"""Sweep, crossing and known-answer logic of B-P1 (no simulator, no PDK)."""

import importlib.util
import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

BENCH = Path(__file__).resolve().parents[1] / "bench.py"
spec = importlib.util.spec_from_file_location("p1db_bench", BENCH)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def reading(cg, w2=None):
    gains = {"w1": cg, "w2": cg if w2 is None else w2}
    return {"cg_db": gains, "failures": [], "wall_s": 0.0,
            "if_peak_v": {w: dict.fromkeys(("deck", "python"), 10 ** (gain / 20))
                          for w, gain in gains.items()}}


def cubic(a3):
    """The closed-form gain of the fixture, as a stand-in simulator."""
    def measure(requests):
        out = {}
        for dbm, leg in requests:
            amplitude = bench.source_oc_v(dbm) / 2
            out[dbm, leg] = reading(20 * math.log10(1 + 3 * a3 * amplitude ** 2 / 4))
        return out
    return measure


class Sweep(unittest.TestCase):
    def test_cubic_recovers_the_closed_form(self):
        for jobs in (1, 8):
            out, readings = bench.run_sweep(cubic(bench.POLY_A3), bench.BOUND_KA_DBM, jobs=jobs)
            self.assertEqual(out["status"], "crossing")
            self.assertAlmostEqual(out["p1db"]["input_available_dbm"],
                                   bench.expected_p1db_dbm(1.0, bench.POLY_A3), delta=0.05)
            low, high = out["bracket_dbm"]
            self.assertEqual(high - low, 1.0)
            self.assertIn((low, bench.HALF), readings)
            self.assertIn((high, bench.HALF), readings)

    def test_linear_control_is_not_reached(self):
        out, readings = bench.run_sweep(cubic(0.0), bench.BOUND_KA_DBM, jobs=4)
        self.assertEqual((out["status"], out["p1db"]), ("not_reached", None))
        self.assertIn((bench.BOUND_KA_DBM, bench.FULL), readings)

    def test_known_answer_grading(self):
        good = bench.run_sweep(cubic(bench.POLY_A3), bench.BOUND_KA_DBM)[0]
        linear = bench.run_sweep(cubic(0.0), bench.BOUND_KA_DBM)[0]
        self.assertEqual(bench.known_answer(good, linear)[1], [])
        self.assertTrue(bench.known_answer(linear, linear)[1])
        self.assertTrue(bench.known_answer(good, good)[1])

    def test_reference_checks_block_the_reading(self):
        out, _ = bench.run_sweep(cubic(bench.POLY_A3), 0.0, v5_cg_db=0.5)
        self.assertEqual((out["status"], out["p1db"]), ("reference_failed", None))
        out, _ = bench.run_sweep(cubic(-30000.0), 0.0)
        self.assertEqual((out["status"], out["p1db"]), ("reference_failed", None))

    def test_crossing_requires_own_reference_and_convergence_in_both_windows_and_steps(self):
        def sweep(shifted, change, ref_offset=0):
            def measure(requests):
                result = {}
                for dbm, leg in requests:
                    base = {-14: -0.95, -13: -1.05}.get(dbm, 0)
                    gains = []
                    for window in ("w1", "w2"):
                        offset = ref_offset + (change if dbm in (-14, -13) else 0)
                        gains.append(base + (offset if shifted(leg, window) else 0))
                    result[dbm, leg] = reading(*gains)
                return result
            return bench.run_sweep(measure, -13)[0]

        for shifted in (lambda leg, w: leg == bench.HALF, lambda leg, w: w == "w2",
                        lambda leg, w: leg == bench.HALF and w == "w2"):
            for change, status in ((0.005, "crossing"), (0.04, "gate_failed"), (0.07, "gate_failed")):
                with self.subTest(shifted=shifted, change=change):
                    # A common gain offset cancels against this leg/window's own reference.
                    result = sweep(shifted, change, ref_offset=0.01)
                    self.assertEqual(result["status"], status)
                    check = result["crossing_check"]
                    self.assertAlmostEqual(check["candidates"]["s1"]["w1"]["input_available_dbm"], -13.5)
                    candidate = check["candidates"]["s2"]["w2"]
                    if change == 0.07:
                        self.assertIsNone(candidate)
                    else:
                        self.assertAlmostEqual(candidate["input_available_dbm"], -13.5 + 10 * change)
                        self.assertAlmostEqual(max(check["max_deltas_db"]["input_available_dbm"].values()),
                                               10 * change)
                    self.assertEqual(result["p1db"] is not None, status == "crossing")

    def test_endpoint_gate_failure_gives_no_value(self):
        def failing(requests):
            out = cubic(bench.POLY_A3)(requests)
            for key in out:
                if key[0] == -30.0:
                    out[key]["failures"] = ["M1"]
            return out
        out, _ = bench.run_sweep(failing, 0.0)
        self.assertEqual((out["status"], out["p1db"]), ("gate_failed", None))

    def test_direct_runner_timeout_keeps_preceding_drives_and_elapsed_time(self):
        def capped(requests):
            if any(dbm > -30 for dbm, _ in requests):
                raise bench.runner.CapExceeded("stopped", 60, 60.25)
            return cubic(bench.POLY_A3)(requests)

        out, readings = bench.run_sweep(capped, 0)
        self.assertEqual((out["status"], out["p1db"]), ("cap_exceeded", None))
        self.assertIn((-30, bench.FULL), readings)
        self.assertEqual(out["stopped_legs"][0]["wall_s"], 60.25)

    def test_timeout_keeps_completed_siblings_and_all_stopped_leg_times(self):
        ka = {name: bench.run_sweep(cubic(a3), bench.BOUND_KA_DBM)
              for name, a3 in (("cubic", bench.POLY_A3), ("linear", 0))}
        with tempfile.TemporaryDirectory() as work:
            legs = bench.Legs("ngspice", work, 1200, 2, "design", bench.design_deck, say=lambda _: None)
            for keep_sibling in (False, True):
                def simulate(dbm, leg, cap):
                    if keep_sibling and dbm == bench.REF_LOW_DBM:
                        return {**reading(0), "wall_s": 11.25, "hbt_extrema": {}, "model_window": "inside"}
                    tag = bench.leg_tag("design", dbm, leg)
                    raise bench.runner.CapExceeded(tag, cap, 1200.27)

                with self.subTest(keep_sibling=keep_sibling), mock.patch.object(legs, "one", simulate):
                    sweep = bench.run_sweep(legs, 0)
                    record = bench.make_record("design", ka, ({}, sweep), {}, 1200, 2, 2000)
                    design = record["design"]
                    self.assertEqual((design["status"], design["p1db"]), ("cap_exceeded", None))
                    self.assertFalse(record["pass"])
                    self.assertEqual(design["stopped_leg"], "design-m40-s1")
                    self.assertEqual([s["wall_s"] for s in design["stopped_legs"]],
                                     [1200.27] * (1 if keep_sibling else 2))
                    if keep_sibling:
                        self.assertEqual(design["drives"][0]["input_available_dbm"], bench.REF_LOW_DBM)
                        self.assertAlmostEqual(record["wall_clock_s"]["legs"], 1211.52)
                    else:
                        self.assertEqual(design["drives"], [])
                        self.assertIsNone(record["model_validity"]["inside"])
                        self.assertAlmostEqual(record["wall_clock_s"]["legs"], 2400.54)

    def test_exhausted_run_budget_never_launches_another_leg(self):
        legs = bench.Legs("ngspice", ".", 1200, 1, "design", bench.design_deck, deadline=0, say=lambda _: None)
        with mock.patch.object(legs, "one") as launch:
            out, _ = bench.run_sweep(legs, 0)
        launch.assert_not_called()
        self.assertEqual(out["status"], "cap_exceeded")
        for stopped in out["stopped_legs"]:
            self.assertEqual(stopped["wall_s"], 0)
            self.assertIn("run budget exhausted before launch", stopped["reason"])

    def test_simulator_failure_publishes_a_failed_record_through_run_sh(self):
        with tempfile.TemporaryDirectory() as work:
            work = Path(work)
            stub = work / "ngspice"
            stub.write_text('#!/bin/sh\nif [ "$1" = --version ]; then echo ngspice-46; exit 0; fi\n'
                            'echo "timestep too small" > "$3"\nexit 1\n')
            stub.chmod(0o755)
            record_path = work / "record.json"
            proc = subprocess.run([BENCH.with_name("run.sh"), "--ngspice", stub, "--jobs", "2",
                                   "--workdir", work, "--record", record_path], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            record = json.loads(record_path.read_text())
            self.assertFalse(record["pass"])
            for name in ("linear", "cubic"):
                result = record["known_answer"][name]
                self.assertEqual((result["status"], result["p1db"]), ("simulator_failed", None))
                self.assertEqual(len(result["stopped_legs"]), 2)
                for stopped in result["stopped_legs"]:
                    self.assertIn("timestep too small", stopped["reason"])
                    self.assertGreater(stopped["wall_s"], 0)

    def test_interpolate_requires_a_bracket(self):
        self.assertEqual(bench.interpolate(-20, 0.5, -19, 1.5), -19.5)
        with self.assertRaises(ValueError):
            bench.interpolate(-20, 0.1, -19, 0.9)


if __name__ == "__main__":
    unittest.main()
