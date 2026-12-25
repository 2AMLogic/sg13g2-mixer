"""The design-stage integrity preflight: one master for every design entry point.

Not a bench mechanic (record 0002's M1-M7 live under ``lib/``) and not part
of any known-answer closure: this module imports the design generator, so a
bench whose known-answer stage is kept free of the design files
(``sim/s11-design/bench.py``, its ``v5()``) imports it on the design path
only.

A design simulation may run against the PDK and the OSDI model binaries only
once ``verify()`` has passed, in this order and stopping at the first
failure: ``design/mixer.spice`` is ``design/generate.py``'s output;
``PDK_ROOT`` is set; ``sim/tools/verify_pdk.py --profile mixer`` accepts the
SPICE library closures; every ``mixer_osdi`` file pinned in
``sim/toolchain.json`` is present with its sha256. A failure stops the entry
point before any simulation starts. ``link()`` then puts the three paths a
design deck names -- ``models/``, ``osdi/`` and ``mixer.spice`` -- into a run
directory as symlinks; ``prepare()`` is the two in sequence. The OSDI
directory is where ``design/build-osdi.sh`` installs the pinned binaries.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from collections import namedtuple

from design.generate import NETLIST, check_netlist
from sim.bench import runner
from sim.tools.verify_pdk import sha256

ROOT = Path(__file__).resolve().parents[2]
VERIFY_PDK = ROOT / "sim/tools/verify_pdk.py"
OSDI_DIR = ROOT / ".tools/mixer-osdi"
Paths = namedtuple("Paths", "pdk osdi netlist")


def verify(flag=None):
    """The gate; returns the resolved paths it checked.

    ``flag`` names the entry point's option that needs the PDK (B-S11's
    ``--design``); it is appended to the ``PDK_ROOT`` message. The order is
    fixed: the netlist, ``PDK_ROOT``, the PDK closure, the OSDI hashes. The
    first failure raises (``SystemExit``, or ``verify_pdk.py``'s own nonzero
    exit) and nothing after it is reached.
    """
    check_netlist()
    if not os.environ.get("PDK_ROOT"):
        raise SystemExit("set PDK_ROOT to the directory containing ihp-sg13g2/" + (f" ({flag})" if flag else ""))
    pdk = Path(os.environ["PDK_ROOT"]).resolve()
    subprocess.run([sys.executable, "-I", str(VERIFY_PDK), "--pdk-root", pdk, "--profile", "mixer"], check=True)
    with open(runner.TOOLCHAIN_MANIFEST, encoding="utf-8") as fh:
        expected = json.load(fh)["mixer_osdi"]["files"]
    for name, digest in expected.items():
        binary = OSDI_DIR / name
        if not binary.is_file() or sha256(binary) != digest:
            raise SystemExit(f"missing or mismatched OSDI artifact: {binary}")
    return Paths(pdk, OSDI_DIR, NETLIST)


def link(paths, work):
    """Symlink ``models/``, ``osdi/`` and ``mixer.spice`` into the run directory ``work``."""
    tech = paths.pdk / "ihp-sg13g2/libs.tech/ngspice"
    os.symlink(tech / "models", os.path.join(work, "models"))
    os.symlink(paths.osdi, os.path.join(work, "osdi"))
    os.symlink(paths.netlist, os.path.join(work, "mixer.spice"))


def prepare(work, flag=None):
    """``verify()`` then ``link()``: the gate and the run directory in one call."""
    link(verify(flag), work)
