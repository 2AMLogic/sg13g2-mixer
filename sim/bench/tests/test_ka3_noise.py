"""Unit tests for the KA3 ideal-multiplier noise bench (V4 check 3).

The evaluation (M3 band powers in, M7 error, M6 factors, gates) is exercised
on synthetic chi-square band powers with the band's own degrees of freedom, so
every gate is seen to fire for its own reason without a simulator. Tests
also drive ``main`` end to end against a synthetic simulator and check the
written evidence records. Needs numpy (``sim/bench/mkenv.sh``);
skipped when the venv is absent.
"""
import contextlib
import importlib.util
import io
import json
import math
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

if importlib.util.find_spec("numpy") is None:
    raise unittest.SkipTest("numpy not installed (sim/bench/mkenv.sh)")

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from sim.bench import runner                               # noqa: E402
from sim.bench.lib import noisefactor                          # noqa: E402

_SPEC = importlib.util.spec_from_file_location(
    "ka3_bench", ROOT / "sim" / "ka3-ideal-multiplier-noise" / "bench.py")
ka3 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ka3)

BAND_BINS = 13                         # bins of f_IF +/- 1 MHz at 152.6 kHz
BW = BAND_BINS * runner.BIN_HZ
G = ka3.IDEAL_GAIN


def synthetic_leg(n, seed, *, added=False, step_s=0.0):
    """``n`` window band powers: chi-square with the band's degrees of freedom."""
    oracle = ka3.source_prediction(G, G, BW, step_s,
                                    s_add_v2_hz=ka3.S_ADD_IDEAL if added else 0.0)
    dof = int(round(2.0 * BW / (1.5 * runner.BIN_HZ)))
    z = np.random.default_rng(seed).normal(size=(n, dof))
    powers = oracle["n_out_w"] / dof * np.sum(z * z, axis=1)
    return {"band_powers_w": powers.tolist(), "bandwidth_hz": BW,
            "gain_wanted": {"w1": G, "w2": G}, "gain_image": {"w1": G, "w2": G},
            "parseval_failures": [],
            "run_window_counts": [min(64, n - start) for start in range(0, n, 64)]}


def two_legs(n, seed=20261219, **kwargs):
    return {"s1": synthetic_leg(n, seed, **kwargs),
            "s2": synthetic_leg(n, seed + 1, **kwargs)}


def stable_legs(n, **kwargs):
    """Hold half-window means at the physical prediction to isolate other gates."""
    legs = two_legs(n, **kwargs)
    expected = ka3.source_prediction(G, G, BW, kwargs.get("step_s", 0.0),
                                     s_add_v2_hz=ka3.S_ADD_IDEAL if kwargs.get("added") else 0.0)
    for leg in legs.values():
        powers = np.array(leg["band_powers_w"])
        for start in range(0, n, 64):
            for half in np.array_split(powers[start:start + 64], 2):
                half *= expected["n_out_w"] / half.mean()
        leg["band_powers_w"] = powers.tolist()
    return legs


def add_restart_transient(legs):
    """Shift each run's early and late means without changing its total."""
    for leg in legs.values():
        powers = leg["band_powers_w"]
        for start in range(0, len(powers), 64):
            powers[start:start + 32] = [0.9 * p for p in powers[start:start + 32]]
            powers[start + 32:start + 64] = [1.1 * p for p in powers[start + 32:start + 64]]


class TestOracle(unittest.TestCase):
    def test_lossless_equal_sidebands_at_zero_noise_step(self):
        oracle = ka3.source_prediction(G, G, BW, 0.0)
        self.assertAlmostEqual(oracle["f_ssb"], 2.0, places=12)
        self.assertAlmostEqual(oracle["f_dsb"], 1.0, places=12)
        self.assertEqual(oracle["added_w"], 0.0)

    def test_oracle_agrees_with_the_m6_stamp(self):
        for step in (0.0, 12.5e-12, 100e-12):
            for added in (False, True):
                oracle = ka3.source_prediction(2.0, 1.3, BW, step,
                                                s_add_v2_hz=ka3.S_ADD_IDEAL if added else 0.0)
                factors = ka3.noise_factors(
                    {"source_wanted": oracle["source_wanted_w"], "source_image": oracle["source_image_w"],
                     "dut": oracle["added_w"], "load": 0.0}, BW, 2.0, 1.3)
                self.assertAlmostEqual(factors["ssb"], oracle["f_ssb"], places=12)
                self.assertAlmostEqual(factors["dsb"], oracle["f_dsb"], places=12)

    def test_trnoise_amplitude_and_first_order_hold_response(self):
        for t_k, step in ((290.0, 12.5e-12), (0.0, 100e-12), (300.0, 1e-9)):
            na = ka3.noise_amplitude(t_k, step, 50.0)
            self.assertAlmostEqual(2.0 * na * na * step, 4.0 * ka3.K_B * t_k * 50.0, places=20)
        self.assertEqual(ka3.hold_response(0.0, 100e-12), 1.0)
        self.assertEqual(ka3.hold_response(2.44e9, 0.0), 1.0)
        self.assertAlmostEqual(ka3.hold_response(1e9, 1e-9), 0.0, places=12)   # first null
        # measured on ngspice-46 at TS = 100 ps: 0.6708 at 2.44 GHz
        self.assertAlmostEqual(ka3.hold_response(runner.F_RF, 100e-12), 0.670204, places=5)
        self.assertAlmostEqual(ka3.hold_response(runner.F_RF, 12.5e-12), 0.993890, places=5)

    def test_added_noise_case_is_exactly_three(self):
        oracle = ka3.source_prediction(G, G, BW, 0.0, s_add_v2_hz=ka3.S_ADD_IDEAL)
        self.assertAlmostEqual(oracle["f_ssb"], 3.0, places=12)
        self.assertAlmostEqual(oracle["f_dsb"], 1.5, places=12)


