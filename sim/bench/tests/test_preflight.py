"""The design-stage preflight (sim/bench/preflight.py) on a synthetic tree.

No PDK and no simulator: the PDK-closure step is a recorded stand-in for
``verify_pdk.py`` (its own negative controls are in sim/tools/tests), and the
OSDI binaries are two small files hashed into a throwaway manifest, so the
gate's order and its refusals run anywhere.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SIM.parent))
from design import generate
from sim.bench import preflight, runner

OSDI = {"psp103.osdi": b"fixture psp103 binary\n", "r3_cmc.osdi": b"fixture r3_cmc binary\n"}
PDK_MESSAGE = "set PDK_ROOT to the directory containing ihp-sg13g2/"


class Gate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.root = Path(tmp)
        self.osdi, self.pdk, self.work = (self.root / name for name in ("mixer-osdi", "pdk", "run"))
        for directory in (self.osdi, self.pdk, self.work):
            directory.mkdir()
        for name, data in OSDI.items():
            (self.osdi / name).write_bytes(data)
        self.manifest = self.root / "toolchain.json"
        self.manifest.write_text(json.dumps({"mixer_osdi": {"files": {
            name: hashlib.sha256(data).hexdigest() for name, data in OSDI.items()}}}))
        self.calls = []
        for patch in (mock.patch.object(preflight, "OSDI_DIR", self.osdi),
                      mock.patch.object(runner, "TOOLCHAIN_MANIFEST", self.manifest),
                      mock.patch.dict(os.environ, {"PDK_ROOT": str(self.pdk)}),
                      mock.patch.object(preflight, "check_netlist",
                                        side_effect=lambda: self.calls.append("netlist")),
                      mock.patch.object(preflight.subprocess, "run", side_effect=self.verify_pdk)):
            patch.start()
            self.addCleanup(patch.stop)

    def verify_pdk(self, argv, check):
        """The stand-in for ``verify_pdk.py``: records its argv, then passes."""
        self.assertTrue(check)
        self.calls.append(argv)

    @property
    def pdk_step(self):
        """The one ``verify_pdk.py`` invocation the gate makes."""
        return [sys.executable, "-I", str(preflight.VERIFY_PDK),
                "--pdk-root", self.pdk.resolve(), "--profile", "mixer"]

    def assert_refused(self, exception, detail, **prepare):
        """``prepare()`` raises ``exception(detail)`` and the run directory stays empty."""
        with self.assertRaises(exception) as stopped:
            preflight.prepare(self.work, **prepare)
        self.assertEqual(str(stopped.exception), detail)
        self.assertEqual(os.listdir(self.work), [])

    def test_clean_tree_passes_and_returns_the_resolved_paths(self):
        paths = preflight.verify()
        self.assertEqual(paths, preflight.Paths(self.pdk.resolve(), self.osdi, generate.NETLIST))
        self.assertEqual(self.calls, ["netlist", self.pdk_step])

    def test_link_puts_the_deck_paths_in_the_run_directory(self):
        preflight.link(preflight.verify(), self.work)
        tech = self.pdk.resolve() / "ihp-sg13g2/libs.tech/ngspice"
        self.assertEqual({name: os.readlink(self.work / name) for name in os.listdir(self.work)},
                         {"models": str(tech / "models"), "osdi": str(self.osdi),
                          "mixer.spice": str(generate.NETLIST)})

    def test_prepare_verifies_then_links(self):
        preflight.prepare(self.work)
        self.assertEqual(self.calls, ["netlist", self.pdk_step])
        self.assertEqual(sorted(os.listdir(self.work)), ["mixer.spice", "models", "osdi"])

    def test_stale_netlist_stops_the_gate_first(self):
        with mock.patch.object(preflight, "check_netlist", side_effect=SystemExit("stale netlist")):
            self.assert_refused(SystemExit, "stale netlist")
        self.assertEqual(self.calls, [])

    def test_unset_pdk_root_stops_before_the_pdk_closure(self):
        for flag, suffix in ((None, ""), ("--design", " (--design)")):
            with self.subTest(flag=flag), mock.patch.dict(os.environ):
                os.environ.pop("PDK_ROOT")
                self.assert_refused(SystemExit, PDK_MESSAGE + suffix, flag=flag)
            self.assertEqual(self.calls, ["netlist"])
            self.calls.clear()

    def test_a_refused_pdk_closure_stops_before_the_osdi_hashes(self):
        (self.osdi / "psp103.osdi").write_bytes(OSDI["psp103.osdi"] + b"tampered\n")
        refused = subprocess.CalledProcessError(1, "verify_pdk.py")
        with mock.patch.object(preflight.subprocess, "run", side_effect=refused):
            self.assert_refused(subprocess.CalledProcessError, str(refused))
        self.assertEqual(self.calls, ["netlist"])

    def test_mismatched_osdi_file_stops_before_the_run_directory(self):
        path = self.osdi / "psp103.osdi"
        path.write_bytes(OSDI["psp103.osdi"] + b"tampered\n")
        self.assert_refused(SystemExit, f"missing or mismatched OSDI artifact: {path}")
        self.assertEqual(self.calls, ["netlist", self.pdk_step])

    def test_missing_osdi_file_stops_before_the_run_directory(self):
        path = self.osdi / "r3_cmc.osdi"
        path.unlink()
        self.assert_refused(SystemExit, f"missing or mismatched OSDI artifact: {path}")
        self.assertEqual(self.calls, ["netlist", self.pdk_step])


if __name__ == "__main__":
    unittest.main()
