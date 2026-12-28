"""Unit tests for M5 (stamped iip3), iip3_crosscheck, reuse.lock M5 stamp, and KA4 bench."""
import contextlib
import hashlib
import importlib.util
import io
import json
import math
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from sim.bench import runner
from sim.bench.lib import coherence, iip3, iip3_crosscheck


def _load_ka4():
    path = ROOT / "sim" / "ka4-polynomial-iip3" / "bench.py"
    spec = importlib.util.spec_from_file_location("ka4_bench", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ideal_points(pins, *, gain_db=-20.0, iip3_low_dbm=5.0, iip3_high_dbm=5.0,
                  floor_dbm=-180.0, s_fund=1.0, s_im3=3.0):
    pts = []
    for pin in pins:
        p_if1 = gain_db + s_fund * pin
        p_if2 = gain_db + s_fund * pin
        p_im3l = gain_db + s_fund * iip3_low_dbm + s_im3 * (pin - iip3_low_dbm)
        p_im3h = gain_db + s_fund * iip3_high_dbm + s_im3 * (pin - iip3_high_dbm)
        pts.append({
            "pin_dbm": pin,
            "p_if1_dbm": p_if1,
            "p_if2_dbm": p_if2,
            "p_im3l_dbm": p_im3l,
            "p_im3h_dbm": p_im3h,
            "floor_dbm": floor_dbm,
            "status": "ok",
        })
    return pts


def _synthetic_sweep_runs(ka4, bins, *, corrupt_side=None, missing_side=None,
                          tone_errors=None, deck_errors=None, iip3_shift_db=0.0):
    """Build small coherent two-window runs for every drive level in ka4.PIN_SWEEP_DBM."""
    tone_errors = tone_errors or {}
    deck_errors = deck_errors or {}
    a1 = ka4.POLY_A1
    a3 = ka4.POLY_A3 * 10.0 ** (-iip3_shift_db / 10.0)
    k_lo = ka4.K_MULT * ka4.A_LO / 2.0
    runs_by_pin = {}
    for pin in ka4.PIN_SWEEP_DBM:
        pav_w = 1e-3 * 10.0 ** (pin / 10.0)
        v_oc = math.sqrt(8.0 * runner.RS_RF * pav_w)
        v_rf = v_oc * ka4.R_IN / (runner.RS_RF + ka4.R_IN)
        v_fund = k_lo * abs(a1 * v_rf + 2.25 * a3 * v_rf ** 3)
        v_im3 = k_lo * abs(0.75 * a3 * v_rf ** 3)
        base_amps = {
            "if1": v_fund,
            "if2": v_fund,
            "im3l": v_im3,
            "im3h": v_im3,
            "floor_l": 1e-10,
            "floor_h": 1e-10,
        }
        if corrupt_side == "high":
            base_amps["im3h"] = math.hypot(v_im3, ka4.CORRUPT_IM3H_V)
        elif corrupt_side == "low":
            base_amps["im3l"] = math.hypot(v_im3, ka4.CORRUPT_IM3H_V)
        if missing_side == "high":
            base_amps["im3h"] = 1e-10
        elif missing_side == "low":
            base_amps["im3l"] = 1e-10
        elif missing_side == "zero_high":
            base_amps["im3h"] = 0.0
        elif missing_side == "both":
            base_amps["im3l"] = 1e-10
            base_amps["im3h"] = 1e-10
        runs = {}
        for leg, n in (("s1", 256), ("s2", 512)):
            samples, prints = [], {}
            for window in ("w1", "w2"):
                values = [0.0] * n
                for tone, k in bins.items():
                    key = (pin, leg, window, tone)
                    peak = base_amps[tone] * 10.0 ** (tone_errors.get(key, 0.0) / 20.0)
                    prints[f"a_{window}_{tone}"] = peak * 10.0 ** (deck_errors.get(key, 0.0) / 20.0)
                    for i in range(n):
                        values[i] += peak * math.cos(2.0 * math.pi * k * i / n)
                samples.extend(values)
            runs[leg] = {
                "dt_s": 1.0 / (n * runner.BIN_HZ),
                "n_window": n,
                "prints": prints,
                "samples": samples,
                "wall_s": 0.01,
                "fft_wall_s": 0.001,
                "raw_time_points": 2 * n + 1,
            }
        runs_by_pin[pin] = runs
    return runs_by_pin


class TestM5StampedIip3(unittest.TestCase):
    def test_reuse_lock_has_valid_m5_entry_and_all_hashes_match(self):
        lock = json.loads((ROOT / "reuse.lock.json").read_text(encoding="utf-8"))
        self.assertEqual(lock["schema"], 2)
        by_dest = {entry["dest"]: entry for entry in lock["copies"]}
        self.assertIn("sim/bench/lib/iip3.py", by_dest)
        m5 = by_dest["sim/bench/lib/iip3.py"]
        self.assertEqual(m5["sibling"], "2AMLogic/sg13g2-sat-rx")
        self.assertEqual(m5["commit"], "6e5ebaf57ee8ec2288f5bd3048fbfee9b7d41947")
        self.assertEqual(m5["src"], "sim/mixer-topology-feasibility/mixfeas.py")
        self.assertEqual(m5["symbols"], ["_finite", "_linfit", "fit_iip3"])
        self.assertEqual(
            m5["src_sha256"],
            "dce5f3099ea3565e3affb4b1e23192e9163fc9571ccb78d78c58283c30308e8e",
        )
        self.assertEqual(m5["local_edits"], "none")
        for entry in lock["copies"]:
            dest_path = ROOT / entry["dest"]
            self.assertTrue(dest_path.is_file(), f"missing {entry['dest']}")
            digest = hashlib.sha256(dest_path.read_bytes()).hexdigest()
            self.assertEqual(digest, entry["dest_sha256"], entry["dest"])

    def test_exact_one_to_three_fit_and_conservative_sideband(self):
        pts = _ideal_points([-34.0, -30.0, -26.0], iip3_low_dbm=2.0, iip3_high_dbm=3.5)
        res = iip3.fit_iip3(pts)
        self.assertEqual(res["status"], "ok")
        self.assertAlmostEqual(res["iip3_dbm"], 2.0, places=9)
        self.assertAlmostEqual(res["sidebands"]["low"]["slope_fund"], 1.0, places=9)
        self.assertAlmostEqual(res["sidebands"]["low"]["slope_im3"], 3.0, places=9)
        self.assertAlmostEqual(res["sidebands"]["high"]["iip3_dbm"], 3.5, places=9)

    def test_too_few_points_unavailable(self):
        pts = _ideal_points([-34.0, -30.0])
        res = iip3.fit_iip3(pts)
        self.assertEqual(res["status"], "IIP3 unavailable")
        self.assertIn("need >= 3", res["reason"])

    def test_single_corrupted_sideband_reports_unavailable(self):
        pts = _ideal_points([-34.0, -30.0, -26.0])
        for p in pts:
            p["p_im3h_dbm"] = -100.0
        res = iip3.fit_iip3(pts)
        self.assertEqual(res["status"], "IIP3 unavailable")
        self.assertIn("high", res["reason"])
        self.assertEqual(res["sidebands"]["low"]["status"], "ok")
        self.assertEqual(res["sidebands"]["high"]["status"], "IIP3 unavailable")

    def test_im3_below_floor_margin_rejected(self):
        pts = _ideal_points([-34.0, -30.0, -26.0], floor_dbm=-80.0)
        res = iip3.fit_iip3(pts)
        self.assertEqual(res["status"], "IIP3 unavailable")
        for side in ("low", "high"):
            self.assertEqual(res["sidebands"][side]["status"], "IIP3 unavailable")
            self.assertTrue(
                all("floor" in why for why in res["sidebands"][side]["excluded_steps"].values())
            )


class TestIip3Crosscheck(unittest.TestCase):
    def test_clean_points_pass_fixed_and_free(self):
        pts = _ideal_points([-34.0, -30.0, -26.0], iip3_low_dbm=1.25, iip3_high_dbm=1.25)
        res = iip3_crosscheck.fit_iip3_crosschecked(pts)
        self.assertEqual(res["status"], "ok")
        self.assertAlmostEqual(res["iip3_free_dbm"], 1.25, places=9)
        self.assertAlmostEqual(res["iip3_fixed_dbm"], 1.25, places=9)
        self.assertAlmostEqual(res["max_free_fixed_delta_db"], 0.0, places=9)

    def test_free_vs_fixed_disagreement_rejected(self):
        # Slope 2.85 is inside 3 +/- 0.3 for stamped fit_iip3, but extrapolating
        # ~30 dB creates a > 2 dB gap between free-slope and fixed-slope IIP3.
        pts = _ideal_points([-34.0, -30.0, -26.0], iip3_low_dbm=1.25, iip3_high_dbm=1.25, s_im3=2.85)
        raw = iip3.fit_iip3(pts)
        self.assertEqual(raw["status"], "ok")
        checked = iip3_crosscheck.fit_iip3_crosschecked(pts, free_fixed_tol_db=0.5)
        self.assertEqual(checked["status"], "IIP3 unavailable")
        self.assertIn("disagree", checked["reason"])
        for side in ("low", "high"):
            self.assertEqual(checked["sidebands"][side]["status"], "IIP3 unavailable")
            self.assertGreater(checked["sidebands"][side]["free_fixed_delta_db"], 0.5)

    def test_propagates_unavailable_sideband(self):
        pts = _ideal_points([-34.0, -30.0, -26.0])
        for p in pts:
            p["p_im3l_dbm"] = -100.0
        checked = iip3_crosscheck.fit_iip3_crosschecked(pts)
        self.assertEqual(checked["status"], "IIP3 unavailable")
        self.assertIn("low", checked["reason"])
        self.assertEqual(checked["sidebands"]["high"]["status"], "ok")
        self.assertEqual(checked["sidebands"]["low"]["status"], "IIP3 unavailable")

    def test_point_spread_and_invalid_tolerances_rejected(self):
        pts = _ideal_points([-34.0, -30.0, -26.0], iip3_low_dbm=1.25, iip3_high_dbm=1.25)
        pts[0]["p_im3h_dbm"] -= 0.4
        pts[2]["p_im3h_dbm"] += 0.4
        checked = iip3_crosscheck.fit_iip3_crosschecked(
            pts, free_fixed_tol_db=5.0, max_point_spread_db=0.2
        )
        self.assertEqual(checked["status"], "IIP3 unavailable")
        self.assertIn("spread", checked["reason"])
        with self.assertRaises(ValueError):
            iip3_crosscheck.fit_iip3_crosschecked(pts, free_fixed_tol_db=0.0)
        with self.assertRaises(ValueError):
            iip3_crosscheck.fit_iip3_crosschecked(pts, max_point_spread_db=-1.0)


class TestKa4Bench(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ka4 = _load_ka4()

    def _invoke(self, *, case="nominal", corrupt_side=None, missing_side=None,
                tone_errors=None, deck_errors=None, iip3_shift_db=0.0,
                pin_major=46, stub_major=46, stdout=None, argv=None):
        ka4 = self.ka4
        bins = {name: 3 + 5 * i for i, name in enumerate(ka4.BINS)}
        runs_by_pin = _synthetic_sweep_runs(
            ka4, bins, corrupt_side=corrupt_side, missing_side=missing_side,
            tone_errors=tone_errors, deck_errors=deck_errors,
            iip3_shift_db=iip3_shift_db,
        )
        pin_iter = iter(ka4.PIN_SWEEP_DBM)

        def fake_two_step(ngspice, body, b, node, workdir, title):
            return runs_by_pin[next(pin_iter)]

        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp, "toolchain.json")
            manifest.write_text(json.dumps({"ngspice": {"major": pin_major}}))
            rec_path = Path(tmp, "record.json")
            argv = argv if argv is not None else [
                "--case", case, "--workdir", tmp, "--record", str(rec_path)]
            with (
                mock.patch.object(ka4, "BINS", bins),
                mock.patch.object(runner, "TOOLCHAIN_MANIFEST", manifest),
                mock.patch.object(runner, "two_step_resampled_run", side_effect=fake_two_step) as batch,
                mock.patch.object(
                    runner, "ngspice_major",
                    return_value=(stub_major, f"ngspice-{stub_major} banner"),
                ),
                contextlib.redirect_stdout(stdout or io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                try:
                    status = ka4.main(argv)
                except SystemExit as exc:
                    status = exc.code
            record = json.loads(rec_path.read_text()) if rec_path.exists() else None
            return status, record, batch

    def test_default_record_name_is_built_by_the_shared_writer(self):
        """With no ``--record`` KA4 hands ``None`` and its case suffix to the
        shared writer, whose default name keeps the committed records'
        spelling under the bench's ``records/``."""
        ka4 = self.ka4
        for case, suffix in (("nominal", "v4"), ("corrupt-im3h", "v4-corrupt-im3h"),
                             ("missing-im3", "v4-missing-im3")):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                here = Path(tmp, "sim", "ka4-polynomial-iip3")
                here.mkdir(parents=True)
                argv = ["--case", case, "--workdir", str(Path(tmp, "work"))]
                with mock.patch.object(ka4, "HERE", str(here)):
                    status, _, _ = self._invoke(case=case, argv=argv)
                [path] = (here / "records").iterdir()
                self.assertRegex(path.name, rf"\d{{4}}-\d{{2}}-\d{{2}}T\d{{12}}Z-{suffix}\.json")
                record = json.loads(path.read_text())
                self.assertEqual(record["case"], case)
                self.assertEqual(record["pass"], status == 0)

    def test_expected_iip3_closed_form_matches_check4_derivation(self):
        ka4 = self.ka4
        expected_v_in = math.sqrt(4.0 * abs(ka4.POLY_A1) / (3.0 * abs(ka4.POLY_A3)))
        expected_v_oc = expected_v_in * (runner.RS_RF + ka4.R_IN) / ka4.R_IN
        expected_dbm = 10.0 * math.log10((expected_v_oc ** 2 / (8.0 * runner.RS_RF)) / 1e-3)
        for case in ("nominal", "corrupt-im3h"):
            with self.subTest(case=case):
                _, record, _ = self._invoke(case=case)
                expected = record["expected"]
                self.assertAlmostEqual(expected["iip3_poly_input_peak_v"], expected_v_in, places=12)
                self.assertAlmostEqual(expected["iip3_source_oc_peak_v"], expected_v_oc, places=12)
                self.assertAlmostEqual(expected["iip3_avail_dbm"], expected_dbm, places=12)

    def test_two_tone_plan_is_coherent_at_both_steps(self):
        ka4 = self.ka4
        tones = ka4.coherence_tones_hz()
        for dt in (runner.DT_S, runner.DT_S / 2.0):
            problems = coherence.coherence_problems(
                tones, runner.N_WINDOW * runner.DT_S, dt, settle_discard_s=runner.DISCARD_S
            )
            self.assertEqual(problems, [], f"incoherent at dt={dt}")

    def test_dump_deck_reads_all_four_spec_bins_and_ports(self):
        """The dumped circuit deck writes the raw IF record (issue #274); the
        four spec bins are read from it by the circuit-less FFT pass."""
        ka4 = self.ka4
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = ka4.main(["--dump-deck"])
        self.assertEqual(rc, 0)
        deck = out.getvalue()
        self.assertIn("\ntran 1.25e-11 1.63842e-05 3.2766e-06 1.25e-11\nset filetype=binary\n"
                      "write raw-s1.bin v(if)\n", deck)
        self.assertNotIn("linearize", deck)
        deck += runner.coherent.resampled_fft_deck(
            {"w1": "record-s1-w1.bin", "w2": "record-s1-w2.bin"}, (("if", ka4.BINS),), "KA4")
        for window in ("w1", "w2"):
            reads = {t: int(i) for t, i in re.findall(rf"let a_{window}_(\w+) = am\[(\d+)\]", deck)}
            self.assertEqual(reads["im3l"], 14)
            self.assertEqual(reads["if1"], 64)
            self.assertEqual(reads["if2"], 114)
            self.assertEqual(reads["im3h"], 164)
        self.assertIn("rsrf srcrf rf 50", deck)
        self.assertIn("rin rf 0 50", deck)
        self.assertIn("rl if 0 1k", deck)
        self.assertIn("cl if 0 2p", deck)

    def test_nominal_synthetic_run_passes_all_gates(self):
        status, record, batch = self._invoke()
        self.assertEqual(status, 0)
        self.assertTrue(record["pass"])
        self.assertEqual(record["failures"], [])
        self.assertEqual(batch.call_count, len(self.ka4.PIN_SWEEP_DBM))
        self.assertLess(record["deltas"]["iip3_error_db"], 0.5)
        summary = record["measured"]["summary"]
        self.assertEqual(summary["status"], "ok")
        for side in ("low", "high"):
            self.assertTrue(2.7 <= summary["slopes_db_per_db"][side]["im3"] <= 3.3)
            self.assertTrue(0.9 <= summary["slopes_db_per_db"][side]["fund"] <= 1.1)

    def test_corrupted_im3_sideband_reports_unavailable_and_fails(self):
        for side in ("high", "low"):
            with self.subTest(corrupt_side=side):
                status, record, _ = self._invoke(case="corrupt-im3h", corrupt_side=side)
                self.assertEqual(status, 1)
                self.assertFalse(record["pass"])
                summary = record["measured"]["summary"]
                self.assertEqual(summary["status"], "IIP3 unavailable")
                self.assertIn(side, summary["reason"])
                other = "low" if side == "high" else "high"
                self.assertEqual(summary["sidebands"][side]["status"], "IIP3 unavailable")
                self.assertEqual(summary["sidebands"][other]["status"], "ok")
                self.assertTrue(any("IIP3 unavailable" in msg for msg in record["failures"]))

    def test_zero_im3_on_the_nominal_case_still_writes_its_record(self):
        status, record, _ = self._invoke(case="nominal", missing_side="zero_high", stdout=io.StringIO())
        self.assertEqual(status, 1)
        self.assertFalse(record["pass"])
        self.assertTrue(any("im3h python_dft_v closed form: no delta" in f or
                            "im3h deck_fft_v closed form: no delta" in f for f in record["failures"]))
        deltas = [value for point in record["measured"]["sweep_points"].values() for leg in point["closed_form_delta_db"].values()
                  for window in leg.values() for tone in window.values() for value in tone.values()]
        self.assertIn(None, deltas)
        self.assertTrue(any(value is not None for value in deltas))

    def test_missing_im3_reports_unavailable_and_fails(self):
        for mode in ("high", "zero_high", "both"):
            with self.subTest(missing_side=mode):
                stdout = io.StringIO()
                status, record, _ = self._invoke(case="missing-im3", missing_side=mode, stdout=stdout)
                self.assertEqual(status, 1)
                self.assertFalse(record["pass"])
                self.assertEqual(record["measured"]["summary"]["status"], "IIP3 unavailable")
                self.assertTrue(any("IIP3 unavailable" in msg for msg in record["failures"]))
                self.assertEqual(record["protocol"]["polynomial"]["a3"], 0)
                for key in ("iip3_poly_input_peak_v", "iip3_source_oc_peak_v", "iip3_avail_dbm"):
                    self.assertIsNone(record["expected"][key])
                self.assertIn("no finite", record["expected"]["reason"])
                self.assertIn("expected IIP3=no finite", stdout.getvalue())

    def test_m4_rejects_drift_in_either_sideband_intercept(self):
        for side, tone in (("low", "im3l"), ("high", "im3h")):
            with self.subTest(side=side):
                status, record, _ = self._invoke(tone_errors={
                    (-34.0, "s2", "w2", tone): 0.06,
                    (-26.0, "s2", "w2", tone): -0.06,
                })
                self.assertEqual(status, 1)
                for key in ("iip3_following_window_db", "iip3_step_halving_db"):
                    self.assertAlmostEqual(record["deltas"][key], 0.23482, places=4)
                for method in ("deck_fft_v", "python_dft_v"):
                    for delta in ("following-window", "step-halving"):
                        self.assertTrue(any(
                            all(part in msg for part in (side, method, "iip3_free_dbm", delta))
                            for msg in record["failures"]
                        ))

    def test_failed_secondary_fit_reaches_summary_and_headline(self):
        for side, tone in (("low", "im3l"), ("high", "im3h")):
            with self.subTest(side=side):
                stdout = io.StringIO()
                status, record, _ = self._invoke(
                    deck_errors={(-34.0, "s2", "w2", tone): -80}, stdout=stdout,
                )
                self.assertEqual(status, 1)
                measured = record["measured"]
                self.assertEqual(measured["fits"]["s1"]["w1"]["python_dft_v"]["status"], "ok")
                self.assertEqual(measured["fits"]["s2"]["w2"]["python_dft_v"]["status"], "ok")
                summary = measured["summary"]
                self.assertEqual(summary["status"], "IIP3 unavailable")
                self.assertEqual(summary["path"], "s2/w2/deck_fft_v")
                self.assertEqual(summary["failed_paths"], [summary["path"]])
                self.assertIn(side, summary["reason"])
                self.assertNotIn("iip3_free_dbm", summary)
                self.assertNotIn("iip3_fixed_dbm", summary)
                headline = next(line for line in stdout.getvalue().splitlines()
                                if line.startswith("KA4 ("))
                for part in (summary["status"], summary["path"], summary["reason"]):
                    self.assertIn(part, headline)
                self.assertNotIn("fitted free=", headline)

    def test_fixed_intercept_convergence_distinguishes_windows_from_steps(self):
        for expected_delta, paths in (
            ("following-window", (("s1", "w2"), ("s2", "w2"))),
            ("step-halving", (("s2", "w1"), ("s2", "w2"))),
        ):
            with self.subTest(delta=expected_delta):
                errors = {(pin, leg, window, "im3h"): -0.3
                          for pin in self.ka4.PIN_SWEEP_DBM for leg, window in paths}
                status, record, _ = self._invoke(deck_errors=errors)
                self.assertEqual(status, 1)
                fixed = [msg for msg in record["failures"] if "iip3_fixed_dbm" in msg]
                self.assertEqual(len(fixed), 1)
                self.assertIn("high deck_fft_v", fixed[0])
                self.assertIn(f"{expected_delta} delta 0.1500 dB", fixed[0])

    def test_iip3_error_above_half_db_fails(self):
        status, record, _ = self._invoke(iip3_shift_db=0.8)
        self.assertEqual(status, 1)
        self.assertFalse(record["pass"])
        self.assertGreater(record["deltas"]["iip3_error_db"], 0.5)

    def test_m1_and_m4_gates_checked_on_all_four_bins(self):
        pin0 = self.ka4.PIN_SWEEP_DBM[0]
        for tone in ("im3l", "if1", "if2", "im3h"):
            with self.subTest(tone=tone):
                status, record, _ = self._invoke(deck_errors={(pin0, "s2", "w2", tone): 0.08})
                self.assertEqual(status, 1)
                self.assertIn("deck FFT vs DFT", " ".join(record["failures"]))

                status, record, _ = self._invoke(tone_errors={(pin0, "s2", "w2", tone): 0.2})
                self.assertEqual(status, 1)
                reasons = " ".join(record["failures"])
                self.assertIn("following-window", reasons)
                self.assertIn("step-halving", reasons)

    def test_wrong_ngspice_major_refuses_before_simulation(self):
        status, record, batch = self._invoke(pin_major=46, stub_major=47)
        self.assertNotEqual(status, 0)
        self.assertIsNone(record)
        self.assertEqual(batch.call_count, 0)

    def test_dump_deck_negative_cases_and_live_protocol_tolerances(self):
        ka4 = self.ka4
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ka4.main(["--dump-deck", "--case", "corrupt-im3h"]), 0)
        corrupt_deck = out.getvalue()
        self.assertIn("vcorrupt im3bad 0 SIN(0 1e-05 25.0244140625meg)", corrupt_deck)
        self.assertIn("+ V(im3bad)", corrupt_deck)

        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ka4.main(["--dump-deck", "--case", "missing-im3"]), 0)
        missing_deck = out.getvalue()
        self.assertIn("bnl nl 0 V = 1 * V(rf)\n", missing_deck)

        with (
            mock.patch.object(runner.coherent, "DECK_VS_PYTHON_MAX_DB", 0.03),
            mock.patch.object(runner.convergence, "FOLLOWING_WINDOW_MAX_DB", 0.04),
            mock.patch.object(runner.convergence, "STEP_HALVING_MAX_DB", 0.06),
        ):
            status, record, _ = self._invoke()
        self.assertEqual(status, 0)
        self.assertEqual(record["tolerances_db"]["m1_deck_vs_python"], 0.03)
        self.assertEqual(record["tolerances_db"]["following_window"], 0.04)
        self.assertEqual(record["tolerances_db"]["step_halving"], 0.06)


if __name__ == "__main__":
    unittest.main()
