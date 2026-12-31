"""Sweep, crossing and known-answer logic of B-P1 (no simulator, no PDK)."""

import importlib.util
import json
import math
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import os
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


class DesignDeck(unittest.TestCase):
    def test_if_pin_reads_stay_in_control_with_endc_in_a_trailing_comment(self):
        compose = bench.v5().compose_deck

        def commented(*args, **kwargs):
            return compose(*args, **kwargs).replace("\n.end\n", "\n* After .endc\n.end\n")

        dt = bench.runner.DT_S
        with mock.patch.object(bench.v5(), "compose_deck", commented):
            deck = bench.design_deck(bench.REF_DBM, dt, "samples.txt")
        control = deck.split(".control\n", 1)[1].split(".endc\n", 1)[0]
        self.assertIn(bench.if_pin_lines(dt), control)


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

    def test_first_crossing_in_only_the_following_window_blocks_the_control(self):
        def measure(requests):
            out = {}
            for dbm, step in requests:
                w1, w2 = {-11: (0.7864, 0.8021), -10: (0.99, 1.0098),
                          -9: (0.98, 0.98), -8: (1.1, 1.1)}.get(dbm, (0, 0))
                # The second window's reference gain is 0.03 dB higher.
                out[dbm, step] = reading(-w1, 0.03 - w2)
            return out

        good, _ = bench.run_sweep(cubic(bench.POLY_A3), bench.BOUND_KA_DBM)
        for bound in (-10, -8):  # at the bound, or before a later shared crossing
            with self.subTest(bound=bound):
                out, _ = bench.run_sweep(measure, bound, jobs=10)
                self.assertEqual((out["status"], out["p1db"]), ("gate_failed", None))
                self.assertEqual(out["bracket_dbm"], [-11, -10])
                candidates = out["crossing_check"]["candidates"][bench.FULL]
                self.assertIsNone(candidates["w1"])
                self.assertIsNotNone(candidates["w2"])
                self.assertFalse(bench.known_answer(good, out)[0]["pass"])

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

    def test_reference_checks_every_step_and_window_before_sweeping(self):
        reference = bench.v5_reference()
        self.assertEqual(reference["mixer_spice"], "sha256:" + bench.v5().sha256(bench.v5().NETLIST))
        v5 = reference["cg_db"]
        self.assertAlmostEqual(v5, 6.804, delta=0.3)
        for axis in ("s2", "w2", "s2/w2"):
            with self.subTest(axis=axis):
                def measure(requests):
                    result = {}
                    for dbm, step in requests:
                        self.assertIn(dbm, (bench.REF_DBM, bench.REF_LOW_DBM))
                        gains = []
                        for window in ("w1", "w2"):
                            shifted = axis in (step, window, f"{step}/{window}")
                            delta = 0.23 if shifted else 0.15
                            gains.append(v5 + delta if dbm == bench.REF_LOW_DBM else v5)
                        result[dbm, step] = reading(*gains)
                    return result

                out, readings = bench.run_sweep(measure, -32, jobs=10, v5_cg_db=v5)
                self.assertEqual((out["status"], out["p1db"]), ("reference_failed", None))
                self.assertIsNone(out["bracket_dbm"])
                self.assertEqual(len(readings), 4)
                self.assertEqual(len(out["failures"]), 1 if axis == "s2/w2" else 2)
                deltas = out["reference"]["low_drive_deltas_db"]
                for step in ("s1", "s2"):
                    for window in ("w1", "w2"):
                        expected = 0.23 if axis in (step, window, f"{step}/{window}") else 0.15
                        self.assertAlmostEqual(deltas[step][window], expected)
                self.assertAlmostEqual(out["reference"]["low_drive_delta_db"], 0.23)

    def test_reference_rejects_the_limit(self):
        def measure(requests):
            return {(dbm, step): reading(bench.REF_MAX_DB if dbm == bench.REF_LOW_DBM else 0)
                    for dbm, step in requests}

        out, _ = bench.run_sweep(measure, -39)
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

    def test_a_simulator_error_stops_only_at_a_required_drive(self):
        for jobs in (1, 10):
            for failed_drive in (-34, -33, -32, -31):
                with self.subTest(jobs=jobs, failed_drive=failed_drive), tempfile.TemporaryDirectory() as work:
                    legs = bench.Legs("ngspice", work, 1200, jobs, "design", bench.design_deck, say=lambda _: None)

                    def simulate(dbm, step, cap):
                        if (dbm, step) == (failed_drive, bench.FULL):
                            raise RuntimeError("timestep too small")
                        return reading({-33: -0.6, -32: -1.2}.get(dbm, 0))

                    with mock.patch.object(legs, "one", simulate):
                        out, readings = bench.run_sweep(legs, -30, jobs=jobs)
                    if failed_drive <= -32:
                        self.assertEqual((out["status"], out["p1db"]), ("simulator_failed", None))
                        self.assertEqual(out["stopped_leg"], bench.leg_tag("design", failed_drive, bench.FULL))
                    else:
                        self.assertEqual(out["status"], "crossing")
                        self.assertAlmostEqual(out["p1db"]["input_available_dbm"], -32 - 1 / 3)
                        self.assertEqual(out["bracket_dbm"], [-33, -32])
                        self.assertIn((-33, bench.HALF), readings)
                        self.assertIn((-32, bench.HALF), readings)
                        self.assertFalse(out["failures"])
                        self.assertNotIn("stopped_leg", out)
                    if failed_drive <= -32 or jobs == 10:
                        stopped, = out["stopped_legs"]
                        self.assertEqual(stopped["input_available_dbm"], failed_drive)
                        self.assertIn("timestep too small", stopped["reason"])
                    if jobs == 10:
                        self.assertIn((-30, bench.FULL), readings)

    def test_slow_higher_drive_does_not_block_bracket_confirmation(self):
        confirmed = threading.Event()

        def simulate(dbm, step, cap):
            if (dbm, step) == (-31, bench.FULL) and not confirmed.wait(cap):
                raise bench.runner.CapExceeded("design-m31-s1", cap, cap)
            if (dbm, step) == (-32, bench.HALF):
                confirmed.set()
            return reading({-33: -0.6, -32: -1.2}.get(dbm, 0))

        with tempfile.TemporaryDirectory() as work:
            legs = bench.Legs("ngspice", work, 1200, 10, "design", bench.design_deck,
                              say=lambda _: None, deadline=time.monotonic() + 2)
            with mock.patch.object(legs, "one", simulate):
                out, readings = bench.run_sweep(legs, -30, jobs=10)
        self.assertEqual(out["status"], "crossing")
        self.assertEqual(out["bracket_dbm"], [-33, -32])
        self.assertIn((-33, bench.HALF), readings)
        self.assertIn((-32, bench.HALF), readings)
        self.assertIn((-31, bench.FULL), readings)

    def test_required_half_step_timeout_keeps_the_speculative_failure(self):
        def simulate(dbm, step, cap):
            if (dbm, step) == (-31, bench.FULL):
                raise RuntimeError("simulator failed above bracket")
            if (dbm, step) == (-32, bench.HALF):
                raise bench.runner.CapExceeded("design-m32-s2", cap, cap + 0.25)
            return reading({-33: -0.6, -32: -1.2}.get(dbm, 0))

        with tempfile.TemporaryDirectory() as work:
            legs = bench.Legs("ngspice", work, 1200, 10, "design", bench.design_deck, say=lambda _: None)
            with mock.patch.object(legs, "one", simulate):
                out, readings = bench.run_sweep(legs, -30, jobs=10)
        self.assertEqual((out["status"], out["p1db"]), ("cap_exceeded", None))
        self.assertEqual(out["stopped_leg"], "design-m32-s2")
        speculative, required = out["stopped_legs"]
        self.assertEqual(speculative["tag"], "design-m31-s1")
        self.assertEqual((required["tag"], required["wall_s"]), ("design-m32-s2", 1200.25))
        self.assertEqual(out["failures"], [required["reason"]])
        self.assertIn((-33, bench.HALF), readings)

    def test_bracket_model_window_includes_both_step_readings(self):
        ka = {name: bench.run_sweep(cubic(a3), bench.BOUND_KA_DBM)
              for name, a3 in (("cubic", bench.POLY_A3), ("linear", 0))}
        out, readings = bench.run_sweep(cubic(bench.POLY_A3), bench.BOUND_KA_DBM)
        low, high = out["bracket_dbm"]
        for excursion, labels in (((high, bench.HALF), ["inside", "outside"]),
                                  ((low, bench.FULL), ["outside", "inside"])):
            with self.subTest(excursion=excursion):
                for key, leg in readings.items():
                    vce = 0.399 if key == excursion else 0.401
                    faults = bench.v5().classify(1, vce, 0.8, 0.7, 0.8, 0.001)
                    switch = {"vce_min_v": vce, "faults": faults, "vce_above_reliability_limit": False}
                    leg.update(model_window="outside" if faults else "inside",
                               hbt_extrema={"raw": {"hbt": {"sw_ln": switch}, "mos": {}}})
                record = bench.make_record("design", ka, ({}, (out, readings)), {}, 1200, 1, 10)
                design = record["design"]
                self.assertEqual(design["p1db"]["model_window_at_bracket"], labels)
                self.assertFalse(record["model_validity"]["inside"])
                dbm, step = excursion
                endpoint = next(drive for drive in design["drives"] if drive["input_available_dbm"] == dbm)
                for name, leg in (("full_step", bench.FULL), ("halved_step", bench.HALF)):
                    measured = endpoint[name]["hbt_extrema"]["raw"]["hbt"]["sw_ln"]["vce_min_v"]
                    self.assertEqual(measured, 0.399 if leg == step else 0.401)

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
