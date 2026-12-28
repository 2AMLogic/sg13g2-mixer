"""The resampled record of issue #274: the interpolation, the binary raw files,
the two simulator passes, and both IM3 benches on them (no simulator needed).

Known answers: a ten-point Lagrange interpolant reproduces a polynomial of
degree nine exactly, and on the IF node's tones (4.9 GHz products at the
fundamental's amplitude, an IM3 tone 70 dB below them) it holds the IM3 bin
to far below the 0.1 dB gate on every step pattern, where straight lines
move it by tenths of a dB.
"""
import contextlib
import importlib.util
import io
import math
import os
import re
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))))

from sim.bench import runner                                     # noqa: E402
from sim.bench.lib import coherent, resample                     # noqa: E402

DT, T0 = runner.DT_S, runner.DISCARD_S
H1, H2, IF, IM3 = 3992, 3998, 8, 20   # bins in a 2^16-point window at DT


def ka4_wave(n, step=DT, t0=T0):
    """The IF node's tones: two sum products, an IF fundamental, an IM3 tone."""
    f = [b / (2 ** 16 * DT) for b in (H1, H2, IF, IM3)]
    return lambda t: (7.05e-4 * math.cos(2 * math.pi * f[0] * t + 0.3)
                      + 7.05e-4 * math.cos(2 * math.pi * f[1] * t + 1.1)
                      + 7.05e-4 * math.cos(2 * math.pi * f[2] * t)
                      + 2.1e-7 * math.cos(2 * math.pi * f[3] * t + 1.0) + 0.01)


def cut_times(steps, n, step=DT, t0=T0):
    """Raw times from a pattern of step lengths (in units of ``step``), past the grid's end."""
    times = [t0]
    i = 0
    while times[-1] < t0 + n * step:
        times.append(times[-1] + steps[i % len(steps)] * step)
        i += 1
    return times


def uniform_steps():
    return [1.0]


def mild_cuts():
    """Four steps in five are cut a little, as the truncation check does at a tight reltol."""
    return [1.0, 0.93, 1.0, 0.87, 0.96]


def clusters():
    """A cluster of short steps every fifty."""
    return [1.0] * 45 + [0.5] * 5


