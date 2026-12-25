"""Sweep, crossing and known-answer logic of B-P1 (no simulator, no PDK)."""

import importlib.util
import math
from pathlib import Path
import unittest

BENCH = Path(__file__).resolve().parents[1] / "bench.py"
spec = importlib.util.spec_from_file_location("p1db_bench", BENCH)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def reading(cg, failures=()):
    peak = math.sqrt(10 ** (cg / 10))
    return {"cg_db": {"w1": cg, "w2": cg}, "failures": list(failures), "wall_s": 0.0,
            "if_peak_v": {w: {"deck": peak, "python": peak} for w in ("w1", "w2")}}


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

    def test_gate_failure_and_cap_give_no_value(self):
        def failing(requests):
            out = cubic(bench.POLY_A3)(requests)
            for key in out:
                if key[0] == -30.0:
                    out[key]["failures"] = ["M1"]
            return out

        def capped(requests):
            if any(dbm > -30 for dbm, _ in requests):
                raise bench.runner.CapExceeded("leg-x", 1.0, 1.0)
            return cubic(bench.POLY_A3)(requests)

        for measure, status in ((failing, "gate_failed"), (capped, "cap_exceeded")):
            out, _ = bench.run_sweep(measure, 0.0)
            self.assertEqual((out["status"], out["p1db"]), (status, None))

    def test_interpolate_requires_a_bracket(self):
        self.assertEqual(bench.interpolate(-20, 0.5, -19, 1.5), -19.5)
        with self.assertRaises(ValueError):
            bench.interpolate(-20, 0.1, -19, 0.9)


if __name__ == "__main__":
    unittest.main()
