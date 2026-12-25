"""The DC smoke entry point on the design-stage gate (sim/bench/preflight.py).

No PDK and no simulator: the gate is patched at ``verify()`` and ``link()``
and the batch is a stub that writes the operating-point file.
"""
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from design import dc_smoke
from sim.bench import preflight

PATHS = preflight.Paths(Path("pdk"), Path("osdi"), Path("netlist"))


class PreflightTests(unittest.TestCase):
    def test_a_refused_gate_stops_the_smoke_before_the_simulator_is_touched(self):
        with mock.patch.object(preflight, "verify", side_effect=SystemExit("gate")) as verify, \
             mock.patch.object(dc_smoke, "require_pinned_ngspice") as pin, \
             mock.patch.object(dc_smoke.subprocess, "run") as run:
            with self.assertRaises(SystemExit):
                dc_smoke.main()
        verify.assert_called_once_with()
        pin.assert_not_called()
        run.assert_not_called()

    def test_the_verified_paths_are_linked_into_the_scratch_directory(self):
        def batch(argv, cwd, **kwargs):
            (Path(cwd) / "bias.dat").write_text("0 0\n")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.dict(os.environ, {"NGSPICE": "ngspice"}), \
             mock.patch.object(preflight, "verify", return_value=PATHS) as verify, \
             mock.patch.object(preflight, "link") as link, \
             mock.patch.object(dc_smoke, "require_pinned_ngspice", return_value="ngspice-46"), \
             mock.patch.object(dc_smoke.subprocess, "run", side_effect=batch) as run, \
             mock.patch.object(dc_smoke, "report") as report, \
             contextlib.redirect_stdout(io.StringIO()):
            dc_smoke.main()
        verify.assert_called_once_with()
        link.assert_called_once_with(PATHS, mock.ANY)
        self.assertEqual(link.call_args.args[1], run.call_args.kwargs["cwd"])
        self.assertEqual(run.call_args.args[0], ["ngspice", "-n", "-b", "dc.cir"])
        report.assert_called_once()


if __name__ == "__main__":
    unittest.main()