class ResampleTests(unittest.TestCase):
    def check(self, label, times, wave, n=2 ** 16):
        values = [wave(t) for t in times]
        samples = resample.resample(times, values, T0, DT, n)
        grid = [T0 + i * DT for i in range(n)]
        worst = max(abs(a - wave(t)) for a, t in zip(samples, grid))
        im3 = coherent.dft_amplitude(samples, IM3)
        self.assertLess(worst, 1e-9, label)
        self.assertAlmostEqual(20 * math.log10(im3 / 2.1e-7), 0.0, places=4, msg=label)
        return samples

    def test_uncut_record_and_cut_records_keep_the_im3_bin(self):
        for label, steps in (("uniform", uniform_steps()), ("mild cuts", mild_cuts()), ("clusters", clusters())):
            with self.subTest(label):
                raw = cut_times(steps, 2 ** 16)
                samples = self.check(label, raw, ka4_wave(2 ** 16))
                self.assertGreater(len(raw), 2 ** 16)
                if label == "uniform":
                    self.assertEqual(len(raw), 2 ** 16 + 1)
                else:
                    self.assertGreater(len(raw), 2 ** 16 + 1)

    def test_straight_lines_move_the_im3_bin_on_the_same_records(self):
        """The failure the resampler replaces: joining the same points with
        chords moves bin 20 by tenths of a dB (issue #274's 0.3 dB)."""
        import bisect
        wave = ka4_wave(2 ** 16)
        for label, steps in (("mild cuts", mild_cuts()), ("clusters", clusters())):
            with self.subTest(label):
                raw = cut_times(steps, 2 ** 16)
                values = [wave(t) for t in raw]
                lines = []
                for i in range(2 ** 16):
                    t = T0 + i * DT
                    j = min(max(bisect.bisect_right(raw, t) - 1, 0), len(raw) - 2)
                    f = (t - raw[j]) / (raw[j + 1] - raw[j])
                    lines.append(values[j] + f * (values[j + 1] - values[j]))
                moved = abs(20 * math.log10(coherent.dft_amplitude(lines, IM3) / 2.1e-7))
                self.assertGreater(moved, 0.01, label)

    def test_the_interpolant_is_exact_for_polynomials_of_its_degree(self):
        p = resample.STENCIL - 1
        for steps in (uniform_steps(), mild_cuts(), [1.0] * 3 + [0.2] * 4):
            with self.subTest(steps=steps[:3]):
                raw = cut_times(steps, 400)
                wave = lambda t: sum((t - T0) ** k * (0.9 - 0.1 * k) for k in range(p + 1))   # noqa: E731
                samples = resample.resample(raw, [wave(t) for t in raw], T0, DT, 400)
                for a, t in zip(samples, (T0 + i * DT for i in range(400))):
                    self.assertAlmostEqual(a, wave(t), delta=1e-13)

    def test_record_must_reach_the_grids_end(self):
        wave = ka4_wave(0)
        short = [T0 + i * DT for i in range(290)]
        with self.assertRaisesRegex(ValueError, "ends at"):
            resample.resample(short, [wave(t) for t in short], T0, DT, 299)

    def test_bad_records_are_refused(self):
        wave = ka4_wave(0)
        times = [T0 + i * DT for i in range(resample.STENCIL + 2)]
        values = [wave(t) for t in times]
        for bad_times, bad_values, n in ((times[:5], values[:5], 4),
                                         (times, values[:-1], 4),
                                         (times, values, 0),
                                         ([T0] + times, [0.0] + values, 4)):
            with self.subTest(n=len(bad_times)), self.assertRaises(ValueError):
                resample.resample(bad_times, bad_values, T0, DT, n)

    def test_a_target_on_a_node_is_that_sample(self):
        times = [T0 + i * DT for i in range(40)]
        values = [float(i) for i in range(40)]
        self.assertEqual(resample.resample(times, values, T0, DT, 40), values)
        cut = [T0, T0 + 0.5 * DT] + [T0 + i * DT for i in range(1, 40)]
        cut_values = [float(i * i) for i in range(len(cut))]       # a parabola: exact at the nodes too
        samples = resample.resample(cut, cut_values, T0, DT, 39)
        for i in range(1, 39):
            self.assertAlmostEqual(samples[i], cut_values[i + 1], delta=1e-9)

    def test_multiple_targets_in_one_cut_stencil_share_the_node_products(self):
        times = [0.0] + [i - 0.25 for i in range(1, resample.STENCIL)]
        with mock.patch.object(resample, "_node_products", wraps=resample._node_products) as products:
            samples = resample.resample(times, [x * x for x in times], 0.5, 1.0, len(times) - 1)
        products.assert_called_once_with(times, 0)
        for i, value in enumerate(samples):
            self.assertAlmostEqual(value, (i + 0.5) ** 2)

    def test_chained_slides_stay_on_the_direct_products(self):
        times = [T0 + i * DT * (1 + 0.01 * math.sin(i)) for i in range(80)]
        products = resample._node_products(times, 0)
        for a in range(60):
            products = resample._slide(products, times, a)
            direct = resample._node_products(times, a + 1)
            for slid, exact in zip(products, direct):
                self.assertAlmostEqual(slid, exact, delta=1e-14 * abs(exact))


