"""Exercise the V3 entry points with small, coherent two-window records."""
import ast
import contextlib
import datetime
import decimal
import importlib.util
import io
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SIM.parent))
from sim.bench import runner


def rewritten(source, label, **overrides):
    """``source`` with each top-level ``NAME = value`` line replaced."""
    for name, value in overrides.items():
        source, count = re.subn(
            rf"(?m)^({re.escape(name)}\s*=\s*)[^#\n]+",
            rf"\g<1>{value!r} ",
            source,
        )
        if count != 1:
            raise AssertionError(f"{label}: expected 1 {name} definition, found {count}")
    return source


def load_runner(**overrides):
    """A fresh ``sim.bench.runner`` whose top-level ``NAME = value`` lines are
    replaced, so every constant derived from them follows (``V_RF_OC`` and
    the dBm spelling from ``P_AVAIL_W``, for instance)."""
    path = SIM / "bench" / "runner.py"
    spec = importlib.util.spec_from_file_location("sim.bench.runner", path)
    module = importlib.util.module_from_spec(spec)
    source = rewritten(path.read_text(), "sim/bench/runner.py", **overrides)
    exec(compile(source, str(path), "exec"), module.__dict__)
    return module


def load_bench(directory, *, runner_module=runner, **overrides):
    """A bench module, loaded against ``runner_module`` with its own top-level
    ``NAME = value`` lines replaced (``overrides``)."""
    path = SIM / directory / "bench.py"
    spec = importlib.util.spec_from_file_location(directory, path)
    module = importlib.util.module_from_spec(spec)
    # The bench's ``from sim.bench import runner`` binds whatever the package
    # carries while the bench is loaded, so a reloaded runner goes in there.
    with mock.patch.object(sys.modules["sim.bench"], "runner", runner_module):
        if not overrides:
            spec.loader.exec_module(module)
            return module
        source = rewritten(path.read_text(), directory, **overrides)
        exec(compile(source, str(path), "exec"), module.__dict__)
    return module


KA1 = load_bench("ka1-ideal-multiplier")
KA2 = load_bench("ka2-switch-mixer")
KA5 = load_bench("ka5-window-coherence")

DECK_PORTS = {
    "ka1-ideal-multiplier": ("rsrf srcrf rf 50", "rl if 0 1k", "cl if 0 2p"),
    "ka2-switch-mixer": ("rsrf srcrf rf 50", "rl if 0 1k", "cl if 0 2p"),
    "ka5-window-coherence": ("rs in out 50", "rl out 0 1k", "cl out 0 2p"),
}
PORT_CONSTANTS = ("RS_RF", "R_LOAD", "C_LOAD")

CAPPED_DECKS = {
    "v5-design-cg": ((),),
    "s11-design": ((), ("--design",), ("--fixture", "switched", "--fault", "wave")),
    "iso-design": ((), ("--design", "--run", "rfon"), ("--run", "rfon")),
}


def capped_benches():
    """(bench module, name, deck variants) of the three capped benches."""
    return [(load_bench(name), name, variants) for name, variants in CAPPED_DECKS.items()]


def discard_writes():
    """(path, line, enclosing top-level statement) of every assignment to
    ``DISCARD_S`` in the tracked sources, tests aside."""
    root = SIM.parent
    tracked = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", "*.py"],
                             check=True, capture_output=True).stdout.decode().split("\0")
    writes = []
    for path in filter(None, tracked):
        if "/tests/" in f"/{path}" or Path(path).name.startswith("test_"):
            continue
        for statement in ast.parse((root / path).read_text(encoding="utf-8"), path).body:
            owner = (statement.name if isinstance(statement, (ast.FunctionDef, ast.ClassDef))
                     else "<module>")
            for node in ast.walk(statement):
                targets = node.targets if isinstance(node, ast.Assign) else (
                    [node.target] if isinstance(node, (ast.AugAssign, ast.AnnAssign)) else [])
                for target in targets:
                    named = target.id if isinstance(target, ast.Name) else (
                        target.attr if isinstance(target, ast.Attribute) else None)
                    if named == "DISCARD_S":
                        writes.append((path, node.lineno, owner))
    return writes


def dump_deck(bench, *argv):
    """A bench's 12.5 ps deck as ``--dump-deck`` prints it."""
    with contextlib.redirect_stdout(io.StringIO()) as out:
        status = bench.main(["--dump-deck", *argv])
    if status != 0:
        raise AssertionError(f"--dump-deck exited {status}")
    return out.getvalue()


def element_line(deck, name):
    """The words of the deck's ``name`` element line."""
    lines = [line.split() for line in deck.splitlines() if line.split()[:1] == [name]]
    if len(lines) != 1:
        raise AssertionError(f"{name}: {len(lines)} element lines, expected one")
    return lines[0]


def sine_frequency(line):
    """The frequency token of a ``SIN(0 amp freq)`` element ``line``."""
    return line[-1].rstrip(")")


def fft_reads(deck, window):
    """{tone: bin} that a deck's control block reads in ``window``."""
    return {tone: int(index) for tone, index in
            re.findall(rf"let a_{window}_(\w+) = am\[(\d+)\]", deck)}


SI_SCALE = {"": 1.0, "f": 1e-15, "p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3,
            "k": 1e3, "meg": 1e6, "g": 1e9, "t": 1e12}


def si(token):
    """An ngspice value with its scale suffix, in base units (ohm, farad, hertz)."""
    mantissa, suffix = re.fullmatch(
        r"(\d+(?:\.\d*)?(?:e[+-]?\d+)?)([a-z]*)", token).groups()
    return float(mantissa) * SI_SCALE[suffix]


def ngspice_number(token):
    """The value ngspice computes for a number token: INPevaluate gathers
    the mantissa digits into an integer and multiplies by a power of ten."""
    mantissa, suffix = re.fullmatch(r"(\d+(?:\.\d*)?)([a-z]+)", token).groups()
    whole, _, fraction = mantissa.partition(".")
    return int(whole + fraction) * 10.0 ** (math.log10(SI_SCALE[suffix]) - len(fraction))


def synthetic_runs(bins, amplitude, tone_errors, deck_errors):
    """Inject dB errors in the waveform or just the ngspice reading."""
    runs = {}
    for leg, n in (("s1", 256), ("s2", 512)):
        samples, prints = [], {}
        for window in ("w1", "w2"):
            values = [0.0] * n
            for tone, k in bins.items():
                key = (leg, window, tone)
                peak = amplitude * 10 ** (tone_errors.get(key, 0) / 20)
                if tone in ("image", "lofeed"):
                    peak = 0.0
                prints[f"a_{window}_{tone}"] = peak * 10 ** (deck_errors.get(key, 0) / 20)
                for i in range(n):
                    values[i] += peak * math.cos(2 * math.pi * k * i / n)
            samples.extend(values)
        runs[leg] = dict(n_window=n, samples=samples, prints=prints,
                         dt_s=1 / (n * runner.BIN_HZ), wall_s=0.0)
    return runs


