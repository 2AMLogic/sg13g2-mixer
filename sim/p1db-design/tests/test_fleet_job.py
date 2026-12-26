"""Exercise the Spot entry point with the expensive build and sweep stubbed."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


FLEET_JOB = Path(__file__).resolve().parents[1] / "fleet-job.sh"


class FleetJob(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        bench = self.root / "sim/p1db-design"
        bench.mkdir(parents=True)
        self.job = shutil.copy2(FLEET_JOB, bench)
        pin = {"version": "46", "source_url": "ngspice-fixture", "source_sha256": "fixture"}
        (bench.parent / "toolchain.json").write_text(json.dumps({"ngspice": pin}))
        self.write_script("sim/p1db-design/run.sh", 'printf "%s\\n" "$NGSPICE" "$@" > bench-call')
        self.write_script(".tools/src/ngspice-46/configure", "exit 0")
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

    def run_job(self, *args):
        subprocess.run([self.job, *args], cwd=self.root, env=self.env, check=True)
        return (self.root / "bench-call").read_text().splitlines()

    def test_known_answer_needs_only_ngspice(self):
        call = self.run_job("--known-answer-only", "--jobs", "2")
        self.assertEqual(call, [f"{self.root}/.tools/ngspice-46/bin/ngspice", "--jobs", "2"])
        self.assertEqual((self.root / "downloads").read_text().splitlines(), ["ngspice-fixture"])
        self.assertFalse((self.root / ".tools/pdk").exists())

    def test_default_job_still_prepares_and_runs_design(self):
        (self.root / "sim/pdk-artifact.json").write_text('{"upstream":{"commit":"pdk-fixture"}}')
        (self.root / ".tools/pdk/ihp-sg13g2").mkdir(parents=True)
        self.write_script("design/build-osdi.sh", 'echo "$PDK_ROOT" > osdi-call')
        call = self.run_job("--jobs", "10")
        self.assertEqual(call, [f"{self.root}/.tools/ngspice-46/bin/ngspice", "--design", "--jobs", "10"])
        self.assertEqual((self.root / "osdi-call").read_text().strip(), f"{self.root}/.tools/pdk")
        self.assertEqual((self.root / "downloads").read_text().splitlines(), [
            "ngspice-fixture", "https://github.com/IHP-GmbH/IHP-Open-PDK/archive/pdk-fixture.tar.gz",
        ])