class TestEvaluate(unittest.TestCase):
    def test_case_a_passes_when_every_gate_is_met(self):
        measured, deltas, failures = ka3.evaluate(stable_legs(256), "case-a-lossless", 0.0)
        self.assertEqual(failures, [])
        leg = measured["legs"]["s1"]
        self.assertLess(abs(leg["error_db"]), 0.3)
        self.assertLess(leg["sigma_1sigma_db"], 0.3)
        self.assertEqual(leg["n_independent"], 256)
        self.assertAlmostEqual(sum(leg["contributions_w"].values()), leg["n_out_w"], places=20)
        self.assertAlmostEqual(deltas["nf_step_halving_sigma_db"], math.hypot(
            measured["legs"]["s1"]["sigma_1sigma_db"],
            measured["legs"]["s2"]["sigma_1sigma_db"]), places=12)
        self.assertEqual(measured["following_window"]["s1"]["n_independent"], 128)

    def test_under_averaged_record_fails_only_the_count_gate(self):
        measured, _, failures = ka3.evaluate(stable_legs(64), "case-a-lossless", 0.0)
        self.assertEqual(len(failures), 2, failures)
        self.assertTrue(all("independent averages < 256" in line for line in failures), failures)
        self.assertLess(measured["legs"]["s1"]["sigma_1sigma_db"], 0.3)
        self.assertTrue(all(line.startswith(leg) for line, leg in zip(failures, ("s1", "s2"))))

    def test_case_b_passes_and_reports_the_closed_form(self):
        measured, _, failures = ka3.evaluate(
            stable_legs(256, added=True), "case-b-added-noise", 0.0)
        self.assertEqual(failures, [])
        self.assertAlmostEqual(measured["legs"]["s1"]["expected_ssb_db"], 4.7712, places=3)
        self.assertAlmostEqual(measured["legs"]["s1"]["expected_dsb_db"], 1.7609, places=3)
        self.assertGreater(measured["legs"]["s1"]["contributions_w"]["dut"], 0.0)

    def test_image_dropped_control_fails_only_that_gate(self):
        # The honest SSB figure is 3.01 dB; dropping the image band's share
        # before forming the factor puts 0 dB forward, and only that fails.
        measured, _, failures = ka3.evaluate(stable_legs(256), "image-dropped", 0.0)
        self.assertEqual(len(failures), 2, failures)
        self.assertTrue(all("SSB known answer" in line for line in failures), failures)
        self.assertAlmostEqual(measured["legs"]["s1"]["nf_under_test_db"], 0.0, delta=0.3)
        self.assertAlmostEqual(measured["legs"]["s1"]["error_db"], -3.0103, delta=0.3)
        self.assertLess(abs(measured["legs"]["s1"]["honest_ssb_error_db"]), 0.3)
        self.assertAlmostEqual(measured["legs"]["s1"]["expected_ssb_db"], 3.0103, places=3)
        self.assertAlmostEqual(sum(measured["legs"]["s1"]["contributions_w"].values()),
                               measured["legs"]["s1"]["n_out_w"], places=18)

    def test_control_on_a_record_that_is_already_wrong_reports_both(self):
        # If the honest figure already misses, the control is not clean: the
        # record says so beside the defect it was run to demonstrate.
        legs = stable_legs(256)
        for leg in ("s1", "s2"):
            legs[leg]["band_powers_w"] = [p / 4.0 for p in legs[leg]["band_powers_w"]]
        _, _, failures = ka3.evaluate(legs, "dsb-as-ssb", 0.0)
        self.assertTrue(any("bias guard" in msg for msg in failures))
        self.assertEqual(sum("control is not clean" in line for line in failures), 2)
        self.assertEqual(sum("DSB known answer: put forward" in line for line in failures), 2)

    def test_dsb_substituted_for_ssb_control_fails_only_that_gate(self):
        measured, _, failures = ka3.evaluate(stable_legs(256), "dsb-as-ssb", 0.0)
        self.assertEqual(len(failures), 2, failures)
        self.assertTrue(all("DSB known answer" in line for line in failures), failures)
        self.assertAlmostEqual(measured["legs"]["s1"]["error_db"], -3.0103, delta=0.3)

    def test_parseval_rejections_are_failures(self):
        legs = stable_legs(256)
        legs["s1"]["parseval_failures"] = ["window 3: PSD integral / variance = 1.5"]
        _, _, failures = ka3.evaluate(legs, "case-a-lossless", 0.0)
        self.assertEqual(len(failures), 1)
        self.assertIn("s1 Parseval: window 3", failures[0])

    def test_100ps_hold_response_is_only_a_source_diagnostic(self):
        step = 100e-12
        for case, added, ssb, dsb in (("case-a-lossless", False, 2, 1),
                                      ("case-b-added-noise", True, 3, 1.5)):
            with self.subTest(case=case):
                measured, _, failures = ka3.evaluate(two_legs(256, added=added, step_s=step), case, step)
                leg = measured["legs"]["s1"]
                self.assertAlmostEqual(leg["expected_ssb_db"], noisefactor.db(ssb))
                self.assertAlmostEqual(leg["expected_dsb_db"], noisefactor.db(dsb))
                self.assertLess(leg["source_prediction_ssb_db"], leg["expected_ssb_db"] - 1)
                for gate in ("source calibration", "SSB known answer", "DSB known answer"):
                    self.assertTrue(any(gate in msg for msg in failures), failures)

    def test_honest_dsb_is_graded_even_when_ssb_meets_its_target(self):
        legs = stable_legs(256)
        legs["s2"]["gain_image"] = {"w1": G * 2, "w2": G * 2}
        measured, deltas, failures = ka3.evaluate(legs, "case-a-lossless", 0.0)
        self.assertAlmostEqual(measured["legs"]["s2"]["honest_ssb_error_db"], 0.0)
        self.assertAlmostEqual(deltas["nf_step_halving_db"], 0.0)
        self.assertGreater(deltas["nf_dsb_step_halving_db"], 1.0)
        for gate in ("s2 honest DSB known answer", "step-halving delta"):
            self.assertTrue(any(gate in msg for msg in failures), failures)

    def test_fixed_nf_limits_apply_even_inside_statistical_error(self):
        measured, deltas, failures = ka3.evaluate(two_legs(256), "case-a-lossless", 0.0)
        self.assertGreater(deltas["nf_step_halving_db"], 0.1)
        self.assertLess(deltas["nf_step_halving_db"], 3 * deltas["nf_step_halving_sigma_db"])
        following = measured["following_window"]["s1"]
        self.assertGreater(following["delta_db"], 0.1)
        self.assertLess(following["delta_db"], 3 * following["sigma_delta_db"])
        for gate in ("step-halving delta", "s1 SSB NF: following-window delta"):
            self.assertTrue(any(gate in msg for msg in failures), failures)

    def test_following_window_detects_a_transient_after_each_restart(self):
        legs = stable_legs(256)
        add_restart_transient(legs)
        measured, deltas, failures = ka3.evaluate(legs, "case-a-lossless", 0.0)
        for leg in ("s1", "s2"):
            self.assertAlmostEqual(measured["legs"][leg]["error_db"], 0.0)
            self.assertAlmostEqual(deltas["nf_following_window_db"][leg], noisefactor.db(1.1 / 0.9))
        self.assertEqual(sum("NF: following-window delta" in msg for msg in failures), 4, failures)

    def test_nominal_sidebands_must_agree_within_one_sigma(self):
        step = 12.5e-12
        for case, added in (("case-a-lossless", False), ("case-b-added-noise", True)):
            with self.subTest(case=case):
                legs = stable_legs(256, added=added)
                for data in legs.values():
                    data["band_powers_w"] = [p * 10 ** 0.015 for p in data["band_powers_w"]]
                measured, _, failures = ka3.evaluate(legs, case, step)
                for leg, result in measured["legs"].items():
                    self.assertAlmostEqual(result["error_db"], 0.15)
                    self.assertEqual(result["known_answer_tolerance_db"], result["sigma_1sigma_db"])
                    self.assertGreater(result["error_sigmas"], 1.0)
                    self.assertLess(result["error_sigmas"], 2.0)
                    self.assertTrue(any(msg.startswith(f"{leg} SSB known answer") for msg in failures))
                    self.assertTrue(any(msg.startswith(f"{leg} honest DSB known answer") for msg in failures))

    def test_bias_guard_identifies_a_same_sign_miss_on_both_legs(self):
        lifts = {"s1": 0.22, "s2": 0.22}
        legs = stable_legs(256)
        for leg, lift in lifts.items():
            legs[leg]["band_powers_w"] = [p * 10 ** (lift / 10.0) for p in legs[leg]["band_powers_w"]]
        measured, deltas, failures = ka3.evaluate(legs, "case-a-lossless", 0.0)
        self.assertTrue(any("bias guard" in msg for msg in failures))
        self.assertGreater(deltas["known_answer_bias_db"], 0.2)
        self.assertTrue(all(measured["legs"][leg]["error_sigmas"] > 2.0 for leg in ("s1", "s2")))
        self.assertTrue(all(abs(measured["legs"][leg]["error_db"]) < 0.3 for leg in ("s1", "s2")))
        for case in ka3.CONTROLS:
            self.assertTrue(any("bias guard" in msg for msg in ka3.evaluate(legs, case, 0.0)[2]))
        # A lift on one leg alone can fail step halving, but cannot trigger the bias guard.
        legs = stable_legs(256)
        legs["s1"]["band_powers_w"] = [p * 10 ** 0.017 for p in legs["s1"]["band_powers_w"]]
        self.assertFalse(any("bias guard" in msg for msg in ka3.evaluate(legs, "case-a-lossless", 0.0)[2]))

    def test_unknown_case_rejected(self):
        with self.assertRaises(ValueError):
            ka3.evaluate(stable_legs(256), "case-c", 0.0)