def invoke_bench(bench, *, tone_errors=None, deck_errors=None, pin=46, stub_major=None):
    """Run a synthetic bench and return its exit status, optional record and batch mock."""
    if bench is KA5:
        bins = bench.BINS
        amplitude = bench.expected_amplitude()
    else:
        bins = {name: 3 + 5 * i for i, name in enumerate(bench.BINS)}
        amplitude = bench.expected_if_amplitude()
    runs = synthetic_runs(bins, amplitude, tone_errors or {}, deck_errors or {})
    if stub_major is None:
        stub_major = pin
    # The runner this bench bound at load: the shared one, or the reloaded
    # copy a non-default drive was loaded against.
    bound = bench.runner
    with tempfile.TemporaryDirectory() as tmp:
        manifest = Path(tmp, "toolchain.json")
        manifest.write_text(json.dumps({"ngspice": {"major": pin}}))
        path = Path(tmp, "result.json")
        with (
            mock.patch.object(bench, "BINS", bins),
            mock.patch.object(bound, "TOOLCHAIN_MANIFEST", manifest),
            mock.patch.object(bound, "two_step_run", return_value=runs) as batch,
            mock.patch.object(
                bound,
                "ngspice_major",
                return_value=(stub_major, f"ngspice-{stub_major} banner"),
            ),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            try:
                status = bench.main(["--workdir", tmp, "--record", str(path)])
            except SystemExit as exc:
                status = exc.code
        record = json.loads(path.read_text()) if path.exists() else None
        return status, record, batch


def m4_limits(record):
    """The (following_window, step_halving) limits a record quotes."""
    tolerances = record["tolerances_db"]
    return tolerances["following_window"], tolerances["step_halving"]


class TestBenchGates(unittest.TestCase):
    def test_signoff_inventory_lists_sim_sources_imported_at_startup(self):
        root = SIM.parent
        inventory = json.loads((root / "signoff/testbenches/inventory.json").read_text())
        # A fresh interpreter per bench keeps other benches' imports out of its closure.
        probe = """
import runpy
import sys
from pathlib import Path
runpy.run_path(sys.argv[1])
for name, module in sys.modules.items():
    if name.startswith("sim.") and getattr(module, "__file__", None):
        print(Path(module.__file__).relative_to(Path.cwd()).as_posix())
"""
        for bench in inventory["testbenches"]:
            with self.subTest(bench=bench["path"]):
                manifest = json.loads((root / bench["path"]).read_text())
                entry = manifest["entrypoint"]
                result = subprocess.run([sys.executable, "-I", "-c", probe, entry], cwd=root,
                                        text=True, capture_output=True, check=True)
                missing = {entry, *result.stdout.splitlines()}.difference(bench["depends_on"])
                self.assertFalse(missing, f"unattested bench dependencies: {sorted(missing)}")

    def run_bench(self, bench, tone_errors=None, deck_errors=None):
        status, record, _ = invoke_bench(
            bench, tone_errors=tone_errors, deck_errors=deck_errors
        )
        self.assertIsNotNone(record, msg=status)
        self.assertEqual(record["pass"], status == 0)
        return record

    def test_ideal_mixer_controls_pass(self):
        for bench in (KA1, KA2):
            with self.subTest(bench=bench):
                self.assertTrue(self.run_bench(bench)["pass"])

    def test_closed_form_on_fine_leg_and_following_windows(self):
        for bench, base, bad in ((KA1, 0.0, 0.08), (KA2, 0.09, 0.18)):
            for leg, window in (("s2", "w1"), ("s1", "w2"), ("s2", "w2")):
                with self.subTest(bench=bench, leg=leg, window=window):
                    errors = {(s, w, "if"): base for s in ("s1", "s2") for w in ("w1", "w2")}
                    errors[leg, window, "if"] = bad
                    record = self.run_bench(bench, tone_errors=errors)
                    self.assertFalse(record["pass"])
                    self.assertTrue(all(f"{leg}/{window}" in msg for msg in record["failures"]))

    def test_wrong_measured_power_does_not_move_reference(self):
        """A factor-of-two error in the shared conversion (3.0103 dB) fails
        KA1 against its independent closed form, while KA2's voltage grade
        still passes with both of its power diagnostics moved by it."""
        wrong = 10 * math.log10(2)
        correct = runner.power_gain_db
        with mock.patch.object(runner, "power_gain_db",
                               side_effect=lambda a: correct(a) + wrong):
            ka1, ka2 = self.run_bench(KA1), self.run_bench(KA2)
        self.assertFalse(ka1["pass"])
        self.assertAlmostEqual(ka1["deltas"]["b_cg_db"], wrong)
        self.assertTrue(ka2["pass"])
        self.assertAlmostEqual(ka2["expected"]["power_gain_diagnostic_db"],
                               correct(KA2.expected_if_amplitude()) + wrong)
        readings = ka2["measured"]["tone_amplitudes"]
        for leg, windows in ka2["measured"]["power_gain_diagnostic_db"].items():
            for window, moved in windows.items():
                self.assertAlmostEqual(
                    moved, correct(readings[leg][window]["if"]["python_dft_v"]) + wrong)

    def test_non_if_tones_require_convergence_and_agreement(self):
        for bench, tone in ((KA1, "sum"), (KA2, "3lo_rf")):
            with self.subTest(bench=bench):
                errors = {("s2", "w2", tone): 0.25}
                record = self.run_bench(bench, tone_errors=errors)
                reasons = " ".join(record["failures"])
                self.assertIn("following-window", reasons)
                self.assertIn("step-halving", reasons)
                record = self.run_bench(bench, deck_errors={("s2", "w2", tone): 0.06})
                self.assertIn("deck FFT vs DFT", " ".join(record["failures"]))

    def test_deck_windows_start_where_the_grader_slices_the_record(self):
        """``a_w1_*`` is read from the record's first sample and ``a_w2_*``
        from one window later, under the labels ``tone_readings`` pairs with
        the halves ``windows`` returns."""
        n_window = runner.N_WINDOW
        deck = runner.render_deck({"if": runner.BIN_IF}, "", "if", runner.DT_S, "s.txt")
        halves = runner.windows(list(range(2 * n_window)), n_window)
        starts = [int(index) for index in re.findall(r"let lin-tstart = time\[(\d+)\]", deck)]
        self.assertEqual(starts, [part[0] for part in halves])
        self.assertEqual(re.findall(r"let a_(w\d)_if = ", deck), ["w1", "w2"])
        for window in ("w1", "w2"):
            self.assertEqual(fft_reads(deck, window), {"if": runner.BIN_IF})

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "Hann PSD needs numpy")
    def test_all_three_readings_on_every_ka5_window(self):
        self.assertTrue(self.run_bench(KA5)["pass"])
        hann = KA5.hann_amplitude
        for index, (leg, window) in enumerate((("s1", "w1"), ("s1", "w2"),
                                               ("s2", "w1"), ("s2", "w2"))):
            with self.subTest(leg=leg, window=window):
                record = self.run_bench(KA5, deck_errors={(leg, window, "tone"): 20 * math.log10(2)})
                self.assertAlmostEqual(record["deltas"]["reading_spread_db"], 20 * math.log10(2), places=3)
                self.assertFalse(record["pass"])
                factors = iter(2 if i == index else 1 for i in range(4))
                with mock.patch.object(KA5, "hann_amplitude", side_effect=lambda x, dt: next(factors) * hann(x, dt)):
                    record = self.run_bench(KA5)
                self.assertIn(f"{leg}/{window} tone reading spread", " ".join(record["failures"]))

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "Hann PSD needs numpy")
    def test_ka5_convergence_is_checked_for_each_method(self):
        # All three readings agree within 0.05 dB in each window. Only the
        # deck moves by more than 0.1 dB across windows and across steps.
        key = ("s2", "w2", "tone")
        record = self.run_bench(KA5, tone_errors={key: 0.09}, deck_errors={key: 0.04})
        self.assertLess(record["deltas"]["reading_spread_db"], 0.05)
        self.assertFalse(record["pass"])
        self.assertTrue(all("deck_fft_v" in msg for msg in record["failures"]))
        self.assertAlmostEqual(record["deltas"]["following_window_db"], 0.13)
        self.assertAlmostEqual(record["deltas"]["step_halving_db"], 0.13)

    def test_m1_grading_and_record_follow_the_protocol_limit(self):
        benches = [(KA1, "sum"), (KA2, "3lo_rf")]
        if importlib.util.find_spec("numpy"):
            benches.append((KA5, "tone"))
        for bench, tone in benches:
            with self.subTest(bench=bench.__name__):
                errors = {("s2", "w2", tone): 0.04}
                record = self.run_bench(bench, deck_errors=errors)
                self.assertTrue(record["pass"])
                self.assertEqual(record["tolerances_db"]["m1_deck_vs_python"], 0.05)

                with mock.patch.object(runner.coherent, "DECK_VS_PYTHON_MAX_DB", 0.03):
                    record = self.run_bench(bench, deck_errors=errors)
                self.assertFalse(record["pass"])
                self.assertEqual(record["tolerances_db"]["m1_deck_vs_python"], 0.03)
                self.assertIn(f"s2/w2 {tone} deck FFT vs DFT", " ".join(record["failures"]))

    def test_m1_grader_takes_no_separate_limit(self):
        """The grader has no M1 limit argument of its own (issue #194): a
        deck/DFT disagreement above the shared limit fails, and no looser
        limit can be handed to the grader while the record quotes the
        protocol's."""
        record = self.run_bench(KA1, deck_errors={("s2", "w2", "sum"): 0.06})
        self.assertFalse(record["pass"])
        self.assertEqual(record["tolerances_db"]["m1_deck_vs_python"], 0.05)
        readings = record["measured"]["tone_amplitudes"]
        with self.assertRaises(TypeError):
            runner.grade_tones(readings, ("if", "sum"), m1_tolerance_db=0.07)

    def test_record_m4_limits_are_read_from_the_grader(self):
        """A record's M4 limits are the grader's constants, not its own literals
        kept in step by hand (issue #112)."""
        grader = runner.convergence
        benches = [(KA1, "KA1", "sum"), (KA2, "KA2", "3lo_rf")]
        if importlib.util.find_spec("numpy"):
            benches.append((KA5, "KA5", "tone"))
        for bench, name, tone in benches:
            with self.subTest(bench=name):
                record = self.run_bench(bench)
                self.assertEqual(m4_limits(record), (0.1, 0.1))
                with (mock.patch.object(grader, "FOLLOWING_WINDOW_MAX_DB", 0.02),
                      mock.patch.object(grader, "STEP_HALVING_MAX_DB", 0.03)):
                    record = self.run_bench(bench, tone_errors={("s2", "w2", tone): 0.05})
                    limits = (grader.FOLLOWING_WINDOW_MAX_DB, grader.STEP_HALVING_MAX_DB)
                self.assertEqual(m4_limits(record), limits)
                reasons = " ".join(record["failures"])
                for limit in limits:
                    self.assertIn(f">= {limit} dB", reasons)

    def test_nonfinite_oracle_prevents_signoff(self):
        with mock.patch.object(runner.coherent, "dft_amplitude", return_value=math.nan):
            with self.assertRaisesRegex(ValueError, "non-finite"):
                self.run_bench(KA1)


