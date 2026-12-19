"""Unit tests for mechanic M6 (stamped noise factors) and its reuse.lock entry.

M6 is the oracle family of known-answer check 3 (SSB NF 3.01 dB, DSB NF 0 dB on
a lossless equal-sideband mixer). The tests pin the behaviours the bench relies
on: ``gain_image=None`` is an omission and is rejected, the lossless
equal-sideband SSB factor is exactly 2 (3.0103 dB), and the reference
temperature is this repo's R6 value (290 K) only when it is passed explicitly
-- the stamp's default is upstream's ``T0_K`` (300.15 K).
"""
import hashlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from sim.bench.lib import nfcommon, noisefactor          # noqa: E402

T0_R6 = 290.0
B_HZ = 2.0e6
G = 3.1623            # 5 dB conversion gain, both sidebands
KTB = nfcommon.K_B * T0_R6 * B_HZ      # available noise power in the band, W
N_SOURCE = KTB * G                     # one sideband's noise at the output, W


def budget(*, n_out, source_wanted=N_SOURCE, source_image=N_SOURCE, dut=0.0,
           load=0.0, gain_image=G, t_wanted=T0_R6, t_image=T0_R6):
    return noisefactor.NoiseBudget(
        bandwidth_hz=B_HZ, gain_wanted=G, gain_image=gain_image, n_out_w=n_out,
        contributions={"source_wanted": source_wanted, "source_image": source_image,
                       "dut": dut, "load": load},
        t_source_wanted_k=t_wanted, t_source_image_k=t_image)


class TestM6Stamp(unittest.TestCase):
    def test_reuse_lock_entry_and_every_dest_hash(self):
        lock = json.loads((ROOT / "reuse.lock.json").read_text(encoding="utf-8"))
        self.assertEqual(lock["schema"], 2)
        entries = [e for e in lock["copies"] if e["dest"] == "sim/bench/lib/noisefactor.py"]
        self.assertEqual(len(entries), 1)
        m6 = entries[0]
        self.assertEqual(m6["sibling"], "2AMLogic/sg13g2-sat-rx")
        self.assertEqual(m6["commit"], "6e5ebaf57ee8ec2288f5bd3048fbfee9b7d41947")
        self.assertEqual(m6["src"], "sim/mixer-nf-method/nfmethod.py")
        self.assertEqual(m6["symbols"], [
            "NoiseBudget", "_validate_budget", "n_out_at_t0", "ssb_noise_factor",
            "dsb_noise_factor", "db", "attenuator_ideal_mixer_f_ssb",
            "y_factor_f_ssb"])
        self.assertEqual(m6["src_sha256"], "b52223ed42a5f1519c6014eafdcf6d16a4e87072a380166eb21ec1b3621a094a")
        self.assertEqual(m6["extract_sha256"],
                         "3b65dfc763f9c20c061338bdbe608568387b0ab163041fe346403df7fbf5f299")
        self.assertEqual(m6["license"], "Apache-2.0")
        self.assertEqual(m6["local_edits"], "none")
        dests = [e["dest"] for e in lock["copies"]]
        self.assertEqual(len(dests), len(set(dests)), "one entry per dest")
        for entry in lock["copies"]:
            data = (ROOT / entry["dest"]).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), entry["dest_sha256"],
                             entry["dest"])

    def test_stdlib_only_and_the_shared_preamble(self):
        text = (ROOT / "sim/bench/lib/noisefactor.py").read_text(encoding="utf-8")
        self.assertNotIn("import numpy", text)
        self.assertIn("from .nfcommon import", text)
        self.assertIs(noisefactor.MethodError, nfcommon.MethodError)
        self.assertIs(noisefactor.ImageAccountingError, nfcommon.ImageAccountingError)
        self.assertIs(noisefactor.NormalizationError, nfcommon.NormalizationError)

    def test_stamp_default_reference_is_upstream_300_15_k(self):
        # Why every B-NF call site passes t0=290.0 (R6) explicitly.
        self.assertEqual(noisefactor.T0_K, 300.15)
        self.assertNotEqual(noisefactor.T0_K, T0_R6)


