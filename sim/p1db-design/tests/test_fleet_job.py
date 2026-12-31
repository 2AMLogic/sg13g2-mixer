"""Exercise both Spot entry points with the expensive builds and benches stubbed."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[2]


class FleetJob(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ngspice = str(self.root / ".tools/ngspice-46/bin/ngspice")
        self.pdk = self.root / ".tools/pdk"
        for script in (
            "p1db-design/fleet-job.sh",
            "v5-design-cg/fleet-job.sh",
            "bench/fleet-bootstrap.sh",
        ):
            dest = self.root / "sim" / script
            dest.parent.mkdir(parents=True)
            shutil.copy2(SIM / script, dest)
        pin = {
            "version": "46",
            "source_url": "ngspice-fixture",
            "source_sha256": "fixture",
        }
        (self.root / "sim/toolchain.json").write_text(json.dumps({"ngspice": pin}))
        self.write_script(
            "sim/p1db-design/run.sh", 'printf "%s\\n" "$NGSPICE" "$@" > bench-call'
        )
        self.source_dir = self.root / ".tools/src/ngspice-46"
        self.write_script(
            ".tools/src/ngspice-46/configure", 'printf "%s\\n" "$@" > configure-call'
        )
        for tool in ("make", "tar"):
            self.write_script("bin/" + tool, "exit 0")
        self.write_script("bin/sha256sum", "cat >/dev/null")
        self.write_script("bin/curl", 'echo "${!#}" >> downloads')
        self.env = {**os.environ, "PATH": f"{self.root}/bin:{os.environ['PATH']}"}

    def write_script(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/usr/bin/env bash\n" + body + "\n")
        path.chmod(0o755)

    def run_job(self, bench, *args):
        job = self.root / "sim" / bench / "fleet-job.sh"
        return subprocess.run(
            [job, *args], cwd=self.root / "bin", env=self.env, check=False
        ).returncode

    def prepare_design(self):
        (self.root / "sim/pdk-artifact.json").write_text(
            '{"upstream":{"commit":"pdk-fixture"}}'
        )
        (self.pdk / "ihp-sg13g2").mkdir(parents=True)
        self.write_script("design/build-osdi.sh", 'echo "$PDK_ROOT" > osdi-call')

    def lines(self, name):
        return (self.root / name).read_text().splitlines()

    def assert_configure_args(self, *extra):
        self.assertEqual(
            (self.source_dir / "configure-call").read_text().splitlines(),
            [
                f"--prefix={self.source_dir}/../../ngspice-46",
                "--with-x=no",
                "--with-ngshared=no",
                *extra,
            ],
        )

    def test_known_answer_needs_only_ngspice(self):
        self.assertEqual(
            self.run_job("p1db-design", "--known-answer-only", "--jobs", "2"), 0
        )
        self.assert_configure_args()
        self.assertEqual(self.lines("bench-call"), [self.ngspice, "--jobs", "2"])
        self.assertEqual(self.lines("downloads"), ["ngspice-fixture"])
        self.assertFalse(self.pdk.exists())

    def test_default_job_still_prepares_and_runs_design(self):
        self.prepare_design()
        self.assertEqual(self.run_job("p1db-design", "--jobs", "10"), 0)
        self.assert_configure_args()
        self.assertEqual(
            self.lines("bench-call"), [self.ngspice, "--design", "--jobs", "10"]
        )
        self.assertEqual(self.lines("osdi-call"), [str(self.pdk)])
        self.assertEqual(
            (self.pdk / "ihp-sg13g2/.fetched-version").read_text(), "0.3.0\n"
        )
        self.assertEqual(
            self.lines("downloads"),
            [
                "ngspice-fixture",
                "https://github.com/IHP-GmbH/IHP-Open-PDK/archive/pdk-fixture.tar.gz",
            ],
        )

    def assert_v5_shard(self, *args, status=0):
        self.prepare_design()
        (self.root / "sim/v5-design-cg/fleet.py").write_text(
            "import os, sys\n"
            "with open('bench-call', 'w') as f:\n"
            "    print(os.environ['NGSPICE'], os.environ['PDK_ROOT'], *sys.argv[1:], sep='\\n', file=f)\n"
            f"sys.exit({status})\n"
        )
        self.assertEqual(self.run_job("v5-design-cg", *args), status)
        self.assert_configure_args("--with-readline=no")
        self.assertEqual(self.lines("osdi-call"), [str(self.pdk)])
        self.assertEqual(self.lines("bench-call"), [self.ngspice, str(self.pdk), *args])

    def test_v5_enabled_shard(self):
        self.assert_v5_shard("--jobs", "4", "--cap-minutes", "10")

    def test_v5_control_shard(self):
        self.assert_v5_shard("--jobs", "4", "--cap-minutes", "10", "--en", "0")

    def test_v5_stopped_shard(self):
        self.assert_v5_shard(
            "--jobs", "4", "--cap-minutes", "10", "--en", "0", status=2
        )

    def test_checksum_failure_stops_before_build(self):
        self.write_script("bin/sha256sum", "cat >/dev/null\nexit 7")
        self.assertEqual(self.run_job("p1db-design", "--known-answer-only"), 7)
        self.assertFalse((self.source_dir / "configure-call").exists())
        self.assertFalse((self.root / "bench-call").exists())

    def test_osdi_failure_stops_before_dispatch(self):
        self.prepare_design()
        self.write_script("design/build-osdi.sh", "exit 8")
        self.assertEqual(self.run_job("p1db-design"), 8)
        self.assertFalse((self.root / "bench-call").exists())
