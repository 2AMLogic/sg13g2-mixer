#!/usr/bin/env python3
"""DC operating point of the mixer core over the PVT corner box: 45 points.

Issue #273, scope items 1 and 3. One ``op`` per point of
``spec/target-spec.md`` "PVT corner box": the five LV MOS sections
(``mos_tt``, ``mos_ss``, ``mos_ff``, and the two skew corners ``mos_sf`` and
``mos_fs`` with the other models typical), three temperatures and three
supplies. For the mixer core the block reads, per point, the tail current,
both bleed currents and the smallest MOS saturation margin (``Vds - Vdss``,
device named), flags every HBT outside the npn13G2 model window or above
the 1.6 V ``Vce`` limit, and gives the supply current and power. The LO
common mode is ``VDD - 0.06 V`` at every supply (1.56, 1.74, 1.92 V): the
nominal-supply value of record 0006, carried by the headroom argument of
record 0007, and the same rule for both circuits.

Two circuits are swept. ``fixed`` is the netlist of record 0007 at
``f39998a`` (``fixed-vbias-0v63.spice``) driven by the external 0.63 V on
``VBIAS_EN``; ``bias`` is ``design/mixer.spice`` with its on-chip bias and a
logic enable. ``bias`` adds one disabled point (enable 0 V, typical corner)
and the start-up decks: enable stepping 0 V -> VDD at the cold, slow point
at every supply, with the start-up path and with a copy without it.

The grid is a ``klt sim`` deck-list request (``decks[]``): every deck is
rendered here and run verbatim by ``ngspice -b`` on the batch fleet, with the
pinned model libraries and the pinned OSDI binaries shipped beside the decks.
A multi-point grid goes to the fleet, never to a local loop
(``KLT_SIM_BACKEND=batch``; ``--wait-for-capacity 600``). ``render`` writes
the stage; ``klt sim <stage>/request.json -o <stage>/out`` runs it; ``parse``
reads the report and its collected outputs into an append-only record.
The decks, the request and the report are evidence and are kept.

Usage: bench.py render --dut {fixed,bias} --stage DIR --engine-version 47
       bench.py parse --dut {fixed,bias} --stage DIR --report PATH [--record PATH]
       bench.py archive --dut {fixed,bias} --stage DIR --record PATH --dest DIR
       bench.py dump-deck --dut {fixed,bias} POINT
"""

from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import namedtuple
import datetime
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)

from sim.bench import runner  # noqa: E402
from sim.tools.verify_pdk import sha256  # noqa: E402

BENCH = "dc-pvt"
FIXED_NETLIST = os.path.join(HERE, "fixed-vbias-0v63.spice")
DESIGN_NETLIST = os.path.join(ROOT, "design/mixer.spice")
TOOLCHAIN = runner.TOOLCHAIN_MANIFEST
PDK_ARTIFACT = os.path.join(ROOT, "sim/pdk-artifact.json")
PDK_VARIANT = "ihp-sg13g2"
OSDI_DIR = os.path.join(ROOT, ".tools/mixer-osdi")
WAIT_FOR_CAPACITY_S = 600
# Per-unit timeouts; their sum over a stage stays under the fleet's whole-job ceiling.
OP_TIMEOUT_S = 120
STARTUP_TIMEOUT_S = 300
RAMP_TIMEOUT_S = 120
# The fleet's sg13g2 image publishes ngspice 47; sim/toolchain.json pins 46. A request
# pinned to 46 is refused before launch (engine_version_unmet, 2026-12-28). The grid
# therefore runs on the fleet's engine with the pinned model libraries and OSDI binaries
# shipped beside the decks, states the engine it ran on, and ``crosscheck`` re-runs
# three points on the pinned ngspice locally and records the difference.

MOS_SECTIONS = {"tt": "mos_tt", "ss": "mos_ss", "ff": "mos_ff", "sf": "mos_sf", "fs": "mos_fs"}
HBT_SECTIONS = {"tt": "hbt_typ", "ss": "hbt_wcs", "ff": "hbt_bcs", "sf": "hbt_typ", "fs": "hbt_typ"}
RES_SECTIONS = {"tt": "res_typ", "ss": "res_wcs", "ff": "res_bcs", "sf": "res_typ", "fs": "res_typ"}
CAP_SECTIONS = {"tt": "cap_typ", "ss": "cap_wcs", "ff": "cap_bcs", "sf": "cap_typ", "fs": "cap_typ"}
TEMPERATURES_C = (-40, 27, 125)
SUPPLIES_V = (1.62, 1.80, 1.98)
LO_CM_BELOW_VDD_V = 0.06
LO_CM_RULE = "LO common mode = VDD - 0.06 V (1.56, 1.74, 1.92 V): record 0006's 1.74 V at nominal supply"
MODEL_WINDOW = {"vce_v": (0.4, 2.0), "vbe_v": (0.65, 0.96), "ic_nx_max_a": 0.003, "nx": (1, 10)}
VCE_RELIABILITY_V = 1.6
STARTUP_TEMP_C = -40
STARTUP_SET = "ss"                      # cold and slow: all sections slow
STARTUP_EN_STEP_S = 2.0e-6                 # the disabled state settles from the uic state inside this
STARTUP_TSTEP_S = 5.0e-9
STARTUP_TSTOP_S = 12.0e-6
STARTUP_TOLERANCE = 0.05                # started: final supply current within 5 % of the op point
STARTUP_VOLTAGE_TOLERANCE_V = 0.010     # ... and both gate nodes within 10 mV of it
# Distinguish a conducting tail and bleeds from disabled leakage (40 nA tail at nominal).
STARTUP_MIN_BRANCH_CURRENT_A = 1e-6
RAMP_SETTLE_WINDOW_S = 10e-6
RAMP_S = 10.0e-6
RAMP_TSTEP_S = 5.0e-9
RAMP_TSTOP_S = 40.0e-6

Point = namedtuple("Point", "mos temp_c vdd_v")
Dut = namedtuple("Dut", "name netlist_path enable_port fixed_enable_v hbts moss startup extra")
Hbt = namedtuple("Hbt", "name collector base emitter nx")
Mos = namedtuple("Mos", "name instance model head foot")

# Record 0007's core: the devices of the fixed netlist (design/generate.py at f39998a).
FIXED_HBTS = (
    Hbt("gm_p", "left", "bp", "tail", 8), Hbt("gm_n", "right", "bn", "tail", 8),
    Hbt("sw_lp", "IF_P", "LO_P", "left", 1), Hbt("sw_ln", "IF_N", "LO_N", "left", 1),
    Hbt("sw_rp", "IF_N", "LO_P", "right", 1), Hbt("sw_rn", "IF_P", "LO_N", "right", 1),
)
FIXED_MOSS = (
    Mos("tail", "xtail", "sg13_lv_nmos", "tail", "VSS"),
    Mos("bleed_p", "xbl_p", "sg13_lv_pmos", "VDD", "left"),
    Mos("bleed_n", "xbl_n", "sg13_lv_pmos", "VDD", "right"),
)
FIXED_VBIAS_EN_V = 0.63
NOMINAL = Point("tt", 27, 1.80)
CROSSCHECK_POINTS = (NOMINAL, Point("ss", -40, 1.62), Point("ff", 125, 1.98))


def lo_common_mode_v(vdd_v):
    return vdd_v - LO_CM_BELOW_VDD_V


def points():
    return [Point(mos, temp, vdd) for mos in MOS_SECTIONS for temp in TEMPERATURES_C for vdd in SUPPLIES_V]


def point_id(point):
    """``mos_ss`` at -40 C and 1.62 V reads ``ss_-040c_1620mv``: one path segment, sortable per axis."""
    return f"{point.mos}_{point.temp_c:+04d}c_{point.vdd_v * 1000:.0f}mv".replace("+", "")


def startup_points():
    return [Point(STARTUP_SET, STARTUP_TEMP_C, vdd) for vdd in SUPPLIES_V]


def startup_id(point, with_startup):
    return f"su{'_' if with_startup else 'none_'}{point_id(point)}"


def dut(name):
    """The ``fixed`` control or the ``bias`` design, with its device tables."""
    if name == "fixed":
        return Dut("fixed", FIXED_NETLIST, "VBIAS_EN", FIXED_VBIAS_EN_V, FIXED_HBTS, FIXED_MOSS, False, ("pg",))
    from design import generate
    generate.check_netlist()
    hbts = [Hbt(*hbt) for hbt in generate.HBTS]
    moss = [Mos(*mos) for mos in generate.MOSS]
    return Dut("bias", DESIGN_NETLIST, generate.ENABLE_PORT, None, hbts, moss, True,
               ("ng_tail", "pg", "enb", "en_lo", "en_hi", "dn", "dp"))