class TestDecks(unittest.TestCase):
    def test_noise_step_must_be_a_whole_multiple_of_the_time_step(self):
        self.assertEqual(ka3.check_step(100.0), 100e-12)
        self.assertEqual(ka3.check_step(12.5), 12.5e-12)
        for bad in (30.0, 6.25, 0.0, -12.5, float("nan")):
            with self.assertRaises(SystemExit):
                ka3.check_step(bad)

    def test_gain_deck_drives_the_requested_band(self):
        wanted = ka3.gain_deck("wanted")
        self.assertIn(f"vrf src 0 SIN(0 {runner.V_RF_OC:.12g} {ka3._RF_GHZ}g)", wanted)
        image = ka3.gain_deck("image")
        self.assertIn(f"vrf src 0 SIN(0 {runner.V_RF_OC:.12g} {ka3._IMAGE_GHZ}g)", image)
        self.assertEqual(image.replace(ka3._IMAGE_GHZ, ka3._RF_GHZ).replace("image", "wanted"),
                         wanted)
        self.assertNotIn("TRNOISE", wanted)
        with self.assertRaises(ValueError):
            ka3.gain_deck("both")

    def test_source_probe_observes_the_same_transient(self):
        deck = ka3.noise_deck("case-a-lossless", 12.5e-12, runner.DT_S, 4,
                              "if.raw", rf_out_name="rf.raw")
        self.assertIn("save v(if) v(rw)", deck)
        self.assertIn("write rf.raw v(rw)", deck)
        self.assertEqual(deck.count("\ntran "), 1)

    def test_noise_deck_amplitudes_and_leg_plan(self):
        deck = ka3.noise_deck("case-b-added-noise", 100e-12, runner.DT_S, 4, "x.raw")
        amps = ka3.gain_noise_amplitudes("case-b-added-noise", 100e-12)
        self.assertIn(f"TRNOISE({amps['source']!r} 1e-10)", deck)
        self.assertIn(f"TRNOISE({amps['added']!r} 1e-10)", deck)
        self.assertIn("vnadd nif if", deck)
        self.assertIn(f"linearize np={4 * 2 ** 19} v(if)", deck)
        self.assertIn("save v(if)", deck)
        plain = ka3.noise_deck("case-a-lossless", 12.5e-12, runner.DT_S, 4, "x.raw")
        self.assertEqual(plain.count("DC 0 TRNOISE("), 1)
        self.assertNotIn("vnadd", plain)
        self.assertEqual(ka3.gain_noise_amplitudes("case-a-lossless", 12.5e-12)["added"], 0.0)
        n_window, n_full, tstop = ka3.leg_plan(6.25e-12, 256)
        self.assertEqual((n_window, n_full), (2 ** 20, 256 * 2 ** 20))
        self.assertAlmostEqual(tstop - runner.DISCARD_S, 256 * 2 ** 19 * runner.DT_S, places=18)


