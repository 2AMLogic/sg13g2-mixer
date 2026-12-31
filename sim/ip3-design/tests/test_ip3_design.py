"""B-IP3 bench grading on synthetic tones (no PDK, no simulator)."""
import contextlib
import importlib.util
import io
import json
import math
import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SIM.parent))
from sim.bench import runner
from sim.bench.lib import coherent

spec = importlib.util.spec_from_file_location("ip3-bench", SIM / "ip3-design" / "bench.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

KA4 = bench.ka4()
PINS = bench.PIN_SWEEP_DBM
GAIN = 7.0                      # voltage gain from the source's per-tone peak to the IF
A_IIP3 = KA4.source_oc_amplitude_v(-12.0)
FLOOR_V = 1e-9


def cg_db(gain=GAIN):
    """Power gain in dB of a fundamental of amplitude ``gain * V_oc``."""
    pin = -40.0
    return KA4.delivered_power_dbm(gain * KA4.source_oc_amplitude_v(pin)) - pin


def tones(pin, gain=GAIN, saturation_dbm=None, floor=FLOOR_V):
    """Peak volts per reported tone of a cubic, optionally soft-saturating."""
    a = KA4.source_oc_amplitude_v(pin)
    squash = 1.0
    if saturation_dbm is not None:
        squash = 1.0 / (1.0 + (a / KA4.source_oc_amplitude_v(saturation_dbm)) ** 2)
    fund = gain * a * squash
    im3 = gain * a ** 3 / A_IIP3 ** 2 * squash ** 3
    return {"if1": fund, "if2": fund, "im3l": im3, "im3h": im3, "floor_l": floor, "floor_h": floor}


def levels(**kwargs):
    return {pin: {leg: {window: {name: {method: value for method in bench.METHODS}
                                 for name, value in tones(pin, **kwargs).items()}
                        for window in bench.WINDOWS} for leg in ("s1", "s2")} for pin in PINS}


def intercept_keys(value):
    """Every key in a nested record that carries an intercept value."""
    if isinstance(value, dict):
        return [k for k in value if k.startswith(("iip3_", "per_point_iip3"))] + [
            k for v in value.values() for k in intercept_keys(v)]
    return []


class AssessTests(unittest.TestCase):
    def assert_no_value(self, iip3, fits, failures):
        self.assertEqual(intercept_keys(iip3) + intercept_keys(fits), [])
        text = json.dumps([iip3, fits, failures])
        self.assertNotRegex(text, r"-?\d+\.\d+\)? dBm\) and|IIP3 \(-?\d")

    def test_linear_region_reports_both_sidebands_and_slopes(self):
        iip3, fits, failures = bench.assess(levels(), cg_db())
        self.assertEqual((iip3["status"], failures), ("ok", []))
        self.assertAlmostEqual(iip3["iip3_dbm"], -12.0, places=6)
        for side in bench.SIDES:
            self.assertAlmostEqual(iip3["iip3_dbm_by_sideband"][side], -12.0, places=6)
            self.assertAlmostEqual(iip3["slopes_db_per_db"][side]["fund"], 1.0, places=6)
            self.assertAlmostEqual(iip3["slopes_db_per_db"][side]["im3"], 3.0, places=6)
        self.assertEqual(len(fits), 8)

    def test_every_level_compressed_including_the_lowest(self):
        result = bench.assess(levels(saturation_dbm=-46.0), cg_db())
        self.assertEqual(result[0]["status"], "compression-contaminated")
        self.assert_no_value(*result)

    def test_uniformly_compressed_set_the_fit_alone_would_accept(self):
        # 2 dB below small signal with ideal slopes: only the outside reference can see it.
        low = levels(gain=GAIN * 10 ** (-2 / 20))
        self.assertEqual(bench.fit_path(bench.path_points(low, "s1", "w1", "python_dft_v"))["status"], "ok")
        result = bench.assess(low, cg_db())
        self.assertEqual(result[0]["status"], "compression-contaminated")
        self.assert_no_value(*result)

    def test_upper_levels_in_compression(self):
        result = bench.assess(levels(saturation_dbm=-30.0), cg_db())
        self.assertEqual(result[0]["status"], "compression-contaminated")
        self.assert_no_value(*result)

    def test_im3_at_the_floor_is_not_called_compression(self):
        result = bench.assess(levels(floor=1e-3), cg_db())
        self.assertEqual(result[0]["status"], "unavailable")
        self.assert_no_value(*result)

    def test_failed_gate_is_its_own_status(self):
        result = bench.assess(levels(), cg_db(), ["-40 dBm s1/w1 if1: step-halving delta 0.3 dB"])
        self.assertEqual(result[0]["status"], "gate-failed")
        self.assert_no_value(*result)

    def test_intercept_that_moves_with_the_step_fails_its_gate(self):
        moved = levels()
        for pin in PINS:
            for window in bench.WINDOWS:
                for name in ("im3l", "im3h"):
                    for method in bench.METHODS:
                        moved[pin]["s2"][window][name][method] *= 10 ** (0.4 / 20)
        result = bench.assess(moved, cg_db())
        self.assertEqual(result[0]["status"], "gate-failed")
        self.assert_no_value(*result)


SMALL_LO, N = 200, 1024


def synthetic_leg(pin, leg, **kwargs):
    """One leg as ``run_leg`` returns it, two windows of ``N`` samples."""
    amplitudes = tones(pin, **kwargs)
    samples = [sum(a * math.cos(2 * math.pi * KA4.BINS[name] * i / N) for name, a in amplitudes.items())
               for i in range(N)]
    lo = [0.42 * math.cos(2 * math.pi * SMALL_LO * i / N) for i in range(N)]
    design = bench.v5()
    prints = {f"a_{grid}_{quantity}": 0.8 for grid in design.GRIDS for quantity, _, _ in design.extrema_specs()}
    for window in bench.WINDOWS:
        for name, index in KA4.BINS.items():
            prints[f"a_{window}_{name}"] = coherent.dft_amplitude(samples, index)
        prints[f"a_{window}_lo"] = coherent.dft_amplitude(lo, SMALL_LO)
    return {"pin_dbm": pin, "leg": leg, "dt_s": runner.leg_steps()[leg], "n_window": N, "wall_s": 1.0,
            "fft_wall_s": 0.5, "prints": prints, "samples": samples * 2, "lo_samples": lo * 2,
            "raw_time_points": 2 * N, "deck_sha256": "sha256:0"}


CONTEXT = {"cap_s": 1200.0, "toolchain": {"design": {"mixer.spice": "sha256:0"}},
           "known_answer": {"pass": True}, "reference": {"cg_db": cg_db()}, "steps": bench.leg_steps()}


class SolverSweepTests(unittest.TestCase):
    """The step-sensitivity diagnostic: one drive level per setting, deltas and no IIP3."""

    def test_settings_parse_and_default_is_the_empty_card(self):
        self.assertEqual(bench.sweep_settings(["default", "reltol=1e-4", "method=gear,maxord=2"]),
                         [("default", {}), ("reltol=1e-4", {"reltol": "1e-4"}),
                          ("method=gear,maxord=2", {"method": "gear", "maxord": "2"})])
        for tokens in (["default", "default"], ["reltol=1e-4", "reltol=1e-4"], ["reltol"], ["a=1 2"]):
            with self.assertRaises(ValueError):
                bench.sweep_settings(tokens)

    def test_sweep_and_probe_together_are_refused(self):
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit) as stop:
            bench.main(["--solver-sweep", "default", "--probe", "-44"])
        self.assertEqual(stop.exception.code, 2)

    def test_options_is_refused_with_a_sweep_and_when_malformed(self):
        for argv in (["--solver-sweep", "default", "--options", "reltol=1e-5"],
                     ["--options", "reltol"], ["--options", "reltol=1e-5,reltol=1e-4"],
                     ["--options", "reltol=1e-5 method=gear"]):
            with self.subTest(argv=argv), mock.patch("sys.stderr"), self.assertRaises(SystemExit) as stop:
                bench.main(argv)
            self.assertEqual(stop.exception.code, 2)

    def test_step_deltas_are_signed_per_tone_window_and_method(self):
        moved = levels()
        for window in bench.WINDOWS:
            moved[-44.0]["s2"][window]["im3l"]["deck_fft_v"] /= 10 ** (0.2 / 20)
        deltas = bench.step_deltas({-44.0: moved[-44.0]})
        self.assertAlmostEqual(deltas["im3l"]["w1"]["deck_fft_v"], 0.2, places=6)     # the step reads higher
        self.assertAlmostEqual(deltas["im3l"]["w1"]["python_dft_v"], 0.0, places=12)
        self.assertAlmostEqual(deltas["im3l"]["w2"]["deck_fft_v"], 0.2, places=6)
        self.assertAlmostEqual(deltas["if1"]["w2"]["python_dft_v"], 0.0, places=12)
        self.assertAlmostEqual(bench.worst_db(deltas, ("im3l", "im3h")), 0.2, places=6)
        self.assertEqual(bench.worst_db(deltas, ("if1", "if2")), 0.0)
        self.assertEqual(bench.setting_label({}), "ngspice defaults")
        self.assertEqual(bench.setting_label({"reltol": "1e-4", "method": "gear"}), "reltol=1e-4 method=gear")

    def sweep(self, work, out, pin, steps, tokens, fake_leg):
        with (mock.patch.object(runner, "BIN_LO", SMALL_LO), mock.patch.object(bench, "run_leg") as leg,
              contextlib.redirect_stdout(io.StringIO()) as printed):
            leg.side_effect = fake_leg
            code = bench.solver_sweep("ngspice", work, pin, steps, bench.sweep_settings(tokens), out,
                                      cap_s=CONTEXT["cap_s"], toolchain=CONTEXT["toolchain"],
                                      known_answer=CONTEXT["known_answer"])
            calls = leg.call_args_list
        return code, json.loads(Path(out).read_text(encoding="utf-8")), calls, printed.getvalue()

    def test_sweep_runs_each_setting_and_records_deltas_without_an_intercept(self):
        with tempfile.TemporaryDirectory() as work:
            for link in ("models", "osdi", "mixer.spice"):
                os.symlink("target-" + link, os.path.join(work, link))
            out = os.path.join(work, "sweep.json")

            def fake_leg(ngspice, workdir, cap_s, pin, leg, dt, options=None):
                return f"m{abs(pin):g}-{leg}", synthetic_leg(pin, leg)

            code, record, calls, printed = self.sweep(work, out, -48.0, bench.leg_steps(),
                                                      ["default", "reltol=1e-4", "trtol=0.1"], fake_leg)
        self.assertEqual((code, record["pass"], record["failures"]), (0, True, []))
        self.assertEqual([s["name"] for s in record["settings"]], ["default", "reltol=1e-4", "trtol=0.1"])
        self.assertEqual([call.args[6] for call in calls],
                         [{}, {}, {"reltol": "1e-4"}, {"reltol": "1e-4"}, {"trtol": "0.1"}, {"trtol": "0.1"}])
        self.assertEqual(len({call.args[1] for call in calls}), 3)   # a directory per setting
        self.assertEqual(record["command"], "sim/ip3-design/run.sh --solver-sweep default reltol=1e-4 trtol=0.1")
        self.assertEqual(record["iip3"], {"status": "diagnostic",
                                          "reason": "one drive level per setting: no slope fit, so no IIP3"})
        self.assertEqual(intercept_keys(record), [])
        self.assertNotIn("fits", record)
        self.assertNotIn("solver_options", record["protocol"])
        self.assertEqual(record["protocol"]["pin_sweep_dbm_per_tone"], [-48.0])
        self.assertEqual(record["protocol"]["legs"], {"s1": "12.5 ps", "s2": "6.25 ps"})
        self.assertIn("no IIP3", record["row_claim"])
        self.assertEqual(record["known_answer"], CONTEXT["known_answer"])
        self.assertEqual(record["wall_clock_cap_s_per_leg"], CONTEXT["cap_s"])
        for setting in record["settings"]:
            self.assertEqual((setting["pin_dbm_per_tone"], set(setting["legs"])), (-48.0, {"s1", "s2"}))
            self.assertEqual(setting["power_dbm"]["s1"], setting["power_dbm"]["s2"])   # ideal tones: no step error
            self.assertEqual(bench.worst_db(setting["step_halving_db"], KA4.REPORT_TONES), 0.0)
            self.assertEqual((setting["failures"], setting["m4_failures"]), ([], []))
            self.assertEqual(setting["deltas"]["if"]["step_halving_db"], 0.0)
        self.assertEqual(printed.count("): IM3 step-halving"), 3)      # one line per setting, as each completes
        self.assertRegex(bench.sweep_line(record["settings"][1]),
                         r"^reltol=1e-4 \(reltol=1e-4\): IM3 step-halving 0\.0000 dB, IF tones 0\.0000 dB; "
                         r"IM3 low .* -> .* dBm, high .* -> .* dBm; time points 2048 / 2048; wall 1 / 1 s$")

    def test_sweep_record_names_a_cap_stop_and_keeps_what_ran(self):
        with tempfile.TemporaryDirectory() as work:
            for link in ("models", "osdi", "mixer.spice"):
                os.symlink("target-" + link, os.path.join(work, link))
            out = os.path.join(work, "sweep.json")
            stop = runner.CapExceeded("m44-s1", 1200.0, 1200.5)
            legs = iter([(f"m44-{n}", synthetic_leg(-44.0, n)) for n in ("s1", "s2")])

            def fake_leg(ngspice, workdir, cap_s, pin, leg, dt, options=None):
                item = next(legs, stop)
                if isinstance(item, Exception):
                    raise item
                return item

            code, record, calls, printed = self.sweep(work, out, -44.0, bench.leg_steps(1),
                                                      ["default", "trtol=0.1"], fake_leg)
        self.assertEqual((code, record["pass"]), (bench.EXIT_STOPPED, False))
        self.assertEqual((record["stopped"]["setting"], record["stopped"]["leg"]), ("trtol=0.1", "m44-s1"))
        self.assertEqual([s["name"] for s in record["settings"]], ["default"])
        self.assertEqual(len(calls), 3)
        self.assertEqual(record["protocol"]["legs"], {"s1": "6.25 ps", "s2": "3.125 ps"})
        self.assertEqual(record["command"], "sim/ip3-design/run.sh --solver-sweep default trtol=0.1 --refine 1 "
                                             "--pin-dbm -44")
        self.assertTrue(any("reached the cap" in line for line in record["failures"]))
        self.assertIn("sweep stopped, no IIP3 to report", printed)