class RawFileTests(unittest.TestCase):
    def test_round_trip_is_bit_exact(self):
        times = [T0 + i * DT for i in range(9)]
        values = [math.sin(i) for i in range(9)]
        with tempfile.TemporaryDirectory() as work:
            path = os.path.join(work, "r.bin")
            resample.write_raw(path, times, values, "v(if)")
            names, columns = resample.read_raw(path)
            with open(path, "rb") as fh:
                header = fh.read().split(b"Binary:\n")[0].decode()
        self.assertEqual(names, ["time", "v(if)"])
        self.assertEqual(columns, [times, values])
        self.assertIn("Plotname: Transient Analysis\n", header)
        self.assertIn("No. Points: 9\n", header)

    def test_clustered_start_is_exact_when_the_record_brackets_the_grid(self):
        # The raw points bunch just after the grid's first sample: ten of them
        # within 0.03 of a step. With the margin before it, nothing extrapolates.
        offsets = [.344, .3448, .3464, .3492, .352, .35256, .35368, .35592, .3604, .36936]
        margin = [float(k) for k in range(-runner.RAW_MARGIN_STEPS, 1)]
        times = [T0 + k * DT for k in [*margin, *offsets, *range(1, 60)]]
        for label, wave in (("constant", lambda t: 1.0), ("tones", ka4_wave(0))):
            with self.subTest(label):
                samples = resample.resample(times, [wave(t) for t in times], T0, DT, 40)
                for i, value in enumerate(samples):
                    self.assertAlmostEqual(value, wave(T0 + i * DT), delta=1e-8 if label == "tones" else 1e-12)

    def test_a_record_that_starts_after_the_grid_is_refused(self):
        offsets = [.344, .3448, .3464, .3492, .352, .35256, .35368, .35592, .3604, .36936]
        times = [T0 + k * DT for k in [*offsets, *range(1, 50)]]
        with self.assertRaisesRegex(ValueError, "after the grid's first sample"):
            resample.resample(times, [1.0] * len(times), T0, DT, 40)

    def test_an_ill_conditioned_stencil_is_refused(self):
        # Bracketed, but ten points bunched to one side of a whole-step target.
        bunch = [1.0 + 1e-3 * j for j in range(1, 10)]
        times = [T0 + k * DT for k in [0.0, *bunch, *range(2, 30)]]
        with self.assertRaisesRegex(ValueError, "ill-conditioned stencil"):
            resample.resample(times, [1.0] * len(times), T0 + 0.5 * DT, DT, 4)

    def test_malformed_files_are_refused(self):
        with tempfile.TemporaryDirectory() as work:
            path = os.path.join(work, "r.bin")
            for data in (b"Title: x\nValues:\n 0\t0\n",                          # ascii raw
                         b"No. Variables: 2\nNo. Points: 2\nVariables:\n\t0\ttime\ttime\nBinary:\n" + b"\0" * 24,
                         b"No. Points: 2\nVariables:\nBinary:\n",
                         b"No. Variables: 2\nNo. Points: 2\nVariables:\n\t0\ttime\ttime\nBinary:\n" + b"\0" * 8):
                with self.subTest(data=data[:30]), self.assertRaises(ValueError):
                    with open(path, "wb") as fh:
                        fh.write(data)
                    resample.read_raw(path)
            with self.assertRaises(ValueError):
                resample.write_raw(path, [1.0], [1.0, 2.0], "v(if)")


class DeckTests(unittest.TestCase):
    """The two simulator passes of the resampled path, and nothing linearised in between."""

    def test_raw_deck_runs_the_transient_and_writes_the_raw_points(self):
        deck, n_window = runner.render_raw_deck("body", "if", DT, "raw-s1.bin")
        self.assertEqual(deck, "body\n.control\nset specwindow=none\ntran 1.25e-11 1.63842e-05 3.2766e-06 1.25e-11\n"
                               "set filetype=binary\nwrite raw-s1.bin v(if)\nset filetype=ascii\n.endc\n.end\n")
        self.assertEqual(n_window, runner.N_WINDOW)
        self.assertNotIn("linearize", deck)
        self.assertNotIn("wrdata", deck)
        halved, n_window = runner.render_raw_deck("body", "if", DT / 2, "raw-s2.bin")
        _, stop, start, _ = re.search(r"^tran (\S+) (\S+) (\S+) (\S+)$", halved, re.M).groups()
        margin = runner.RAW_MARGIN_STEPS * DT / 2
        self.assertAlmostEqual(float(start), T0 - margin, delta=1e-18)
        self.assertAlmostEqual(float(stop), T0 + 2 * runner.N_WINDOWS * runner.N_WINDOW * DT / 2 + margin, delta=1e-18)
        self.assertEqual(n_window, 2 * runner.N_WINDOW)

    def test_fft_deck_loads_each_window_and_fft_s_it_as_it_lies(self):
        reads = (("if", {"im3h": 164}),)
        deck = coherent.resampled_fft_deck({"w1": "r-w1.bin", "w2": "r-w2.bin"}, reads, "KA4")
        self.assertEqual(deck, "\n".join([
            "* KA4: the deck half of M1 on the resampled record; no circuit.", ".control", "set specwindow=none",
            "set filetype=binary", "load r-w1.bin", "set filetype=ascii", "set uniform = $curplot",
            "fft v(if)", "let am = mag(v(if))", "let a_w1_im3h = am[164]", "print a_w1_im3h",
            "set filetype=binary", "load r-w2.bin", "set filetype=ascii", "set uniform = $curplot",
            "fft v(if)", "let am = mag(v(if))", "let a_w2_im3h = am[164]", "print a_w2_im3h",
            "set sim_status = 0", ".endc", ".end"]) + "\n")
        self.assertNotIn("linearize", deck)
        self.assertEqual(re.findall(r"^print (a_w\d_\w+)$", deck, re.M),
                         re.findall(r"^print (a_w\d_\w+)$", coherent.two_window_fft(8, reads), re.M))
        # The linearised record's read (with a circuit behind it) is unchanged.
        self.assertEqual(coherent.window_fft("if", {"im3h": 164}, 8, "w1", 0),
                         "setplot $uniform\nlet lin-tstart = time[0]\nlinearize np=8 v(if)\nfft v(if)\n"
                         "let am = mag(v(if))\nlet a_w1_im3h = am[164]\nprint a_w1_im3h\n")

    def test_fft_pass_writes_the_windows_it_loads(self):
        grid = [T0 + i * DT for i in range(16)]
        samples = [float(i) for i in range(16)]
        with tempfile.TemporaryDirectory() as work, \
                mock.patch.object(runner, "step_plan", return_value=(16, 8, T0, T0 + 16 * DT)), \
                mock.patch.object(runner, "run_ngspice", return_value=("", 0.25)) as simulator:
            prints, wall = runner.fft_pass("ngspice", work, "s1", DT, grid, samples, {"im3h": 164}, "if", "KA4")
            names, columns = resample.read_raw(os.path.join(work, "record-s1-w1.bin"))
            names2, columns2 = resample.read_raw(os.path.join(work, "record-s1-w2.bin"))
        deck = simulator.call_args.args[1]
        self.assertEqual((names, columns), (["time", "v(if)"], [grid[:8], samples[:8]]))
        self.assertEqual(columns2, [grid[8:], samples[8:]])
        self.assertEqual([line for line in deck.splitlines() if line.startswith("load")],
                         ["load record-s1-w1.bin", "load record-s1-w2.bin"])
        self.assertEqual(simulator.call_args.args[3], "s1-fft")
        self.assertEqual((prints, wall), ({}, 0.25))



