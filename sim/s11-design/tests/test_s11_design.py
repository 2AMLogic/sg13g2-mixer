"""Exercise the B-S11 entry point on small, coherent two-window legs (no PDK, no simulator)."""
import cmath
import contextlib
import importlib.util
import io
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SIM.parent))
from sim.bench import preflight, runner
from sim.bench.lib import coherent

spec = importlib.util.spec_from_file_location("s11-bench", SIM / "s11-design" / "bench.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

SMALL = {"BIN_RF": 1000, "BIN_LO": 998, "BIN_IF": 2, "F_IF": 2 * runner.BIN_HZ, "F_LO": 998 * runner.BIN_HZ,
         "F_RF": 1000 * runner.BIN_HZ}
RF_BIN, A_PEAK, PHI = 1000, 3.1622776601683794e-3, 0.3
WINDOWS = ("w1", "w2")


def window_count(dt_s):
    return 2048 * round(runner.DT_S / dt_s)


def load_reflection(name, index, n, rf_hz):
    """The fixture's reflection coefficient at sample ``index`` (complex).

    The switched resistor alternates between its two states at the LO bin.
    A cosine stand-in for the square wave keeps this model band-limited:
    its products with the RF tone leave the RF bin exactly as a square
    wave's do, so the reflected wave there still carries the mean.
    """
    if name == "switched":
        mean = 0.5 * (bench.reflection(bench.R_A) + bench.reflection(bench.R_B))
        swing = 0.5 * (bench.reflection(bench.R_A) - bench.reflection(bench.R_B))
        return mean + swing * complex(math.cos(2.0 * math.pi * SMALL["BIN_LO"] * index / n),
                                      math.sin(2.0 * math.pi * SMALL["BIN_LO"] * index / n))
    if name == "matched":
        return 1e-12   # not exactly zero: a level to read, far below the -40 dB bound
    return bench.expected(name, rf_hz)


def synthetic_leg(dt_s, name, rf_hz, fault=None, deck_mag_db=0.0, deck_phase_deg=0.0):
    """One leg as ``run_case`` hands it to the evaluation, built from the physical load.

    The source drives the load; the wave nodes follow the deck's (possibly
    faulted) definition; the deck half reads the same samples with an
    optional magnitude and phase error.
    """
    n = window_count(dt_s)
    scale = bench.FAULT_Z0 / (bench.FAULT_Z0 + runner.RS_RF) if fault == "z0" else 0.5
    sign = 1.0 if fault == "wave" else -1.0
    src_peak = 2.0 * A_PEAK
    samples = {"a": [], "b": []}
    prints = {}
    for window in WINDOWS:
        chunk = {"a": [], "b": []}
        for i in range(n):
            phase = 2.0 * math.pi * RF_BIN * i / n + PHI
            load = load_reflection(name, i, n, rf_hz)
            src = src_peak * complex(math.cos(phase), math.sin(phase))
            rf = (1.0 + load) * src / 2.0
            a = scale * src
            b = rf + sign * a
            chunk["a"].append(a.real)
            chunk["b"].append(b.real)
        lo = [0.42 * math.cos(2 * math.pi * SMALL["BIN_LO"] * i / n) for i in range(n)]
        prints[f"a_{window}_lo"] = abs(coherent.dft_phasor(lo, SMALL["BIN_LO"]))
        for node in ("a", "b"):
            samples[node].extend(chunk[node])
            phasor = coherent.dft_phasor(chunk[node], RF_BIN)
            prints[f"a_{window}_{node}"] = abs(phasor) * 10 ** (deck_mag_db / 20.0)
            prints[f"a_{window}_{node}_ph"] = math.atan2(phasor.imag, phasor.real) + math.radians(deck_phase_deg)
    return {"dt_s": dt_s, "n_window": n, "wall_s": 1.0, "prints": prints,
            "a": samples["a"], "b": samples["b"], "lo": lo * len(WINDOWS),
            "deck_sha256": "sha256:" + "0" * 64}


def legs_of(name, rf_hz, fault=None, **kwargs):
    return {leg: synthetic_leg(dt, name, rf_hz, fault, **kwargs) for leg, dt in runner.leg_steps().items()}


def dump_deck(*argv):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        status = bench.main(list(argv))
    if status != 0:
        raise AssertionError(f"--dump-deck exited {status}")
    return out.getvalue()


class ClosedFormTests(unittest.TestCase):
    def test_known_answers_are_the_textbook_values(self):
        self.assertEqual(bench.expected("matched", 2.4e9), 0j)
        self.assertAlmostEqual(20 * math.log10(abs(bench.expected("open100", 2.4e9))), -9.542425, places=5)
        w = 2 * math.pi * 2.44140625e9
        zl = 1.0 / (1.0 / 100.0 + 1j * w * 0.5e-12)
        self.assertAlmostEqual(bench.expected("rc", 2.44140625e9), (zl - 50.0) / (zl + 50.0), places=15)
        g = 0.5 * (bench.reflection(bench.R_A) + bench.reflection(bench.R_B))
        self.assertAlmostEqual(bench.expected("switched", 2.44140625e9), g, places=15)
        self.assertAlmostEqual(g, 2.0 / 15.0, places=15)

    def test_tolerances_are_the_stated_ones(self):
        self.assertEqual(bench.KA_DB_TOL, runner.protocol_tolerances()["step_halving"])
        self.assertAlmostEqual(bench.KA_PHASE_TOL_DEG, 0.6635, places=4)
        self.assertAlmostEqual(bench.REL_0_1_DB, 10 ** (0.1 / 20) - 1.0, places=15)
        self.assertEqual(bench.GAMMA_FLOOR, 0.01)
        self.assertAlmostEqual(bench.REL_0_1_DB * bench.GAMMA_FLOOR, 1.158e-4, places=6)
        self.assertEqual(bench.Z0, runner.RS_RF)


class DeckTests(unittest.TestCase):
    def test_fixture_deck_defines_the_waves_and_reads_both_windows(self):
        deck = dump_deck("--dump-deck", "--fixture", "rc")
        for line in ("vrf src 0 SIN(0 6.32455532m 2.44140625g)", "rs src rf 50", "rl rf 0 100", "cl rf 0 0.5p",
                     "ba a 0 V = V(src) * 0.5", "bb b 0 V = V(rf) - V(src) * 0.5",
                     "tran 1.25e-11 1.6384e-05 3.2768e-06 1.25e-11", "linearize np=1048576 v(a) v(b)",
                     "wrdata samples-rc-a.txt v(a)", "wrdata samples-rc-b.txt v(b)",
                     "let a_w1_a = am[16000]", "let a_w1_b_ph = ap[16000]", "let a_w2_a_ph = ap[16000]",
                     "let a_w2_b = am[16000]", "let lin-tstart = time[524288]"):
            self.assertTrue(line in deck, f"missing: {line}")
        self.assertNotIn(".options", deck)

    def test_passive_fixtures_carry_no_pdk_and_the_switched_one_has_an_lo(self):
        for name in bench.FIXTURES:
            deck = dump_deck("--dump-deck", "--fixture", name)
            self.assertNotIn("pre_osdi", deck)
            self.assertNotIn(".lib", deck)
        switched = dump_deck("--dump-deck", "--fixture", "switched")
        self.assertIn("vlo lo 0 PULSE(-1 1 0 1p 1p 204.62248995984p 411.24497991968p)", switched)
        self.assertIn("bload rf 0 I = V(rf) * (0.0225 + 0.0175 * V(lo))", switched)
        self.assertIn("rl rf 0 50", dump_deck("--dump-deck", "--fixture", "matched"))

    def test_negative_controls_change_the_wave_definition_only(self):
        z0 = dump_deck("--dump-deck", "--fixture", "rc", "--fault", "z0")
        self.assertIn("ba a 0 V = V(src) * 0.6", z0)
        self.assertIn("bb b 0 V = V(rf) - V(src) * 0.6", z0)
        self.assertIn("NEGATIVE CONTROL: reference impedance mistaken for 75 ohm", z0)
        wave = dump_deck("--dump-deck", "--fixture", "rc", "--fault", "wave")
        self.assertIn("ba a 0 V = V(src) * 0.5", wave)
        self.assertIn("bb b 0 V = V(rf) + V(src) * 0.5", wave)
        self.assertIn("NEGATIVE CONTROL: reflected wave", wave)

    def test_design_deck_is_the_v5_fixture_with_the_waves(self):
        deck = dump_deck("--dump-deck", "--design")
        for line in ("Xdut RF LO_P LO_N IF_P IF_N VBIAS_EN VDD 0 sg13g2_mixer",
                     "ba a 0 V = V(srcrf) * 0.5", "bb b 0 V = V(RF) - V(srcrf) * 0.5",
                     "pre_osdi osdi/psp103.osdi", ".lib models/cornerHBT.lib hbt_typ",
                     "vlop lop 0 SIN(1.74 0.4472136 2.431640625g)", "print a_w1_lo", "print a_raw_vce_max_gm_p"):
            self.assertTrue(line in deck, f"missing: {line}")
        self.assertEqual(deck.count("tran "), 1)

    def test_design_plan_retunes_rf_and_lo_and_can_switch_the_lo_off(self):
        low = bench.design_deck(15729, True, runner.DT_S, "s")
        ghz = lambda hz: runner.source_frequency(hz, 1e9)
        self.assertIn(f"vrf srcrf 0 SIN(0 6.32455532m {ghz(15729 * runner.BIN_HZ)}g)", low)
        self.assertIn(f"vlop lop 0 SIN(1.74 0.4472136 {ghz(15665 * runner.BIN_HZ)}g)", low)
        self.assertIn("let a_w1_lo = am[15665]", low)   # the LO pin swing is read at the retuned LO bin
        self.assertIn("let a_w2_lo = am[15665]", low)
        self.assertNotIn("am[15936]", low)
        off = bench.design_deck(16275, False, runner.DT_S, "s")
        self.assertIn(f"vrf srcrf 0 SIN(0 6.32455532m {ghz(16275 * runner.BIN_HZ)}g)", off)
        self.assertIn("vlop lop 0 1.74", off)
        self.assertIn("vlon lon 0 1.74", off)
        self.assertNotIn("SIN(1.74 0.4472136", off)
        for name, rf_bin in bench.BAND_BINS:
            self.assertEqual(bench.plan(rf_bin).lo_bin, rf_bin - 64)


class SyntheticTests(unittest.TestCase):
    """The evaluation on synthetic legs; the plan shrinks to 2048-point windows."""

    def setUp(self):
        patcher = mock.patch.multiple(runner, **SMALL)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.rf_hz = RF_BIN * runner.BIN_HZ

    def test_every_fixture_passes_its_known_answer_and_the_gates(self):
        for name in bench.FIXTURES:
            with self.subTest(fixture=name):
                result = bench.evaluate_fixture(legs_of(name, self.rf_hz), RF_BIN, name)
                self.assertEqual(result["failures"], [])
                self.assertEqual(result["known_answer_failures"], [])
                measured = result["measured"]["s1"]["w1"]["python"]
                target = bench.expected(name, self.rf_hz)
                if name == "matched":
                    self.assertLess(measured["db"], -200.0)
                    continue
                self.assertAlmostEqual(measured["db"], 20 * math.log10(abs(target)), places=9)
                self.assertAlmostEqual(measured["re"], target.real, places=12)
                self.assertAlmostEqual(measured["im"], target.imag, places=12)

    def test_each_fault_fails_every_known_answer_but_not_the_gates(self):
        for fault in bench.FAULTS:
            for name in bench.FIXTURES:
                with self.subTest(fault=fault, fixture=name):
                    result = bench.evaluate_fixture(legs_of(name, self.rf_hz, fault), RF_BIN, name, fault)
                    self.assertTrue(result["known_answer_failures"])
                    self.assertEqual(result["failures"], [])

    def test_matched_load_is_graded_by_its_level_and_not_its_phase(self):
        legs = legs_of("matched", self.rf_hz)
        for leg in legs.values():
            leg["prints"].update({k: 1.2 for k in leg["prints"] if k.endswith("_ph") and "_b_ph" in k})
        result = bench.evaluate_fixture(legs, RF_BIN, "matched")
        self.assertEqual(result["failures"], [])
        self.assertEqual(result["known_answer_failures"], [])
        level = bench.gamma(bench.read(legs["s1"], RF_BIN, "w1"), "python")
        self.assertLess(bench.magnitude_db(level), -200.0)

    def test_m1_grades_phase_and_magnitude_on_both_waves(self):
        for kwargs in ({"deck_phase_deg": 0.1}, {"deck_mag_db": 0.06}):
            result = bench.evaluate_fixture(legs_of("open100", self.rf_hz, **kwargs), RF_BIN, "open100")
            self.assertTrue(any("deck FFT vs DFT" in line for line in result["failures"]), kwargs)
            self.assertEqual(result["known_answer_failures"], [])
        clean = bench.evaluate_fixture(legs_of("open100", self.rf_hz, deck_phase_deg=0.02, deck_mag_db=0.04),
                                       RF_BIN, "open100")
        self.assertEqual(clean["failures"], [])

    def test_s11_convergence_is_relative_above_the_floor_and_absolute_below(self):
        base = 0.3 + 0.1j
        small = base * (1.0 + 0.5 * bench.REL_0_1_DB)
        large = base * (1.0 + 2.0 * bench.REL_0_1_DB)
        self.assertEqual(bench.s11_convergence_failures(base, small, "x", "following window"), [])
        self.assertTrue(bench.s11_convergence_failures(base, large, "x", "following window"))
        self.assertTrue(bench.s11_convergence_failures(base, large, "x", "step halving"))
        self.assertIn("step halving", bench.s11_convergence_failures(base, large, "x", "step halving")[0])
        self.assertIn("settling discard", bench.s11_convergence_failures(base, large, "x", "following window")[0])
        turned = base * complex(math.cos(math.radians(0.7)), math.sin(math.radians(0.7)))
        self.assertTrue(bench.s11_convergence_failures(base, turned, "x", "following window"))
        barely = base * complex(math.cos(math.radians(0.5)), math.sin(math.radians(0.5)))
        self.assertEqual(bench.s11_convergence_failures(base, barely, "x", "following window"), [])
        tiny_a, tiny_b = 3e-4j, 1e-4j
        self.assertTrue(bench.s11_convergence_failures(tiny_a, tiny_b, "x", "following window"))
        self.assertEqual(bench.s11_convergence_failures(2e-4j, 1e-4j, "x", "following window"), [])
        zero = bench.s11_convergence_failures(0j, 0j, "x", "following window")
        self.assertEqual(zero, [])

    def test_following_window_and_step_halving_gate_the_design_reading(self):
        legs = legs_of("open100", self.rf_hz)
        n = legs["s1"]["n_window"]
        legs["s1"]["b"] = legs["s1"]["b"][:n] + [v * 10 ** (0.3 / 20) for v in legs["s1"]["b"][n:]]
        legs["s2"]["b"] = [v * 10 ** (-0.3 / 20) for v in legs["s2"]["b"]]
        for leg in legs.values():   # the deck half follows the samples, so only M4 on S11 can fail
            for window, start in (("w1", 0), ("w2", leg["n_window"])):
                phasor = coherent.dft_phasor(leg["b"][start:start + leg["n_window"]], RF_BIN)
                leg["prints"][f"a_{window}_b"], leg["prints"][f"a_{window}_b_ph"] = abs(phasor), cmath.phase(phasor)
        _, _, failures = bench.grade_case(legs, RF_BIN)
        self.assertTrue(any("following window" in line and "S11" in line for line in failures))
        self.assertTrue(any("step halving" in line and "S11" in line for line in failures))
        self.assertFalse(any("incident wave" in line or "deck FFT vs DFT" in line for line in failures))
        deltas = bench.s11_deltas(bench.case_readings(legs, RF_BIN), "python")
        self.assertAlmostEqual(deltas["following_window_db"], 0.3, places=6)
        self.assertAlmostEqual(deltas["step_halving_db"], 0.6, places=6)   # w2 of s1 moved the other way

    def test_incident_wave_amplitude_is_gated_in_db(self):
        legs = legs_of("rc", self.rf_hz)
        n = legs["s2"]["n_window"]
        legs["s2"]["a"] = legs["s2"]["a"][:n] + [v * 10 ** (0.2 / 20) for v in legs["s2"]["a"][n:]]
        reading = bench.read(legs["s2"], RF_BIN, "w2")
        legs["s2"]["prints"].update({"a_w2_a": abs(reading["a"]["python"]) * 10 ** (0.2 / 20)})
        _, _, failures = bench.grade_case(legs, RF_BIN)
        self.assertTrue(any("s2 incident wave" in line and "following-window" in line for line in failures))

    def test_design_reading_reports_s11_without_grading_it_against_r2(self):
        legs = legs_of("open100", self.rf_hz)
        point, failures = bench.evaluate_design(legs, RF_BIN, True, "mid/on: ")
        self.assertEqual(failures, [])
        self.assertAlmostEqual(point["s11"]["db"], -9.542425, places=5)
        self.assertEqual(point["lo_hz"], 998 * runner.BIN_HZ)
        self.assertFalse(point["r2"]["below_threshold"])
        self.assertEqual(point["r2"]["threshold_db"], -10.0)
        self.assertIn("no row is claimed", point["r2"]["status"])
        self.assertAlmostEqual(point["lo_pin_diff_peak_v"]["s1"]["w1"], 0.42, places=9)
        point, failures = bench.evaluate_design(legs, RF_BIN, False, "mid/off: ")
        self.assertIsNone(point["lo_hz"])
        self.assertIn("does not satisfy R2", point["r2"]["status"])
        self.assertNotIn("lo_pin_diff_peak_v", point)
        legs = legs_of("matched", self.rf_hz)
        point, _ = bench.evaluate_design(legs, RF_BIN, True, "mid/on: ")
        self.assertTrue(point["r2"]["below_threshold"])

    def test_lo_pin_swing_is_gated_when_the_lo_is_on(self):
        legs = legs_of("open100", self.rf_hz)
        n = legs["s2"]["n_window"]
        legs["s2"]["lo"] = legs["s2"]["lo"][:n] + [v * 10 ** (0.3 / 20) for v in legs["s2"]["lo"][n:]]
        phasor = coherent.dft_phasor(legs["s2"]["lo"][n:], SMALL["BIN_LO"])
        legs["s2"]["prints"]["a_w2_lo"] = abs(phasor)
        _, failures = bench.evaluate_design(legs, RF_BIN, True, "mid/on: ")
        self.assertTrue(any("lo" in line and "following-window" in line for line in failures))
        legs = legs_of("open100", self.rf_hz)
        for leg in legs.values():
            leg["prints"].update({"a_w1_lo": 0.0, "a_w2_lo": 0.0})
        point, failures = bench.evaluate_design(legs, RF_BIN, True, "mid/on: ")
        self.assertTrue(any("missing positive LO pin swing" in line for line in failures))
        self.assertEqual(point["deltas"]["lo_pin_swing"], {})

    def test_record_states_the_protocol_and_is_strict_json(self):
        ka = {name: bench.evaluate_fixture(legs_of(name, self.rf_hz), RF_BIN, name) for name in bench.FIXTURES}
        controls = {fault: {name: bench.evaluate_fixture(legs_of(name, self.rf_hz, fault), RF_BIN, name, fault)
                            for name in bench.FIXTURES} for fault in bench.FAULTS}
        legs = legs_of("rc", self.rf_hz)
        design = {("mid", RF_BIN, "on"): bench.evaluate_design(legs, RF_BIN, True, "mid/on: ")}
        all_legs = {f"{name}-ka-{leg}": data for name in bench.FIXTURES
                    for leg, data in legs_of(name, self.rf_hz).items()}
        with mock.patch.object(bench.v5(), "model_validity", return_value={"inside": True}):
            record = bench.make_record("design", ka, controls, design,
                                       {"wall_clock_s": {}, "deck_sha256": {}, "legs": all_legs},
                                       {"design": {"mixer.spice": "sha256:abc"}}, 1200.0, 0.5)
        self.assertTrue(record["pass"], record["failures"])
        self.assertEqual(record["netlist"], {"mixer.spice": "sha256:abc"})
        self.assertEqual(record["wall_clock_s"]["post_processing"], 0.5)
        protocol = record["protocol"]
        self.assertEqual(protocol["reference_impedance_ohm"], 50.0)
        self.assertEqual(protocol["window_points"], 2 ** 19)
        self.assertEqual(protocol["fft_length_by_step"], {"s1": 2 ** 19, "s2": 2 ** 20})
        self.assertEqual(protocol["settle_discard_s"], 3.2768e-6)
        self.assertIn("0 dBm available", protocol["lo_drive"])
        self.assertEqual(protocol["tones_hz"]["low"],
                         {"rf": 15729 * runner.BIN_HZ, "lo": (15729 - SMALL["BIN_IF"]) * runner.BIN_HZ,
                          "if": runner.F_IF})
        self.assertEqual(record["row_claim"], "none: R2 is a typ-corner reading; no row is claimed met")
        self.assertFalse(record["r2_comparison"]["on"]["below_threshold_at_every_point"])
        json.dumps(record, allow_nan=False)
        ka_record = bench.make_record("known-answer", ka, controls, {}, {"wall_clock_s": {}, "deck_sha256": {}, "legs": {}}, {}, 1200.0, 0.5)
        self.assertNotIn("measured", ka_record)
        self.assertTrue(ka_record["pass"])
        self.assertIn("B-S11 known answers", bench.summary_line(ka_record))
        self.assertIn("LO off (does not satisfy R2)", bench.summary_line(record))


class PhasePathTests(unittest.TestCase):
    def test_phasor_returns_amplitude_and_phase(self):
        n = 256
        for phase in (0.0, math.pi / 2, 0.7, -2.0):
            tone = [0.3 * math.cos(2.0 * math.pi * 5 * i / n + phase) for i in range(n)]
            phasor = coherent.dft_phasor(tone, 5)
            self.assertAlmostEqual(abs(phasor), 0.3, places=12)
            self.assertAlmostEqual(abs(phasor - 0.3 * cmath.exp(1j * phase)), 0.0, places=12)
        self.assertAlmostEqual(coherent.dft_phasor([0.25 + 0.1 * math.cos(2.0 * math.pi * 7 * i / n) for i in range(n)], 7).real, 0.1, places=12)

    def test_phasor_rejects_bad_bins_like_amplitude(self):
        for samples, index in (([0.0] * 8, 4), ([0.0] * 8, -1), ([], 1)):
            with self.assertRaises(ValueError):
                coherent.dft_phasor(samples, index)

    def test_deck_half_prints_the_phase_on_request(self):
        plain = coherent.window_fft("a", {"a": 64}, 8, "w1", 0)
        phased = coherent.window_fft("a", {"a": 64}, 8, "w1", 0, phase=True)
        self.assertNotIn("ph(", plain)
        for line in ("let ap = ph(v(a))", "let a_w1_a_ph = ap[64]", "print a_w1_a_ph"):
            self.assertIn(line, phased)
        self.assertIn("print a_w1_a\n", phased)


class PreflightTests(unittest.TestCase):
    """The entry point on the design-stage gate (sim/bench/preflight.py)."""

    def test_a_refused_gate_stops_the_design_reading_before_any_leg(self):
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(runner, "require_pinned_ngspice", return_value="ngspice-46"), \
             mock.patch.object(bench.v5(), "pins", return_value={}), \
             mock.patch.object(bench, "coherence_gate", return_value=True), \
             mock.patch.object(preflight, "prepare", side_effect=SystemExit("gate")) as prepare, \
             mock.patch.object(bench, "run_case") as run_case, \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                bench.main(["--design", "--record", str(Path(tmp, "r.json")), "--workdir", tmp])
            work = prepare.call_args.args[0]
            self.assertEqual(Path(work).parent, Path(tmp).absolute())
            self.assertEqual(list(Path(work).iterdir()), [])
        prepare.assert_called_once_with(work, flag="--design")
        run_case.assert_not_called()

    def test_loading_the_bench_leaves_the_gate_and_the_design_out_of_the_module(self):
        """The known-answer closure stays free of the design files: the gate,
        which imports the generator, is loaded on the design path only."""
        probe = ("import importlib.util, sys; sys.path.insert(0, sys.argv[1]); "
                 "spec = importlib.util.spec_from_file_location('s11', sys.argv[2]); "
                 "module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); "
                 "print(sorted(name for name in sys.modules "
                 "if name in ('sim.bench.preflight', 'design', 'design.generate')))")
        loaded = subprocess.run([sys.executable, "-c", probe, str(SIM.parent), str(SIM / "s11-design" / "bench.py")],
                                capture_output=True, text=True)
        self.assertEqual((loaded.returncode, loaded.stdout), (0, "[]\n"), loaded.stderr)


class WrapTests(unittest.TestCase):
    def test_wrap_folds_to_half_a_turn(self):
        self.assertAlmostEqual(bench.wrap(math.radians(190)), -170.0, places=12)
        self.assertAlmostEqual(bench.wrap(math.radians(-190)), 170.0, places=12)
        self.assertAlmostEqual(bench.wrap(math.radians(5)), 5.0, places=12)


if __name__ == "__main__":
    unittest.main()
