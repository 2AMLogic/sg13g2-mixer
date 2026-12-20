"""Unit tests for the KA3 ideal-multiplier noise bench (V4 check 3).

The evaluation (M3 band powers in, M7 error, M6 factors, gates) is exercised
on synthetic chi-square band powers with the band's own degrees of freedom, so
every gate is seen to fire for its own reason without a simulator. One test
drives ``main`` end to end against a synthetic simulator so the evidence
record is checked to be strict JSON. Needs numpy (``sim/bench/mkenv.sh``);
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
    oracle = ka3.independent_oracle(G, G, BW, step_s,
                                    s_add_v2_hz=ka3.S_ADD_IDEAL if added else 0.0)
    dof = int(round(2.0 * BW / (1.5 * runner.BIN_HZ)))
    z = np.random.default_rng(seed).normal(size=(n, dof))
    powers = oracle["n_out_w"] / dof * np.sum(z * z, axis=1)
    return {"band_powers_w": powers.tolist(), "bandwidth_hz": BW,
            "gain_wanted": G, "gain_image": G, "parseval_failures": []}


def two_legs(n, seed=20261219, **kwargs):
    return {"s1": synthetic_leg(n, seed, **kwargs),
            "s2": synthetic_leg(n, seed + 1, **kwargs)}


class TestOracle(unittest.TestCase):
    def test_lossless_equal_sidebands_at_zero_noise_step(self):
        oracle = ka3.independent_oracle(G, G, BW, 0.0)
        self.assertAlmostEqual(oracle["f_ssb"], 2.0, places=12)
        self.assertAlmostEqual(oracle["f_dsb"], 1.0, places=12)
        self.assertEqual(oracle["added_w"], 0.0)

    def test_oracle_agrees_with_the_m6_stamp(self):
        for step in (0.0, 12.5e-12, 100e-12):
            for added in (False, True):
                oracle = ka3.independent_oracle(2.0, 1.3, BW, step,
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
        oracle = ka3.independent_oracle(G, G, BW, 0.0, s_add_v2_hz=ka3.S_ADD_IDEAL)
        self.assertAlmostEqual(oracle["f_ssb"], 3.0, places=12)
        self.assertAlmostEqual(oracle["f_dsb"], 1.5, places=12)


class TestEvaluate(unittest.TestCase):
    def test_case_a_passes_when_every_gate_is_met(self):
        measured, deltas, failures = ka3.evaluate(two_legs(256), "case-a-lossless", 0.0)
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
        measured, _, failures = ka3.evaluate(two_legs(64), "case-a-lossless", 0.0)
        self.assertEqual(len(failures), 2, failures)
        self.assertTrue(all("independent averages < 256" in line for line in failures), failures)
        self.assertLess(measured["legs"]["s1"]["sigma_1sigma_db"], 0.3)
        self.assertTrue(all(line.startswith(leg) for line, leg in zip(failures, ("s1", "s2"))))

    def test_case_b_passes_and_reports_the_closed_form(self):
        measured, _, failures = ka3.evaluate(
            two_legs(256, added=True), "case-b-added-noise", 0.0)
        self.assertEqual(failures, [])
        self.assertAlmostEqual(measured["legs"]["s1"]["expected_ssb_db"], 4.7712, places=3)
        self.assertAlmostEqual(measured["legs"]["s1"]["expected_dsb_db"], 1.7609, places=3)
        self.assertGreater(measured["legs"]["s1"]["contributions_w"]["dut"], 0.0)

    def test_image_dropped_control_fails_only_that_gate(self):
        # The honest SSB figure is 3.01 dB; dropping the image band's share
        # before forming the factor puts 0 dB forward, and only that fails.
        measured, _, failures = ka3.evaluate(two_legs(256), "image-dropped", 0.0)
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
        legs = two_legs(256)
        for leg in ("s1", "s2"):
            legs[leg]["band_powers_w"] = [p / 4.0 for p in legs[leg]["band_powers_w"]]
        _, _, failures = ka3.evaluate(legs, "dsb-as-ssb", 0.0)
        self.assertEqual(len(failures), 4, failures)
        self.assertEqual(sum("control is not clean" in line for line in failures), 2)
        self.assertEqual(sum("DSB known answer" in line for line in failures), 2)

    def test_dsb_substituted_for_ssb_control_fails_only_that_gate(self):
        measured, _, failures = ka3.evaluate(two_legs(256), "dsb-as-ssb", 0.0)
        self.assertEqual(len(failures), 2, failures)
        self.assertTrue(all("DSB known answer" in line for line in failures), failures)
        self.assertAlmostEqual(measured["legs"]["s1"]["error_db"], -3.0103, delta=0.3)

    def test_parseval_rejections_are_failures(self):
        legs = two_legs(256)
        legs["s1"]["parseval_failures"] = ["window 3: PSD integral / variance = 1.5"]
        _, _, failures = ka3.evaluate(legs, "case-a-lossless", 0.0)
        self.assertEqual(len(failures), 1)
        self.assertIn("s1 Parseval: window 3", failures[0])

    def test_noise_step_response_is_in_the_oracle(self):
        # At TS = 100 ps the TRNOISE first-order-hold response is
        # sinc^4(pi f TS) = 0.6702 at 2.44 GHz: the delivered k T B G per
        # sideband shrinks by that factor while the k T0 B G_w normalisation
        # does not, so the lossless answer moves from 3.0103 dB to
        # 10 log10(0.6702 + 0.6745), and the estimate, drawn from it, passes.
        step = 100e-12
        measured, _, failures = ka3.evaluate(two_legs(256, step_s=step), "case-a-lossless", step)
        self.assertEqual(failures, [])
        response = ka3.hold_response(runner.F_RF, step) + ka3.hold_response(ka3.F_IMAGE, step)
        self.assertAlmostEqual(measured["legs"]["s1"]["expected_ssb_db"],
                               noisefactor.db(response), places=12)
        self.assertAlmostEqual(measured["legs"]["s1"]["expected_ssb_db"], 1.2863, delta=0.001)
        self.assertAlmostEqual(measured["legs"]["s1"]["expected_dsb_db"],
                               noisefactor.db(response / 2.0), delta=0.001)

    def test_bias_guard_fails_a_same_sign_miss_on_both_legs(self):
        # Lifts that put each leg beyond 2 sigma and still inside the
        # known-answer tolerance: not scatter, and not a tolerance miss either.
        lifts = {"s1": 0.17, "s2": 0.22}
        legs = two_legs(256)
        for leg, lift in lifts.items():
            legs[leg]["band_powers_w"] = [p * 10 ** (lift / 10.0) for p in legs[leg]["band_powers_w"]]
        measured, deltas, failures = ka3.evaluate(legs, "case-a-lossless", 0.0)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("bias guard", failures[0])
        self.assertGreater(deltas["known_answer_bias_db"], 0.2)
        self.assertTrue(all(measured["legs"][leg]["error_sigmas"] > 2.0 for leg in ("s1", "s2")))
        self.assertTrue(all(abs(measured["legs"][leg]["error_db"]) < 0.3 for leg in ("s1", "s2")))
        # the same lift on one leg only is scatter to the guard
        legs = two_legs(256)
        legs["s1"]["band_powers_w"] = [p * 10 ** 0.017 for p in legs["s1"]["band_powers_w"]]
        self.assertEqual(ka3.evaluate(legs, "case-a-lossless", 0.0)[2], [])

    def test_unknown_case_rejected(self):
        with self.assertRaises(ValueError):
            ka3.evaluate(two_legs(256), "case-c", 0.0)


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


def write_raw(path, values, dt_s, tstart):
    header = ("Title: t\nDate: d\nCommand: c\nPlotname: Transient Analysis (linearized)\n"
              "Flags: real\nNo. Variables: 2\nNo. Points: %d\nVariables:\n"
              "\t0\ttime\ttime\n\t1\tv(if)\tvoltage\nBinary:\n" % len(values))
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


def _synthetic_main(record_dir, argv):
    """``main`` against a fake simulator: gains from the closed form, noise
    records of white samples written where the deck's ``write`` names them."""
    gains = {}
    for port in ("wanted", "image"):
        legs = {leg: {w: {"deck_fft_v": runner.db10(G), "python_dft_v": runner.db10(G)}
                      for w in ("w1", "w2")} for leg in ("s1", "s2")}
        legs["wall_s"] = {"s1": 0.1, "s2": 0.2}
        gains[port] = legs
    gain_deltas = {"m1_deck_vs_python_db": 0.0, "following_window_db": 0.0, "step_halving_db": 0.0}

    def fake_ngspice(ngspice, deck_text, workdir, tag):
        n_full = int(re.search(r"linearize np=(\d+)", deck_text).group(1))
        dt = 12.5e-12 if "12.5ps" not in tag and float(re.search(r"tran (\S+)", deck_text).group(1)) > 1e-11 else 6.25e-12
        out = re.search(r"write (\S+) v\(if\)", deck_text).group(1)
        write_raw(os.path.join(workdir, out), np.random.default_rng(11).normal(size=n_full) * 1e-5,
                  dt, runner.DISCARD_S)
        return "", 0.5

    with mock.patch.object(ka3, "measure_gains", return_value=(gains, {}, gain_deltas, [])), \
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


