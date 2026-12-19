"""Unit tests for mechanics M4 (settling / convergence gate) and M7 (Welch
statistical-error gate), both written here.

The M4 gate encodes this repo's protocol numbers (< 0.1 dB following-window,
< 0.1 dB step halving) — not upstream's 0.25 dB policy constants, which the
stamp would have imported (record 0002, M4). M7 is the 1-sigma Welch error the
B-NF protocol names (>= 256 independent averages, <= 0.3 dB 1-sigma), not
upstream's Student-t 95 % interval sized for an 8-seed regime (record 0002,
M7).
"""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))))

from sim.bench.lib import convergence                  # noqa: E402


class TestConvergenceGate(unittest.TestCase):
    def test_clean_below_tolerance(self):
        self.assertEqual(
            convergence.convergence_failures(0.099, 0.099, name="x"), [])

    def test_boundary_is_a_failure(self):
        # The protocol says reproduce to < 0.1 dB: a delta of exactly 0.1
        # has not reproduced the figure.
        self.assertEqual(len(convergence.convergence_failures(0.1, 0.1)), 2)

    def test_following_window_only_leg(self):
        out = convergence.convergence_failures(0.2, None)
        self.assertEqual(len(out), 1)
        self.assertIn("following-window", out[0])

    def test_missing_or_negative_rejected(self):
        self.assertTrue(convergence.convergence_failures(None))
        self.assertTrue(convergence.convergence_failures(-0.01, name="x"))
        self.assertTrue(convergence.convergence_failures(0.0, -1.0, name="x"))

    def test_nonfinite_deltas_fail_independently(self):
        for invalid in (float("nan"), float("inf"), float("-inf")):
            self.assertTrue(convergence.convergence_failures(invalid, 0.0))
            self.assertTrue(convergence.convergence_failures(0.0, invalid))
            self.assertEqual(len(convergence.convergence_failures(invalid, invalid)), 2)

    def test_named_failure_strings(self):
        out = convergence.convergence_failures(0.5, 0.5, name="b_cg")
        self.assertTrue(all(l.startswith("b_cg:") for l in out))
        self.assertIn("lengthen the settling discard", out[0])
        self.assertIn("fix the bench, do not proceed", out[1])


class TestM7WelchStatError(unittest.TestCase):
    """The 1-sigma estimator and the two protocol gates of B-NF."""

    def test_protocol_numbers(self):
        self.assertEqual(convergence.MIN_INDEPENDENT_AVERAGES, 256)
        self.assertEqual(convergence.STAT_ERROR_MAX_DB, 0.3)

    def test_identical_band_powers_have_zero_error(self):
        self.assertEqual(convergence.welch_sigma_db([4.0e-15] * 256), 0.0)

    def test_closed_form_on_a_two_valued_sample(self):
        # Powers alternating 1 and 3: mean 2, sample std sqrt(n / (n - 1)),
        # so the 1-sigma error of the mean is 10 log10(e) / (2 sqrt(n - 1)).
        n = 128
        expected = 10.0 / math.log(10.0) / (2.0 * math.sqrt(n - 1))
        self.assertAlmostEqual(
            convergence.welch_sigma_db([1.0, 3.0] * (n // 2)), expected, places=12)

    def test_error_falls_as_one_over_sqrt_n(self):
        base = [1.0 + 0.1 * ((i * 7) % 13) for i in range(64)]
        quadrupled = base * 4
        ratio = (convergence.welch_sigma_db(base)
                 / convergence.welch_sigma_db(quadrupled))
        # exactly 2 apart from the n / (n - 1) of the sample standard deviation
        self.assertAlmostEqual(ratio, 2.0 * math.sqrt(255.0 / 252.0), places=12)

    def test_overlapping_windows_count_only_the_independent_ones(self):
        # 512 overlapping segments of which only 256 are independent carry
        # the error of 256 independent averages, not of 512.
        vals = [1.0 + 0.1 * ((i * 7) % 13) for i in range(512)]
        full = convergence.welch_sigma_db(vals)
        half = convergence.welch_sigma_db(vals, n_independent=256)
        self.assertAlmostEqual(full * math.sqrt(2.0), half, places=12)

    def test_independent_count_must_be_plausible(self):
        vals = [1.0] * 8
        for bad in (0, 1, 9, 100):
            with self.assertRaises(ValueError):
                convergence.welch_sigma_db(vals, n_independent=bad)
        with self.assertRaises(ValueError):
            convergence.welch_sigma_db([1.0])
        for bad_values in ([1.0, float("nan")], [1.0, 0.0], [2.0, -1.0],
                           [1.0, float("inf")], []):
            with self.assertRaises(ValueError):
                convergence.welch_sigma_db(bad_values)

    def test_average_count_gate(self):
        out = convergence.stat_failures(255, 0.09)
        self.assertEqual(len(out), 1)
        self.assertIn("255 independent averages < 256", out[0])
        self.assertEqual(convergence.stat_failures(256, 0.09), [])
        self.assertEqual(convergence.stat_failures(1024, 0.0), [])

    def test_stat_error_gate_at_the_protocol_bound(self):
        # The protocol says <= 0.3 dB 1-sigma: exactly 0.3 dB passes.
        self.assertEqual(convergence.stat_failures(256, 0.3), [])
        out = convergence.stat_failures(256, 0.3001, name="nf_ssb")
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith("nf_ssb:"))
        self.assertIn("0.3001 dB > 0.3 dB", out[0])
        for invalid in (None, float("nan"), float("inf"), -0.1):
            self.assertEqual(len(convergence.stat_failures(256, invalid)), 1)

    def test_two_invalid_inputs_report_two_failures(self):
        self.assertEqual(len(convergence.stat_failures(64, 0.5)), 2)

    def test_statistical_delta_gate(self):
        # A random figure cannot reproduce to a fixed dB: two estimates agree
        # when their difference is inside the stated sigma multiple.
        self.assertEqual(convergence.stat_delta_failures(0.74, 0.25), [])
        self.assertEqual(convergence.stat_delta_failures(0.0, 0.25), [])
        out = convergence.stat_delta_failures(0.75, 0.25, name="nf_ssb w1/w2")
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith("nf_ssb w1/w2:"))
        self.assertIn(">= 3 x 0.2500 dB statistical error", out[0])
        for delta, sigma in ((0.1, 0.0), (0.1, -1.0), (0.1, None),
                             (float("nan"), 0.1), (-0.1, 0.1), (None, 0.1)):
            self.assertEqual(len(convergence.stat_delta_failures(delta, sigma)), 1)


if __name__ == "__main__":
    unittest.main()
