"""Exercise the V5 entry point with small, coherent two-window legs (no PDK, no simulator)."""
import contextlib
import importlib.util
import io
import json
import math
import os
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SIM.parent))
from design import generate
from sim.bench import runner

spec = importlib.util.spec_from_file_location("v5-bench", SIM / "v5-design-cg" / "bench.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

SMALL_BINS = {"BIN_IF": 2, "BIN_RF": 1000, "BIN_LO": 998}
INSIDE = {name: dict(vce_min=0.8, vce_max=1.0, vbe_min=0.775, vbe_max=0.79, ic_max=1.4e-4)
          for name in (hbt[0] for hbt in bench.HBTS)}
SATURATED = dict(vds_min=0.153, vds_max=0.157, vdss_min=0.1378, vdss_max=0.1378, margin_min=0.0152)
INSIDE_MOS = {"tail": SATURATED,
              "bleed_p": dict(vds_min=0.75, vds_max=0.78, vdss_min=0.46, vdss_max=0.46, margin_min=0.29),
              "bleed_n": dict(vds_min=0.75, vds_max=0.78, vdss_min=0.46, vdss_max=0.46, margin_min=0.29)}
# Every analog MOS device of design/generate.py (MOSS) is reported: the bias reference's four.
for _name in (mos[0] for mos in bench.MOSS if mos[0].startswith("bias_")):
    INSIDE_MOS[_name] = dict(vds_min=0.33, vds_max=0.75, vdss_min=0.17, vdss_max=0.50, margin_min=0.16)


def tone(peak, index, n):
    return [peak * math.cos(2 * math.pi * index * i / n) for i in range(n)]


def extrema_prints(grid, hbts, mos):
    prints = {}
    for quantity, _, vector in bench.extrema_specs():
        if vector.startswith(("vce_", "vbe_", "ic_")):
            kind, agg = quantity.split("_")[:2]
            name = vector.split("_", 1)[1]
            prints[f"a_{grid}_{quantity}"] = hbts[name][f"{kind}_{agg}"]
        else:
            mos_name, kind = vector.rsplit("_", 1)
            agg = quantity.rsplit("_", 1)[1]
            prints[f"a_{grid}_{quantity}"] = mos[mos_name][f"{kind}_{agg}"]
    return prints


def synthetic_leg(dbm, dt_s, *, if_peak, others=None, deck_error_db=0.0, lo_peak=0.42,
                  isup=1.7425e-3, hbts=None, mos=None):
    """One leg as ``run_cell`` hands it to ``evaluate``: coherent tones on a tiny plan."""
    others = {"lofeed": 17.7e-6} if others is None else others
    hbts = INSIDE if hbts is None else hbts
    mos = INSIDE_MOS if mos is None else mos
    n = 2048 * round(runner.DT_S / dt_s)
    samples, prints = [], dict(extrema_prints("raw", hbts, mos), **extrema_prints("uni", hbts, mos))
    lo_samples = []
    for window in ("w1", "w2"):
        values = [0.0] * n
        for name, index in bench.bins().items():
            peak = if_peak if name == "if" else others.get(name, 0.0)
            prints[f"a_{window}_{name}"] = peak * 10 ** (deck_error_db / 20)
            for i, value in enumerate(tone(peak, index, n)):
                values[i] += value
        samples.extend(values)
        prints[f"a_{window}_lo"] = lo_peak
        lo_samples.extend(tone(lo_peak, runner.BIN_LO, n))
    return {"dbm": dbm, "dt_s": dt_s, "n_window": n, "wall_s": 1.0, "prints": prints,
            "samples": samples, "lo_samples": lo_samples, "isup": [isup] * (2 * n),
            "deck_sha256": "sha256:0" * 64}


def cell(if_peak=None, low_scale_db=0.0, **kwargs):
    """The four legs; the -46 dBm drive carries the 6 dB lower RF amplitude."""
    peak = math.sqrt(2 * runner.R_LOAD * 1e-7) if if_peak is None else if_peak
    legs = {}
    for dbm in bench.DRIVES_DBM:
        scale = 10 ** (-6 / 20) * 10 ** (low_scale_db / 20) if dbm == -46.0 else 1.0
        for leg, dt in runner.leg_steps().items():
            legs[bench.leg_tag(dbm, leg)] = synthetic_leg(dbm, dt, if_peak=peak * scale, **kwargs)
    return legs


def evaluate(legs, enable_v=1.8, **overrides):
    record = bench.evaluate(legs, cap_s=1200.0, toolchain={"ngspice": "test"}, enable_v=enable_v)
    record.update(overrides)
    return record


def dump_deck(*argv):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        status = bench.main(list(argv))
    if status != 0:
        raise AssertionError(f"--dump-deck exited {status}")
    return out.getvalue()


class DeckTests(unittest.TestCase):
    def test_deck_states_the_cell_and_reads_the_protocol_bins(self):
        deck = dump_deck("--dump-deck")
        for line in ("Xdut RF LO_P LO_N IF_P IF_N EN VDD 0 sg13g2_mixer",
                     "Rload IF_P IF_N 1k", "Cload IF_P IF_N 2p", "rsrf srcrf RF 50",
                     "rlop lop LO_P 50", "rlon lon LO_N 50", "Vsupply VDD 0 1.8",
                     "Venable EN VDD 0", ".temp 27", ".include mixer.spice",
                     ".lib models/cornerHBT.lib hbt_typ", ".lib models/cornerMOSlv.lib mos_tt",
                     ".lib models/cornerRES.lib res_typ", ".lib models/cornerCAP.lib cap_typ",
                     "vrf srcrf 0 SIN(0 6.32455532m 2.44140625g)",
                     "vlop lop 0 SIN(1.74 0.4472136 2.431640625g)",
                     "vlon lon 0 SIN(1.74 -0.4472136 2.431640625g)",
                     "tran 1.25e-11 1.6384e-05 3.2768e-06 1.25e-11",
                     "let a_w1_if = am[64]", "let a_w2_if = am[64]",
                     "let a_w1_image = am[15872]", "let a_w1_lofeed = am[15936]",
                     "let a_w1_rffeed = am[16000]", "let a_w2_lo = am[15936]",
                     "pre_osdi osdi/psp103.osdi", "pre_osdi osdi/r3_cmc.osdi"):
            self.assertTrue(line in deck, f"missing: {line}")
        self.assertEqual(deck.count("tran "), 1)
        self.assertIn(".options reltol=1e-5 trtol=1\n", deck)
        self.assertNotIn("balun", deck.replace("No balun", ""))
        for hbt in (hbt[0] for hbt in bench.HBTS):
            for grid in bench.GRIDS:
                for quantity, _, _ in bench.extrema_specs():
                    if quantity.endswith(hbt):
                        self.assertIn(f"print a_{grid}_{quantity}", deck)

    def test_en_override_reaches_the_deck(self):
        self.assertIn("Venable EN 0 0", dump_deck("--dump-deck", "--en", "0"))
        self.assertIn("Venable EN 0 0.5",
                      bench.compose_deck(-40.0, runner.DT_S, "s.txt", enable_v=0.5))

    def test_each_disabled_control_deck_differs_only_at_the_enable_source(self):
        for dbm in bench.DRIVES_DBM:
            for leg, dt in runner.leg_steps().items():
                with self.subTest(dbm=dbm, leg=leg):
                    samples = f"samples-{bench.leg_tag(dbm, leg)}.txt"
                    enabled = bench.compose_deck(dbm, dt, samples)
                    disabled = bench.compose_deck(dbm, dt, samples, enable_v=0)
                    self.assertIn("Venable EN 0 0\n", disabled)
                    self.assertEqual(disabled, enabled.replace("Venable EN VDD 0\n", "Venable EN 0 0\n"))

    def test_render_inputs_replace_their_own_cards_and_nothing_else(self):
        """``source_lines``, ``header`` and ``options`` land where V5 renders its own cards;
        every other card is the default deck's, and an empty mapping adds no card."""
        first_lib = ".lib models/cornerHBT.lib hbt_typ"
        default = bench.deck_body(-40.0).split("\n")
        rendered = bench.deck_body(-40.0, source_lines="vrf1 a b SIN(0 1 2g)\nvrf2 b 0 SIN(0 1 3g)",
                                   header="* a supplied header.\n", options={"reltol": "1e-4"}).split("\n")
        self.assertEqual(rendered[:rendered.index(first_lib)], ["* a supplied header."])
        at = rendered.index(".options reltol=1e-4")
        self.assertEqual(rendered[at - 1:at + 2], [".include mixer.spice", ".options reltol=1e-4", ".temp 27"])
        at = rendered.index("vrf1 a b SIN(0 1 2g)")
        self.assertEqual(rendered[at - 1:at + 3],
                         ["Venable EN VDD 0", "vrf1 a b SIN(0 1 2g)", "vrf2 b 0 SIN(0 1 3g)", "rsrf srcrf RF 50"])

        def rest(lines):
            return [line for line in lines[lines.index(first_lib):] if not line.startswith(("vrf", ".options"))]

        self.assertEqual(rest(rendered), rest(default))
        self.assertEqual(bench.deck_body(-40.0, options={}), bench.deck_body(-40.0))

    def test_dump_deck_matches_retry_discard(self):
        self.assertIn("tran 1.25e-11 2.62144e-05 1.31072e-05 1.25e-11",
                      dump_deck("--dump-deck", "--discard-windows", "2"))
        self.assertIn("tran 1.25e-11 1.6384e-05 3.2768e-06 1.25e-11", dump_deck("--dump-deck"))

    def test_six_db_lower_drive_lowers_the_rf_amplitude_by_6_db(self):
        low = bench.compose_deck(-46.0, runner.DT_S, "s.txt")
        expected = f"vrf srcrf 0 SIN(0 {bench.rf_open_circuit_v(-46.0) * 1e3:.10g}m 2.44140625g)"
        self.assertTrue(expected in low, f"missing: {expected}")
        self.assertAlmostEqual(20 * math.log10(bench.rf_open_circuit_v(-46.0)
                                               / bench.rf_open_circuit_v(-40.0)), -6.0, places=12)

    def test_source_amplitudes_are_the_ratified_rows(self):
        self.assertAlmostEqual(bench.rf_open_circuit_v(-40.0), math.sqrt(8 * 50 * 1e-7), places=12)
        self.assertAlmostEqual(bench.rf_open_circuit_v(-46.0) / bench.rf_open_circuit_v(-40.0),
                               10 ** (-6 / 20), places=12)
        self.assertAlmostEqual(bench.LO_OC_SIDE_V ** 2 / 200, 1e-3, places=12)

    def test_power_gain_is_power_into_the_r9_load(self):
        self.assertAlmostEqual(bench.power_gain_db(math.sqrt(2 * 1000 * 1e-7), -40.0), 0.0, places=12)
        self.assertAlmostEqual(bench.power_gain_db(1e-3, -40.0),
                               10 * math.log10(1e-3 ** 2 / 2 / 1000 / 1e-7), places=12)


class EvaluateTests(unittest.TestCase):
    """``evaluate`` on synthetic legs; the plan shrinks to 2048-point windows
    with three low bins so every tone lands on a bin centre and runs fast."""

    def setUp(self):
        patcher = mock.patch.multiple(runner, **SMALL_BINS)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_linear_cell_passes_and_reports_the_reading(self):
        record = evaluate(cell())
        self.assertTrue(record["pass"], record["failures"])
        self.assertEqual(record["failures"], [])
        self.assertAlmostEqual(record["measured"]["cg_db_nominal"], 0.0, places=9)
        self.assertAlmostEqual(record["measured"]["step_6db_delta_db"], 0.0, places=9)
        self.assertAlmostEqual(record["measured"]["dc_power_w"]["-40"]["s1"]["w1"]["power_w"],
                               1.8 * 1.7425e-3, places=12)
        self.assertAlmostEqual(record["measured"]["lo_pin_diff_peak_v"]["-40"]["s2"]["w2"], 0.42, places=9)
        self.assertTrue(record["model_validity"]["inside"])
        self.assertEqual(record["model_validity"]["findings"], [])
        self.assertEqual(record["row_claim"], "none: R5 is a typ-corner reading; no row is claimed met")
        self.assertEqual(record["validation_step"], "V5")
        self.assertEqual(record["measured"]["numerical_floor_bins"], ["image", "rffeed"])
        self.assertEqual(set(record["deltas"]["by_tone"]), {"if", "lo", "lofeed"})
        self.assertEqual(record["protocol"]["solver_options"], bench.SOLVER_OPTIONS)
        self.assertEqual(record["protocol"]["window_points_by_step"], {"s1": 2**19, "s2": 2**20})
        self.assertEqual(record["wall_clock_cap_s_per_leg"], 1200.0)
        self.assertEqual(record["protocol"]["bins"], {"if": 2, "image": 996, "lofeed": 998, "rffeed": 1000})
        self.assertEqual(sorted(record["hbt_extrema"]), ["m40-s1", "m40-s2", "m46-s1", "m46-s2"])
        self.assertIn("ngspice_m40-s1_12.5ps", record["wall_clock_s"])
        self.assertEqual(record["dut"], "design/mixer.spice sg13g2_mixer: 2 x npn13G2 Nx=8 (RF pair), "
                        "4 x npn13G2 Nx=1 (switching quad), "
                        + ", ".join(f"{count} x {model} ({generate.ROLES[model]})"
                                    for model, count in (("sg13_lv_nmos", 5), ("sg13_lv_pmos", 5)))
                        + ", rppd, cap_cmim")
        self.assertEqual(record["protocol"]["ports"]["enable"],
                         "EN 1.8 V (logic level; the on-chip bias sets the gate voltages)")
        self.assertEqual(record["control"], {"enable_v": 1.8, "nominal_enable_v": 1.8, "is_control": False})
        self.assertEqual(set(record["hbt_extrema"]["m40-s1"]["raw"]["mos"]), {mos[0] for mos in bench.MOSS})
        self.assertEqual(set(record["hbt_extrema"]["m40-s1"]["raw"]["mos"]),
                         {"tail", "bleed_p", "bleed_n", "bias_n1", "bias_n2", "bias_p1", "bias_p2"})
        self.assertEqual(record["hbt_extrema"]["m40-s1"]["raw"]["tail"],
                         record["hbt_extrema"]["m40-s1"]["raw"]["mos"]["tail"])
        json.dumps(record, allow_nan=False)

    def test_collapsed_conversion_gain_fails_instead_of_reading(self):
        record = evaluate(cell(if_peak=1e-9))
        self.assertFalse(record["pass"])
        self.assertLess(record["measured"]["cg_db_nominal"], bench.CG_FLOOR_DB)
        self.assertTrue(any("conversion gain collapsed" in line for line in record["failures"]))
        floor_v = math.sqrt(2 * runner.R_LOAD * 1e-7) * 10 ** (bench.CG_FLOOR_DB / 20)
        self.assertTrue(evaluate(cell(if_peak=floor_v * 10 ** (0.01 / 20)))["pass"])
        self.assertFalse(evaluate(cell(if_peak=floor_v * 10 ** (-0.01 / 20)))["pass"])

    def test_non_nominal_enable_level_is_marked_as_a_control_run(self):
        record = evaluate(cell(), enable_v=0.0)
        self.assertEqual(record["control"], {"enable_v": 0.0, "nominal_enable_v": 1.8, "is_control": True})
        self.assertEqual(record["protocol"]["ports"]["enable"],
                         "EN 0 V (logic level; the on-chip bias sets the gate voltages)")
        self.assertIn("control run at EN 0 V (nominal enable 1.8 V), not design evidence", record["row_claim"])
        self.assertTrue(record["pass"])

    def test_bias_device_margin_is_reported_apart_from_the_bleeds(self):
        mos = {name: dict(values) for name, values in INSIDE_MOS.items()}
        mos["bias_n2"]["margin_min"] = -0.005
        record = evaluate(cell(mos=mos))
        self.assertEqual(record["model_validity"]["tail_sink_leaves_saturation"], [])
        self.assertEqual(record["model_validity"]["bleed_source_leaves_saturation"], [])
        self.assertEqual(record["model_validity"]["bias_device_leaves_saturation"],
                         [f"{tag}/{grid}: bias_n2 margin -5.0000 mV"
                          for tag in ("m40-s1", "m40-s2", "m46-s1", "m46-s2") for grid in ("raw", "uni")])
        self.assertTrue(record["pass"])

    def test_compression_fails_the_six_db_step(self):
        record = evaluate(cell(low_scale_db=0.3))
        self.assertFalse(record["pass"])
        self.assertAlmostEqual(record["measured"]["step_6db_delta_db"], 0.3, places=6)
        self.assertTrue(any("6 dB step" in line and "compression" in line for line in record["failures"]))

    def test_following_window_and_step_halving_gate_the_if_tone(self):
        legs = cell()
        tag = bench.leg_tag(-40.0, "s1")
        n = legs[tag]["n_window"]
        legs[tag]["samples"] = (legs[tag]["samples"][:n]
                                + [v * 10 ** (0.2 / 20) for v in legs[tag]["samples"][n:]])
        following = evaluate(legs)
        self.assertFalse(following["pass"])
        self.assertTrue(any("following-window delta" in line for line in following["failures"]))
        legs = cell()
        tag = bench.leg_tag(-40.0, "s2")
        legs[tag]["samples"] = [v * 10 ** (-0.2 / 20) for v in legs[tag]["samples"]]
        halving = evaluate(legs)
        self.assertFalse(halving["pass"])
        self.assertTrue(any("step-halving delta" in line for line in halving["failures"]))

    def test_both_lo_tones_are_graded_at_each_window_and_step(self):
        for name, channel in (("lo", "lo_samples"), ("lofeed", "samples")):
            for metric in ("m1_deck_vs_python_db", "following_window_db", "step_halving_db"):
                with self.subTest(tone=name, delta=metric):
                    legs = cell()
                    for step in ("s1", "s2"):
                        run = legs[bench.leg_tag(-46, step)]
                        n = run["n_window"]
                        for index, window in enumerate(bench.WINDOWS):
                            if metric == "following_window_db" and window == "w1":
                                continue
                            if metric == "step_halving_db" and step == "s1":
                                continue
                            key = f"a_{window}_{name}"
                            peak = run["prints"][key]
                            run["prints"][key] *= 2
                            if metric != "m1_deck_vs_python_db":
                                start = index * n
                                for i, value in enumerate(tone(peak, runner.BIN_LO, n)):
                                    run[channel][start + i] += value
                    record = evaluate(legs)
                    self.assertFalse(record["pass"])
                    self.assertTrue(any(name in line for line in record["failures"]))
                    deltas = record["deltas"]["by_tone"][name]
                    for key, delta in deltas.items():
                        expected = 20 * math.log10(2) if key == metric else 0
                        self.assertAlmostEqual(delta, expected, places=6)

    def test_zero_output_lo_fft_is_a_failed_gate(self):
        legs = cell()
        legs["m40-s2"]["prints"]["a_w2_lofeed"] = 0.0
        record = evaluate(legs)
        self.assertFalse(record["pass"])
        self.assertTrue(any("lofeed" in line for line in record["failures"]))
        json.dumps(record, allow_nan=False)

    def test_deck_fft_disagreement_with_the_dft_fails_m1(self):
        record = evaluate(cell(deck_error_db=0.1))
        self.assertFalse(record["pass"])
        self.assertTrue(any("deck FFT vs DFT" in line for line in record["failures"]))

    def test_dc_power_is_gated_like_every_reported_figure(self):
        legs = cell()
        tag = bench.leg_tag(-40.0, "s2")
        n = legs[tag]["n_window"]
        legs[tag]["isup"] = [v * 10 ** (0.2 / 10) for v in legs[tag]["isup"]]
        record = evaluate(legs)
        self.assertFalse(record["pass"])
        self.assertTrue(any("DC power" in line and "step-halving" in line for line in record["failures"]))

    def test_model_window_faults_flag_the_cell_without_failing_the_measurement(self):
        hbts = {name: dict(values) for name, values in INSIDE.items()}
        hbts["sw_lp"].update(vbe_min=0.34, vbe_max=0.83)
        record = evaluate(cell(hbts=hbts))
        self.assertTrue(record["pass"])
        self.assertFalse(record["model_validity"]["inside"])
        self.assertEqual(sorted(record["model_validity"]["findings"]),
                         sorted(f"{tag}/{grid} sw_lp: vbe outside 0.65-0.96 V"
                                for tag in ("m40-s1", "m40-s2", "m46-s1", "m46-s2")
                                for grid in ("raw", "uni")))
        self.assertEqual(record["model_validity"]["vce_reliability_findings"], [])

    def test_vce_above_the_reliability_limit_is_a_separate_finding(self):
        hbts = {name: dict(values) for name, values in INSIDE.items()}
        hbts["sw_rp"].update(vce_max=1.7)
        record = evaluate(cell(hbts=hbts))
        self.assertTrue(record["model_validity"]["inside"])
        self.assertEqual(len(record["model_validity"]["vce_reliability_findings"]), 8)
        hbts["sw_rp"].update(vce_min=0.3, ic_max=3.1e-3)
        record = evaluate(cell(hbts=hbts))
        self.assertFalse(record["model_validity"]["inside"])
        findings = " ".join(record["model_validity"]["findings"])
        self.assertIn("vce outside 0.4-2.0 V", findings)
        self.assertIn("ic/Nx at or above 3 mA", findings)
        self.assertTrue(record["pass"])

    def test_peak_ic_is_reported_per_stripe(self):
        hbts = {name: dict(values) for name, values in INSIDE.items()}
        hbts["gm_p"].update(ic_max=2.8e-4)
        record = evaluate(cell(hbts=hbts))
        nx = dict((hbt[0], hbt[4]) for hbt in bench.HBTS)["gm_p"]
        self.assertEqual(nx, 8)
        self.assertAlmostEqual(record["hbt_extrema"]["m40-s1"]["raw"]["hbt"]["gm_p"]["ic_nx_max_a"],
                               2.8e-4 / nx, places=12)
        self.assertTrue(record["model_validity"]["inside"])

    def test_tail_sink_margin_is_reported(self):
        mos = {name: dict(values) for name, values in INSIDE_MOS.items()}
        mos["tail"]["margin_min"] = -0.002
        record = evaluate(cell(mos=mos))
        self.assertFalse(record["hbt_extrema"]["m40-s1"]["raw"]["tail"]["saturated_throughout"])
        self.assertEqual(len(record["model_validity"]["tail_sink_leaves_saturation"]), 8)
        self.assertEqual(record["model_validity"]["bleed_source_leaves_saturation"], [])
        self.assertTrue(record["pass"])

    def test_bleed_source_margin_is_reported(self):
        mos = {name: dict(values) for name, values in INSIDE_MOS.items()}
        mos["bleed_n"]["margin_min"] = -0.01
        record = evaluate(cell(mos=mos))
        self.assertFalse(record["hbt_extrema"]["m46-s2"]["uni"]["mos"]["bleed_n"]["saturated_throughout"])
        self.assertEqual(record["model_validity"]["tail_sink_leaves_saturation"], [])
        self.assertEqual(record["model_validity"]["bleed_source_leaves_saturation"],
                         [f"{tag}/{grid}: bleed_n margin -10.0000 mV"
                          for tag in ("m40-s1", "m40-s2", "m46-s1", "m46-s2") for grid in ("raw", "uni")])
        self.assertTrue(record["pass"])


class ReferenceTests(unittest.TestCase):
    def test_reference_rejects_failed_controls_and_other_netlists(self):
        sha = "sha256:" + "1" * 64
        other = "sha256:" + "2" * 64
        with tempfile.TemporaryDirectory() as tmp:
            records = Path(tmp)
            for i, (record_sha, passed, control) in enumerate([
                (sha, True, False), (sha, False, False), (sha, True, True), (other, True, False),
            ]):
                (records / f"{i}.json").write_text(json.dumps({
                    "pass": passed, "control": {"is_control": control},
                    "toolchain": {"design": {"mixer.spice": record_sha}},
                    "measured": {"cg_db_nominal": 6.8 + i},
                }))
            found = bench.small_signal_reference(sha, tmp)
            self.assertEqual(found["cg_db"], 6.8)
            self.assertEqual(Path(found["record"]).name, "0.json")


class ConcurrentCap(unittest.TestCase):
    def test_cap_scales_with_concurrent_legs(self):
        self.assertEqual(bench.leg_cap_s(20, 1), 1200.0)
        self.assertEqual(bench.leg_cap_s(20, 4), 4800.0)


class FleetCommandTests(unittest.TestCase):
    def test_documented_fleet_caps_end_inside_the_shard_timeout(self):
        # The bench must be able to write its stopped record before the fleet
        # ends the shard: leave 20 minutes for the cold build and collection.
        readme = (SIM / "v5-design-cg/README.md").read_text()
        command = readme[readme.index("repo-script-submit.py --source-dir"):]
        command = command[:command.index("```")]
        timeout_s = float(command.split("--timeout ")[1].split()[0])
        shards = [part.split('"')[0] for part in command.split('--shard "')[1:]]
        self.assertEqual(len(shards), 2)
        for shard in shards:
            args = bench.parse_args(shard.split())
            self.assertLessEqual(bench.leg_cap_s(args.cap_minutes, args.jobs) + 1200, timeout_s, shard)


class CapTests(unittest.TestCase):
    def test_a_leg_that_reaches_the_cap_is_killed_and_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "ngspice"
            fake.write_text('#!/bin/sh\n[ "$OMP_THREAD_LIMIT" = 1 ] || exit 1\nexec sleep 30\n')
            fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
            with self.assertRaises(bench.CapExceeded) as caught:
                bench.run_leg(str(fake), "* deck\n.end\n", tmp, "m40-s1", 1.0)
        self.assertIn("m40-s1: 1 s wall-clock cap reached", str(caught.exception))
        self.assertEqual(caught.exception.tag, "m40-s1")
        self.assertGreaterEqual(caught.exception.wall_s, 1.0)

    def test_run_cell_stops_at_the_first_capped_leg(self):
        with mock.patch.object(bench, "run_leg", side_effect=bench.CapExceeded("m40-s1", 1.0, 1.01)) as run_leg:
            with self.assertRaises(bench.CapExceeded):
                bench.run_cell("ngspice", ".", 1.0)
        self.assertEqual(run_leg.call_count, 1)

    def test_concurrent_legs_keep_the_leg_order_and_run_every_leg_once(self):
        with mock.patch.object(bench, "run_leg", return_value=("", 10.0)) as run_leg, \
             mock.patch.object(runner, "parse_samples", return_value=[]):
            serial = bench.run_cell("ngspice", ".", 20.0)
            parallel = bench.run_cell("ngspice", ".", 20.0, jobs=4)
        self.assertEqual(run_leg.call_count, 8)
        self.assertEqual(list(parallel), list(serial))
        self.assertEqual(parallel, serial)

    def test_two_waves_count_the_union_of_simulator_intervals(self):
        intervals = {"m40-s1": (101, 111), "m40-s2": (103, 109),
                     "m46-s1": (115, 125), "m46-s2": (117, 128)}
        wave = threading.Barrier(2)

        def simulate(ngspice, deck, work, tag, cap_s, *, on_interval):
            wave.wait(timeout=5)
            start, end = intervals[tag]
            on_interval((start, end))
            return "", end - start

        with mock.patch.object(bench, "run_leg", side_effect=simulate), \
             mock.patch.object(runner, "parse_samples", return_value=[]), \
             mock.patch.object(bench, "evaluate", return_value={"wall_clock_s": {}}), \
             mock.patch.object(bench.time, "monotonic", side_effect=[100.0, 130.0]):
            record = bench.measure_cell("ngspice", ".", 20.0, {}, jobs=2)
        self.assertEqual(record["cell_elapsed_s"], 30)
        self.assertEqual(record["wall_clock_s"]["post_processing"], 7)
        self.assertEqual(record["concurrent_legs"], 2)

    def test_concurrent_timeouts_stop_pending_legs_and_record_both_caps(self):
        launched = threading.Barrier(2)

        def timeout(ngspice, deck, work, tag, cap_s, *, on_interval):
            launched.wait(timeout=5)
            on_interval((100, 120))
            raise bench.CapExceeded(tag, cap_s, 20)

        with mock.patch.object(bench, "run_leg", side_effect=timeout) as run_leg, \
             mock.patch.object(bench.time, "monotonic", side_effect=[100.0, 122.0]):
            record = bench.measure_cell("ngspice", ".", 20, {}, jobs=2)
        self.assertEqual(run_leg.call_count, 2)
        self.assertEqual(record["stopped"]["capped_legs"], ["m40-s1", "m40-s2"])
        self.assertEqual(record["wall_clock_s"], {"ngspice_m40-s1": 20, "ngspice_m40-s2": 20,
                                                 "post_processing": 2})
        self.assertNotIn("measured", record)

    def test_stopped_cell_includes_a_peer_that_finishes_after_the_timeout(self):
        launched = threading.Barrier(2)
        stopped = threading.Event()

        def simulate(ngspice, deck, work, tag, cap_s, *, on_interval):
            launched.wait(timeout=5)
            if tag == "m40-s1":
                on_interval((101, 121))
                raise bench.CapExceeded(tag, cap_s, 20)
            self.assertTrue(stopped.wait(timeout=5))
            on_interval((110, 125))
            return "", 15

        with mock.patch.object(bench, "threading") as threading_module, \
             mock.patch.object(bench, "run_leg", side_effect=simulate) as run_leg, \
             mock.patch.object(runner, "parse_samples", return_value=[]), \
             mock.patch.object(bench.time, "monotonic", side_effect=[100.0, 126.0]):
            threading_module.Event.return_value = stopped
            record = bench.measure_cell("ngspice", ".", 20, {}, jobs=2)
        self.assertEqual(run_leg.call_count, 2)
        self.assertEqual(record["stopped"]["capped_legs"], ["m40-s1"])
        self.assertEqual(record["wall_clock_s"], {"ngspice_m40-s1": 20, "ngspice_m40-s2": 15,
                                                 "post_processing": 2})

    def test_cell_clock_includes_evaluation(self):
        now = 0.0

        def run_cell(*args, **kwargs):
            nonlocal now
            kwargs["on_interval"]((now, now + 10))
            now += 10
            return {"m40-s1": {"wall_s": 10.0}}

        def grade(legs, **kwargs):
            nonlocal now
            now += 5
            return {"wall_clock_s": {"ngspice_m40-s1_12.5ps": legs["m40-s1"]["wall_s"]}}

        with mock.patch.object(bench.time, "monotonic", side_effect=lambda: now), \
             mock.patch.object(bench, "run_cell", side_effect=run_cell), \
             mock.patch.object(bench, "evaluate", side_effect=grade):
            record = bench.measure_cell("ngspice", ".", 1200.0, {})
        self.assertEqual(record["cell_elapsed_s"], 15.0)
        self.assertEqual(record["wall_clock_s"], {"ngspice_m40-s1_12.5ps": 10.0, "post_processing": 5.0})

    def test_cell_clock_accounts_for_the_capped_leg_and_reports_no_cg(self):
        cap = bench.CapExceeded("m40-s2", 20, 20.0)
        def simulate(ngspice, deck, work, tag, cap_s, *, on_interval):
            if tag == cap.tag:
                on_interval((111, 131))
                raise cap
            on_interval((100, 110))
            return "", 10

        with mock.patch.object(bench, "run_leg", side_effect=simulate) as run_leg, \
             mock.patch.object(runner, "parse_samples", return_value=[]), \
             mock.patch.object(bench.time, "monotonic", side_effect=[100.0, 131.5]):
            record = bench.measure_cell("ngspice", ".", 20.0, {})
        self.assertEqual(run_leg.call_count, 2)
        self.assertEqual(record["status"], "stopped")
        self.assertEqual(record["stopped"]["leg"], "m40-s2")
        self.assertFalse(record["stopped"]["cg_reported"])
        self.assertEqual(record["cell_elapsed_s"], 31.5)
        self.assertEqual(record["wall_clock_s"], {"ngspice_m40-s1": 10, "ngspice_m40-s2": 20,
                                                 "post_processing": 1.5})
        self.assertNotIn("measured", record)
        self.assertNotIn("hbt_extrema", record)
        self.assertEqual((record["pass"], record["failures"]), (False, [str(cap)]))
        json.dumps(record, allow_nan=False)


class FleetTests(unittest.TestCase):
    def test_fresh_record_and_exit_status_must_agree_on_the_control(self):
        spec = importlib.util.spec_from_file_location("v5_fleet", SIM / "v5-design-cg/fleet.py")
        fleet = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, {"bench": bench}):
            spec.loader.exec_module(fleet)

        gain = -98.0
        collapsed = {"control": {"enable_v": 0, "is_control": True}, "pass": False,
                     "failures": [bench.gain_floor_failure(gain)], "measured": {"cg_db_nominal": gain}}
        passed = dict(collapsed, failures=[], measured={"cg_db_nominal": 6.9}, **{"pass": True})
        cases = [
            ("floor only", 0, 1, collapsed, 0),
            ("extra failure", 0, 1, dict(collapsed, failures=collapsed["failures"] + ["M4"]), 1),
            ("unexpected pass", 0, 0, passed, 1),
            ("nonzero enable", 1.2, 1, collapsed, 1),
            ("wrong control", 0, 1, dict(collapsed, control={"enable_v": 1.8, "is_control": False}), 1),
            ("preflight failure", 0, 1, None, 1),
            ("missing output", 0, 0, None, 1),
            ("timeout", 0, 2, {"status": "stopped"}, 2),
            ("enabled pass", 1.8, 0, passed, 0),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for name, enable, status, record, expected in cases:
                path = Path(tmp, name + ".json")
                if record is not None:
                    path.write_text(json.dumps(record))
                with self.subTest(name=name), mock.patch.object(bench, "run_with_record",
                        return_value=(status, path)), contextlib.redirect_stdout(io.StringIO()), \
                        contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(fleet.main(["--en", str(enable)]), expected)
                if record is not None:
                    self.assertEqual(json.loads(path.read_text()), record)


class PreflightTests(unittest.TestCase):
    """The entry point on the design-stage gate (sim/bench/preflight.py)."""

    def run_main(self, tmp, paths):
        record = {"measured": {"cg_db": {"-40": {}}, "step_6db_delta_db": None},
                  "model_validity": {}, "failures": []}
        with mock.patch.object(bench.preflight, "verify", return_value=paths) as verify, \
             mock.patch.object(bench.preflight, "link") as link, \
             mock.patch.object(runner, "require_pinned_ngspice", return_value="ngspice-46"), \
             mock.patch.object(bench, "pins", return_value={}), \
             mock.patch.object(bench, "measure_cell", return_value=record) as measure, \
             mock.patch.object(runner, "save_bench_record", return_value=Path(tmp, "record.json")), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = bench.main(["--workdir", tmp])
        return rc, verify, link, measure

    def test_a_refused_gate_stops_the_bench_before_the_simulator_is_touched(self):
        with mock.patch.object(bench.preflight, "verify", side_effect=SystemExit("gate")) as verify, \
             mock.patch.object(runner, "require_pinned_ngspice") as pin, \
             mock.patch.object(bench, "measure_cell") as measure:
            with tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(SystemExit):
                    bench.main(["--workdir", tmp])
                self.assertEqual(list(Path(tmp).iterdir()), [])
        verify.assert_called_once_with()
        pin.assert_not_called()
        measure.assert_not_called()

    def test_the_verified_paths_are_linked_into_a_fresh_run_directory(self):
        paths = bench.preflight.Paths("pdk", "osdi", "netlist")
        with tempfile.TemporaryDirectory() as tmp:
            rc, verify, link, measure = self.run_main(tmp, paths)
            work = link.call_args.args[1]
            self.assertEqual(os.path.dirname(work), os.path.abspath(tmp))
        self.assertEqual(rc, 0)
        verify.assert_called_once_with()
        link.assert_called_once_with(paths, work)
        measure.assert_called_once()
        self.assertEqual(measure.call_args.args[1], work)


if __name__ == "__main__":
    unittest.main()