def ports(design):
    """The subcircuit's port names, in order; the last is VSS, which the fixture ties to node 0."""
    with open(design.netlist_path, encoding="ascii") as fh:
        first = next(line for line in fh if line.startswith(".subckt"))
    names_ = first.split()[2:]
    if names_[-1] != "VSS":
        raise SystemExit(f"{design.netlist_path}: the last port must be VSS")
    return names_


def dut_card(design):
    return f"Xdut {' '.join(ports(design)[:-1])} 0 sg13g2_mixer\n"


def voltage(node, port_names):
    if node == "VSS":
        return "0"
    prefix = "" if node in port_names else "xdut."
    return f"v({prefix}{node})"


def mos_probe(mos, param):
    return f"@n.xdut.{mos.instance}.n{mos.model}[{param}]"


def op_probes(design):
    """wrdata columns after the scale: five per HBT, the IF pins, three per MOS, tail node, two currents."""
    names_ = ports(design)
    probes, labels = [], []
    for hbt in design.hbts:
        probes.extend([f"({voltage(hbt.collector, names_)}-{voltage(hbt.emitter, names_)})",
                       f"({voltage(hbt.base, names_)}-{voltage(hbt.emitter, names_)})",
                       f"(@q.xdut.x{hbt.name}.qnpn13g2[ic]/{hbt.nx})",
                       f"(@q.xdut.x{hbt.name}.qnpn13g2[gm])",
                       f"(@q.xdut.x{hbt.name}.qnpn13g2[gmu])"])
        labels.extend([f"vce_{hbt.name}", f"vbe_{hbt.name}", f"icnx_{hbt.name}", f"gm_{hbt.name}", f"gmu_{hbt.name}"])
    probes.extend(["v(IF_P)", "v(IF_N)"])
    labels.extend(["IF_P", "IF_N"])
    for mos in design.moss:
        probes.extend([f"({voltage(mos.head, names_)}-{voltage(mos.foot, names_)})",
                       f"({mos_probe(mos, 'vdss')})", f"({mos_probe(mos, 'ide')})"])
        labels.extend([f"vds_{mos.name}", f"vdss_{mos.name}", f"id_{mos.name}"])
    probes.append(voltage("tail", names_))
    labels.append("tail")
    for node in design.extra:
        probes.append(voltage(node, names_))
        labels.append(node)
    # Supply and enable currents are ``let`` first: wrdata mis-parses a leading minus in ngspice 46.
    probes.extend(["isupply", "ienable", f"v({design.enable_port})"])
    labels.extend(["isupply", "ienable", "enable"])
    return probes, labels


def corner_libs(point):
    return (f".lib models/cornerHBT.lib {HBT_SECTIONS[point.mos]}\n"
            f".lib models/cornerMOSlv.lib {MOS_SECTIONS[point.mos]}\n"
            f".lib models/cornerRES.lib {RES_SECTIONS[point.mos]}\n"
            f".lib models/cornerCAP.lib {CAP_SECTIONS[point.mos]}\n")


def fixture(point, design, enable_card):
    lo_cm = lo_common_mode_v(point.vdd_v)
    return (f".temp {point.temp_c}\n"
            f"Vsupply VDD 0 {point.vdd_v:.2f}\n"
            f"{enable_card}\n"
            f"Rsource RF 0 50\n"
            f"Vlo locm 0 {lo_cm:.2f}\n"
            f"Rlo_p locm LO_P 50\n"
            f"Rlo_n locm LO_N 50\n"
            f"Rload IF_P IF_N 1k\n"
            f"Cload IF_P IF_N 2p\n"
            f"{dut_card(design)}")


PRELUDE = "pre_osdi osdi/psp103.osdi\npre_osdi osdi/r3_cmc.osdi\n"
WRDATA = "set wr_singlescale\nset numdgt=12\n"
CURRENT_LETS = "let isupply = -i(vsupply)\nlet ienable = -i(venable)\n"


def enabled_voltage(point, design):
    return point.vdd_v if design.fixed_enable_v is None else design.fixed_enable_v


def op_deck(point, design, *, enabled=True, title=None):
    probes, _ = op_probes(design)
    enable_v = enabled_voltage(point, design) if enabled else 0.0
    unit = point_id(point) if enabled else f"off_{point_id(point)}"
    return (f"* SG13G2 mixer DC operating point: {title or unit} (simulated; {design.name} circuit)\n"
            f"* {MOS_SECTIONS[point.mos]} / {HBT_SECTIONS[point.mos]} / {RES_SECTIONS[point.mos]} / "
            f"{CAP_SECTIONS[point.mos]}, {point.temp_c} C, VDD {point.vdd_v:.2f} V, "
            f"{design.enable_port} {enable_v:g} V, LO common mode {lo_common_mode_v(point.vdd_v):.2f} V undriven\n"
            f"{corner_libs(point)}"
            f".include mixer.spice\n"
            f"{fixture(point, design, f'Venable {design.enable_port} 0 {enable_v:g}')}"
            f".control\n{PRELUDE}op\n{CURRENT_LETS}{WRDATA}wrdata out/{unit}.dat {' '.join(probes)}\nquit\n.endc\n.end\n"), unit


def saved_parameters(probes):
    """Every device parameter (``@dev[param]``) the probes read, each once.

    ``tran`` keeps a history only for what is saved before it: an unsaved device
    parameter reads its final value in every row, which looks settled from 50 ps on.
    """
    return list(dict.fromkeys(ref for probe in probes for ref in re.findall(r"@[\w.]+\[\w+\]", probe)))


def ramp_deck(point, design):
    """The fallback of one operating point whose Newton ``op`` does not converge: a supply ramp.

    Every source ramps from zero to its value over ``RAMP_S``; the operating point is the
    state at ``RAMP_TSTOP_S``, read from the last row with the same columns as the ``op``.
    The deck runs no ``op``: with every source at zero the ``uic`` state is the circuit's,
    and a Newton ``op`` that does not converge is what this deck replaces.
    """
    text, unit = op_deck(point, design)
    probes, _ = op_probes(design)
    enable_v = enabled_voltage(point, design)
    ramp = f"PWL(0 0 {RAMP_S:g} {{v}})"
    text = (text.replace(f"Vsupply VDD 0 {point.vdd_v:.2f}", f"Vsupply VDD 0 {ramp.format(v=f'{point.vdd_v:.2f}')}")
                .replace(f"Vlo locm 0 {lo_common_mode_v(point.vdd_v):.2f}",
                         f"Vlo locm 0 {ramp.format(v=f'{lo_common_mode_v(point.vdd_v):.2f}')}")
                .replace(f"Venable {design.enable_port} 0 {enable_v:g}",
                         f"Venable {design.enable_port} 0 {ramp.format(v=f'{enable_v:g}')}")
                .replace(f"op\n{CURRENT_LETS}{WRDATA}wrdata out/{unit}.dat",
                         f"{WRDATA}save all {' '.join(saved_parameters(probes))}\n"
                         f"tran {RAMP_TSTEP_S:g} {RAMP_TSTOP_S:g} uic\n{CURRENT_LETS}wrdata out/{unit}.dat")
                .replace(f"* SG13G2 mixer DC operating point: {unit}",
                         f"* SG13G2 mixer DC operating point by supply ramp (op did not converge): {unit}"))
    fallback_id = ramp_id(unit)
    text = text.replace(f"out/{unit}.dat", f"out/{fallback_id}.dat")
    return text, fallback_id


def ramp_id(unit):
    return f"ramp_{unit}"


