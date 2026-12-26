"""The sibling-bench loader and the design-stage preflight entry (sim/bench/sibling.py)."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SIM.parent))
from sim.bench import preflight, sibling

DESIGN_FILES = "('sim.bench.preflight', 'design', 'design.generate')"
PROBE = ("import sys; sys.path.insert(0, sys.argv[1]); from sim.bench import sibling; "
         "sibling.load(sys.argv[2]) if sys.argv[2] != '-' else None; "
         "print(sorted(name for name in sys.modules if name in " + DESIGN_FILES + "))")
V5_IMPORTS = ["design", "design.generate", "sim.bench.preflight"]


def design_files_loaded(directory):
    """The design files a fresh process holds after importing ``sibling`` and
    loading ``directory`` through it (``-``: the import alone)."""
    done = subprocess.run([sys.executable, "-c", PROBE, str(SIM.parent), directory],
                          capture_output=True, text=True)
    return done.returncode, done.stdout, done.stderr


class Load(unittest.TestCase):
    def test_each_bench_is_loaded_once_and_v5_is_the_v5_bench(self):
        self.assertIs(sibling.load("s11-design"), sibling.load("s11-design"))
        self.assertIs(sibling.v5(), sibling.load("v5-design-cg"))
        self.assertIsNot(sibling.v5(), sibling.load("s11-design"))

    def test_the_loader_pulls_in_no_design_file(self):
        """``sibling`` itself, and the benches a design bench loads with its
        own body (B-ISO's B-S11, B-IP3's KA4), leave the gate and the design
        out of the process; ``v5()`` is lazy, so the import alone does too."""
        for directory in ("-", "s11-design", "ka4-polynomial-iip3"):
            with self.subTest(load=directory):
                self.assertEqual(design_files_loaded(directory)[:2], (0, "[]\n"))

    def test_loading_the_v5_bench_brings_the_design_in(self):
        """The control: the V5 bench imports the generator, so the empty
        readings above are the loader's doing, not the probe's."""
        code, out, err = design_files_loaded("v5-design-cg")
        self.assertEqual((code, out), (0, repr(V5_IMPORTS) + "\n"), err)


class DesignPreflight(unittest.TestCase):
    def test_it_is_the_gate_then_the_run_directory_under_the_design_flag(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(preflight, "prepare") as prepare:
            sibling.design_preflight(tmp)
        prepare.assert_called_once_with(tmp, flag="--design")


if __name__ == "__main__":
    unittest.main()