class TestSourceCalibration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            "ka3_calibration", Path(ka3.__file__).with_name("source_calibration.py"))
        cls.probe = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, {"bench": ka3}):
            spec.loader.exec_module(cls.probe)

    def test_observed_rf_and_if_localise_source_drift(self):
        dt = runner.DT_S
        na = ka3.noise_amplitude(ka3.T0_R6, dt, runner.RS_RF)
        x = np.random.default_rng(216).normal(0, na, 4 * runner.N_WINDOW)
        phase = 2 * np.pi * runner.F_LO * (runner.DISCARD_S + np.arange(len(x)) * dt)
        y = ka3.K_MULT * ka3.A_LO * np.sin(phase) * x
        measured, failures = self.probe.analyse(x, y, dt, dt)
        self.assertEqual(failures, [])
        self.assertEqual(measured["bands"]["if_bnf"]["bins"], 13)
        self.assertAlmostEqual(measured["if_vs_sampled_product_db"], 0, places=7)
        x[len(x) // 2:] *= 1.2
        y[len(y) // 2:] *= 1.2
        measured, failures = self.probe.analyse(x, y, dt, dt)
        self.assertTrue(any("RF knot mean-square changed" in f for f in failures))
        self.assertAlmostEqual(measured["knot_power"]["last_over_first_db"],
                               20 * math.log10(1.2), delta=0.03)
        measured, failures = self.probe.analyse(x * 2, y, dt, dt)
        self.assertTrue(any("RF neighbourhood PSD" in f for f in failures))
        self.assertTrue(any("measured IF versus sampled RF" in f for f in failures))

    def test_hold_prediction_at_knot_and_half_knot_sampling(self):
        f = np.array([runner.F_RF, ka3.F_IMAGE])
        dt = runner.DT_S
        np.testing.assert_array_equal(self.probe.sampled_hold(f, dt, dt), np.ones(2))
        # For two samples per knot the impulse response is [1/2, 1, 1/2].
        expected = np.cos(np.pi * f * dt / 2) ** 4
        np.testing.assert_allclose(self.probe.sampled_hold(f, dt, dt / 2), expected)

    def test_quiet_traces_write_failed_calibration_records(self):
        dt = runner.DT_S
        na = ka3.noise_amplitude(ka3.T0_R6, dt, runner.RS_RF)
        rf = np.random.default_rng(216).normal(0, na, 2 * runner.N_WINDOW)
        phase = 2 * np.pi * runner.F_LO * (runner.DISCARD_S + np.arange(len(rf)) * dt)
        output = ka3.K_MULT * ka3.A_LO * np.sin(phase) * rf
        quiet = np.zeros_like(rf)

        for rf_quiet, if_quiet in ((True, True), (True, False), (False, True)):
            with self.subTest(rf_quiet=rf_quiet, if_quiet=if_quiet), tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp, "work")

                def fake_ngspice(_ngspice, deck, workdir, tag):
                    directory = Path(workdir)
                    self.assertEqual(directory.parent, work)
                    (directory / f"deck-{tag}.cir").write_text(deck)
                    write_raw(directory / "rf.raw", quiet if rf_quiet else rf, dt,
                              runner.DISCARD_S, vector="v(rw)")
                    write_raw(directory / "if.raw", quiet if if_quiet else output, dt, runner.DISCARD_S)
                    return "", 0.5

                record_path = Path(tmp, "calibration.json")
                args = ["source_calibration.py", "--windows", "2", "--workdir", os.path.relpath(work),
                        "--record", str(record_path)]
                with mock.patch.object(sys, "argv", args), \
                     mock.patch.object(tempfile, "TemporaryDirectory", wraps=tempfile.TemporaryDirectory) as run_dir, \
                     mock.patch.object(runner, "require_pinned_ngspice", return_value="ngspice-46 fake"), \
                     mock.patch.object(runner, "run_ngspice", side_effect=fake_ngspice), \
                     contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(self.probe.main(), 1)

                # Python 3.10 preserves a relative dir; newer versions resolve it.
                self.assertEqual(Path(run_dir.call_args.kwargs["dir"]), work)
                record = json.loads(record_path.read_text())
                self.assertIs(record["pass"], False)
                measured = record["measured"]
                self.assertIsNone(measured["if_vs_sampled_product_db"])
                self.assertEqual(len(measured["windows"]), 2)
                if rf_quiet:
                    for key in ("rf_near_lo_error_db", "rf_near_lo_nominal_sigma_db"):
                        self.assertIsNone(measured[key])
                    knot_power = measured["knot_power"]
                    self.assertEqual(knot_power["first_half_over_na2"], 0.0)
                    self.assertEqual(knot_power["last_half_over_na2"], 0.0)
                    self.assertIsNone(knot_power["last_over_first_db"])
                    self.assertTrue(any(msg.startswith("RF knot mean-square") for msg in record["failures"]))
                else:
                    self.assertIsNotNone(measured["rf_near_lo_error_db"])
                    self.assertIsNotNone(measured["rf_near_lo_nominal_sigma_db"])
                    self.assertIsNotNone(measured["knot_power"]["last_over_first_db"])
                for node, key, is_quiet in (("rf", "rf_near_lo_v2_per_hz", rf_quiet),
                                            ("if", "if_bnf_v2_per_hz", if_quiet),
                                            ("product", "product_bnf_v2_per_hz", rf_quiet)):
                    for index, row in enumerate(measured["windows"]):
                        if is_quiet:
                            self.assertEqual(row[key], 0.0)
                            self.assertTrue(any(msg.startswith(f"{node} window {index} Parseval:")
                                                for msg in record["failures"]))
                        else:
                            self.assertGreater(row[key], 0.0)
                if if_quiet:
                    self.assertTrue(any(msg.startswith("IF B-NF band") for msg in record["failures"]))
                if rf_quiet:
                    self.assertTrue(any(msg.startswith("RF-derived IF B-NF band") for msg in record["failures"]))

    def test_zero_power_rf_window_makes_welch_uncertainty_unavailable(self):
        dt = runner.DT_S
        na = ka3.noise_amplitude(ka3.T0_R6, dt, runner.RS_RF)
        rf = np.random.default_rng(216).normal(0, na, 2 * runner.N_WINDOW)
        rf[:runner.N_WINDOW] = 0.0
        phase = 2 * np.pi * runner.F_LO * (runner.DISCARD_S + np.arange(len(rf)) * dt)
        output = ka3.K_MULT * ka3.A_LO * np.sin(phase) * rf

        measured, failures = self.probe.analyse(rf, output, dt, dt)
        self.assertEqual(measured["windows"][0]["rf_near_lo_v2_per_hz"], 0.0)
        self.assertIsNone(measured["rf_near_lo_nominal_sigma_db"])
        self.assertIsNotNone(measured["rf_near_lo_error_db"])
        knot_power = measured["knot_power"]
        self.assertEqual(knot_power["first_half_over_na2"], 0.0)
        self.assertGreater(knot_power["last_half_over_na2"], 0.0)
        self.assertIsNone(knot_power["last_over_first_db"])
        self.assertAlmostEqual(measured["if_vs_sampled_product_db"], 0.0, places=7)
        self.assertTrue(any(msg.startswith("RF neighbourhood PSD") for msg in failures))


def write_raw(path, values, dt_s, tstart, *, vector="v(if)"):
    header = ("Title: t\nDate: d\nCommand: c\nPlotname: Transient Analysis (linearized)\n"
              "Flags: real\nNo. Variables: 2\nNo. Points: %d\nVariables:\n"
              "\t0\ttime\ttime\n\t1\t%s\tvoltage\nBinary:\n" % (len(values), vector))
    times = tstart + np.arange(len(values)) * dt_s
    with open(path, "wb") as fh:
        fh.write(header.encode())
        fh.write(np.column_stack([times, values]).astype("<f8").tobytes())


class TestRawRecord(unittest.TestCase):
    def test_round_trip(self):
        values = np.random.default_rng(7).normal(size=1000) * 1e-6
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.raw")
            write_raw(path, values, 12.5e-12, runner.DISCARD_S)
            back, grid_error = ka3.read_raw(path, 1000, 12.5e-12, runner.DISCARD_S)
        np.testing.assert_array_equal(back, values)
        self.assertLess(grid_error, 1e-9)
        self.assertNotEqual(values[0], 0.0)

    def test_calibration_rejects_a_nonfinite_time_grid(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "rf.raw")
            write_raw(path, np.ones(40), runner.DT_S, runner.DISCARD_S, vector="v(rw)")
            header, data = path.read_bytes().split(b"Binary:\n", 1)
            points = np.frombuffer(data, dtype="<f8").copy().reshape(-1, 2)
            points[5, 0] = np.nan
            path.write_bytes(header + b"Binary:\n" + points.tobytes())
            with self.assertRaisesRegex(ValueError, "time grid"):
                ka3.read_raw(path, 40, runner.DT_S, runner.DISCARD_S, vector="v(rw)")

    def test_wrong_length_grid_and_flags_are_refused(self):
        values = np.zeros(40)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.raw")
            write_raw(path, values, 12.5e-12, runner.DISCARD_S)
            with self.assertRaises(ValueError):
                ka3.read_raw(path, 41, 12.5e-12, runner.DISCARD_S)
            with self.assertRaises(ValueError):
                ka3.read_raw(path, 40, 6.25e-12, runner.DISCARD_S)
            with self.assertRaises(ValueError):
                ka3.read_raw(path, 40, 12.5e-12, 0.0)
            text = Path(path).read_bytes().replace(b"Flags: real", b"Flags: complex")
            Path(path).write_bytes(text)
            with self.assertRaises(ValueError):
                ka3.read_raw(path, 40, 12.5e-12, runner.DISCARD_S)

    def test_welch_band_powers_of_white_noise(self):
        # White Gaussian samples of variance s^2 have a one-sided PSD of
        # 2 s^2 / fs, so a band holds 2 s^2 x bandwidth within statistics.
        n_window, k = 2 ** 14, 64
        dt = 1e-9
        x = np.random.default_rng(3).normal(size=k * n_window) * 1e-3
        out = ka3.welch_band_powers(x, n_window, dt, 0.8e6, 1.2e6)
        self.assertEqual(out["band_bins"], 6)
        # a one-sided PSD of 2 s^2 / fs across R_LOAD, integrated over the band
        expected = 2.0 * 1e-6 / (1.0 / dt) * out["bandwidth_hz"] / runner.R_LOAD
        self.assertEqual(len(out["band_powers_w"]), k)
        self.assertEqual(out["parseval_failures"], [])
        self.assertAlmostEqual(math.fsum(out["band_powers_w"]) / k, expected, delta=0.2 * expected)
        self.assertEqual(out["meta"]["enbw_bins"], 1.5)
        self.assertEqual(len(out["band_psd_mean_v2_per_hz"]), out["band_bins"])
        with self.assertRaises(ValueError):
            ka3.welch_band_powers(x[:-1], n_window, dt, 0.9e6, 1.1e6)


def _synthetic_main(record_dir, argv, *, zero_signal=False, noise_scale=1e-5):
    """``main`` against a fake simulator: gains from the closed form, noise
    records of white samples written where the deck's ``write`` names them."""
    def fake_ngspice(ngspice, deck_text, workdir, tag):
        n_full = int(re.search(r"linearize np=(\d+)", deck_text).group(1))
        dt = 12.5e-12 if "12.5ps" not in tag and float(re.search(r"tran (\S+)", deck_text).group(1)) > 1e-11 else 6.25e-12
        out = re.search(r"write (\S+) v\(if\)", deck_text).group(1)
        samples = (np.zeros(n_full) if zero_signal
                   else noise_scale * np.random.default_rng(11).normal(size=n_full))
        write_raw(os.path.join(workdir, out), samples, dt, runner.DISCARD_S)
        return "", 0.5

    with mock.patch.object(ka3, "measure_gains", return_value=(gain_readings(), {
            port: {"s1": 0.1, "s2": 0.2} for port in ("wanted", "image")})), \
            mock.patch.object(runner, "run_ngspice", side_effect=fake_ngspice), \
            mock.patch.object(runner, "require_pinned_ngspice", return_value="ngspice-46 fake"), \
            mock.patch.object(ka3, "HERE", record_dir), \
            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return ka3.main(argv)


class TestMain(unittest.TestCase):
    def test_record_is_strict_json_and_the_gate_fires(self):
        with tempfile.TemporaryDirectory() as tmp:
            workdir = os.path.join(tmp, "work")
            os.makedirs(os.path.join(tmp, "records"))
            code = _synthetic_main(tmp, ["--averages", "4", "--noise-step", "100",
                                         "--workdir", workdir])
            self.assertEqual(code, 1)
            records = list(Path(tmp, "records").glob("*.json"))
            self.assertEqual(len(records), 1)
            self.assertTrue(records[0].name.endswith("-v4-case-a-lossless-avg4-ts100ps.json"), records[0])
            record = json.loads(records[0].read_text())
        self.assertFalse(record["pass"])
        count_failures = [line for line in record["failures"]
                          if "independent averages < 256" in line]
        self.assertEqual([line.split(":")[0] for line in count_failures], ["s1 band power", "s2 band power"],
                         record["failures"])
        self.assertEqual(record["command"], "sim/ka3-ideal-multiplier-noise/run.sh --case case-a-lossless --averages 4 --noise-step 100")
        self.assertEqual(record["protocol"]["independent_averages"], 4)
        self.assertEqual(record["measured"]["summary"]["n_independent"], 4)
        self.assertEqual(record["wall_clock_s"]["per_leg"]["s1"]["noise_samples"], 4 * 2 ** 19)
        self.assertEqual(record["wall_clock_s"]["per_leg"]["s2"]["noise_samples"], 4 * 2 ** 20)
        self.assertAlmostEqual(record["measured"]["legs"]["s1"]["gain_wanted"], G, places=12)

    def test_overlapping_invocations_keep_their_own_noise_samples(self):
        read_raw = ka3.read_raw
        read_paths = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workdir = root / "work"
            record_a = root / "case-a.json"
            record_b = root / "case-b.json"
            shared_args = ["--averages", "4", "--noise-step", "100", "--workdir", str(workdir)]

            def interleaved_read(path, *args):
                read_paths.append(Path(path))
                # Let Case B finish while Case A's first raw file is still pending.
                if len(read_paths) == 1:
                    code_b = _synthetic_main(tmp, shared_args + [
                        "--case", "case-b-added-noise", "--record", str(record_b)],
                        noise_scale=2e-5)
                    self.assertEqual(code_b, 1)
                return read_raw(path, *args)

            with mock.patch.object(ka3, "read_raw", side_effect=interleaved_read):
                code_a = _synthetic_main(tmp, shared_args + [
                    "--case", "case-a-lossless", "--record", str(record_a)])
            self.assertEqual(code_a, 1)
            case_a = json.loads(record_a.read_text())
            case_b = json.loads(record_b.read_text())

        self.assertEqual(case_a["case"], "case-a-lossless")
        self.assertEqual(case_b["case"], "case-b-added-noise")
        a_s1, b_s1, b_s2, a_s2 = [path.parent.parent for path in read_paths]
        self.assertEqual(a_s1, a_s2)
        self.assertEqual(b_s1, b_s2)
        self.assertNotEqual(a_s1, b_s1)
        self.assertEqual({a_s1.parent, b_s1.parent}, {workdir})
        for leg in runner.leg_steps():
            powers_a = case_a["measured"]["legs"][leg]["band_powers_w"]
            powers_b = case_b["measured"]["legs"][leg]["band_powers_w"]
            self.assertEqual(len(powers_a), 4)
            self.assertGreater(min(powers_a), 0.0)
            np.testing.assert_allclose(powers_b, 4 * np.array(powers_a), rtol=1e-12, atol=0)

    def test_leg_is_simulated_in_runs_of_at_most_chunk_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            workdir = os.path.join(tmp, "work")
            os.makedirs(os.path.join(tmp, "records"))
            with mock.patch.object(ka3, "CHUNK_WINDOWS", 3):
                _synthetic_main(tmp, ["--averages", "8", "--workdir", workdir])
            record = json.loads(next(Path(tmp, "records").glob("*.json")).read_text())
        legs = record["measured"]["legs"]
        for leg, samples in (("s1", 8 * 2 ** 19), ("s2", 8 * 2 ** 20)):
            self.assertEqual(legs[leg]["n_independent"], 8)
            self.assertEqual(len(legs[leg]["band_powers_w"]), 8)
            self.assertEqual(legs[leg]["wall_clock_s"]["ngspice_runs"], 3)
            self.assertEqual(legs[leg]["run_window_counts"], [3, 3, 2])
            self.assertEqual(record["measured"]["following_window"][leg]["n_independent"], 3)
            self.assertEqual(legs[leg]["wall_clock_s"]["noise_samples"], samples)
            self.assertEqual(record["wall_clock_s"]["per_leg"][leg]["ngspice_runs"], 3)
        self.assertTrue(record["command"].endswith("--case case-a-lossless --averages 8"))

    def test_merge_welch_concatenates_runs_in_order(self):
        n_window = 2 ** 14
        dt = 1e-9
        x = np.random.default_rng(5).normal(size=4 * n_window) * 1e-3
        one = ka3.welch_band_powers(x[:3 * n_window], n_window, dt, 0.8e6, 1.2e6)
        two = ka3.welch_band_powers(x[3 * n_window:], n_window, dt, 0.8e6, 1.2e6)
        merged = ka3.merge_welch([one, two])
        whole = ka3.welch_band_powers(x, n_window, dt, 0.8e6, 1.2e6)
        self.assertEqual(merged["band_powers_w"], whole["band_powers_w"])
        np.testing.assert_array_equal(merged["band_psd_mean_v2_per_hz"], whole["band_psd_mean_v2_per_hz"])
        self.assertEqual(merged["parseval_ratio"], whole["parseval_ratio"])
        one["parseval_failures"].append("window 2: PSD integral / variance = 1.5")
        two["parseval_failures"].append("window 0: PSD integral / variance = 1.5")
        self.assertEqual(ka3.merge_welch([one, two])["parseval_failures"],
                         ["window 2: PSD integral / variance = 1.5",
                          "window 3: PSD integral / variance = 1.5"])
        two["bandwidth_hz"] = 0.0
        with self.assertRaises(ValueError):
            ka3.merge_welch([one, two])

    def test_all_parseval_windows_rejected_in_first_or_later_chunk(self):
        x = np.zeros(2 * 512)
        x[64::512] = 1.0
        rejected = ka3.welch_band_powers(x, 512, 1e-9, 10e6, 30e6)
        self.assertEqual(len(rejected["parseval_failures"]), 2)
        self.assertIsNone(rejected["parseval_ratio"])
        merged = ka3.merge_welch([rejected, rejected])
        self.assertIsNone(merged["parseval_ratio"])
        self.assertEqual([s.split(":")[0] for s in merged["parseval_failures"]],
                         ["window 0", "window 1", "window 2", "window 3"])

    def test_all_rejected_zero_signal_writes_a_failed_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "record.json"
            code = _synthetic_main(tmp, ["--averages", "4", "--workdir", tmp, "--record", str(out)],
                                   zero_signal=True)
            record = json.loads(out.read_text())
        self.assertEqual(code, 1)
        self.assertFalse(record["pass"])
        self.assertIsNone(record["measured"]["summary"]["nf_ssb_db"])
        self.assertEqual(sum("Parseval: window" in msg for msg in record["failures"]), 8)
        for leg in record["measured"]["legs"].values():
            self.assertIsNone(leg["parseval_ratio"])
            self.assertEqual(len(leg["parseval_failures"]), 4)

    def test_chunk_windows_keeps_a_run_under_the_ngspice_vector_limit(self):
        # 2^31 bytes of doubles is ngspice's ceiling for one linearized vector.
        self.assertLess(ka3.CHUNK_WINDOWS * 2 ** 20 * 8, 2 ** 31)
        self.assertGreaterEqual(4 * ka3.CHUNK_WINDOWS * 2 ** 20 * 8, 2 ** 31)

    def test_dump_deck_needs_no_simulator(self):
        with tempfile.TemporaryDirectory():
            with mock.patch.object(runner, "require_pinned_ngspice") as pinned, \
                    mock.patch("sys.stdout") as out:
                code = ka3.main(["--dump-deck", "--averages", "4", "--case", "image-dropped"])
        self.assertEqual(code, 0)
        pinned.assert_not_called()
        self.assertIn("vnois nw 0 DC 0 TRNOISE(", out.write.call_args[0][0])


def gain_readings():
    amplitude = math.sqrt(2 * runner.R_LOAD * runner.P_AVAIL_W * G)
    return {port: {leg: {w: {"if": {"deck_fft_v": amplitude, "python_dft_v": amplitude}}
                         for w in ("w1", "w2")} for leg in ("s1", "s2")}
            for port in ("wanted", "image")}


def passing_record(n=256):
    """A passing Case A record as ``replay`` reads it, from synthetic band powers."""
    legs, measured = stable_legs(n, step_s=12.5e-12), {}
    for leg, window_points in (("s1", 2 ** 19), ("s2", 2 ** 20)):
        density = np.mean(legs[leg]["band_powers_w"]) * runner.R_LOAD / BW
        measured[leg] = dict(legs[leg], gain_wanted=G, gain_image=G, band_bins=13,
                             psd={"enbw_bins": 1.5, "window_points": window_points},
                             band_psd_mean_v2_per_hz=[density] * 13, parseval_ratio=[0.99, 1.01],
                             wall_clock_s={"noise_samples": n * window_points,
                                           "time_grid_max_error_steps": 1e-10})
    return {
        "bench": "ka3-ideal-multiplier-noise", "case": "case-a-lossless", "pass": True,
        "date": "2026-12-19", "command": "sim/ka3-ideal-multiplier-noise/run.sh --case case-a-lossless",
        "protocol": {"noise_step_ps": 12.5, "independent_averages": n,
                     "added_output_noise": {"present": False, "s_add_v2_per_hz": 0.0, "calibration": None}},
        "toolchain": {"ngspice": "ngspice-46 fake"},
        "measured": {"legs": measured, "gain_tone_amplitudes_v": gain_readings()},
        "deltas": {"m1_deck_vs_python_db": 0.0, "following_window_db": 0.0,
                   "step_halving_db": 0.0},
    }


class TestReplay(unittest.TestCase):
    def _replay(self, record, argv):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "case-a.json")
            Path(source).write_text(json.dumps(record), encoding="utf-8")
            out = os.path.join(tmp, "out.json")
            with mock.patch.object(ka3, "measure_gains") as gains, \
                    mock.patch.object(runner, "run_ngspice") as ngspice, \
                    mock.patch.object(runner, "require_pinned_ngspice") as pinned, \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = ka3.main(argv + ["--from-record", source, "--record", out,
                                        "--workdir", os.path.join(tmp, "work")])
            gains.assert_not_called()
            ngspice.assert_not_called()
            pinned.assert_not_called()
            written = (json.loads(Path(out).read_text(encoding="utf-8"))
                       if os.path.exists(out) else None)
            return code, written, source

    def test_accounting_controls_re_evaluate_a_passing_record(self):
        for case, token in (("image-dropped", "SSB known answer"), ("dsb-as-ssb", "DSB known answer")):
            with self.subTest(case=case):
                code, record, source = self._replay(passing_record(), ["--case", case])
                self.assertEqual(code, 1)
                self.assertFalse(record["pass"])
                self.assertEqual(len(record["failures"]), 2, record["failures"])
                self.assertTrue(all(token in line for line in record["failures"]), record["failures"])
                self.assertEqual(record["replay"]["source_record"], "case-a.json")
                self.assertEqual(record["replay"]["source_case"], "case-a-lossless")
                self.assertEqual(record["protocol"]["independent_averages"], 256)
                self.assertEqual(record["protocol"]["noise_step_ps"], 12.5)
                self.assertEqual(record["measured"]["legs"]["s1"]["n_independent"], 256)
                self.assertIsNone(record["wall_clock_s"]["per_leg"]["s1"]["ngspice_s"])
                self.assertIsNone(record["wall_clock_s"]["per_leg"]["s2"]["gain_wanted_ngspice_s"])
                self.assertEqual(record["wall_clock_s"]["per_leg"]["s1"]["noise_samples"], 256 * 2 ** 19)
                self.assertEqual(record["toolchain"]["ngspice"], "ngspice-46 fake")
                self.assertTrue(record["command"].endswith(
                    f" --case {case} --from-record {source}"),
                    record["command"])

    def test_only_a_well_formed_ka3_record_is_replayed(self):
        def foreign(r):
            r["bench"] = "ka1-ideal-multiplier"

        def miscounted(r):
            r["protocol"]["independent_averages"] = 128

        def wrong_run_sizes(r):
            r["measured"]["legs"]["s1"]["run_window_counts"] = [64, -64, 256]

        for mutate in (foreign, miscounted, wrong_run_sizes):
            record = passing_record()
            mutate(record)
            with self.assertRaises(SystemExit):
                self._replay(record, ["--case", "dsb-as-ssb"])

    def test_a_failing_record_is_re_evaluated_and_names_its_source_verdict(self):
        record = passing_record()
        record["pass"], record["failures"] = False, ["s1 SSB known answer: ..."]
        code, written, _ = self._replay(record, ["--case", "case-a-lossless"])
        self.assertEqual(code, 0)
        self.assertTrue(written["pass"])
        self.assertFalse(written["replay"]["source_pass"])
        self.assertEqual(written["replay"]["source_failures"], ["s1 SSB known answer: ..."])

    def test_under_averaged_control_keeps_the_first_windows_of_a_record(self):
        code, record, _ = self._replay(passing_record(), ["--case", "case-a-lossless",
                                                          "--averages", "64"])
        self.assertEqual(code, 1)
        self.assertFalse(record["pass"])
        count_failures = [line for line in record["failures"]
                          if "independent averages < 256" in line]
        self.assertEqual([line.split(":")[0] for line in count_failures],
                         ["s1 band power", "s2 band power"], record["failures"])
        self.assertEqual(record["protocol"]["independent_averages"], 64)
        self.assertEqual(record["replay"]["windows_kept_per_leg"], 64)
        self.assertEqual(record["replay"]["source_independent_averages"], 256)
        self.assertEqual(len(record["measured"]["legs"]["s2"]["band_powers_w"]), 64)
        self.assertEqual(record["measured"]["following_window"]["s1"]["n_independent"], 32)
        self.assertIn("--case case-a-lossless --from-record ", record["command"])
        self.assertTrue(record["command"].endswith(" --averages 64"))

        for leg in record["measured"]["legs"].values():
            self.assertIsNone(leg["band_psd_mean_v2_per_hz"])
            self.assertIsNone(leg["parseval_ratio"])
            self.assertEqual(leg["wall_clock_s"]["noise_samples"], 64 * leg["psd"]["window_points"])
            self.assertEqual(leg["wall_clock_s"]["source_noise_samples"], 256 * leg["psd"]["window_points"])

    def test_replay_regrades_gain_readings_and_retains_parseval_failures(self):
        source = passing_record()
        source["measured"]["gain_tone_amplitudes_v"]["wanted"]["s1"]["w1"]["if"]["deck_fft_v"] *= 2
        msg = "s1 Parseval: window 0: PSD integral / variance = 1.5"
        source["pass"], source["failures"] = False, [msg, "s1 SSB known answer: obsolete"]
        code, record, _ = self._replay(source, [])
        self.assertEqual(code, 1)
        self.assertIn(msg, record["failures"])
        self.assertTrue(any("deck FFT vs DFT" in failure for failure in record["failures"]))
        self.assertAlmostEqual(record["deltas"]["m1_deck_vs_python_db"], 6.0206, places=4)
        self.assertFalse(any("obsolete" in failure for failure in record["failures"]))

    def test_replay_recovers_legacy_simulator_run_boundaries(self):
        source = passing_record()
        legs = source["measured"]["legs"]
        add_restart_transient(legs)
        for leg in legs.values():
            del leg["run_window_counts"]
        code, record, _ = self._replay(source, [])
        self.assertEqual(code, 1)
        for leg in ("s1", "s2"):
            self.assertEqual(record["measured"]["legs"][leg]["run_window_counts"], [64] * 4)
            self.assertAlmostEqual(record["deltas"]["nf_following_window_db"][leg],
                                   noisefactor.db(1.1 / 0.9))

    def test_settling_uses_wanted_and_image_gains_from_each_window(self):
        for ports, ssb_delta, dsb_delta in ((("wanted", "image"), 0.15, 0.15),
                                            (("image",), 0.07, 0.11)):
            with self.subTest(ports=ports):
                source = passing_record()
                for leg, data in source["measured"]["legs"].items():
                    data["band_powers_w"] = [
                        power * 10 ** ((-0.035 if i % 64 < 32 else 0.035) / 10)
                        for i, power in enumerate(data["band_powers_w"])]
                    for port in ports:
                        tones = source["measured"]["gain_tone_amplitudes_v"][port][leg]
                        for window, offset_db in (("w1", 0.04), ("w2", -0.04)):
                            for reader in tones[window]["if"]:
                                tones[window]["if"][reader] *= 10 ** (offset_db / 20)
                code, record, _ = self._replay(source, [])
                self.assertEqual(code, 1, record["failures"])
                expected_failures = []
                for leg in ("s1", "s2"):
                    settling = record["measured"]["following_window"][leg]
                    for band, delta, key in (("ssb", ssb_delta, "nf_following_window_db"),
                                             ("dsb", dsb_delta, "nf_dsb_following_window_db")):
                        windows = settling[f"nf_{band}_db"]
                        self.assertAlmostEqual(windows["w2"] - windows["w1"], delta)
                        self.assertAlmostEqual(record["deltas"][key][leg], delta)
                        if delta >= 0.1:
                            expected_failures.append(f"{leg} {band.upper()} NF")
                self.assertCountEqual([msg.partition(":")[0] for msg in record["failures"]],
                                      expected_failures)
                self.assertTrue(all("following-window delta" in msg for msg in record["failures"]))

    def test_subset_replay_grades_only_retained_parseval_windows(self):
        for legacy in (False, True):
            for window, expected_code in ((400, 0), (30, 1)):
                with self.subTest(legacy=legacy, window=window):
                    source = passing_record(512)
                    message = f"window {window}: PSD integral / variance = 1.5"
                    verdict = ["s1 Parseval: " + message] if legacy else ["original verdict"]
                    if not legacy:
                        source["measured"]["legs"]["s1"]["parseval_failures"] = [message]
                    source["pass"], source["failures"] = False, verdict
                    code, record, _ = self._replay(source, ["--averages", "256"])
                    self.assertEqual(code, expected_code)
                    self.assertEqual(record["failures"], ["s1 Parseval: " + message] if code else [])
                    self.assertFalse(record["replay"]["source_pass"])
                    self.assertEqual(record["replay"]["source_failures"], verdict)

    def test_subset_replay_truncates_the_last_retained_run(self):
        source = passing_record(512)
        for leg in source["measured"]["legs"].values():
            leg["run_window_counts"] = [128] * 4
        code, record, _ = self._replay(source, ["--averages", "320"])
        self.assertEqual(code, 0, record["failures"])
        for leg in ("s1", "s2"):
            self.assertEqual(record["measured"]["legs"][leg]["run_window_counts"], [128, 128, 64])
            settling = record["measured"]["following_window"][leg]
            self.assertEqual(settling["n_independent"], 160)
            self.assertAlmostEqual(settling["delta_db"], 0.0)

    def test_case_b_replay_uses_the_recorded_generator_density(self):
        source = passing_record()
        source["case"] = "case-b-added-noise"
        source["protocol"]["added_output_noise"] = {"present": True, "s_add_v2_per_hz": 2 * ka3.S_ADD_IDEAL,
                                                    "calibration": "two wanted-sideband noise powers"}
        _, written, _ = self._replay(source, [])
        for leg in written["measured"]["legs"].values():
            self.assertAlmostEqual(leg["expected_ssb_db"], noisefactor.db(4.0))
            self.assertAlmostEqual(leg["expected_dsb_db"], noisefactor.db(2.0))

    def test_replaying_a_legacy_subset_drops_full_source_summaries(self):
        source = passing_record()
        source["protocol"]["independent_averages"] = 64
        for leg in source["measured"]["legs"].values():
            leg["band_powers_w"] = leg["band_powers_w"][:64]
            del leg["run_window_counts"]
        _, record, _ = self._replay(source, [])
        for leg in record["measured"]["legs"].values():
            self.assertIsNone(leg["band_psd_mean_v2_per_hz"])
            self.assertIsNone(leg["parseval_ratio"])
            self.assertEqual(leg["wall_clock_s"]["noise_samples"], 64 * leg["psd"]["window_points"])
        with self.assertRaises(SystemExit):
            self._replay(source, ["--averages", "256"])

    def test_contradicting_options_are_refused(self):
        for extra in (["--case", "case-b-added-noise"], ["--noise-step", "50"], ["--averages", "512"], ["--averages", "63"],
                      ["--averages", "2"]):
            with self.assertRaises(SystemExit):
                self._replay(passing_record(), ["--case", "dsb-as-ssb"] + extra)


if __name__ == "__main__":
    unittest.main()