def passing_record():
    """A passing Case A record as ``replay`` reads it, from synthetic band powers."""
    legs, measured = two_legs(256, step_s=100e-12), {}
    for leg in ("s1", "s2"):
        measured[leg] = dict(legs[leg], band_bins=13, psd={"enbw_bins": 1.5},
                             band_psd_mean_v2_per_hz=[0.0] * 13, parseval_ratio=[0.99, 1.01],
                             wall_clock_s={"noise_samples": 256 * 2 ** 19,
                                           "time_grid_max_error_steps": 1e-10})
    gdb = runner.db10(G)
    reading = {"deck_fft_v": gdb, "python_dft_v": gdb}
    gains = {port: {"s1": {"w1": reading, "w2": reading},
                    "s2": {"w1": reading, "w2": reading},
                    "wall_s": {"s1": 1.0, "s2": 2.0}} for port in ("wanted", "image")}
    return {
        "bench": "ka3-ideal-multiplier-noise", "case": "case-a-lossless", "pass": True,
        "date": "2026-12-19", "command": "sim/ka3-ideal-multiplier-noise/run.sh --case case-a-lossless --noise-step 100",
        "protocol": {"noise_step_ps": 100.0, "independent_averages": 256},
        "toolchain": {"ngspice": "ngspice-46 fake"},
        "measured": {"legs": measured, "gains_db": gains, "gain_tone_amplitudes_v": {}},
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
                self.assertEqual(record["protocol"]["noise_step_ps"], 100.0)
                self.assertEqual(record["measured"]["legs"]["s1"]["n_independent"], 256)
                self.assertIsNone(record["wall_clock_s"]["per_leg"]["s1"]["ngspice_s"])
                self.assertIsNone(record["wall_clock_s"]["per_leg"]["s2"]["gain_wanted_ngspice_s"])
                self.assertEqual(record["wall_clock_s"]["per_leg"]["s1"]["noise_samples"], 256 * 2 ** 19)
                self.assertEqual(record["toolchain"]["ngspice"], "ngspice-46 fake")
                self.assertTrue(record["command"].endswith(
                    f" --case {case} --from-record {source} --noise-step 100"),
                    record["command"])

    def test_only_a_well_formed_ka3_record_is_replayed(self):
        def failing(r):
            r["pass"] = False

        def foreign(r):
            r["bench"] = "ka1-ideal-multiplier"

        def miscounted(r):
            r["protocol"]["independent_averages"] = 128

        for mutate in (foreign, miscounted):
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
        self.assertTrue(record["command"].endswith(" --averages 64 --noise-step 100"))

    def test_contradicting_options_are_refused(self):
        for extra in (["--noise-step", "50"], ["--averages", "512"], ["--averages", "63"],
                      ["--averages", "2"]):
            with self.assertRaises(SystemExit):
                self._replay(passing_record(), ["--case", "dsb-as-ssb"] + extra)


if __name__ == "__main__":
    unittest.main()