class RecordTests(unittest.TestCase):
    def record(self, options=None, **kwargs):
        legs = {f"m{abs(pin):g}-{leg}": synthetic_leg(pin, leg, **kwargs) for pin in PINS for leg in ("s1", "s2")}
        with mock.patch.object(runner, "BIN_LO", SMALL_LO):
            return bench.make_record(legs, **CONTEXT, options=options)

    def test_record_carries_the_reading_netlist_and_validity(self):
        record = self.record()
        self.assertTrue(record["pass"], record["failures"])
        self.assertEqual(record["iip3"]["status"], "ok")
        self.assertAlmostEqual(record["iip3"]["iip3_dbm"], -12.0, places=5)
        self.assertEqual(record["netlist"], {"mixer.spice": "sha256:0"})
        self.assertEqual(record["raw_time_points"], {tag: 2 * N for tag in record["deck_sha256"]})
        self.assertEqual(record["wall_clock_s"]["fft_m48-s1"], 0.5)
        self.assertEqual(record["wall_clock_s"]["ngspice_m48-s1"], 1.0)
        self.assertIn("resample.py", record["protocol"]["sampling"])
        self.assertEqual(record["protocol"]["solver_options"], bench.SOLVER_OPTIONS)
        self.assertEqual(record["protocol"]["pin_sweep_dbm_per_tone"], list(PINS))
        self.assertEqual(len(record["hbt_extrema"]), 6)
        # vce = vbe = ic = 0.8 everywhere: ic/Nx is far above the window.
        self.assertFalse(record["model_validity"]["inside"])
        self.assertIn("outside model validity", record["row_claim"])
        json.dumps(record, allow_nan=False)

    def test_refined_step_pair_is_stated(self):
        self.assertEqual(bench.leg_steps(1), {"s1": runner.DT_S / 2, "s2": runner.DT_S / 4})
        record = bench.stopped_record(runner.CapExceeded("m48-s2", 1200.0, 1200.5), {}, levels=PINS,
                                      **{**CONTEXT, "steps": bench.leg_steps(1)})
        self.assertEqual(record["protocol"]["legs"], {"s1": "6.25 ps", "s2": "3.125 ps"})
        self.assertEqual(record["protocol"]["fft_length_by_step"], {"s1": 2 ** 20, "s2": 2 ** 21})
        self.assertIn("--refine 1", record["command"])

    def test_compressed_record_has_no_value(self):
        record = self.record(saturation_dbm=-46.0)
        self.assertFalse(record["pass"])
        self.assertEqual(record["iip3"]["status"], "compression-contaminated")
        self.assertEqual(intercept_keys(record["iip3"]) + intercept_keys(record["fits"]), [])

    def test_cap_stop_is_distinct_and_has_no_value(self):
        record = bench.stopped_record(runner.CapExceeded("m44-s1", 1200.0, 1200.5), {"m40-s1": 3.0},
                                      levels=PINS, **CONTEXT)
        self.assertEqual((record["status"], record["iip3"]["status"]), ("stopped", "stopped"))
        self.assertNotIn("fits", record)
        self.assertEqual(intercept_keys(record["iip3"]), [])

    def test_recorded_command_replays_the_same_options_card(self):
        """The command a record stores, fed back to the CLI, composes a deck
        with the ``.options`` card the record was made under."""
        def card(argv):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(bench.main([*argv, "--dump-deck"]), 0)
            return [line for line in out.getvalue().split("\n") if line.startswith(".options")]

        for options in (bench.SOLVER_OPTIONS, {"reltol": "1e-5"}, {"reltol": "1e-4", "method": "gear"}):
            with self.subTest(options=options):
                program, *argv = shlex.split(self.record(options=options)["command"])
                self.assertEqual(program, "sim/ip3-design/run.sh")
                self.assertEqual(card(argv), [runner.options_card(options).strip()])

    def test_empty_or_repeated_option_is_refused(self):
        for argv in (["--options", ""], ["--options", "reltol=1e-4", "--options", "reltol=1e-5"],
                     ["--options", "", "--solver-sweep", "default"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), \
                    contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as caught:
                bench.main([*argv, "--dump-deck"])
            self.assertEqual(caught.exception.code, 2)

    def test_invalid_reading_settings_stop_before_simulator_preflight(self):
        invalid = (
            (["--options", "reltoll=1e-5"], "reltoll"),
            (["--options", "RELTOL=1e-4", "--options", "reltol=1e-5"], "repeated"),
            (["--options", "temp=85"], "temp"),
            (["--options", "method=gaer"], "method"),
            (["--options", "trtol=1oops"], "trtol"),
            (["--options", "reltol=0"], "reltol"),
            (["--options", "reltol=0.001e309"], "reltol"),
            (["--options", "reltol=5e-324"], "reltol"),
        )
        for mode in ([], ["--probe", "-44"], ["--dump-deck"]):
            for flags, message in invalid:
                with self.subTest(mode=mode, flags=flags), contextlib.redirect_stderr(io.StringIO()) as err:
                    with (mock.patch.object(runner, "require_pinned_ngspice", side_effect=AssertionError),
                          self.assertRaises(SystemExit) as stop):
                        bench.main([*mode, *flags])
                    self.assertEqual(stop.exception.code, 2)
                    self.assertIn(message, err.getvalue())

    def test_options_override_is_stated_and_spelled_out_in_the_command(self):
        """A reading run under ``--options`` states it where the bench's setting
        is stated, and its command reproduces it from any later default."""
        default = self.record()
        self.assertEqual((default["command"], default["protocol"]["solver_options"]),
                         ("sim/ip3-design/run.sh", bench.SOLVER_OPTIONS))
        self.assertEqual(self.record(options=bench.SOLVER_OPTIONS)["command"], "sim/ip3-design/run.sh")
        for options, command in (({"reltol": "1e-5"}, "sim/ip3-design/run.sh --options reltol=1e-5"),
                                 ({"reltol": "1e-4", "method": "gear"},
                                  "sim/ip3-design/run.sh --options reltol=1e-4 --options method=gear")):
            with self.subTest(options=options):
                record = self.record(options=options)
                self.assertTrue(record["pass"], record["failures"])
                self.assertEqual(record["protocol"]["solver_options"], options)
                self.assertEqual(record["command"], command)
        stopped = bench.stopped_record(runner.CapExceeded("m44-s1", 1200.0, 1200.5), {}, levels=PINS,
                                       **{**CONTEXT, "steps": bench.leg_steps(1)}, options={"reltol": "1e-5"})
        self.assertEqual(stopped["command"], "sim/ip3-design/run.sh --options reltol=1e-5 --refine 1")
        self.assertEqual(stopped["protocol"]["solver_options"], {"reltol": "1e-5"})


class PreconditionTests(unittest.TestCase):
    def test_deck_has_two_tones_in_place_of_the_v5_source(self):
        deck = bench.compose_deck(-44.0, runner.DT_S, "samples-m44-s1.txt")
        sources = [line.split() for line in deck.splitlines() if line.startswith("vrf")]
        self.assertEqual([s[:3] for s in sources], [["vrf1", "srcrf", "srcmid"], ["vrf2", "srcmid", "0"]])
        for source, index in zip(sources, (16000, 16050)):
            self.assertAlmostEqual(float(source[-1].rstrip(")g")) * 1e9, index * runner.BIN_HZ, places=3)
        self.assertIn("Xdut RF LO_P LO_N", deck)
        # The IF record is the simulator's own points, written raw; its bins
        # are read from the resampled record by the circuit-less pass below.
        self.assertIn("tran 1.25e-11 1.63842e-05 3.2766e-06 1.25e-11\nset filetype=binary\n"
                      "write samples-m44-s1-raw.bin v(ifd)\nset filetype=ascii\n", deck)
        self.assertNotIn("wrdata samples-m44-s1.txt", deck)
        # The margin moves where the saved points start, not V5's LO record.
        self.assertIn("setplot tran1\nlet lin-tstart = 3.2768e-06\n", deck)
        for index in (14, 64, 114, 164, 39, 139):
            self.assertNotIn(f"= am[{index}]", deck)

    def test_lo_grid_start_survives_a_leading_post_block_comment(self):
        post = bench.v5().post_block

        def commented(*args, **kwargs):
            return "* LO and device reads\n" + post(*args, **kwargs)

        with mock.patch.object(bench.v5(), "post_block", commented):
            deck = bench.compose_deck(-44.0, runner.DT_S, "samples.txt")
        self.assertIn("setplot tran1\nlet lin-tstart = 3.2768e-06\n", deck)

    def test_deck_carries_the_bench_solver_options_before_temp(self):
        def cards(deck):
            return [line for line in deck.split("\n") if line.startswith(".options")]

        for setting in ({"reltol": "1e-4", "method": "gear"}, {}):
            with self.subTest(setting=setting), mock.patch.object(bench, "SOLVER_OPTIONS", setting):
                card = runner.options_card(setting).strip()
                for pin, dt in ((-44.0, runner.DT_S), (-40.0, runner.DT_S / 4)):
                    deck = bench.compose_deck(pin, dt, "samples.txt")
                    self.assertEqual(cards(deck), [card] if card else [])
                    if card:
                        self.assertLess(deck.index(card + "\n"), deck.index(".temp 27"))
                self.assertEqual(cards(bench.deck_body(-44.0)), [card] if card else [])
                v5 = bench.v5()
                self.assertEqual(cards(v5.compose_deck(-40.0, runner.DT_S, "samples.txt")),
                                 [runner.options_card(v5.SOLVER_OPTIONS).strip()])
        # An explicit setting overrides the tree's; an empty one leaves no card.
        self.assertEqual(cards(bench.deck_body(-44.0, {"reltol": "1e-4", "method": "gear"})),
                         [".options reltol=1e-4 method=gear"])
        self.assertEqual(cards(bench.deck_body(-44.0, {})), [])
        # A caller of the shared fixture selects its own solver settings.
        self.assertEqual(cards(bench.v5().deck_body(-40.0)), [])

    def test_known_answer_sources_hash_the_resampling_module(self):
        self.assertIn("sim/bench/lib/resample.py", bench.KA4_SOURCES)
        self.assertTrue(all(os.path.isfile(SIM.parent / name) for name in bench.KA4_SOURCES))

    def test_known_answer_deck_carries_the_options_it_is_given(self):
        body = bench.ka4().deck_body(-30.0, options={"reltol": "1e-4"})
        self.assertIn("\n.options reltol=1e-4\nvrf1 srcrf", body)
        self.assertNotIn(".options", bench.ka4().deck_body(-30.0))

    def test_dump_deck_carries_the_options_given(self):
        cases = (
            ([], ".options reltol=1e-4"),
            (["--options", "RELTOL=1e-5,method=GEAR", "--options", "TrTol=70"],
             ".options reltol=1e-5 method=gear trtol=70"),
        )
        for extra, card in cases:
            with self.subTest(extra=extra), contextlib.redirect_stdout(io.StringIO()) as printed:
                self.assertEqual(bench.main(["--dump-deck", "--pin-dbm", "-44", *extra]), 0)
            self.assertEqual([line for line in printed.getvalue().split("\n") if line.startswith(".options")],
                             [card])

    def test_deck_counts_the_simulators_own_time_points(self):
        deck = bench.compose_deck(-44.0, runner.DT_S, "samples.txt")
        self.assertIn("set numdgt=15\nsetplot tran1\nlet a_raw_points = length(time)\n"
                      "print a_raw_points\n.endc", deck)

    def test_leg_resamples_the_raw_record_and_reads_it_in_a_second_pass(self):
        """``run_leg`` is the sampling path KA4 runs (issue #274): the circuit
        deck's raw record goes through ``runner.resample_file`` and its bins
        come from ``runner.fft_pass``, the circuit-less deck half of M1."""
        deck = bench.compose_deck(-44.0, runner.DT_S, "samples.txt")
        self.assertIn("set filetype=binary\nwrite samples-raw.bin v(ifd)", deck)
        with tempfile.TemporaryDirectory() as work:
            log = "a_raw_points = 4.898000e+03\n"
            with (mock.patch.object(bench.runner, "run_capped", return_value=(log, 2.0)) as capped,
                  mock.patch.object(bench.runner, "parse_samples", return_value=[0.0] * 2 * N),
                  mock.patch.object(bench.runner, "resample_file", return_value=([0.0], [0.1], 4898)) as resampled,
                  mock.patch.object(bench.runner, "fft_pass", return_value=({"a_w1_if": 0.1}, 0.5)) as fft,
                  contextlib.redirect_stdout(io.StringIO())):
                tag, leg = bench.run_leg("ngspice", work, 1200.0, -44.0, "s1", runner.DT_S)
        self.assertEqual(tag, "m44-s1")
        self.assertEqual(resampled.call_args.args[0], os.path.join(work, "samples-m44-s1-raw.bin"))
        self.assertEqual(resampled.call_args.args[1], runner.DT_S)
        self.assertEqual(fft.call_args.args[1:9],
                         (work, "m44-s1", runner.DT_S, [0.0], [0.1], KA4.BINS, bench.v5().IF_SENSE, "B-IP3"))
        self.assertEqual((capped.call_count, resampled.call_count, fft.call_count), (1, 1, 1))
        self.assertEqual((leg["samples"], leg["raw_time_points"]), ([0.1], 4898))
        self.assertEqual((leg["wall_s"], leg["fft_wall_s"]), (2.0, 0.5))
        self.assertEqual(leg["prints"]["a_w1_if"], 0.1)
        self.assertEqual(leg["prints"]["a_raw_points"], 4898.0)

    def test_the_fft_pass_runs_on_what_is_left_of_the_legs_cap(self):
        """A delayed second pass stops the leg as a delayed transient does."""
        def capped(ngspice, deck_text, workdir, tag, cap_s):
            if tag.endswith("-fft"):
                raise runner.CapExceeded(tag, cap_s, cap_s + 0.5)
            return "a_raw_points = 4.898e+03\n", 700.0

        for label, side_effect, budgets, wall in (
                ("delayed FFT", capped, [1200.0, 500.0], 1200.5),
                ("nothing left", lambda *args: ("a_raw_points = 4.898e+03\n", 1200.0), [1200.0], 1200.0)):
            with (self.subTest(label), tempfile.TemporaryDirectory() as work,
                  mock.patch.object(bench.runner, "run_capped", side_effect=side_effect) as simulator,
                  mock.patch.object(bench.runner, "parse_samples", return_value=[0.0] * 2 * N),
                  mock.patch.object(bench.runner, "resample_file",
                                    return_value=([0.0] * 2 * N, [0.1] * 2 * N, 4898)),
                  mock.patch.object(bench.runner, "step_plan", return_value=(2 * N, N, 0.0, 1.0)),
                  contextlib.redirect_stdout(io.StringIO())):
                with self.assertRaises(runner.CapExceeded) as stop:
                    bench.run_leg("ngspice", work, 1200.0, -44.0, "s1", runner.DT_S)
                self.assertEqual((stop.exception.tag, stop.exception.wall_s), ("m44-s1", wall))
                self.assertEqual([call.args[4] for call in simulator.call_args_list], budgets)

    def test_leg_refuses_a_raw_record_that_disagrees_with_the_deck_count(self):
        with tempfile.TemporaryDirectory() as work:
            with (mock.patch.object(bench.runner, "run_capped", return_value=("a_raw_points = 4e+03\n", 2.0)),
                  mock.patch.object(bench.runner, "resample_file", return_value=([0.0], [0.1], 4898)),
                  contextlib.redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError)):
                bench.run_leg("ngspice", work, 1200.0, -44.0, "s1", runner.DT_S)

    def test_failed_known_answer_refuses(self):
        with self.assertRaises(SystemExit):
            bench.check_ka4(1, __file__)
        with mock.patch("builtins.open", mock.mock_open(read_data=b'{"pass": false, "case": "nominal"}')):
            with self.assertRaises(SystemExit):
                bench.check_ka4(0, __file__)

    def test_solver_options_reach_the_known_answer_command_and_its_check(self):
        options = {"reltol": "1e-4", "method": "gear"}
        ka4_record = {"pass": True, "case": "nominal", "expected": {"iip3_avail_dbm": 1.25},
                      "deltas": {"iip3_error_db": 0.09}, "tolerances_db": {"iip3": 0.5},
                      "protocol": {"solver_options": options}}
        with tempfile.TemporaryDirectory() as work:
            path = os.path.join(work, "ka4-record.json")

            def fake_run(argv):
                Path(path).write_text(json.dumps(ka4_record), encoding="utf-8")
                return mock.Mock(returncode=0)

            with mock.patch.object(bench.subprocess, "run", side_effect=fake_run) as run:
                summary = bench.run_ka4("ngspice", work, options)
                self.assertEqual(run.call_args.args[0][-4:], ["--options", "reltol=1e-4", "--options", "method=gear"])
            self.assertEqual(summary["solver_options"], options)
            Path(path).write_text(json.dumps({**ka4_record, "protocol": {"solver_options": {}}}),
                                  encoding="utf-8")
            with self.assertRaises(SystemExit):          # ran with a setting other than the bench's
                bench.check_ka4(0, path, options)
            Path(path).unlink()
            with self.assertRaises(SystemExit):          # no record written: refused before any design leg
                bench.check_ka4(0, path, options)

    def test_reference_is_bound_to_the_netlist(self):
        with self.assertRaises(SystemExit):
            bench.small_signal_reference("sha256:" + "0" * 64)
        found = bench.small_signal_reference(bench.file_sha256("design/mixer.spice"))
        self.assertIn("v5-design-cg", found["record"])
        self.assertAlmostEqual(found["cg_db"], 6.804, delta=0.3)


if __name__ == "__main__":
    unittest.main()