def fake_simulator(ngspice, deck_text, workdir, tag, cap_s=None):
    """Both simulator passes, without ngspice.

    A circuit deck writes its raw record (and any ``wrdata`` files) from the
    ``tran`` line; an FFT deck's prints are the Python DFT of the record it
    loads, bin for bin as its ``let`` lines ask.
    """
    if re.search(r"^load ", deck_text, re.M):
        values, log = None, []
        for line in deck_text.splitlines():
            match = re.match(r"load (\S+)$", line)
            if match:
                values = resample.read_raw(os.path.join(workdir, match.group(1)))[1][1]
            match = re.match(r"let (a_w\d_\w+) = am\[(\d+)\]$", line)
            if match:
                log.append(f"{match.group(1)} = {coherent.dft_amplitude(values, int(match.group(2))):.9e}")
        return "\n".join(log) + "\n", 0.25
    tstep, tstop, tstart, _ = (float(x) for x in re.search(r"^tran (\S+) (\S+) (\S+) (\S+)$", deck_text, re.M).groups())
    times = cut_times(mild_cuts(), int(round((tstop - tstart) / tstep)), tstep, tstart)
    # ``wrdata`` follows the linearised record, on the grid: from ``lin-tstart``
    # where the deck pins it, inside the raw record's margin.
    pinned = re.search(r"^let lin-tstart = (\S+)$", deck_text, re.M)
    grid_start = float(pinned.group(1)) if pinned else tstart
    n_full = int(round((tstop - tstart) / tstep - 2 * (grid_start - tstart) / tstep))
    raw, node = re.search(r"^write (\S+) v\((\w+)\)$", deck_text, re.M).groups()
    wave = ka4_wave(0)
    resample.write_raw(os.path.join(workdir, raw), times, [wave(t) for t in times], f"v({node})")
    for path, vector in re.findall(r"^wrdata (\S+) (\S+)$", deck_text, re.M):
        with open(os.path.join(workdir, path), "w", encoding="utf-8") as fh:
            for i in range(n_full):
                fh.write(f"{grid_start + i * tstep:.9e} {wave(grid_start + i * tstep) * (i % 2 and 1 or -1):.9e}\n")
    return f"a_raw_points = {len(times):.6e}\n", 1.0


