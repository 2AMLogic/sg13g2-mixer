"""Unit tests for mechanic M1 (coherent single-bin DFT), written here.

Known answers: a pure tone of peak amplitude A exactly at bin k must read A
whatever its phase, and the reading must be phase-independent — the property
known-answer case 5 grades across the deck half and this Python half.
"""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))))

from sim.bench.lib import coherent                      # noqa: E402


def tone(n, k, amp, phase):
    return [amp * math.cos(2.0 * math.pi * k * i / n + phase)
            for i in range(n)]


class TestDftAmplitude(unittest.TestCase):
    def test_exact_bin_returns_peak_amplitude_any_phase(self):
        n = 256
        for phase in (0.0, math.pi / 2, 0.7, -2.0):
            self.assertAlmostEqual(
                coherent.dft_amplitude(tone(n, 5, 0.3, phase), 5), 0.3, places=12)

    def test_amplitude_scales(self):
        n = 128
        for amp in (1e-3, 1.0, 12.5):
            self.assertAlmostEqual(
                coherent.dft_amplitude(tone(n, 3, amp, 0.0), 3), amp, places=12)

    def test_dc_offset_does_not_leak_into_exact_bin(self):
        n = 128
        x = [0.25 + 0.1 * math.cos(2.0 * math.pi * 7 * i / n) for i in range(n)]
        self.assertAlmostEqual(coherent.dft_amplitude(x, 7), 0.1, places=12)

    def test_bin_outside_half_length_rejected(self):
        with self.assertRaises(ValueError):
            coherent.dft_amplitude([0.0] * 8, 4)          # k must be < N/2
        with self.assertRaises(ValueError):
            coherent.dft_amplitude([0.0] * 8, -1)
        with self.assertRaises(ValueError):
            coherent.dft_amplitude([], 1)

    def test_phasor_keeps_the_phase_amplitude_drops(self):
        import cmath
        n = 256
        for phase in (0.0, math.pi / 2, 0.7, -2.0):
            phasor = coherent.dft_phasor(tone(n, 5, 0.3, phase), 5)
            self.assertAlmostEqual(abs(phasor - 0.3 * cmath.exp(1j * phase)), 0.0, places=12)
        self.assertAlmostEqual(abs(coherent.dft_phasor(tone(n, 3, 0.5, 0.0), 3) - 0.5), 0.0, places=12)
        for samples, index in (([0.0] * 8, 4), ([0.0] * 8, -1), ([], 1)):
            with self.assertRaises(ValueError):
                coherent.dft_phasor(samples, index)

    def test_window_fft_prints_the_phase_only_on_request(self):
        plain = coherent.window_fft("if", {"if": 64}, 8, "w1", 0)
        self.assertNotIn("ph(", plain)
        self.assertEqual(plain, "setplot $uniform\nlet lin-tstart = time[0]\nlinearize np=8 v(if)\n"
                               "fft v(if)\nlet am = mag(v(if))\nlet a_w1_if = am[64]\nprint a_w1_if\n")
        self.assertEqual(coherent.window_fft("if", {"if": 64}, 8, "w1", 0, phase=True),
                         "setplot $uniform\nlet lin-tstart = time[0]\nlinearize np=8 v(if)\nfft v(if)\n"
                         "let am = mag(v(if))\nlet ap = ph(v(if))\nlet a_w1_if = am[64]\nprint a_w1_if\n"
                         "let a_w1_if_ph = ap[64]\nprint a_w1_if_ph\n")

    def test_two_window_fft_is_the_single_read_in_both_windows(self):
        pair = (("if", {"if": 64}),)
        self.assertEqual(coherent.two_window_fft(8, pair),
                         coherent.window_fft("if", {"if": 64}, 8, "w1", 0)
                         + coherent.window_fft("if", {"if": 64}, 8, "w2", 8))
        self.assertEqual(coherent.two_window_fft(8, pair, phase=True),
                         coherent.window_fft("if", {"if": 64}, 8, "w1", 0, phase=True)
                         + coherent.window_fft("if", {"if": 64}, 8, "w2", 8, phase=True))

    def test_two_window_fft_finishes_a_window_before_the_next_node(self):
        """Several nodes keep their order inside each window: every ``w1``
        read, then every ``w2`` read (B-S11 and B-ISO read two nodes)."""
        reads = (("a", {"a": 64}), ("b", {"b": 16000}))
        text = coherent.two_window_fft(8, reads, phase=True)
        self.assertEqual([line.split()[1] for line in text.splitlines() if line.startswith("print ")],
                         ["a_w1_a", "a_w1_a_ph", "a_w1_b", "a_w1_b_ph",
                          "a_w2_a", "a_w2_a_ph", "a_w2_b", "a_w2_b_ph"])
        self.assertEqual([line for line in text.splitlines() if line.startswith("let lin-tstart")],
                         ["let lin-tstart = time[0]"] * 2 + ["let lin-tstart = time[8]"] * 2)
        self.assertEqual([line for line in text.splitlines() if line.startswith("linearize")],
                         ["linearize np=8 v(a)", "linearize np=8 v(b)"] * 2)

    def test_two_window_fft_reads_both_windows_from_a_one_shot_iterator(self):
        reads = (("a", {"a": 64}), ("b", {"b": 16000}))
        for phase in (False, True):
            with self.subTest(phase=phase):
                self.assertEqual(coherent.two_window_fft(8, iter(reads), phase=phase),
                                 coherent.two_window_fft(8, reads, phase=phase))

    def test_deck_recipe_names_the_saved_vectors_and_files(self):
        rendered = coherent.DECK_RECIPE.format(tstep="1", tstop="2", tstart="0.5", n_full=8,
                                               vectors="v(a) v(b)", wrdata="wrdata a.txt v(a)\nwrdata b.txt v(b)")
        self.assertIn("linearize np=8 v(a) v(b)\nwrdata a.txt v(a)\nwrdata b.txt v(b)\nset uniform = $curplot\n", rendered)
        self.assertIn("set specwindow=none\n", rendered)

    def test_db(self):
        self.assertAlmostEqual(coherent.db(10.0 ** (6.0 / 20.0)), 6.0, places=12)
        with self.assertRaises(ValueError):
            coherent.db(0.0)


if __name__ == "__main__":
    unittest.main()