def startup_deck(point, design, *, with_startup):
    """Enable stepping 0 V -> VDD at ``STARTUP_EN_STEP_S`` from the disabled (zero-current) state.

    No ``op`` is run: with ``uic`` every node starts at zero and the circuit settles into its
    disabled state (enable 0 V) before the step; the ``before_step`` reading is the sample at
    the step time. The Newton ``op`` of the disabled state does not converge on every engine.
    """
    unit = startup_id(point, with_startup)
    netlist = "mixer.spice" if with_startup else "mixer-nostartup.spice"
    names_ = ports(design)
    # PSP's ``ide`` is not a live transient vector: the trace carries the bias's own outputs
    # (both gate nodes), the tail node, the IF pins and the supply current.
    probes = [voltage("ng_tail", names_), voltage("pg", names_), voltage("tail", names_),
              "v(IF_P)", "v(IF_N)", "isupply"]
    labels = ["ng_tail", "pg", "tail", "IF_P", "IF_N", "isupply"]
    step = f"PWL(0 0 {STARTUP_EN_STEP_S:g} 0 {STARTUP_EN_STEP_S * 1.001:g} {point.vdd_v:.2f})"
    deck = (f"* SG13G2 mixer start-up: {unit} (simulated; {design.name} circuit{' without' if not with_startup else ' with'} its start-up path)\n"
            f"* {MOS_SECTIONS[point.mos]} / {HBT_SECTIONS[point.mos]} / {RES_SECTIONS[point.mos]} / "
            f"{CAP_SECTIONS[point.mos]}, {point.temp_c} C, VDD {point.vdd_v:.2f} V; {design.enable_port} steps 0 V -> VDD at "
            f"{STARTUP_EN_STEP_S * 1e6:g} us from the disabled state (uic: every node at zero, the sources at their value)\n"
            f"{corner_libs(point)}"
            f".include {netlist}\n"
            f"{fixture(point, design, f'Venable {design.enable_port} 0 {step}')}"
            f".control\n{PRELUDE}{WRDATA}tran {STARTUP_TSTEP_S:g} {STARTUP_TSTOP_S:g} uic\n{CURRENT_LETS}"
            f"wrdata out/{unit}.dat {' '.join(probes)}\nquit\n.endc\n.end\n")
    return deck, unit, labels


def without_startup(netlist_text):
    """The netlist minus every start-up instance (``Xsu_*``) and its comment, for the no-start-up control."""
    lines = netlist_text.splitlines()
    kept = [line for line in lines if not line.startswith("Xsu_")
            and not (line.startswith("*") and ("Xsu_" in line or "tart-up path" in line))]
    removed = len(lines) - len(kept) - sum(1 for line in lines if line.startswith("*") and ("Xsu_" in line or "tart-up path" in line))
    if removed == 0:
        raise SystemExit("design/mixer.spice names no start-up instance (Xsu_*): cannot build the control")
    return "\n".join(kept) + "\n", removed


def pinned_major():
    with open(TOOLCHAIN, encoding="utf-8") as fh:
        return str(json.load(fh)["ngspice"]["major"])


def pinned_inputs(stage):
    """The pinned model libraries and OSDI binaries beside the decks, after checking both pins."""
    with open(PDK_ARTIFACT, encoding="utf-8") as fh:
        artifact = json.load(fh)
    with open(TOOLCHAIN, encoding="utf-8") as fh:
        tool = json.load(fh)
    pdk_root = os.environ.get("PDK_ROOT")
    if not pdk_root:
        raise SystemExit("set PDK_ROOT to the directory containing ihp-sg13g2/")
    hashes = {**artifact["files"], **artifact["profiles"]["mixer"]["files"]}
    os.makedirs(os.path.join(stage, "models"), exist_ok=True)
    staged = []
    for rel, digest in hashes.items():
        src = os.path.join(pdk_root, artifact["install_subtree"], rel)
        if not os.path.isfile(src) or sha256(src) != digest:
            raise SystemExit(f"missing or mismatched PDK model file: {src}")
        dst = os.path.join(stage, "models", os.path.basename(rel))
        shutil.copyfile(src, dst)
        staged.append({"name": f"models/{os.path.basename(rel)}", "kind": "library", "sha256": digest})
    os.makedirs(os.path.join(stage, "osdi"), exist_ok=True)
    for name, digest in tool["mixer_osdi"]["files"].items():
        src = os.path.join(OSDI_DIR, name)
        if not os.path.isfile(src) or sha256(src) != digest:
            raise SystemExit(f"missing or mismatched OSDI artifact: {src}")
        shutil.copyfile(src, os.path.join(stage, "osdi", name))
        staged.append({"name": f"osdi/{name}", "kind": "osdi", "sha256": digest})
    return {"pdk": artifact["upstream"], "ngspice_major": tool["ngspice"]["major"], "files": staged}