def load_runner(**overrides):
    """``sim.bench.runner`` reloaded with top-level constants replaced (as test_bench_gates does)."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runner.py")
    with open(path, encoding="utf-8") as fh:
        source = fh.read()
    for name, value in overrides.items():
        source, count = re.subn(rf"(?m)^({name}\s*=\s*)[^#\n]+", rf"\g<1>{value!r} ", source)
        assert count == 1, name
    module = types.ModuleType("sim.bench.runner")
    module.__dict__["__file__"] = path
    exec(compile(source, path, "exec"), module.__dict__)
    return module


def load_bench(directory, runner_module):
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.pardir, directory, "bench.py")
    spec = importlib.util.spec_from_file_location(directory, path)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.object(sys.modules["sim.bench"], "runner", runner_module):
        spec.loader.exec_module(module)
    return module


class BothBenchesTests(unittest.TestCase):
    """KA4's legs and B-IP3's legs take the same path: raw record, resample, FFT pass."""

    def setUp(self):
        self.small = load_runner(N_WINDOW=1024)
        self.ka4 = load_bench("ka4-polynomial-iip3", self.small)
        self.ip3 = load_bench("ip3-design", self.small)

    def test_ka4_legs_are_resampled_and_read_twice(self):
        work = tempfile.mkdtemp()
        with mock.patch.object(self.small, "run_ngspice", side_effect=fake_simulator) as simulator:
            runs = self.small.two_step_resampled_run("ngspice", self.ka4.deck_body(-34.0), self.ka4.BINS, "if", work, "KA4")
        for tag, dt in self.small.leg_steps().items():
            n_full, n_window = self.small.step_plan(dt)[:2]
            run = runs[tag]
            self.assertEqual(len(run["samples"]), n_full)
            self.assertEqual(run["n_window"], n_window)
            self.assertGreater(run["raw_time_points"], n_full + 1)
            self.assertEqual((run["wall_s"], run["fft_wall_s"]), (1.0, 0.25))
            for window, samples in zip(("w1", "w2"), self.small.windows(run["samples"], run["n_window"])):
                for tone, index in self.ka4.BINS.items():
                    deck = run["prints"][f"a_{window}_{tone}"]
                    self.assertLess(abs(coherent.db(deck / coherent.dft_amplitude(samples, index))), 1e-6)
        self.assertEqual([call.args[3] for call in simulator.call_args_list], ["s1", "s1-fft", "s2", "s2-fft"])
        self.assertIn("write raw-s1.bin v(if)", simulator.call_args_list[0].args[1])
        self.assertEqual([line for line in simulator.call_args_list[1].args[1].splitlines() if line.startswith("load")],
                         ["load record-s1-w1.bin", "load record-s1-w2.bin"])
        self.assertIn("write raw-s2.bin v(if)", simulator.call_args_list[2].args[1])
        self.assertIn("load record-s2-w1.bin", simulator.call_args_list[3].args[1])
        self.assertNotIn("linearize", simulator.call_args_list[1].args[1])

    def test_b_ip3_leg_takes_the_same_path(self):
        work = tempfile.mkdtemp()
        with (mock.patch.object(self.small, "run_capped", side_effect=fake_simulator) as simulator,
              mock.patch.object(self.small, "run_ngspice") as uncapped,
              contextlib.redirect_stdout(io.StringIO()) as printed):
            tag, leg = self.ip3.run_leg("ngspice", work, 60.0, -44.0, "s1", self.small.DT_S)
        n_full, n_window = self.small.step_plan(self.small.DT_S)[:2]
        self.assertEqual(tag, "m44-s1")
        self.assertEqual((len(leg["samples"]), leg["n_window"]), (n_full, n_window))
        self.assertEqual(len(leg["lo_samples"]), 2 * n_window)
        self.assertEqual(leg["raw_time_points"], leg["prints"]["a_raw_points"])
        for window, samples in zip(("w1", "w2"), self.small.windows(leg["samples"], n_window)):
            for tone, index in self.ka4.BINS.items():
                deck = leg["prints"][f"a_{window}_{tone}"]
                self.assertLess(abs(coherent.db(deck / coherent.dft_amplitude(samples, index))), 1e-6)
        # Both passes run capped; the second gets what the transient left (1 s here).
        uncapped.assert_not_called()
        self.assertEqual([(call.args[3], call.args[4]) for call in simulator.call_args_list],
                         [("m44-s1", 60.0), ("m44-s1-fft", 59.0)])
        self.assertEqual([line for line in simulator.call_args.args[1].splitlines() if line.startswith("load")],
                         ["load record-m44-s1-w1.bin", "load record-m44-s1-w2.bin"])
        self.assertIn("write samples-m44-s1-raw.bin v(ifd)", self.ip3.compose_deck(-44.0, self.small.DT_S, "samples-m44-s1.txt"))
        self.assertIn("resampling the IF record", printed.getvalue())


if __name__ == "__main__":
    unittest.main()