class TestNoiseBudget(unittest.TestCase):
    def test_gain_image_none_is_rejected(self):
        b = budget(n_out=2 * N_SOURCE, gain_image=None)
        with self.assertRaises(nfcommon.ImageAccountingError):
            noisefactor.ssb_noise_factor(b, t0=T0_R6)
        with self.assertRaises(nfcommon.ImageAccountingError):
            noisefactor.dsb_noise_factor(b, t0=T0_R6)

    def test_contributions_must_reproduce_the_measured_total(self):
        with self.assertRaises(nfcommon.MethodError):
            noisefactor.ssb_noise_factor(budget(n_out=2 * N_SOURCE * 1.01), t0=T0_R6)
        b = budget(n_out=2 * N_SOURCE)
        del b.contributions["dut"]
        with self.assertRaises(nfcommon.MethodError):
            noisefactor.ssb_noise_factor(b, t0=T0_R6)
        b = budget(n_out=N_SOURCE, source_image=0.0)
        del b.contributions["source_image"]
        with self.assertRaises(nfcommon.ImageAccountingError):
            noisefactor.ssb_noise_factor(b, t0=T0_R6)

    def test_lossless_equal_sidebands_at_290_k(self):
        # Case A of known-answer check 3: SSB 3.0103 dB, DSB exactly 0 dB.
        b = budget(n_out=2 * N_SOURCE)
        self.assertAlmostEqual(noisefactor.ssb_noise_factor(b, t0=T0_R6), 2.0, places=9)
        self.assertAlmostEqual(noisefactor.dsb_noise_factor(b, t0=T0_R6), 1.0, places=9)
        self.assertAlmostEqual(noisefactor.db(2.0), 3.0102999566398, places=9)

    def test_explicit_reference_temperature_with_added_output_noise(self):
        # Case B: an output noise generator adding one wanted-band kT0B at the
        # output. Sources at 290 K, t0 = 290 K: F_SSB = 3, F_DSB = 3/2.
        n_added = N_SOURCE
        b = budget(n_out=2 * N_SOURCE + n_added, dut=n_added)
        self.assertAlmostEqual(noisefactor.ssb_noise_factor(b, t0=T0_R6), 3.0, places=9)
        self.assertAlmostEqual(noisefactor.dsb_noise_factor(b, t0=T0_R6), 1.5, places=9)
        # The stamp's default reference (300.15 K) is a different figure.
        self.assertNotAlmostEqual(noisefactor.ssb_noise_factor(b), 3.0, places=3)

    def test_source_temperatures_are_re_referenced_to_t0(self):
        # Sources physically at 300.15 K, referenced to R6's 290 K: the
        # estimator removes the excess exactly, leaving the lossless answer.
        hot = N_SOURCE * 300.15 / T0_R6
        b = budget(n_out=2 * hot, source_wanted=hot, source_image=hot,
                   t_wanted=300.15, t_image=300.15)
        self.assertAlmostEqual(noisefactor.ssb_noise_factor(b, t0=T0_R6), 2.0, places=9)
        # A physical 0 K image port declared honestly is re-referenced to T0:
        # the estimator answers the T0 question, F_SSB = 2 again.
        cold = budget(n_out=N_SOURCE, source_image=0.0, t_image=0.0)
        self.assertAlmostEqual(noisefactor.ssb_noise_factor(cold, t0=T0_R6), 2.0, places=9)
        # The same record accounted as if the image sat at T0 (the omission a
        # missing-image-noise control emulates): only the wanted noise is left.
        undeclared = budget(n_out=N_SOURCE, source_image=0.0)
        self.assertAlmostEqual(
            noisefactor.ssb_noise_factor(undeclared, t0=T0_R6), 1.0, places=9)

    def test_closed_form_attenuator_answer(self):
        f = noisefactor.attenuator_ideal_mixer_f_ssb(1.0, T0_R6, G, G, t0=T0_R6)
        self.assertAlmostEqual(noisefactor.db(f), 3.0102999566398, places=9)
        # 3 dB matched attenuator at T0 ahead of a noiseless mixer: 3.01 + 3.0 dB.
        f = noisefactor.attenuator_ideal_mixer_f_ssb(10 ** 0.3, T0_R6, G, G, t0=T0_R6)
        self.assertAlmostEqual(noisefactor.db(f), 6.0102999566398, places=9)
        unequal = noisefactor.attenuator_ideal_mixer_f_ssb(1.0, T0_R6, G, G / 2, t0=T0_R6)
        self.assertAlmostEqual(unequal, 1.5, places=12)
        with self.assertRaises(nfcommon.MethodError):
            noisefactor.attenuator_ideal_mixer_f_ssb(0.5, T0_R6, G, G, t0=T0_R6)

    def test_y_factor_needs_the_image_gain(self):
        with self.assertRaises(nfcommon.ImageAccountingError):
            noisefactor.y_factor_f_ssb(2.0, 600.0, 300.0, G, None, t0=T0_R6)
        with self.assertRaises(nfcommon.MethodError):
            noisefactor.y_factor_f_ssb(1.0, 600.0, 300.0, G, G, t0=T0_R6)
        # A noiseless equal-sideband mixer: Y = T_hot / T_cold, Te = 0.
        y = 580.0 / T0_R6
        self.assertAlmostEqual(
            noisefactor.y_factor_f_ssb(y, 580.0, T0_R6, G, G, t0=T0_R6), 2.0, places=9)


if __name__ == "__main__":
    unittest.main()