def render(args):
    design = dut(args.dut)
    stage = args.stage
    if os.path.exists(stage):
        raise SystemExit(f"{stage} exists: a stage is rendered once (give a new directory)")
    os.makedirs(stage)
    pins = pinned_inputs(stage)
    with open(design.netlist_path, encoding="ascii") as fh:
        netlist_text = fh.read()
    shutil.copyfile(design.netlist_path, os.path.join(stage, "mixer.spice"))
    decks = []
    for point in points():
        text, unit = op_deck(point, design)
        decks.append((unit, text, OP_TIMEOUT_S))
        # The fallback of the same point, run in the same job: its supply-ramp deck.
        text, fid = ramp_deck(point, design)
        decks.append((fid, text, RAMP_TIMEOUT_S))
    nominal = NOMINAL
    text, unit = op_deck(nominal, design, enabled=False, title="disabled, typical corner")
    decks.append((unit, text, OP_TIMEOUT_S))
    startup = []
    if design.startup:
        control, removed = without_startup(netlist_text)
        with open(os.path.join(stage, "mixer-nostartup.spice"), "w", encoding="ascii") as fh:
            fh.write(control)
        for point in startup_points():
            for with_startup in (True, False):
                text, unit, labels = startup_deck(point, design, with_startup=with_startup)
                decks.append((unit, text, STARTUP_TIMEOUT_S))
                startup.append({"id": unit, "point": point_id(point), "with_startup": with_startup,
                                "temp_c": point.temp_c, "vdd_v": point.vdd_v, "columns": ["scale"] + labels})
        startup_control = {"removed_instances": removed,
                           "sha256": "sha256:" + hashlib.sha256(control.encode("ascii")).hexdigest()}
    else:
        startup_control = None
    request = {
        "_comment": f"sg13g2-mixer {BENCH}: DC operating points of the {design.name} circuit over the PVT corner box "
                    "(issue #273). Pre-composed decks; the pinned model libraries and OSDI binaries are shipped beside them.",
        "backend": "batch",
        "engine": "ngspice",
        "engine_version": args.engine_version,
        "models": {"pdk": PDK_VARIANT},
        "decks": [{"id": unit, "deck": f"{unit}.cir", "outputs": [f"out/{unit}.dat"], "timeout_s": timeout}
                  for unit, _, timeout in decks],
        "options": {"max_workers": 8, "timeout_s": OP_TIMEOUT_S},
    }
    for unit, text, _ in decks:
        with open(os.path.join(stage, f"{unit}.cir"), "w", encoding="ascii") as fh:
            fh.write(text)
    with open(os.path.join(stage, "request.json"), "w", encoding="utf-8") as fh:
        json.dump(request, fh, indent=1)
        fh.write("\n")
    probes, labels = op_probes(design)
    manifest = {
        "schema": 2, "bench": BENCH, "kind": "simulated", "dut": design.name,
        "deck_sha256": {unit: hashlib.sha256(text.encode("ascii")).hexdigest() for unit, text, _ in decks},
        "netlist": {"path": os.path.relpath(design.netlist_path, ROOT).replace(os.sep, "/"),
                    "sha256": "sha256:" + hashlib.sha256(netlist_text.encode("ascii")).hexdigest()},
        "enable": {"port": design.enable_port, "on_v": design.fixed_enable_v,
                   "on_rule": "point VDD" if design.fixed_enable_v is None else "fixed voltage"},
        "op_columns": ["scale"] + labels, "op_points": [point_id(p) for p in points()] + [f"off_{point_id(nominal)}"],
        "fallback": "a supply-ramp deck per point (ramp_<id>), read only where the Newton op is non-finite or times out",
        "startup": startup, "startup_control": startup_control, "pins": pins,
        "engine_version": args.engine_version, "pinned_ngspice_major": pinned_major(),
        "crosscheck_points": [point_id(p) for p in CROSSCHECK_POINTS],
        "corner_box": {"mos": MOS_SECTIONS, "hbt": HBT_SECTIONS, "res": RES_SECTIONS, "cap": CAP_SECTIONS,
                       "temperatures_c": list(TEMPERATURES_C), "supplies_v": list(SUPPLIES_V)},
        "lo_common_mode_rule": LO_CM_RULE,
        "command": f"klt sim <stage>/request.json -o <stage>/out --wait-for-capacity {WAIT_FOR_CAPACITY_S} --format json > <stage>/report.json",
        "date": runner.record_date(),
    }
    with open(os.path.join(stage, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1)
        fh.write("\n")
    print(f"rendered {len(decks)} decks into {stage}")
    return 0


def hbt_report(design, values):
    hbts, flags = {}, []
    for hbt in design.hbts:
        vce, vbe, density = values[f"vce_{hbt.name}"], values[f"vbe_{hbt.name}"], values[f"icnx_{hbt.name}"]
        gm, gmu = values[f"gm_{hbt.name}"], values[f"gmu_{hbt.name}"]
        entry = {"nx": hbt.nx, "vce_v": vce, "vbe_v": vbe, "ic_nx_a": density}
        faults = []
        if not (MODEL_WINDOW["vce_v"][0] <= vce <= MODEL_WINDOW["vce_v"][1]
                and MODEL_WINDOW["vbe_v"][0] <= vbe <= MODEL_WINDOW["vbe_v"][1]
                and density < MODEL_WINDOW["ic_nx_max_a"] and MODEL_WINDOW["nx"][0] <= hbt.nx <= MODEL_WINDOW["nx"][1]):
            faults.append("outside model validity")
        if vce > VCE_RELIABILITY_V:
            faults.append(f"above Vce reliability limit ({vce:.3f} V > 1.6 V)")
        entry["faults"] = faults
        entry["gbc_over_gm"] = gmu / gm if gm > 0 else None
        hbts[hbt.name] = entry
        flags.extend(f"{hbt.name}: {fault}" for fault in faults)
    return hbts, flags


def mos_report(design, values):
    mos = {}
    for device in design.moss:
        vds, vdss, current = values[f"vds_{device.name}"], values[f"vdss_{device.name}"], values[f"id_{device.name}"]
        mos[device.name] = {"instance": device.instance, "model": device.model,
                            "vds_v": vds, "vdss_v": vdss, "id_a": current, "margin_v": vds - vdss,
                            "saturated": vds > vdss}
    return mos


def op_record(unit, point, design, values, *, enabled=True):
    mos = mos_report(design, values)
    hbts, hbt_flags = hbt_report(design, values)
    smallest = min(mos.items(), key=lambda item: item[1]["margin_v"])
    failures = []
    if enabled:
        for name in ("tail", "bleed_p", "bleed_n"):
            if not mos[name]["saturated"] or abs(mos[name]["id_a"]) <= 0:
                failures.append(f"{name} lacks saturation headroom or drain current")
        gm_currents = [hbts[name]["ic_nx_a"] * hbts[name]["nx"] for name in ("gm_p", "gm_n")]
        if max(gm_currents) - min(gm_currents) > 0.01 * max(gm_currents):
            failures.append("RF leg currents differ by more than 1%")
        if abs(values["IF_P"] - values["IF_N"]) > 0.001:
            failures.append("differential IF offset exceeds 1 mV")
    return {
        "id": unit, "mos": point.mos, "sections": {"hbt": HBT_SECTIONS[point.mos], "mos": MOS_SECTIONS[point.mos],
                                                    "res": RES_SECTIONS[point.mos], "cap": CAP_SECTIONS[point.mos]},
        "temp_c": point.temp_c, "vdd_v": point.vdd_v, "lo_common_mode_v": lo_common_mode_v(point.vdd_v),
        "enable_v": values["enable"], "enabled": enabled,
        "tail": {"id_a": mos["tail"]["id_a"], "vds_v": mos["tail"]["vds_v"], "vdss_v": mos["tail"]["vdss_v"],
                 "margin_v": mos["tail"]["margin_v"]},
        "bleed_p": {"id_a": mos["bleed_p"]["id_a"], "vsd_v": mos["bleed_p"]["vds_v"], "vdss_v": mos["bleed_p"]["vdss_v"],
                    "margin_v": mos["bleed_p"]["margin_v"]},
        "bleed_n": {"id_a": mos["bleed_n"]["id_a"], "vsd_v": mos["bleed_n"]["vds_v"], "vdss_v": mos["bleed_n"]["vdss_v"],
                    "margin_v": mos["bleed_n"]["margin_v"]},
        "smallest_mos_margin": {"device": smallest[0], "instance": smallest[1]["instance"],
                                "margin_v": smallest[1]["margin_v"]},
        "devices": mos, "hbt": hbts, "hbt_flags": hbt_flags,
        "if_p_v": values["IF_P"], "if_n_v": values["IF_N"], "tail_node_v": values["tail"],
        "bias_nodes": {node: values[node] for node in design.extra},
        "supply_current_a": values["isupply"], "enable_current_a": values["ienable"],
        # The external logic driver also supplies the on-chip level dividers.
        "power_w": point.vdd_v * values["isupply"] + values["enable"] * values["ienable"],
        "model_window": {key: list(value) if isinstance(value, tuple) else value for key, value in MODEL_WINDOW.items()},
        "vce_reliability_limit_v": VCE_RELIABILITY_V, "failures": failures,
    }


def startup_record(entry, rows, op, source):
    """Whether the enable step brought the core to its operating point; the whole trace is summarised."""
    cols = entry["columns"]
    wanted = {name: index for index, name in enumerate(cols)}
    final = rows[-1] if rows else None
    out = {"id": entry["id"], "point": entry["point"], "with_startup": entry["with_startup"],
           "temp_c": entry["temp_c"], "vdd_v": entry["vdd_v"], "enable_step_s": STARTUP_EN_STEP_S,
           "tstop_s": final[0] if final else None, "samples": len(rows), "tolerance": STARTUP_TOLERANCE,
           "source": source}
    if not complete_trace(rows, STARTUP_TSTEP_S, STARTUP_TSTOP_S):
        return {**out, "started": None, "reason": "no complete start-up trace"}

    def read(row, key):
        return row[wanted[key]]

    # The PWL source is still low at the edge. A later sample may already be conducting.
    edge_index = bisect_right(rows, STARTUP_EN_STEP_S, key=lambda row: row[0]) - 1
    before = rows[edge_index]
    out["before_step"] = {"ng_tail_v": read(before, "ng_tail"), "pg_v": read(before, "pg"),
                          "supply_current_a": read(before, "isupply")}
    out["final"] = {"ng_tail_v": read(final, "ng_tail"), "pg_v": read(final, "pg"), "tail_node_v": read(final, "tail"),
                    "if_p_v": read(final, "IF_P"), "if_n_v": read(final, "IF_N"), "supply_current_a": read(final, "isupply")}
    if (abs(read(before, "ng_tail")) > STARTUP_VOLTAGE_TOLERANCE_V
            or abs(read(before, "pg") - entry["vdd_v"]) > STARTUP_VOLTAGE_TOLERANCE_V):
        return {**out, "started": None, "reason": "bias gates were not disabled before enable"}

    if (not op or not op["enabled"] or not math.isclose(op["enable_v"], entry["vdd_v"], abs_tol=1e-6)
            or op["supply_current_a"] <= 0
            or any(op[name]["id_a"] <= STARTUP_MIN_BRANCH_CURRENT_A for name in ("tail", "bleed_p", "bleed_n"))
            or op["bias_nodes"]["ng_tail"] <= STARTUP_VOLTAGE_TOLERANCE_V
            or entry["vdd_v"] - op["bias_nodes"]["pg"] <= STARTUP_VOLTAGE_TOLERANCE_V):
        return {**out, "started": None, "reason": "no conducting enabled reference at this corner"}
    out["op_point"] = {"ng_tail_v": op["bias_nodes"]["ng_tail"], "pg_v": op["bias_nodes"]["pg"],
                       "tail_id_a": op["tail"]["id_a"], "bleed_p_id_a": op["bleed_p"]["id_a"],
                       "bleed_n_id_a": op["bleed_n"]["id_a"], "supply_current_a": op["supply_current_a"]}
    errors = {name: abs(read(final, name) - out["op_point"][f"{name}_v"]) for name in ("ng_tail", "pg")}
    current_error = abs(read(final, "isupply") - op["supply_current_a"]) / abs(op["supply_current_a"])
    out["gate_voltage_error_v"] = errors
    out["supply_current_relative_error"] = current_error
    out["tolerances"] = {"gate_voltage_v": STARTUP_VOLTAGE_TOLERANCE_V, "supply_current": STARTUP_TOLERANCE}
    out["started"] = (max(errors.values()) <= STARTUP_VOLTAGE_TOLERANCE_V
                      and current_error <= STARTUP_TOLERANCE)
    out["trace"] = [{"t_s": row[0], **{name: row[wanted[name]] for name in ("ng_tail", "pg", "tail", "IF_P", "IF_N", "isupply")}}
                    for row in rows[::max(1, len(rows) // 200)] + [rows[-1]]]
    return out


def parse_point_id(point_id_):
    mos, temp, millivolt = point_id_.split("_")
    return Point(mos, int(temp.rstrip("c")), int(millivolt.rstrip("mv")) / 1000.0)


def fallback(args):
    """Render the supply-ramp decks of the listed points into the rendered stage, as ``request-fallback.json``."""
    stage = args.stage
    with open(os.path.join(stage, "manifest.json"), encoding="utf-8") as fh:
        manifest = json.load(fh)
    with open(os.path.join(stage, "request.json"), encoding="utf-8") as fh:
        request = json.load(fh)
    verify_stage(manifest, stage)
    by_id = {d["id"]: d for d in request["decks"]}
    decks = []
    for pid in args.points.split(","):
        fid = ramp_id(pid)
        if fid not in by_id:
            raise SystemExit(f"{fid} is not a deck of {stage}")
        decks.append(by_id[fid])
    request["decks"] = decks
    with open(os.path.join(stage, "request-fallback.json"), "w", encoding="utf-8") as fh:
        json.dump(request, fh, indent=1)
        fh.write("\n")
    print(f"rendered {len(decks)} supply-ramp decks into {stage}; run: klt sim {stage}/request-fallback.json "
          f"-o {stage}/out-fallback --wait-for-capacity {WAIT_FOR_CAPACITY_S} --format json > {stage}/report-fallback.json")
    return 0


def followup(args):
    """A second request from a rendered stage: the named decks again (``request-<tag>.json``).

    Used when a first job lost decks to a timeout on the fleet's engine: the op decks of the
    lost points at a longer timeout, their supply-ramp fallbacks, and the start-up decks.
    """
    stage, tag = args.stage, args.tag
    with open(os.path.join(stage, "manifest.json"), encoding="utf-8") as fh:
        manifest = json.load(fh)
    with open(os.path.join(stage, "request.json"), encoding="utf-8") as fh:
        request = json.load(fh)
    verify_stage(manifest, stage)
    by_id = {d["id"]: d for d in request["decks"]}
    decks = []
    for did in args.decks.split(","):
        if did not in by_id:
            raise SystemExit(f"{did} is not a deck of {stage}")
        decks.append(dict(by_id[did]))
    if args.timeout_s:
        for deck in decks:
            deck["timeout_s"] = args.timeout_s
    request["decks"] = decks
    path = os.path.join(stage, f"request-{tag}.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(request, fh, indent=1)
        fh.write("\n")
    print(f"rendered {len(decks)} decks into {stage}/{os.path.basename(path)}; run: klt sim {path} "
          f"-o {stage}/out-{tag} --wait-for-capacity {WAIT_FOR_CAPACITY_S} --format json > {stage}/report-{tag}.json")
    return 0


def complete_trace(rows, step, stop):
    return (len(rows) >= 2 and 0 <= rows[0][0] <= step
            and math.isclose(rows[-1][0], stop, rel_tol=1e-9)
            and all(0 < b[0] - a[0] <= step * (1 + 1e-6) for a, b in zip(rows, rows[1:])))


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def staged_digests(manifest):
    """Stage-relative name to SHA-256 of every included circuit and pinned dependency."""
    expected = {"mixer.spice": manifest["netlist"]["sha256"]}
    if manifest["startup_control"]:
        expected["mixer-nostartup.spice"] = manifest["startup_control"]["sha256"]
    expected.update({entry["name"]: entry["sha256"] for entry in manifest["pins"].get("files", [])})
    return {name: digest.removeprefix("sha256:") for name, digest in expected.items()}


def unit_netlist(unit_id):
    """The one circuit file a deck may include: only the no-start-up control reads the stripped copy."""
    return "mixer-nostartup.spice" if unit_id.startswith("sunone_") else "mixer.spice"


def verify_request(path, decks, report=None):
    """Check the full render request, or a run's request for a subset of those decks."""
    request = load_json(path)
    rows = request["decks"]
    ids = {row["id"] for row in rows}
    if (not ids or len(ids) != len(rows) or not ids.issubset(decks)
            or (report is None and ids != set(decks))
            or any(row["deck"] != f"{row['id']}.cir" or row["outputs"] != [f"out/{row['id']}.dat"]
                   for row in rows)):
        raise SystemExit(f"{path}: request deck IDs, paths or outputs differ from the rendered stage")
    if report is not None:
        env = report["environment"]
        expected = {"backend": report["backend"], "engine": env["engine"], "engine_version": env["engine_version"]}
        if (any(str(request[key]) != str(value) for key, value in expected.items() if key in request)
                or any(unit["id"] not in ids for unit in report["units"])):
            raise SystemExit(f"{path}: request does not match the reported backend, engine or units")


def verify_stage(manifest, stage):
    """Refuse a stage whose files are not the ones a record would name by the manifest's hashes."""
    expected = staged_digests(manifest)
    for name, digest in expected.items():
        path = os.path.join(stage, name)
        if not os.path.isfile(path) or sha256(path) != digest:
            raise SystemExit(f"{stage}: staged {name} is missing or does not match the manifest sha256")
    decks = manifest.get("deck_sha256")
    if not decks:
        raise SystemExit(f"{stage}: no render-time deck hashes; render a fresh stage")
    verify_request(os.path.join(stage, "request.json"), decks)
    for unit, digest in decks.items():
        path = os.path.join(stage, f"{unit}.cir")
        if not os.path.isfile(path) or sha256(path) != digest:
            raise SystemExit(f"{stage}: {unit}.cir does not match its render-time deck_sha256")
        with open(path, encoding="ascii") as fh:
            includes = [fields[1:] for line in fh if (fields := line.split())
                        and fields[0].lower() in (".inc", ".include")]
        if includes != [[unit_netlist(unit)]]:
            raise SystemExit(f"{stage}: {unit}.cir must include only {unit_netlist(unit)}")
    return expected


Run = namedtuple("Run", "report outdir name report_sha256")


def report_suffix(name):
    """The shared suffix of report[-TAG].json, request[-TAG].json and out[-TAG]."""
    match = re.fullmatch(r"report(-.+)?\.json", name)
    if not match:
        raise SystemExit(f"no default output directory for {name}: parse requires --outdir")
    return match.group(1) or ""


class RunCollection:
    """Read one stage's reports, tracking the physical outputs used for this comparison."""

    def __init__(self, stage, manifest):
        self.stage = stage
        self.expected = verify_stage(manifest, stage)
        self.decks = manifest["deck_sha256"]
        self.output_dirs = set()
        self.output_files = {}

    def load_runs(self, report_paths, *, backend, version, output_dirs=None):
        paths = report_paths.split(",")
        if output_dirs is not None:
            dirs = output_dirs.split(",")
            if len(paths) != len(dirs):
                raise SystemExit("--outdir must supply one directory per --report path")
        else:
            dirs = [os.path.join(self.stage, "out" + report_suffix(os.path.basename(path))) for path in paths]
        runs = []
        for path, outdir in zip(paths, dirs):
            name = os.path.basename(path)
            with open(path, "rb") as fh:
                payload = fh.read()
            report = json.loads(payload)
            if report.get("backend") != backend:
                raise SystemExit(f"{name}: expected {backend} backend, found {report.get('backend')}")
            env = report.get("environment", {})
            if env.get("engine") != "ngspice" or str(env.get("engine_version")) != str(version):
                raise SystemExit(f"{name}: expected ngspice {version} for {backend} run")
            root = os.path.realpath(outdir)
            if root in self.output_dirs:
                raise SystemExit(f"{name}: reused output directory {outdir}")
            self.output_dirs.add(root)
            runs.append(Run(report, outdir, name, hashlib.sha256(payload).hexdigest()))
        return runs

    def unit_rows(self, units, unit_id, columns):
        """Read only the output from the selected report's successful attempt."""
        if unit_id not in units:
            return [], None
        unit, run = units[unit_id]
        output = f"out/{unit_id}.dat"
        if (unit.get("status") != "pass" or unit.get("timed_out")
                or unit.get("exit_code", 0) != 0
                or output not in unit.get("outputs", [])):
            return [], None
        deck_name = f"{unit_id}.cir"
        deck_path = os.path.join(self.stage, deck_name)
        if (unit.get("deck") != deck_name or unit_id not in self.decks
                or unit.get("deck_sha256") != self.decks[unit_id] or not os.path.isfile(deck_path)
                or sha256(deck_path) != self.decks[unit_id]):
            raise SystemExit(f"{run.name}: {unit_id} deck_sha256 does not match staged {deck_name}")

        unit_dir = os.path.join(run.outdir, unit_id)
        collected_deck = os.path.join(unit_dir, deck_name)
        if os.path.isfile(collected_deck) and sha256(collected_deck) != unit["deck_sha256"]:
            raise SystemExit(f"{run.name}: {unit_id} deck_sha256 does not match collected {deck_name}")
        label = f"{run.name}: {unit_id}"
        version = str(run.report["environment"]["engine_version"])
        if str(unit.get("engine_version")) != version:
            raise SystemExit(f"{label} unit engine_version differs from report")
        completion = self.check_run_inputs(unit, unit_id, unit_dir, label)
        path = os.path.join(unit_dir, output)
        try:
            payload = self.read_output(path, run.name)
            digest = hashlib.sha256(payload).hexdigest()
            expected = (unit.get("output_sha256") or {}).get(output)
            if not expected:
                raise SystemExit(f"{label} reports no output digest binding {output} to this run")
            if digest != expected:
                return [], None
            recorded = (completion.get("output_sha256") or {}).get(output)
            if recorded and digest != recorded:
                raise SystemExit(f"{run.name}: {unit_id} {output} does not match the digest in its unit.json")
            rows = [[float(token) for token in line.split()] for line in payload.splitlines() if line.strip()]
        except (OSError, ValueError, EOFError, zlib.error):
            return [], None
        if not all(len(row) == columns and all(map(math.isfinite, row)) for row in rows):
            return [], None
        return rows, {"report": run.name, "report_sha256": run.report_sha256, "unit": unit_id,
                      "deck_sha256": unit["deck_sha256"], "output_sha256": digest}

    def read_output(self, path, run_name):
        """The bytes of one collected output; an archive may keep a large trace as ``<path>.gz``.

        The digest is taken over the decompressed bytes, so the record names the same
        ``output_sha256`` as the report whether the file is stored plain or gzipped.
        """
        gzipped = not os.path.isfile(path) and os.path.isfile(path + ".gz")
        with open(path + ".gz" if gzipped else path, "rb") as fh:
            stat = os.fstat(fh.fileno())
            file_id = (stat.st_dev, stat.st_ino)
            if file_id in self.output_files:
                raise SystemExit(f"{run_name}: {path} reuses an output from {self.output_files[file_id]}")
            self.output_files[file_id] = run_name
            payload = fh.read()
        return gzip.decompress(payload) if gzipped else payload

    def check_run_inputs(self, unit, unit_id, unit_dir, label):
        """Require proof of which files the unit's deck included; return its ``unit.json`` (or ``{}``).

        The report row's ``include_sha256`` and ``unit.json``'s ``key.includes`` are each
        held to the exact set: the unit's circuit, the models and OSDI, by name and digest.
        A batch row may carry ``include_sha256: null``, but a unit with neither is refused.
        """
        netlist = unit_netlist(unit_id)
        others = {"mixer.spice", "mixer-nostartup.spice"} - {netlist}
        wanted = {name: digest for name, digest in self.expected.items() if name not in others}
        record = os.path.join(unit_dir, "unit.json")
        completion = load_json(record) if os.path.isfile(record) else None
        key = completion.get("key", {}) if completion is not None else {}
        for name, digest in self.expected.items():
            copy = os.path.join(unit_dir, name)
            if os.path.isfile(copy) and sha256(copy) != digest:
                raise SystemExit(f"{label} collected {name} does not match the manifest sha256")
        for reported in (unit.get("input_sha256"), key.get("inputs")):
            for name, digest in (reported or {}).items():
                if self.expected.get(name, digest) != digest:
                    raise SystemExit(f"{label} reported digest of {name} does not match the manifest sha256")
        includes = [found for found in (unit.get("include_sha256"), key.get("includes")) if found]
        if not includes:
            raise SystemExit(f"{label} reports no include digests: the circuit it ran is unverified")
        for found in includes:
            differing = sorted(name for name in {*found, *wanted} if found.get(name) != wanted.get(name))
            if differing:
                raise SystemExit(f"{label} included files do not match the manifest: {', '.join(differing)}")
        if completion is not None:
            result = completion.get("result", {})
            version = str(unit["engine_version"])
            if (str(key.get("engine_version")) != version or key.get("engine") != "ngspice"
                    or str(result.get("engine_version")) != version):
                raise SystemExit(f"{label} unit.json engine differs from report")
            fields = ("id", "deck", "deck_sha256", "status", "exit_code", "timed_out", "duration_s", "outputs")
            if (key.get("deck_sha256") != unit["deck_sha256"]
                    or any(field not in result or result[field] != unit.get(field) for field in fields)):
                raise SystemExit(f"{label} unit.json result differs from the reported run")
        return completion or {}

    def collect(self, manifest, runs, *, op_ids=None):
        """Assemble one grid, or just the requested independent cross-check points."""
        design = dut(manifest["dut"])
        labels = manifest["op_columns"][1:]
        units = {}
        for run in runs:
            # Follow-ups can replace a unit, but only with their own collected output.
            units.update({unit["id"]: (unit, run) for unit in run.report.get("units", [])})
        ids = manifest["op_points"] if op_ids is None else op_ids
        rows, missing = {}, []
        for unit_id in ids:
            enabled = not unit_id.startswith("off_")
            point = parse_point_id(unit_id.removeprefix("off_"))
            data, source = self.unit_rows(units, unit_id, len(labels) + 1)
            if len(data) == 1:
                values = dict(zip(labels, data[0][1:]))
                expected = enabled_voltage(point, design) if enabled else 0.0
                if math.isclose(values["enable"], expected, abs_tol=1e-6):
                    rows[unit_id] = op_record(unit_id, point, design, values, enabled=enabled)
                    rows[unit_id]["source"] = source
                    continue
            ramped = self.ramp_result(units, point, design, labels) if enabled and op_ids is None else None
            if ramped is not None:
                rows[unit_id] = ramped
                continue
            unit = units[unit_id][0] if unit_id in units else {}
            missing.append({"id": unit_id, "status": unit.get("status", "not in report"),
                            "diagnostics": unit.get("diagnostics"),
                            "note": "no valid Newton operating point or settled supply-ramp fallback" if op_ids is None
                            else "no valid Newton operating point in the local run"})
        return rows, missing, units

    def ramp_result(self, units, point, design, labels):
        """Use a complete ramp only when the final state is settled."""
        pid = point_id(point)
        fid = ramp_id(pid)
        rows, source = self.unit_rows(units, fid, len(labels) + 1)
        if not complete_trace(rows, RAMP_TSTEP_S, RAMP_TSTOP_S):
            return None
        last = rows[-1]
        # In a transient, ``gmu`` is not the DC conductance: it reads 2 uS where ``op`` gives 29 pS
        # and jumps with the time step. It is neither graded here nor published.
        graded = [i for i, label in enumerate(labels, 1) if not label.startswith("gmu_")]
        # Include the sample at or just before the start of the final 10 us.
        start = bisect_right(rows, RAMP_TSTOP_S - RAMP_SETTLE_WINDOW_S, key=lambda row: row[0]) - 1
        if not all(math.isclose(row[i], last[i], rel_tol=1e-3, abs_tol=1e-9)
                   for row in rows[start:] for i in graded):
            return None
        values = dict(zip(labels, last[1:]))
        if not math.isclose(values["enable"], enabled_voltage(point, design), abs_tol=1e-6):
            return None
        record = op_record(pid, point, design, values)
        for hbt in record["hbt"].values():
            hbt["gbc_over_gm"] = None
        record.update({"method": "supply-ramp transient (Newton op did not converge)", "deck": fid,
                       "settled": True, "settling_window_s": RAMP_SETTLE_WINDOW_S, "ramp_s": RAMP_S,
                       "tstop_s": last[0], "samples": len(rows), "source": source})
        return record


def write_json(path, record):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "x", encoding="utf-8") as fh:
        json.dump(record, fh, indent=1, allow_nan=False)
        fh.write("\n")


def stage_manifest(args):
    manifest = load_json(os.path.join(args.stage, "manifest.json"))
    if manifest["dut"] != args.dut:
        raise SystemExit(f"{args.stage} was rendered for {manifest['dut']}, expected {args.dut}")
    return manifest


def crosscheck(args):
    """Re-run exactly three operating points using the pinned engine."""
    stage = args.stage
    manifest = stage_manifest(args)
    request = load_json(os.path.join(stage, "request.json"))
    ids = manifest["crosscheck_points"]
    verify_stage(manifest, stage)
    binary = shutil.which(os.environ.get("NGSPICE", "ngspice"))
    if binary is None:
        raise SystemExit("ngspice executable not found; set NGSPICE or put the pinned binary on PATH")
    runner.require_pinned_ngspice(binary, BENCH)
    request.update({"backend": "local", "engine_version": pinned_major(),
                    "decks": [d for d in request["decks"] if d["id"] in ids],
                    "options": {"ngspice_binary": os.path.abspath(binary)}})
    path = os.path.join(stage, "request-crosscheck.json")
    report_path = os.path.join(stage, "report-crosscheck.json")
    outdir = os.path.join(stage, "out-crosscheck")
    write_json(path, request)
    # Older local KLT emits output digests only in unit.json. Collect from a
    # fresh directory of this invocation, before the report can be paired
    # with separately supplied output. Preserve KLT's raw stdout alongside it.
    os.mkdir(outdir)
    raw_path = os.path.join(stage, "klt-crosscheck.json")
    with open(raw_path, "x", encoding="utf-8") as out:
        proc = subprocess.run(["klt", "sim", path, "-o", outdir, "--backend", "local", "--format", "json"],
                              stdout=out, stderr=subprocess.PIPE, text=True)
    if proc.returncode:
        raise SystemExit(proc.stderr.strip() or f"klt sim crosscheck exited {proc.returncode}: see {raw_path}")
    report = load_json(raw_path)
    if report.get("backend") != "local":
        raise SystemExit(f"{raw_path}: expected a local cross-check")
    for unit in report["units"]:
        if unit["id"] not in ids:
            raise SystemExit(f"{raw_path}: unexpected unit {unit['id']}")
        output = f"out/{unit['id']}.dat"
        if output in unit.get("outputs", []) and not (unit.get("output_sha256") or {}).get(output):
            unit_dir = os.path.join(outdir, unit["id"])
            completion = load_json(os.path.join(unit_dir, "unit.json"))
            unit["output_sha256"] = {output: completion["output_sha256"][output]}
    report["local_collection"] = {"raw_report": os.path.basename(raw_path), "sha256": sha256(raw_path)}
    write_json(report_path, report)
    collection = RunCollection(stage, manifest)  # again: the files must still match after the run
    runs = collection.load_runs(report_path, backend="local", version=manifest["pinned_ngspice_major"])
    rows, missing, _ = collection.collect(manifest, runs, op_ids=ids)
    record = {"schema": 1, "bench": BENCH, "kind": "simulated", "dut": manifest["dut"],
              "netlist": manifest["netlist"], "pins": manifest["pins"],
              "environment": runs[0].report["environment"], "points": list(rows.values()),
              "missing_points": missing, "date": runner.record_date()}
    record_path = os.path.join(stage, "crosscheck.json")
    write_json(record_path, record)
    print(f"local cross-check: {len(rows)}/{len(ids)} points, {record_path}")
    return int(bool(missing))


def collect_record(stage, manifest, reports, output_dirs=None):
    """Derive the record from the staged evidence, both for parse and for archive verification."""
    collection = RunCollection(stage, manifest)
    runs = collection.load_runs(reports, backend="batch", version=manifest["engine_version"],
                                output_dirs=output_dirs)
    report = runs[-1].report
    rows, missing, units = collection.collect(manifest, runs)
    startup = []
    for entry in manifest["startup"]:
        unit_id = entry["id"]
        trace, source = collection.unit_rows(units, unit_id, len(entry["columns"]))
        item = startup_record(entry, trace, rows.get(entry["point"]), source)
        item["unit_status"] = units[unit_id][0].get("status") if unit_id in units else None
        startup.append(item)
    environment = report.get("environment", {})
    fleet = [{"report": run.name, "report_sha256": run.report_sha256,
              "job_id": (run.report["environment"].get("remote") or {}).get("job_id"),
              "status": run.report.get("status"), "units": run.report.get("unit_count")} for run in runs]
    return {
        "schema": 1, "bench": BENCH, "kind": "simulated", "issue": 273,
        "check": f"DC operating points of the {manifest['dut']} circuit over the PVT corner box (45 points)",
        "row_claim": "none: DC readings over the corner box; no row is claimed met",
        "dut": manifest["dut"], "netlist": manifest["netlist"], "enable": manifest["enable"],
        "corner_box": manifest["corner_box"], "lo_common_mode_rule": manifest["lo_common_mode_rule"],
        "model_window": {key: list(value) if isinstance(value, tuple) else value for key, value in MODEL_WINDOW.items()},
        "pins": manifest["pins"],
        "environment": {"engine": environment.get("engine"), "engine_version": environment.get("engine_version"),
                        "klt_version": environment.get("klt_version"), "max_workers": environment.get("max_workers"),
                        "remote": environment.get("remote"), "fleet_jobs": fleet},
        "points": [point for point in rows.values() if point["enabled"]],
        "disabled": rows.get(f"off_{point_id(NOMINAL)}"),
        "startup": startup, "startup_control": manifest["startup_control"],
        "engine_note": (f"The report lists ngspice {environment.get('engine_version')}. "
                        f"sim/toolchain.json pins {manifest['pinned_ngspice_major']}. "
                        "The pinned model libraries and OSDI binaries were shipped beside the decks."),
        "crosscheck": crosscheck_block(collection, rows, manifest),
        "missing_points": missing,
        "klt_report_status": report.get("status"), "klt_report_error": report.get("error"),
        "command": manifest["command"], "date": runner.record_date(),
    }


def parse(args):
    manifest = stage_manifest(args)
    record = collect_record(args.stage, manifest, args.report, args.outdir)
    path = args.record or os.path.join(HERE, "records", f"{datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H%M%S%fZ')}-{BENCH}-{manifest['dut']}.json")
    write_json(path, record)
    print(summary(record))
    print(f"record: {path}")
    comparison = record["crosscheck"] or {}
    return int(bool(record["missing_points"] or comparison.get("missing_local"))
               or any(item["started"] is None for item in record["startup"]))


def crosscheck_block(collection, rows, manifest):
    """Compare the requested fleet points to the separately collected pinned-engine points."""
    path = os.path.join(collection.stage, "report-crosscheck.json")
    if not os.path.isfile(path):
        return None
    ids = manifest["crosscheck_points"]
    runs = collection.load_runs(path, backend="local", version=manifest["pinned_ngspice_major"])
    local, missing, _ = collection.collect(manifest, runs, op_ids=ids)
    version = runs[0].report["environment"]["engine_version"]
    out = {"local_engine_version": version, "points": [], "missing_local": missing,
           "missing_grid": [pid for pid in ids if pid not in rows]}
    for pid, point in local.items():
        if pid not in rows:
            continue
        fleet = rows[pid]
        entry = {"id": pid, "grid_source": fleet["source"], "local_source": point["source"]}
        for key in ("tail", "bleed_p", "bleed_n"):
            a, b = fleet[key]["id_a"], point[key]["id_a"]
            entry[key] = {"fleet_a": a, "pinned_a": b, "relative": (a - b) / b if b else None}
        entry["smallest_margin_v"] = {"fleet": fleet["smallest_mos_margin"]["margin_v"],
                                      "pinned": point["smallest_mos_margin"]["margin_v"]}
        out["points"].append(entry)
    out["max_relative_current_difference"] = max(
        (abs(entry[key]["relative"]) for entry in out["points"] for key in ("tail", "bleed_p", "bleed_n")
         if entry[key]["relative"] is not None), default=None)
    return out


def summary(record):
    pts = record["points"]
    if not pts:
        return "no operating point collected"
    def rng(key, sub=None):
        vals = [p[key][sub] if sub else p[key] for p in pts]
        return f"{min(vals) * 1e3:.3f}-{max(vals) * 1e3:.3f} mA"
    worst = min(pts, key=lambda p: p["smallest_mos_margin"]["margin_v"])
    power = [p["power_w"] for p in pts]
    nominal = next((p for p in pts if p["mos"] == "tt" and p["temp_c"] == 27 and p["vdd_v"] == 1.80), None)
    line = (f"{BENCH} {record['dut']} (simulated, {len(pts)} points): tail {rng('tail', 'id_a')}, "
            f"bleed_p {rng('bleed_p', 'id_a')}, bleed_n {rng('bleed_n', 'id_a')}; "
            f"smallest MOS margin {worst['smallest_mos_margin']['margin_v'] * 1e3:.1f} mV at {worst['id']} "
            f"({worst['smallest_mos_margin']['device']}); power {min(power) * 1e3:.3f}-{max(power) * 1e3:.3f} mW")
    if nominal:
        line += (f"; nominal tail {nominal['tail']['id_a'] * 1e3:.3f} mA, bleeds "
                 f"{nominal['bleed_p']['id_a'] * 1e3:.3f}/{nominal['bleed_n']['id_a'] * 1e3:.3f} mA, "
                 f"{nominal['power_w'] * 1e3:.3f} mW")
    return line


def table(record):
    """The 45-point table of the issue's first acceptance criterion, as Markdown."""
    lines = [("| MOS set | T (°C) | VDD (V) | I_tail (mA) | I_bleed,p (mA) | I_bleed,n (mA) | Smallest MOS margin (mV) | "
              "I_supply (mA) | P (mW) | HBT flags | Failed DC checks | Method |"),
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|"]
    for p in record["points"]:
        flags = sorted({flag.split(": ", 1)[1].split(" (")[0] for flag in p["hbt_flags"]})
        failures = sorted({failure.split(" lacks")[0] + " headroom" if " lacks saturation" in failure
                           else "leg balance" if "leg currents" in failure else "IF offset" for failure in p["failures"]})
        margin = p["smallest_mos_margin"]
        lines.append(f"| {p['mos']} | {p['temp_c']} | {p['vdd_v']:.2f} | {p['tail']['id_a'] * 1e3:.3f} | "
                     f"{p['bleed_p']['id_a'] * 1e3:.3f} | {p['bleed_n']['id_a'] * 1e3:.3f} | "
                     f"{margin['margin_v'] * 1e3:.0f} ({margin['device']}) | {p['supply_current_a'] * 1e3:.3f} | "
                     f"{p['power_w'] * 1e3:.2f} | {'; '.join(flags) or '—'} | {'; '.join(failures) or '—'} | "
                     f"{'supply ramp' if p.get('method') else 'op'} |")
    return "\n".join(lines)


ARCHIVE_GZIP_BYTES = 1 << 20


def archive_name(name):
    """Record and manifest names must each be a single path component."""
    if not isinstance(name, str) or name in ("", ".", "..") or any(c in name for c in "/\\,\0"):
        raise SystemExit(f"invalid archive name: {name!r}")
    return name


def copy_run(stage, dest, name, decks):
    """Copy the named report and its matching request. Return the paired output directory."""
    suffix = report_suffix(name)
    request = f"request{suffix}.json"
    shutil.copyfile(stage / name, dest / name)
    shutil.copyfile(stage / request, dest / request)
    report = load_json(dest / name)
    verify_request(dest / request, decks, report)
    if name == "report-crosscheck.json":
        raw = report.get("local_collection")
        if raw:
            original = "klt-crosscheck.json"
            shutil.copyfile(stage / original, dest / original)
            if raw["raw_report"] != original or raw["sha256"] != sha256(dest / original):
                raise SystemExit(f"{original} does not match {name}")
        if (stage / "crosscheck.json").is_file():
            shutil.copyfile(stage / "crosscheck.json", dest / "crosscheck.json")
    return "out" + suffix


def copy_evidence(stage, dest, manifest, record):
    """Copy only the selected output for each reading, preserving the run that supplied it."""
    decks = manifest["deck_sha256"]
    for unit in decks:
        archive_name(unit)
    collection = RunCollection(stage, manifest)
    reports = [archive_name(job["report"]) for job in record["environment"]["fleet_jobs"]]
    if not reports or len(set(reports)) != len(reports) or "report-crosscheck.json" in reports:
        raise SystemExit("expected distinct fleet reports and a separate local cross-check")
    shutil.copyfile(stage / "manifest.json", dest / "manifest.json")
    if "report.json" not in reports:
        shutil.copyfile(stage / "request.json", dest / "request.json")
    if manifest["startup_control"]:
        shutil.copyfile(stage / "mixer-nostartup.spice", dest / "mixer-nostartup.spice")
    for unit in decks:
        shutil.copyfile(stage / f"{unit}.cir", dest / f"{unit}.cir")
    outputs = {name: copy_run(stage, dest, name, decks) for name in reports}
    entries = [*record["points"], record["disabled"] or {}, *record["startup"]]
    fleet = [entry["source"] for entry in entries if entry.get("source")]
    local = []
    if record["crosscheck"] is not None:
        name = "report-crosscheck.json"
        outputs[name] = copy_run(stage, dest, name, decks)
        local = [entry["local_source"] for entry in record["crosscheck"]["points"]]
    for source in fleet + local:
        name = archive_name(source["report"])
        unit = archive_name(source["unit"])
        if name not in outputs or unit not in decks:
            raise SystemExit(f"unresolved reading: {name}, {unit}")
        directory = Path(outputs[name], unit)
        (dest / directory / "out").mkdir(parents=True)
        completion = directory / "unit.json"
        if (stage / completion).is_file():
            shutil.copyfile(stage / completion, dest / completion)
        path = directory / "out" / f"{unit}.dat"
        payload = collection.read_output(str(stage / path), name)
        if hashlib.sha256(payload).hexdigest() != source["output_sha256"]:
            raise SystemExit(f"{name}: {path} does not match the record's output_sha256")
        if len(payload) > ARCHIVE_GZIP_BYTES:
            with gzip.GzipFile(filename=dest / (str(path) + ".gz"), mode="wb", mtime=0) as zipped:
                zipped.write(payload)
        else:
            (dest / path).write_bytes(payload)
    return reports, len(fleet), len(local)


def archive(args):
    """Publish a write-once archive only if the copied evidence reproduces the record."""
    stage, dest = Path(args.stage).resolve(), Path(args.dest)
    if os.path.lexists(dest):
        raise SystemExit(f"{dest} exists: an evidence directory is written once")
    try:
        record = load_json(args.record)
        manifest = stage_manifest(args)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            draft = Path(tmp) / "evidence"
            draft.mkdir()
            reports, fleet, local = copy_evidence(stage, draft, manifest, record)
            # Re-stage only the dependencies a reader supplies. Replay everything else
            # from the archive, including the stripped control and any gzipped traces.
            inputs = ("mixer.spice", "models", "osdi")
            for name in inputs:
                (draft / name).symlink_to(stage / name)
            paths = ",".join(str(draft / name) for name in reports)
            replay = collect_record(draft, load_json(draft / "manifest.json"), paths)
            replay["date"] = record["date"]  # parse stamps the day it runs
            if replay != record:
                raise SystemExit(f"{args.record}: archived evidence does not reproduce the record")
            for name in inputs:
                (draft / name).unlink()
            draft.rename(dest)
    except (OSError, ValueError, KeyError, EOFError, zlib.error) as exc:
        raise SystemExit(f"cannot archive {args.record}: {exc}") from exc
    print(f"archived {fleet} fleet and {local} local units into {dest}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--dut", choices=("fixed", "bias"), required=True)
    d = sub.add_parser("dump-deck", parents=[common])
    d.add_argument("point", help="a point id, e.g. ss_-040c_1620mv")
    r = sub.add_parser("render", parents=[common])
    r.add_argument("--stage", required=True)
    r.add_argument("--engine-version", default=pinned_major(),
                   help="the ngspice major the fleet must run (default: the pin; the fleet publishes 47)")
    p = sub.add_parser("parse", parents=[common])
    p.add_argument("--stage", required=True)
    p.add_argument("--report", required=True, help="comma-separated reports in run order")
    p.add_argument("--outdir", help="comma-separated output directories paired with the reports "
                   "(default: report.json maps to stage/out, report-TAG.json to stage/out-TAG)")
    p.add_argument("--record", help="output path (default: new UTC-stamped evidence record)")
    u = sub.add_parser("followup", parents=[common])
    u.add_argument("--stage", required=True)
    u.add_argument("--decks", required=True, help="comma-separated deck ids to run again")
    u.add_argument("--tag", required=True, help="names request-<tag>.json and the out-<tag> directory")
    u.add_argument("--timeout-s", type=float, help="per-unit timeout for every deck of the follow-up")
    f = sub.add_parser("fallback", parents=[common])
    f.add_argument("--stage", required=True)
    f.add_argument("--points", required=True, help="comma-separated point ids whose op did not converge")
    v = sub.add_parser("verify", help="check a stage's circuit and pinned files before submitting it")
    v.add_argument("--stage", required=True)
    c = sub.add_parser("crosscheck", parents=[common])
    c.add_argument("--stage", required=True)
    a = sub.add_parser("archive", parents=[common], help="copy a record's evidence out of its stage")
    a.add_argument("--stage", required=True)
    a.add_argument("--record", required=True, help="the record parse wrote from this stage")
    a.add_argument("--dest", required=True, help="a new evidence directory")
    t = sub.add_parser("table")
    t.add_argument("record", help="an evidence record")
    args = ap.parse_args(argv)
    if args.command == "table":
        with open(args.record, encoding="utf-8") as fh:
            sys.stdout.write(table(json.load(fh)) + "\n")
        return 0
    if args.command == "verify":
        verify_stage(load_json(os.path.join(args.stage, "manifest.json")), args.stage)
        return 0
    design = dut(args.dut)
    if args.command == "dump-deck":
        mos, temp, millivolt = args.point.split("_")
        point = Point(mos, int(temp.rstrip("c")), int(millivolt.rstrip("mv")) / 1000.0)
        sys.stdout.write(op_deck(point, design)[0])
        return 0
    args.dut = design.name
    if args.command == "render":
        return render(args)
    if args.command == "crosscheck":
        return crosscheck(args)
    if args.command == "fallback":
        return fallback(args)
    if args.command == "followup":
        return followup(args)
    if args.command == "archive":
        return archive(args)
    return parse(args)


if __name__ == "__main__":
    sys.exit(main())
