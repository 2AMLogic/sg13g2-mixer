"""Exercise B-ISO on small, coherent two-window legs (no PDK, no simulator)."""
import cmath
import contextlib
import importlib.util
import io
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SIM.parent))
from sim.bench import runner

spec = importlib.util.spec_from_file_location("iso-bench", SIM / "iso-design" / "bench.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

N = 2048
SMALL = {"BIN_RF": 1000, "BIN_LO": 998, "BIN_IF": 2, "F_IF": 2 * runner.BIN_HZ, "F_LO": 998 * runner.BIN_HZ,
         "F_RF": 1000 * runner.BIN_HZ}
WINDOWS = ("w1", "w2")


def readings(amplitude, tone="t"):
    """One tone's readings; ``amplitude(leg, window, half)`` gives each peak."""
    return {leg: {window: {tone: {half: amplitude(leg, window, half) for half in bench.HALVES}}
                  for window in WINDOWS} for leg in ("s1", "s2")}


def pair_readings(amplitude):
    return {"rfon": readings(amplitude, "rf_at_if")}


class Floor(unittest.TestCase):
    def test_floor_tone_is_reported_as_floor_and_passes_the_gates(self):
        # Moves 30x between windows and steps, as a numerical residue does.
        values = {("s1", "w1"): 2.3e-10, ("s1", "w2"): 2.5e-11, ("s2", "w1"): 4.6e-11, ("s2", "w2"): 7.5e-12}
        entry = bench.evaluate_pair(pair_readings(lambda leg, window, half: values[(leg, window)]), "rf_to_if")
        self.assertTrue(entry["numerical_floor"])
        self.assertIsNone(entry["isolation_db"])
        self.assertEqual(entry["failures"], [])

    def test_exact_zero_is_a_floor(self):
        entry = bench.evaluate_pair(pair_readings(lambda *_: 0.0), "rf_to_if")
        self.assertTrue(entry["numerical_floor"])
        self.assertEqual(entry["failures"], [])

    def test_tone_above_the_floor_is_gated(self):
        for moved in (("s1", "w2"), ("s2", "w1")):   # following window, step halving
            entry = bench.evaluate_pair(pair_readings(
                lambda leg, window, half: 1e-4 * (1.02 if (leg, window) == moved else 1.0)), "rf_to_if")
            self.assertFalse(entry["numerical_floor"])
            self.assertTrue(entry["failures"], moved)
        deck_off = bench.evaluate_pair(pair_readings(
            lambda leg, window, half: 1e-4 * (1.01 if half == "deck_fft_v" else 1.0)), "rf_to_if")
        self.assertIn("deck FFT vs DFT", " ".join(deck_off["failures"]))

    def test_tone_straddling_the_floor_is_gated_and_fails(self):
        for low in (0.0, 0.1 * bench.FLOOR_V):
            entry = bench.evaluate_pair(pair_readings(
                lambda leg, window, half: low if window == "w2" else 10 * bench.FLOOR_V), "rf_to_if")
            self.assertFalse(entry["numerical_floor"])
            self.assertTrue(entry["failures"])

    def test_clean_tone_reads_its_isolation(self):
        entry = bench.evaluate_pair(pair_readings(lambda *_: 1e-4), "rf_to_if")
        self.assertEqual(entry["failures"], [])
        self.assertAlmostEqual(entry["isolation_db"], 10 * math.log10(1e-7 / (1e-8 / 2000.0)))


class Power(unittest.TestCase):
    def test_available_powers_and_the_fault(self):
        self.assertAlmostEqual(bench.referral_w("lo"), 1e-3)
        self.assertAlmostEqual(bench.referral_w("rf"), 1e-7)
        self.assertAlmostEqual(bench.referral_w("lo", "lo-referral"), 2e-3)
        self.assertEqual(bench.referral_w("rf", "lo-referral"), bench.referral_w("rf"))

    def test_divider_against_nodal_solver(self):
        x = bench.solve([[2, -1], [-1, 2]], [1, 0])
        self.assertAlmostEqual(x[0], 2 / 3)
        self.assertAlmostEqual(x[1], 1 / 3)

    def test_equal_lo_coupling_would_cancel(self):
        equal = (("c", "rf", "lo_p", 1e-14), ("c", "rf", "lo_n", 1e-14),
                 ("r", "if_p", "0", 680.0), ("r", "if_n", "0", 680.0))
        with mock.patch.object(bench, "NETWORK", equal):
            volts = bench.node_voltages(2.4e9, {"lo_p": 0.4, "lo_n": -0.4})
        self.assertLess(abs(volts["rf"]), 1e-12)


def tone(phasor, bin_index, n):
    return [(phasor * cmath.exp(2j * math.pi * bin_index * i / n)).real for i in range(n)]


def synthetic_leg(dt_s, run, scale=1.0):
    """A leg of the known-answer network as ``s11.run_case`` hands it over."""
    ratio = round(runner.DT_S / dt_s)
    n = N * ratio
    lo = bench.node_voltages(runner.F_LO, {"lo_p": bench.LO_OC_SIDE_V, "lo_n": -bench.LO_OC_SIDE_V})
    rf = (bench.node_voltages(runner.F_RF, {"rf": runner.V_RF_OC}) if run == "rfon"
          else dict.fromkeys(lo, 0j))
    phasors = {"rf": {"lo": lo["rf"] * scale, "rf": rf["rf"]},
               "ifd": {"lo": (lo["if_p"] - lo["if_n"]) * scale, "rf": rf["if_p"] - rf["if_n"], "if": 0j}}
    bins = bench.tone_bins()
    leg = {"dt_s": dt_s, "n_window": n, "wall_s": 0.0, "deck_sha256": "sha256:x", "prints": {}}
    for node, parts in phasors.items():
        samples = [0.0] * n
        for name, value in parts.items():
            samples = [a + b for a, b in zip(samples, tone(value, bins[name], n))]
        leg[node] = samples * 2
    for name, (node, key) in bench.TONES[run].items():
        for window in WINDOWS:
            leg["prints"][f"a_{window}_{name}"] = abs(phasors[node].get(key, 0j))
    return leg


def fake_run_case(scale=1.0, calls=None):
    def run_case(ngspice, workdir, cap_s, group, run, deck_for, channels=(), watch=None):
        if calls is not None:
            calls.append(group)
        legs = {}
        for leg, dt in runner.leg_steps().items():
            deck_for(leg, dt, "samples")
            legs[leg] = synthetic_leg(dt, run, scale)
        return legs
    return run_case


@mock.patch.multiple(runner, **SMALL)
class KnownAnswers(unittest.TestCase):
    def ka_readings(self, scale=1.0):
        return {run: bench.run_readings(
            {leg: synthetic_leg(dt, run, scale) for leg, dt in runner.leg_steps().items()}, run)
            for run in bench.RUNS}

    def test_all_three_pairs_return_the_closed_form(self):
        pairs, failures = bench.evaluate_known_answer(self.ka_readings())
        self.assertEqual(failures, [])
        for entry in pairs.values():
            self.assertLess(abs(entry["isolation_db"] - entry["closed_form_db"]), 1e-6)

    def test_control_fails_the_lo_pairs_only(self):
        pairs, failures = bench.evaluate_control(self.ka_readings())
        self.assertEqual(failures, [])
        self.assertEqual({p: e["known_answer_pass"] for p, e in pairs.items()},
                         {"lo_to_rf": False, "lo_to_if": False, "rf_to_if": True})
        self.assertAlmostEqual(pairs["lo_to_rf"]["isolation_db"] - bench.expected_db("lo_to_rf"),
                               10 * math.log10(2))

    def test_a_control_that_does_not_fail_is_a_failure(self):
        with mock.patch.object(bench, "FAULT_LO_R", bench.LO_R_DIFF):
            _, failures = bench.evaluate_control(self.ka_readings())
        self.assertEqual(len(failures), 2)

    def test_wrong_leakage_fails(self):
        _, failures = bench.evaluate_known_answer(self.ka_readings(scale=1.02))
        self.assertIn("lo_to_rf", " ".join(failures))

    def test_rf_tone_in_the_silent_run_fails(self):
        values = self.ka_readings()
        values["rfoff"]["s1"]["w1"]["rf_at_rf"]["python_dft_v"] = 1e-3
        self.assertIn("RF tone at the RF port", " ".join(bench.drive_failures(values)))

    def test_numerical_residue_in_the_silent_run_passes(self):
        values = self.ka_readings()
        values["rfoff"]["s1"]["w1"]["rf_at_rf"]["python_dft_v"] = 2 * bench.FLOOR_V
        self.assertEqual(bench.drive_failures(values), [])

    def run_main(self, argv, scale=1.0):
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            record = str(Path(tmp, "r.json"))
            with mock.patch.object(bench.s11, "run_case", fake_run_case(scale, calls)), \
                    mock.patch.object(bench.s11, "design_preflight"), \
                    mock.patch.object(bench.v5(), "pins", return_value={"design": {}}), \
                    mock.patch.object(runner, "require_pinned_ngspice", return_value="ngspice-46"), \
                    mock.patch.object(bench, "coherence_gate", return_value=True), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc = bench.main(argv + ["--record", record, "--workdir", tmp])
            return rc, json.loads(Path(record).read_text()), calls

    def test_entry_point_known_answer_stage(self):
        rc, record, calls = self.run_main([])
        self.assertEqual((rc, record["pass"], record["failures"]), (0, True, []))
        self.assertEqual(calls, ["ka", "ka"])

    def test_no_design_leg_after_a_failed_known_answer(self):
        rc, record, calls = self.run_main(["--design"], scale=1.02)
        self.assertEqual(rc, 1)
        self.assertEqual(calls, ["ka", "ka"])
        self.assertNotIn("measured", record)


class DesignDeck(unittest.TestCase):
    def test_lo_drive_matches_v5(self):
        self.assertEqual(bench.LO_OC_SIDE_V, bench.v5().LO_OC_SIDE_V)

    def test_rfoff_silences_only_the_rf_source(self):
        on, off = bench.design_body("rfon").split("\n"), bench.design_body("rfoff").split("\n")
        self.assertIn("vrf srcrf 0 0", off)
        self.assertFalse([line for line in off if line.startswith("vrf srcrf 0 SIN(")])
        changed = [line for line in on if line not in off]
        self.assertEqual(len(changed), 1)
        self.assertTrue(changed[0].startswith("vrf srcrf 0 SIN("))


if __name__ == "__main__":
    unittest.main()