class TestSharedScaffold(unittest.TestCase):
    """The CLI / record scaffold folded into the shared runner (issue #108)."""

    def test_bench_args_defaults_and_flags(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            args = runner.bench_args(os.path.join("x", ".tools", "kaX-work"), [])
        self.assertEqual(args.workdir, os.path.join("x", ".tools", "kaX-work"))
        self.assertIsNone(args.record)
        self.assertFalse(args.dump_deck)
        self.assertEqual(args.ngspice, "ngspice")
        with mock.patch.dict(os.environ, {"NGSPICE": "./.tools/ngspice-46/bin/ngspice"}):
            self.assertEqual(runner.bench_args("w", []).ngspice,
                             str(Path.cwd() / ".tools/ngspice-46/bin/ngspice"))
            picked = runner.bench_args("w", ["--dump-deck", "--ngspice", "bin/ngspice",
                                             "--record", "out.json", "--workdir", "scratch"])
        self.assertTrue(picked.dump_deck)
        self.assertEqual(picked.record, "out.json")
        self.assertEqual(picked.workdir, "scratch")
        self.assertEqual(picked.ngspice, str(Path.cwd() / "bin/ngspice"))

    def test_ka4_registers_the_shared_cli_options(self):
        """KA4 takes the four common options from the runner's one registration,
        between its own ``--case`` and ``--pin-dbm`` (then ``--options``), with
        its scratch default and V4 record help."""
        ka4 = load_bench("ka4-polynomial-iip3")
        real = runner.add_bench_args
        calls = []

        def spy(ap, workdir, **kwargs):
            calls.append((ap.format_usage(), workdir, kwargs))
            return real(ap, workdir, **kwargs)

        out = io.StringIO()
        with (mock.patch.object(runner, "add_bench_args", side_effect=spy),
              contextlib.redirect_stdout(out), self.assertRaises(SystemExit)):
            ka4.parse_args(["--help"])
        [(before, workdir, kwargs)] = calls
        self.assertEqual(workdir, os.path.join(ka4.ROOT, ".tools", "ka4-work"))
        self.assertEqual(kwargs, {"record_help":
                                  "output path (default: new UTC-stamped v4 evidence record)"})
        self.assertEqual(re.findall(r"--[a-z-]+", before), ["--case"])
        usage = out.getvalue().split("\n\n")[0]
        self.assertEqual(re.findall(r"--[a-z-]+", usage),
                         ["--case", "--ngspice", "--record", "--workdir",
                          "--dump-deck", "--pin-dbm", "--options"])

    def test_ka4_options_become_the_decks_options_card_and_the_records_entry(self):
        """``--options`` is the one way a bench hands KA4 its solver settings:
        the card sits in the deck KA4 runs, the setting in the record it writes."""
        ka4 = load_bench("ka4-polynomial-iip3")
        picked = ka4.parse_args(["--options", "reltol=1e-4,method=gear"])
        self.assertEqual(picked.solver_options, {"reltol": "1e-4", "method": "gear"})
        deck = ka4.deck_body(-30.0, options=picked.solver_options)
        self.assertEqual(deck.count("\n.options reltol=1e-4 method=gear\nvrf1 srcrf"), 1)
        self.assertNotIn(".options", ka4.deck_body(-30.0, options=ka4.parse_args([]).solver_options))
        for bad in (["reltol"], ["reltol=1e 4"], ["reltol=1e-4;tran"], ["a=1", "a=2"], ["reltol=1e-4,reltol=1e-5"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                ka4.parse_args(["--options", *bad])

    def test_solver_option_tokens_cannot_carry_a_card(self):
        self.assertEqual(runner.parse_options(["trtol=0.1", "maxord=2,method=gear"]),
                         {"trtol": "0.1", "maxord": "2", "method": "gear"})
        self.assertEqual(runner.options_card({}), "")
        self.assertEqual(runner.options_card({"reltol": "1e-4", "method": "gear"}),
                         ".options reltol=1e-4 method=gear\n")
        for bad in ("reltol", "reltol=", "=1e-4", "reltol = 1e-4", "reltol=1e-4\n.tran 1u",
                    "method=gear trap", "reltol=1e-4,x", "1reltol=1", "reltol=1e-4,", "reltol='1e-4'"):
            with self.subTest(token=bad), self.assertRaises(ValueError):
                runner.parse_options([bad])

    def test_ka4_common_options_parse_like_the_shared_v3_cli(self):
        """Under each environment and path spelling, KA4's four common options
        read the same as ``bench_args`` does for the same words."""
        ka4 = load_bench("ka4-polynomial-iip3")
        workdir = os.path.join(ka4.ROOT, ".tools", "ka4-work")
        shared_argv = ["--ngspice", "bin/ngspice", "--record", "out.json",
                       "--workdir", "scratch", "--dump-deck"]
        ka4_argv = ["--case", "missing-im3", "--ngspice", "bin/ngspice",
                    "--record", "out.json", "--pin-dbm", "-26",
                    "--workdir", "scratch", "--dump-deck"]
        for env in ({}, {"NGSPICE": "./.tools/ngspice-46/bin/ngspice"},
                    {"NGSPICE": "/opt/ngspice"}):
            for shared_words, ka4_words in (([], []),
                                            (shared_argv, ka4_argv),
                                            (["--ngspice", "/usr/bin/ngspice"],
                                             ["--ngspice", "/usr/bin/ngspice"])):
                with (self.subTest(env=env, argv=ka4_words),
                      mock.patch.dict(os.environ, env, clear=True)):
                    shared = runner.bench_args(workdir, shared_words)
                    picked = ka4.parse_args(ka4_words)
                for name in ("ngspice", "record", "workdir", "dump_deck"):
                    self.assertEqual(getattr(picked, name), getattr(shared, name), name)
        picked = ka4.parse_args(ka4_argv)
        self.assertEqual((picked.case, picked.pin_dbm), ("missing-im3", -26.0))

    def test_protocol_common_is_the_shared_record_block(self):
        self.assertEqual(runner.protocol_common(), {
            "legs": {"s1": "12.5 ps", "s2": "6.25 ps"},
            "windows": {"w1": "analysis", "w2": "following"},
            "step_s": runner.DT_S,
            "step_halved_s": runner.DT_S / 2,
            "window_points": runner.N_WINDOW,
            "window_s": runner.N_WINDOW * runner.DT_S,
            "settle_discard_s": runner.DISCARD_S,
        })

    def test_incoherent_benches_return_failure_before_running_ngspice(self):
        with (
            mock.patch.object(runner, "F_IF", runner.F_IF + runner.BIN_HZ / 2),
            mock.patch.object(subprocess, "run", side_effect=AssertionError("ngspice invoked")),
        ):
            for bench, name in ((KA1, "KA1"), (KA2, "KA2"), (KA5, "KA5")):
                with self.subTest(bench=name), contextlib.redirect_stderr(io.StringIO()) as err:
                    self.assertEqual(bench.main([]), 1)
                    self.assertTrue(err.getvalue().startswith(f"{name}: coherence pre-flight FAILED:\n"))
                    self.assertIn("not coherent", err.getvalue())

    def test_coherent_gate_passes_silently(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertTrue(runner.coherence_gate("KAX", {"if": runner.F_IF}))
        self.assertEqual(err.getvalue(), "")

    def test_bench_report_prints_and_returns_the_status(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(runner.bench_report("KAX ok", Path("r.json"), []), 0)
            self.assertEqual(runner.bench_report("KAX bad", Path("r.json"), ["boom"]), 1)
        self.assertEqual(out.getvalue(), "KAX ok\nrecord: r.json  pass=True\n"
                                         "KAX bad\nrecord: r.json  pass=False\n")
        self.assertEqual(err.getvalue(), "FAIL: boom\n")

    def test_wall_clock_and_date_shapes(self):
        runs = {"s1": {"wall_s": 1.5}, "s2": {"wall_s": 3.25}}
        self.assertEqual(runner.wall_clock(runs, 0.5), {"ngspice_12.5ps": 1.5,
                                                        "ngspice_6.25ps": 3.25,
                                                        "post_processing": 0.5})
        self.assertRegex(runner.record_date(), r"^\d{4}-\d{2}-\d{2}$")

    def test_leg_labels_and_wall_clock_keys_follow_the_step(self):
        """A record's leg labels and wall-clock keys are derived from the
        timestep each leg ran at, not kept in step by hand (issue #156)."""
        step_s = 10e-12
        decks, walls = [], {"s1": 1.5, "s2": 3.25}

        def fake_ngspice(ngspice, deck_text, workdir, tag):
            decks.append(deck_text)
            return "", walls[tag]

        with (tempfile.TemporaryDirectory() as tmp,
              mock.patch.object(runner, "DT_S", step_s),
              mock.patch.object(runner, "run_ngspice", side_effect=fake_ngspice),
              mock.patch.object(runner, "parse_samples", return_value=[])):
            runs = runner.two_step_run("ngspice", "", {"if": 64}, "out", tmp)
            protocol = runner.protocol_common()
            clock = runner.wall_clock(runs, 0.5)
        self.assertEqual([re.search(r"^tran (\S+)", deck, re.M)[1] for deck in decks],
                         ["1e-11", "5e-12"])
        self.assertEqual([run["dt_s"] for run in runs.values()], [step_s, step_s / 2])
        self.assertEqual(protocol["legs"], {"s1": "10 ps", "s2": "5 ps"})
        self.assertEqual((protocol["step_s"], protocol["step_halved_s"]),
                         (step_s, step_s / 2))
        self.assertEqual(clock, {"ngspice_10ps": 1.5, "ngspice_5ps": 3.25,
                                 "post_processing": 0.5})

    def test_deck_token_record_label_and_clock_key_agree_on_a_fine_step(self):
        """A step whose picosecond value needs more than six significant
        digits is spelled once: the deck token, converted to ps, equals the
        leg label and the wall-clock key (review of PR #157)."""
        step_s = runner.DT_S / 32
        decks, walls = [], {"s1": 1.5, "s2": 3.25}

        def fake_ngspice(ngspice, deck_text, workdir, tag):
            decks.append(deck_text)
            return "", walls[tag]

        with (tempfile.TemporaryDirectory() as tmp,
              mock.patch.object(runner, "DT_S", step_s),
              mock.patch.object(runner, "run_ngspice", side_effect=fake_ngspice),
              mock.patch.object(runner, "parse_samples", return_value=[])):
            runs = runner.two_step_run("ngspice", "", {"if": 64}, "out", tmp)
            protocol = runner.protocol_common()
            clock = runner.wall_clock(runs, 0.5)
        tokens = [re.search(r"^tran (\S+)", deck, re.M)[1] for deck in decks]
        for tag, token in zip(("s1", "s2"), tokens):
            ps = decimal.Decimal(token) * decimal.Decimal(10) ** 12
            self.assertEqual(decimal.Decimal(protocol["legs"][tag].split()[0]), ps)
            self.assertIn(f"ngspice_{protocol['legs'][tag].split()[0]}ps", clock)
        self.assertEqual(protocol["legs"]["s2"], "0.1953125 ps")
        self.assertEqual(float(tokens[1]), protocol["step_halved_s"])


class TestCappedArgs(unittest.TestCase):
    """The settling-discard retry and the wall-clock cap are defined once in
    the runner and taken by V5, B-S11 and B-ISO alike (issue #258)."""

    COMMON = ["--ngspice", "--record", "--workdir", "--dump-deck"]
    OWN = {"v5-design-cg": ["--en", "--jobs"], "s11-design": ["--fixture", "--fault"],
           "iso-design": ["--run"]}
    OUT_OF_RANGE = (("--discard-windows", "-1", "--discard-windows must be 0 or more"),
                    ("--cap-minutes", "0", "--cap-minutes must be positive"),
                    ("--cap-minutes", "-5", "--cap-minutes must be positive"),
                    ("--cap-minutes", "nan", "--cap-minutes must give a finite timeout in seconds"),
                    ("--cap-minutes", "inf", "--cap-minutes must give a finite timeout in seconds"),
                    ("--cap-minutes", "1e308", "--cap-minutes must give a finite timeout in seconds"))

    def test_capped_benches_register_the_retry_options_from_the_runner(self):
        real = runner.add_capped_args
        for bench, name, _ in capped_benches():
            seen = []

            def spy(ap, cap_minutes):
                seen.append((re.findall(r"--[a-z-]+", ap.format_usage()), cap_minutes))
                return real(ap, cap_minutes)

            out = io.StringIO()
            with (self.subTest(bench=name),
                  mock.patch.object(runner, "add_capped_args", side_effect=spy),
                  contextlib.redirect_stdout(out), self.assertRaises(SystemExit)):
                bench.main(["--help"])
            [(before, cap)] = seen
            self.assertEqual(cap, bench.CAP_MINUTES)
            self.assertEqual(before, self.COMMON + (["--design"] if name != "v5-design-cg" else []))
            self.assertEqual(re.findall(r"--[a-z-]+", out.getvalue().split("\n\n")[0]),
                             before + ["--discard-windows", "--cap-minutes"] + self.OWN[name])
            help_text = " ".join(out.getvalue().split())
            self.assertIn("settling discard as K whole analysis windows instead of the runner's 3.2768 us",
                          help_text)
            self.assertIn(f"wall-clock cap per ngspice leg in minutes (default: {cap:g})", help_text)

    def test_the_retry_options_parse_alike_on_every_capped_bench(self):
        real = runner.check_capped_args
        for bench, name, _ in capped_benches():
            seen = []

            def spy(ap, args):
                seen.append(args)
                return real(ap, args)

            with (self.subTest(bench=name),
                  mock.patch.object(runner, "check_capped_args", side_effect=spy),
                  contextlib.redirect_stdout(io.StringIO())):
                self.assertEqual(bench.main(["--dump-deck"]), 0)
                self.assertEqual(bench.main(["--dump-deck", "--discard-windows", "3",
                                             "--cap-minutes", "2.5"]), 0)
            default, picked = seen
            self.assertEqual((default.discard_windows, default.cap_minutes), (0, bench.CAP_MINUTES))
            self.assertEqual((picked.discard_windows, picked.cap_minutes), (3, 2.5))

    def test_out_of_range_retry_options_are_refused_before_any_deck_is_dumped(self):
        for bench, name, _ in capped_benches():
            for option, value, message in self.OUT_OF_RANGE:
                out, err = io.StringIO(), io.StringIO()
                with (self.subTest(bench=name, argv=[option, value]),
                      contextlib.redirect_stdout(out), contextlib.redirect_stderr(err),
                      self.assertRaises(SystemExit) as stopped):
                    bench.main(["--dump-deck", option, value])
                self.assertEqual(stopped.exception.code, 2)
                self.assertEqual(out.getvalue(), "")
                self.assertTrue(err.getvalue().rstrip().endswith(f"error: {message}"), err.getvalue())

    def test_v5_keeps_its_own_enable_check_after_the_shared_ones(self):
        v5 = load_bench("v5-design-cg")
        for argv, message in ((["--en", "-1"], "--en must be 0 or more"),
                              (["--en", "-1", "--discard-windows", "-1"],
                               "--discard-windows must be 0 or more")):
            err = io.StringIO()
            with (contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err),
                  self.assertRaises(SystemExit)):
                v5.main(["--dump-deck", *argv])
            self.assertTrue(err.getvalue().rstrip().endswith(f"error: {message}"), err.getvalue())

    def test_every_capped_bench_dumps_the_deck_at_the_requested_discard(self):
        """``--discard-windows K`` reaches whatever deck a capped bench dumps,
        offline: the retry deck can be inspected before the run."""
        protocol = runner.DISCARD_S
        with mock.patch.object(runner, "require_pinned_ngspice",
                               side_effect=AssertionError("no simulator expected")):
            for bench, name, variants in capped_benches():
                for variant in variants:
                    # At 16 windows the start needs more than six significant
                    # digits. At 65536 the stop also needs more than nine.
                    for windows in (None, 2, 4, 16, 65536):
                        retry = [] if windows is None else ["--discard-windows", str(windows)]
                        with self.subTest(bench=name, argv=[*variant, *retry]):
                            deck = dump_deck(bench, *variant, *retry)
                            step, stop, start, max_step = map(decimal.Decimal, element_line(deck, "tran")[1:])
                            self.assertEqual(step, decimal.Decimal(str(runner.DT_S)))
                            self.assertEqual(max_step, step)
                            window = runner.N_WINDOW * step
                            discard = decimal.Decimal(str(protocol)) if windows is None else windows * window
                            self.assertEqual(start, discard)
                            self.assertEqual(stop - start, 2 * window)
                            if name == "v5-design-cg" or "--design" in variant:
                                raw_starts = re.findall(r"\[\[([^,]+),", deck)
                                self.assertEqual(set(map(decimal.Decimal, raw_starts)), {start})
                            self.assertEqual(runner.DISCARD_S, protocol)

    def test_discard_override_sets_whole_windows_and_restores_the_value(self):
        protocol = runner.DISCARD_S
        window_s = runner.N_WINDOW * runner.DT_S
        with runner.discard_override(2):
            self.assertEqual(runner.DISCARD_S, 2 * window_s)
            self.assertEqual(runner.step_plan(runner.DT_S)[2:], (2 * window_s, 4 * window_s))
            self.assertEqual(runner.protocol_common()["settle_discard_s"], 2 * window_s)
            deck = runner.render_deck({"if": 64}, "", "if", runner.DT_S, "s.txt")
            self.assertIn("tran 1.25e-11 2.62144e-05 1.31072e-05 1.25e-11", deck)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertTrue(runner.coherence_gate("KAX", {"if": runner.F_IF}))
            self.assertEqual(err.getvalue(), "")
            with runner.discard_override(0), runner.discard_override(5):
                pass
            self.assertEqual(runner.DISCARD_S, 2 * window_s)
        self.assertEqual(runner.DISCARD_S, protocol)
        with self.assertRaises(LookupError):
            with runner.discard_override(3):
                self.assertEqual(runner.DISCARD_S, 3 * window_s)
                raise LookupError("a leg failed")
        self.assertEqual(runner.DISCARD_S, protocol)
        with runner.discard_override(0):
            self.assertEqual(runner.DISCARD_S, protocol)
        self.assertEqual(runner.DISCARD_S, protocol)

    def test_the_override_writes_the_runner_it_is_called_on(self):
        reloaded = load_runner()
        protocol = runner.DISCARD_S
        with reloaded.discard_override(2):
            self.assertEqual(reloaded.DISCARD_S, 2 * reloaded.N_WINDOW * reloaded.DT_S)
            self.assertEqual(reloaded.step_plan(reloaded.DT_S)[2], reloaded.DISCARD_S)
            self.assertEqual(runner.DISCARD_S, protocol)
        self.assertEqual(reloaded.DISCARD_S, protocol)

    def test_the_shared_context_manager_is_the_only_writer_of_the_discard(self):
        """``DISCARD_S`` is assigned outside its definition by
        ``discard_override`` alone: no bench rewrites the protocol itself."""
        writes = discard_writes()
        self.assertEqual([(path, owner) for path, _, owner in writes if owner == "<module>"],
                         [("sim/bench/runner.py", "<module>")])
        rest = [write for write in writes if write[2] != "<module>"]
        self.assertEqual({path for path, _, _ in rest}, {"sim/bench/runner.py"})
        self.assertEqual({owner for _, _, owner in rest}, {"discard_override"})
        self.assertEqual(len(rest), 2)


class TestToolchainPinGate(unittest.TestCase):
    """The expected ngspice major is read from sim/toolchain.json once, by
    the shared runner (issue #104): bumping the pin moves every bench."""

    def test_matching_pin_reaches_the_first_batch(self):
        benches = [(KA1, "KA1"), (KA2, "KA2")]
        if importlib.util.find_spec("numpy"):
            benches.append((KA5, "KA5"))
        for bench, name in benches:
            with self.subTest(bench=name):
                code, record, batch = invoke_bench(bench, pin=47, stub_major=47)
                self.assertEqual(code, 0)
                self.assertTrue(batch.called)
                self.assertTrue(record["pass"])
                self.assertEqual(record["toolchain"]["ngspice"], "ngspice-47 banner")

    def test_mismatched_major_exits_nonzero_before_the_first_batch(self):
        for bench, name in ((KA1, "KA1"), (KA2, "KA2"), (KA5, "KA5")):
            with self.subTest(bench=name):
                code, record, batch = invoke_bench(bench, pin=47, stub_major=46)
                self.assertNotEqual(code, 0)
                self.assertIn(name, code)
                self.assertIn("46", code)
                self.assertIn("47", code)
                self.assertFalse(batch.called)
                self.assertIsNone(record)

    def test_dump_deck_stays_offline(self):
        for bench, name in ((KA1, "KA1"), (KA2, "KA2"), (KA5, "KA5")):
            with self.subTest(bench=name):
                with mock.patch.object(
                        runner, "ngspice_major",
                        side_effect=AssertionError("no simulator expected")):
                    with contextlib.redirect_stdout(io.StringIO()) as out:
                        self.assertEqual(bench.main(["--dump-deck"]), 0)
                self.assertIn("wrdata", out.getvalue())


class TestDeckFftWindow(unittest.TestCase):
    def test_rectangular_window_is_selected_before_each_fft(self):
        variants = {**CAPPED_DECKS, "p1db-design": ((), ("--design",))}
        for path in sorted(SIM.glob("*/bench.py")):
            name = path.parent.name
            for args in variants.get(name, ((),)):
                with self.subTest(bench=name, args=args):
                    if name == "ka3-ideal-multiplier-noise" and not importlib.util.find_spec("numpy"):
                        self.skipTest("KA3 requires numpy")
                    bench = load_bench(name)
                    if name == "dc-pvt":
                        # DC grid: no FFT and no --dump-deck. Scan all its deck kinds.
                        design = bench.dut("bias")
                        deck = "\n".join((
                            bench.op_deck(bench.NOMINAL, design)[0],
                            bench.ramp_deck(bench.NOMINAL, design)[0],
                            bench.startup_deck(bench.NOMINAL, design, with_startup=True)[0]))
                    else:
                        deck = dump_deck(bench, *args)
                    rectangular = False
                    for line in deck.splitlines():
                        words = line.lower().replace("=", " = ").split()
                        if words[:2] == ["set", "specwindow"]:
                            rectangular = words[2:] == ["=", "none"]
                        elif words[:2] == ["unset", "specwindow"]:
                            rectangular = False
                        elif words[:1] == ["fft"]:
                            self.assertTrue(rectangular, f"rectangular window required before {line}")


class TestDeckPorts(unittest.TestCase):
    """The source and load elements of each deck are the shared runner
    constants, read when the bench module is loaded (issue #122)."""

    def test_mixer_rf_source_amplitude(self):
        for name in ("ka1-ideal-multiplier", "ka2-switch-mixer"):
            with self.subTest(bench=name):
                deck = dump_deck(load_bench(name))
                self.assertEqual(element_line(deck, "vrf")[-2], "6.3245553m")
                with mock.patch.object(runner, "V_RF_OC", 0.008):
                    deck = dump_deck(load_bench(name))
                self.assertEqual(element_line(deck, "vrf")[-2], "8m")

    def test_ka2_lo_pulse_edges_follow_edge_s(self):
        """KA2's LO PULSE rise/fall times and pulse width follow EDGE_S
        together so the square wave stays at 50% duty cycle."""
        default_vlo = element_line(dump_deck(load_bench("ka2-switch-mixer")), "vlo")
        self.assertEqual(default_vlo[6:8], ["1p", "1p"])
        edge_s = 2.0e-12
        deck = dump_deck(load_bench("ka2-switch-mixer", EDGE_S=edge_s))
        vlo = element_line(deck, "vlo")
        tr, tf, pw, period = vlo[6], vlo[7], vlo[8], vlo[9].rstrip(")")
        self.assertEqual((tr, tf), ("2p", "2p"))
        self.assertTrue(math.isclose(si(tr), edge_s, rel_tol=1e-12))
        self.assertTrue(math.isclose(si(tf), edge_s, rel_tol=1e-12))
        self.assertTrue(
            math.isclose(si(pw) + (si(tr) + si(tf)) / 2, 0.5 / runner.F_LO, rel_tol=1e-12),
            f"50% duty cycle broken: tr={tr} tf={tf} pw={pw} period={period}")
        self.assertIn("2 ps edges", deck)
        self.assertNotIn("1 ps edges", deck)

    def test_ka5_tone_source_amplitude_follows_tone_v_oc(self):
        """KA5's SIN peak amplitude and analytical reference follow TONE_V_OC."""
        default_bench = load_bench("ka5-window-coherence")
        default_deck = dump_deck(default_bench)
        self.assertEqual(element_line(default_deck, "vin")[-2], "2m")
        tone_v_oc = 5.0e-3
        bench = load_bench("ka5-window-coherence", TONE_V_OC=tone_v_oc)
        deck = dump_deck(bench)
        amp = element_line(deck, "vin")[-2]
        self.assertEqual(amp, "5m")
        self.assertTrue(math.isclose(si(amp), tone_v_oc, rel_tol=1e-12))
        self.assertTrue(
            math.isclose(
                bench.expected_amplitude(),
                default_bench.expected_amplitude() * (tone_v_oc / default_bench.TONE_V_OC),
                rel_tol=1e-12,
            )
        )
        self.assertIn("5 mV peak", deck)
        self.assertNotIn("2 mV peak", deck)

    def test_default_decks_keep_the_signed_off_port_elements(self):
        """At the default constants each deck carries the elements the
        committed records were produced from: names, nodes, values and units."""
        for name, lines in DECK_PORTS.items():
            with self.subTest(bench=name):
                deck = dump_deck(load_bench(name))
                for constant, line in zip(PORT_CONSTANTS, lines):
                    signed_off = line.split()
                    self.assertEqual(element_line(deck, signed_off[0]), signed_off)
                    self.assertEqual(si(signed_off[-1]), getattr(runner, constant))

    def test_port_elements_follow_the_constants(self):
        """Constants set to non-default values before the bench is loaded
        reach that deck's source resistor, load resistor and load capacitor."""
        ports = {"RS_RF": 75.0, "R_LOAD": 2200.0, "C_LOAD": 1.5e-12}
        for name, lines in DECK_PORTS.items():
            with self.subTest(bench=name):
                with mock.patch.multiple(runner, **ports):
                    deck = dump_deck(load_bench(name))
                for constant, line in zip(PORT_CONSTANTS, lines):
                    signed_off = line.split()
                    emitted = element_line(deck, signed_off[0])
                    self.assertEqual(emitted[:-1], signed_off[:-1])
                    self.assertTrue(
                        math.isclose(si(emitted[-1]), ports[constant], rel_tol=1e-12),
                        f"{constant}: deck has {emitted[-1]}, not {ports[constant]}")
                for stale in ("50 ohm", "1 kohm", "2 pF"):
                    self.assertNotIn(stale, deck)


class TestRfDriveLabels(unittest.TestCase):
    """The RF-drive labels of both mixers -- the deck comment and the
    record's RF port description -- spell the available power in dBm as
    derived from the watts, the way the executable source amplitude is
    (issue #158)."""

    MIXERS = (("ka1-ideal-multiplier", KA1), ("ka2-switch-mixer", KA2))

    def test_default_drive_labels_read_minus_40_dbm(self):
        """At the pinned 1e-7 W the four labels read -40 dBm, as the
        committed records do."""
        for name, bench in self.MIXERS:
            with self.subTest(bench=name):
                self.assertIn("* RF: -40 dBm available from 50 ohm "
                              "(6.324555 mV peak, open circuit)", dump_deck(bench))
                status, record, _ = invoke_bench(bench)
                self.assertEqual(status, 0)
                self.assertEqual(record["protocol"]["ports"]["rf_source"],
                                 "50 ohm single-ended, -40 dBm available (1e-7 W)")

    def test_labels_follow_a_non_default_drive(self):
        """Only the available watts change (1e-6 W): the executable source
        reads 20 mV peak and all four labels read -30 dBm, none -40."""
        drive = load_runner(P_AVAIL_W=1e-6)
        for name, _ in self.MIXERS:
            with self.subTest(bench=name):
                bench = load_bench(name, runner_module=drive)
                deck = dump_deck(bench)
                self.assertEqual(element_line(deck, "vrf")[-2], "20m")
                self.assertIn("* RF: -30 dBm available from 50 ohm "
                              "(20 mV peak, open circuit)", deck)
                self.assertNotIn("-40 dBm", deck)
                status, record, _ = invoke_bench(bench)
                self.assertEqual(status, 0)
                self.assertEqual(record["protocol"]["ports"]["rf_source"],
                                 "50 ohm single-ended, -30 dBm available (10e-7 W)")


KA2_PULSE = "vlo lo 0 PULSE(-1 1 0 1p 1p 204.62248995984p 411.24497991968p)"
DEFAULT_TONES = {
    "ka1-ideal-multiplier": {
        "sine": {"vrf": "2.44140625g", "vlo": "2.431640625g"},
        "bins": {"if": 64, "sum": 31936, "lofeed": 15936, "image": 15872},
    },
    "ka2-switch-mixer": {
        "sine": {"vrf": "2.44140625g"}, "pulse": KA2_PULSE,
        "comments": ("2.431640625 GHz (bin 15936)",),
        "bins": {"if": 64, "sum": 31936, "3lo_rf": 31808},
    },
    "ka5-window-coherence": {
        "sine": {"vin": "9.765625meg"},
        "bins": {"tone": 64},
    },
}
# Issue #127's one-bin move: RF and IF go up one bin, the LO stays at 15936,
# and both moved frequencies are recomputed from the unchanged bin width.
ONE_BIN = {"BIN_RF": 16001, "BIN_IF": 65,
           "F_RF": 16001 * runner.BIN_HZ, "F_IF": 65 * runner.BIN_HZ}
MOVED_TONES = {
    "ka1-ideal-multiplier": {
        "sine": {"vrf": "2.441558837890625g", "vlo": "2.431640625g"},
        "bins": {"if": 65, "sum": 31937, "lofeed": 15936, "image": 15871},
    },
    "ka2-switch-mixer": {
        "sine": {"vrf": "2.441558837890625g"}, "pulse": KA2_PULSE,
        "comments": ("2.431640625 GHz (bin 15936)",),
        "bins": {"if": 65, "sum": 31937, "3lo_rf": 31807},
    },
    "ka5-window-coherence": {
        "sine": {"vin": "9.918212890625meg"},
        "bins": {"tone": 65},
    },
}
# The R1 sweep keeps f_IF fixed and retunes RF and LO to bins: RF 64 bins up
# moves the LO = RF - IF with it, and KA2's square-wave period after that.
RETUNED = {"BIN_RF": 16064, "BIN_LO": 16000,
           "F_RF": 16064 * runner.BIN_HZ, "F_LO": 16000 * runner.BIN_HZ}
RETUNED_TONES = {
    "ka1-ideal-multiplier": {
        "sine": {"vrf": "2.451171875g", "vlo": "2.44140625g"},
        "bins": {"if": 64, "sum": 32064, "lofeed": 16000, "image": 15936},
    },
    "ka2-switch-mixer": {
        "sine": {"vrf": "2.451171875g"},
        "pulse": "vlo lo 0 PULSE(-1 1 0 1p 1p 203.80000000000p 409.60000000000p)",
        "comments": ("2.44140625 GHz (bin 16000)",),
        "bins": {"if": 64, "sum": 32064, "3lo_rf": 31936},
    },
    "ka5-window-coherence": DEFAULT_TONES["ka5-window-coherence"],
}
TONE_OF = {"vrf": ("F_RF", "BIN_RF", "g", "GHz"),
           "vlo": ("F_LO", "BIN_LO", "g", "GHz"),
           "vin": ("F_IF", "BIN_IF", "meg", "MHz")}


class TestDeckTonePlan(unittest.TestCase):
    """The stimulus frequencies and the FFT bins of each deck are the
    runner's tone plan, read when the bench module is loaded (issue #127)."""

    def check_decks(self, plan, tones_by_bench):
        """Each deck, loaded under ``plan``, drives and reads its tones."""
        for name, tones in tones_by_bench.items():
            patched = mock.patch.multiple(runner, **plan) if plan else contextlib.nullcontext()
            with self.subTest(bench=name), patched:
                bench = load_bench(name)
                deck = dump_deck(bench)
                for source, token in tones["sine"].items():
                    frequency_of, bin_of, suffix, unit = TONE_OF[source]
                    frequency, index = getattr(runner, frequency_of), getattr(runner, bin_of)
                    with self.subTest(source=source):
                        self.assertEqual(sine_frequency(element_line(deck, source)), token)
                        self.assertEqual(si(token), frequency)
                        self.assertLessEqual(abs(ngspice_number(token) - frequency),
                                             math.ulp(frequency))
                        self.assertIn(f"{token[:-len(suffix)]} {unit} (bin {index})", deck)
                if "pulse" in tones:
                    self.assertEqual(element_line(deck, "vlo"), tones["pulse"].split())
                for phrase in tones.get("comments", ()):
                    self.assertIn(phrase, deck)
                self.assertEqual(bench.BINS, tones["bins"])
                for window in ("w1", "w2"):
                    self.assertEqual(fft_reads(deck, window), tones["bins"])

    def test_default_decks_keep_the_signed_off_tones(self):
        """At the default plan each deck drives the sources and reads the
        bins the committed records were produced from."""
        self.check_decks({}, DEFAULT_TONES)

    def test_decks_follow_a_moved_tone_plan(self):
        """RF and IF one bin up: KA5 drives 9.918212890625 MHz and reads
        bin 65, both mixers drive the moved RF and read the moved products."""
        self.check_decks(ONE_BIN, MOVED_TONES)

    def test_decks_follow_a_retuned_rf_and_lo(self):
        """f_IF fixed, RF and LO retuned: the LO source, KA2's square-wave
        period and every product bin follow the plan."""
        self.check_decks(RETUNED, RETUNED_TONES)

    def test_source_frequency_retains_every_bin_frequency(self):
        """Any bin frequency, in either unit, reads back exactly from the
        mantissa the decks are driven with."""
        for scale in (1e9, 1e6):
            for k in (*range(1 << 16), 31807, 31808, 31936, 31937):
                hz = k * runner.BIN_HZ
                self.assertEqual(float(runner.source_frequency(hz, scale)) * scale, hz,
                                 f"bin {k} at {scale:g}")


class TestTwoStepRun(unittest.TestCase):
    def test_wrdata_names_the_sample_basename_under_a_spaced_workdir(self):
        """ngspice cannot quote a wrdata path, so the deck must name the
        leg's sample file relative to the simulator working directory while
        the Python reader keeps the joined path (issue #103)."""
        body = "* stub body for the shared-runner regression\nrl if 0 1k\n"
        written = {}

        def standin(cmd, **kwargs):
            self.assertEqual(cmd[1:3], ["-b", "-o"])
            log, deck = cmd[3], cmd[4]
            tag = Path(deck).name.removeprefix("deck-").removesuffix(".cir")
            lines = [l for l in Path(deck).read_text().splitlines()
                     if l.startswith("wrdata ")]
            self.assertEqual(len(lines), 1, f"{deck}: one wrdata command")
            self.assertEqual(lines[0].split(),
                             ["wrdata", f"samples-{tag}.txt", "v(if)"])
            samples = Path(kwargs["cwd"], lines[0].split()[1])
            samples.write_text("".join(f"{i} {i}\n" for i in range(4)))
            written[tag] = samples
            Path(log).write_text("* stand-in ngspice log\n")
            return subprocess.CompletedProcess(cmd, 0)

        with tempfile.TemporaryDirectory(suffix=" work with spaces") as tmp:
            with mock.patch.object(subprocess, "run", side_effect=standin):
                runs = runner.two_step_run("ngspice", body, {"if": 3}, "if", tmp)
            for tag in ("s1", "s2"):
                self.assertTrue(written[tag].is_file())
                self.assertEqual(runs[tag]["samples"], [0.0, 1.0, 2.0, 3.0])


class TestLaunchPolicies(unittest.TestCase):
    """``run_ngspice`` and ``run_capped`` are one launch under two subprocess
    policies (issue #275): the same deck and log names, command, exit
    handling and diagnostic scan, so a correction to log acceptance reaches
    the known-answer legs and the design legs together. Only the one-thread
    environment override, the timeout and its ``CapExceeded`` translation
    are the capped entry's own."""

    DECK = "* a stand-in deck\n.end\n"
    DIAGNOSTICS = ("Error: unknown subcircuit", "couldn't find vcc", "the run failed")
    # Banner, note, warning and print lines of an ngspice log that carry a
    # diagnostic substring without being one, plus bytes that are not UTF-8.
    BENIGN = (b"******\n** ngspice-46 : Circuit level simulation program\n",
              b"* Warning: Error: in a warning is not one\n",
              b"Note: couldn't find a note is still a note\n",
              b"FFT: failed bins are skipped\n",
              b"a_w1_if = 1.500000e+00\n",
              b"\xff\xfe invalid utf-8 is replaced\n")

    def launch(self, capped, workdir, *, log=b"* log\n", returncode=0, stderr="", clock=(100.0, 100.5)):
        """One leg through either entry point against a recorded stand-in: (outcome, call).

        The stand-in leaves ``log`` (``None``: nothing) at the log path it
        is given and exits with ``returncode``/``stderr``. ``outcome`` is
        ``("returned", value)`` or ``("raised", exception)``; ``call`` is
        the ``(argv, kwargs)`` ``subprocess.run`` was invoked with.
        """
        calls = []

        def standin(cmd, **kwargs):
            calls.append((cmd, kwargs))
            if log is not None:
                Path(cmd[3]).write_bytes(log)
            return subprocess.CompletedProcess(cmd, returncode, stdout="", stderr=stderr)

        entry = (lambda: runner.run_capped("ngspice", self.DECK, workdir, "leg", 60.0)) if capped \
            else (lambda: runner.run_ngspice("ngspice", self.DECK, workdir, "leg"))
        with mock.patch.object(subprocess, "run", side_effect=standin), \
                mock.patch.object(runner.time, "monotonic", side_effect=clock):
            try:
                outcome = ("returned", entry())
            except (RuntimeError, FileNotFoundError) as exc:
                outcome = ("raised", exc)
        [(cmd, kwargs)] = calls
        return outcome, (cmd, kwargs)

    def both(self, workdir, **scenario):
        """The same leg through both entry points, uncapped then capped."""
        return self.launch(False, workdir, **scenario), self.launch(True, workdir, **scenario)

    @staticmethod
    def same(outcome):
        """What both entry points must agree on: the value, or the type and message."""
        kind, value = outcome
        return outcome if kind == "returned" else (kind, type(value), str(value))

    def test_one_command_deck_and_log_under_two_subprocess_policies(self):
        with tempfile.TemporaryDirectory() as tmp:
            (plain, plain_call), (capped, capped_call) = self.both(tmp)
            deck = Path(tmp, "deck-leg.cir").read_text(encoding="utf-8")
        log = os.path.join(tmp, "run-leg.log")
        self.assertEqual((plain, deck), (("returned", ("* log\n", 0.5)), self.DECK))
        self.assertEqual(self.same(capped), self.same(plain))
        for cmd, kwargs in (plain_call, capped_call):
            self.assertEqual(cmd, ["ngspice", "-b", "-o", log, os.path.join(tmp, "deck-leg.cir")])
            self.assertEqual((kwargs["capture_output"], kwargs["text"], kwargs["cwd"]), (True, True, tmp))
        # Uncapped: the environment is inherited and there is no timeout.
        self.assertEqual(set(plain_call[1]), {"capture_output", "text", "cwd"})
        # Capped: only the one-thread override and the cap are added.
        self.assertEqual(set(capped_call[1]), {"capture_output", "text", "cwd", "env", "timeout"})
        self.assertEqual((capped_call[1]["env"], capped_call[1]["timeout"]),
                         ({**os.environ, "OMP_THREAD_LIMIT": "1"}, 60.0))

    def test_a_log_without_a_real_diagnostic_is_returned_by_both(self):
        log = b"".join(self.BENIGN)
        with tempfile.TemporaryDirectory() as tmp:
            both = self.both(tmp, log=log)
        self.assertEqual(self.same(both[0][0]), ("returned", (log.decode("utf-8", "replace"), 0.5)))
        self.assertEqual(self.same(both[1][0]), self.same(both[0][0]))

    def test_each_real_diagnostic_is_rejected_by_both(self):
        for diagnostic in self.DIAGNOSTICS:
            with self.subTest(diagnostic=diagnostic), tempfile.TemporaryDirectory() as tmp:
                log = os.path.join(tmp, "run-leg.log")
                both = self.both(tmp, log=f"* deck\n{diagnostic}\n".encode())
                for outcome, _ in both:
                    self.assertEqual(self.same(outcome),
                                     ("raised", RuntimeError, f"ngspice reported an error (leg); see {log}"))

    def test_a_nonzero_exit_is_reported_by_both_with_the_stderr_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            both = self.both(tmp, returncode=3, stderr="x" * 2500 + "boom")
        for outcome, _ in both:
            self.assertEqual(self.same(outcome),
                             ("raised", RuntimeError, f"ngspice exited 3 (leg): {'x' * 1996}boom"))

    def test_a_missing_log_is_the_same_error_from_both(self):
        with tempfile.TemporaryDirectory() as tmp:
            both = self.both(tmp, log=None)
        self.assertEqual(self.same(both[0][0]), ("raised", FileNotFoundError,
                                                  f"[Errno 2] No such file or directory: '{tmp}/run-leg.log'"))
        self.assertEqual(self.same(both[1][0]), self.same(both[0][0]))

    def test_only_the_capped_launch_times_out_and_names_the_leg(self):
        intervals = []
        expired = subprocess.TimeoutExpired(["ngspice"], 60.0)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(subprocess, "run", side_effect=expired), \
                mock.patch.object(runner.time, "monotonic", side_effect=[100.0, 161.5, 200.0, 200.5]):
            with self.assertRaises(runner.CapExceeded) as caught:
                runner.run_capped("ngspice", self.DECK, tmp, "leg", 60.0, on_interval=intervals.append)
            # An uncapped leg has no cap to exceed: nothing is translated.
            with self.assertRaises(subprocess.TimeoutExpired) as untranslated:
                runner.run_ngspice("ngspice", self.DECK, tmp, "leg")
        self.assertEqual(intervals, [(100.0, 161.5)])
        self.assertIs(untranslated.exception, expired)
        self.assertEqual(str(caught.exception),
                         "leg: 60 s wall-clock cap reached without a converged leg")
        self.assertEqual((caught.exception.tag, caught.exception.wall_s, caught.exception.completed_wall_s),
                         ("leg", 61.5, {}))
        self.assertIs(caught.exception.__cause__, expired)


class TestEvidence(unittest.TestCase):
    def test_reject_nonfinite_simulator_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "samples")
            for value in ("NaN", "inf", "-Inf", "1e999"):
                with self.subTest(value=value):
                    path.write_text(f"0 {value}\n")
                    with self.assertRaisesRegex(ValueError, "non-finite"):
                        runner.parse_samples(path)
                    with self.assertRaisesRegex(ValueError, "non-finite"):
                        runner.parse_prints(f"a_w2_if = {value}")

    def test_version_line_and_executable_paths(self):
        banner = "******\n** ngspice-46 : Circuit level simulation program\n******"
        proc = subprocess.CompletedProcess([], 0, stdout="", stderr=banner)
        with mock.patch.object(subprocess, "run", return_value=proc):
            self.assertEqual(runner.ngspice_major("ngspice"), (46, banner.splitlines()[1]))
        self.assertEqual(runner.ngspice_command("ngspice"), "ngspice")
        self.assertEqual(runner.ngspice_command("bin/ngspice"), str(Path.cwd() / "bin/ngspice"))

    def test_append_only_evidence_and_reusable_strict_json_scratch(self):
        with tempfile.TemporaryDirectory() as tmp:
            bench = Path(tmp, "sim", "bench1")
            first = runner.save_bench_record(bench, None, {"run": 1})
            second = runner.save_bench_record(bench, None, {"run": 2})
            self.assertNotEqual(first, second)
            with self.assertRaises(FileExistsError):
                runner.save_bench_record(bench, first, {"run": 3})
            self.assertEqual(json.loads(first.read_text()), {"run": 1})
            scratch = Path(tmp, ".tools", "attest.json")
            for i in (1, 2):
                runner.save_bench_record(bench, scratch, {"run": i})
            with self.assertRaises(ValueError):
                runner.save_bench_record(bench, scratch, {"bad": math.nan})
            self.assertEqual(json.loads(scratch.read_text()), {"run": 2})

    def test_default_names_come_from_the_shared_writer(self):
        """One construction builds every default evidence name: the runner's
        UTC stamp and ``records/`` directory around the caller's suffix, ``v3``
        unless a bench passes its own as KA4 does per case. On the default
        path the append-only policy holds: the same clock twice is refused,
        and an explicit name inside another bench's ``records/`` tree too."""
        fixed = datetime.datetime(2026, 12, 17, 9, 30, 15, 123456, datetime.timezone.utc)

        class clock(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                self.assertEqual(tz, datetime.timezone.utc)
                return fixed

        ka4 = "ka4-polynomial-iip3"
        cases = (("ka1-ideal-multiplier", {}, "v3"),
                 ("ka2-switch-mixer", {}, "v3"),
                 ("ka5-window-coherence", {}, "v3"),
                 (ka4, {"suffix": "v4"}, "v4"),
                 (ka4, {"suffix": "v4-corrupt-im3h"}, "v4-corrupt-im3h"),
                 (ka4, {"suffix": "v4-missing-im3"}, "v4-missing-im3"))
        with (tempfile.TemporaryDirectory() as tmp,
              mock.patch.object(runner.datetime, "datetime", clock)):
            sim = Path(tmp, "sim")
            for name, kwargs, suffix in cases:
                with self.subTest(name=name, **kwargs):
                    path = runner.save_bench_record(sim / name, None, {"suffix": suffix}, **kwargs)
                    self.assertEqual(
                        path, sim / name / "records" / f"2026-12-17T093015123456Z-{suffix}.json")
                    self.assertEqual(json.loads(path.read_text()), {"suffix": suffix})
            with self.assertRaises(FileExistsError):
                runner.save_bench_record(sim / ka4, None, {"again": True}, suffix="v4")
            bench = sim / "ka2-switch-mixer"
            foreign = sim / "ka1-ideal-multiplier" / "records" / "chosen.json"
            runner.save_bench_record(bench, foreign, {"run": 1})
            with self.assertRaises(FileExistsError):
                runner.save_bench_record(bench, foreign, {"run": 2})
            self.assertEqual(json.loads(foreign.read_text()), {"run": 1})
