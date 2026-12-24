#!/usr/bin/env python3
"""V5 -- first design cell: B-CG conversion gain of ``design/mixer.spice``.

Validation step V5 (``spec/target-spec.md``, validation plan): one cell of
the committed Gilbert mixer (``sg13g2_mixer``: topology record 0006, sizing
record 0007) at the typical
corner, measured with the B-CG protocol on the shared bench mechanics
(record 0002): the 12.5 ps step with a 6.25 ps halved leg, a 6.5536 us
rectangular window (2^19 and 2^20 points respectively), and the following
window of the same length. Both use coherent tones after >= 2 us of settling.
RF is the R2 50 ohm source at -40 dBm available and at the 6 dB lower step;
the LO is the R3 differential
source (2 x 50 ohm, 0 dBm available, low side, sine); the load is R9
(1 k || 2 pF across IF_P / IF_N). No balun is used: the single-ended RF pin
drives the on-chip active phase splitter that record 0006 selects.

The record carries what the spec's model-validity rule demands: per HBT,
the peak and the low excursions of ``vce``, ``vbe`` and ``ic/Nx`` over the
analysis window with an inside / outside flag, the LO-on tail-sink margin
(record 0006), the DC power from the same run, the image-bin level, the
simulator and PDK pins, the timestep and the measured wall-clock per leg.
It is a reading of R5 at one corner: no row is claimed met here.

Every leg is one ``ngspice -b`` under a wall-clock cap stated in the README
before launch. A leg that reaches the cap is killed, the bench stops and
writes a record that says so; no partial number is reported as CG.

Protocol numbers: the two RF drives are the nominal one and the 6 dB lower
step, whose gains must agree within ``STEP_MAX_DB`` (0.2 dB, B-CG);
``CAP_MINUTES`` (20) is the cap per leg; ``LO_OC_SIDE_V`` (sqrt(0.2) V =
447.2 mV peak per side, open circuit) is the R3 source, 0 dBm available from
2 x 50 ohm; ``MODEL_WINDOW`` is the npn13G2 model-card window of
``spec/target-spec.md``.

The enable bias is ``VBIAS_EN_V`` of ``design/generate.py`` unless
``--vbias-en`` overrides it; the record states the value used and marks a
non-nominal bias as a control run rather than design evidence. A reading
below ``CG_FLOOR_DB`` is a collapsed cell, not a conversion gain: the bench
reports it and fails (the VBIAS_EN-at-0 V negative control must not pass).

Usage: bench.py [--ngspice PATH] [--record PATH] [--workdir DIR]
       bench.py [--discard-windows K] [--cap-minutes M] [--vbias-en V]
       bench.py --dump-deck
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
import tempfile
import time
from collections import namedtuple
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)

from design.generate import HBTS, MOSS, NETLIST, PORTS, VBIAS_EN_V   # noqa: E402
from design.generate import check_netlist, describe, mos_probe   # noqa: E402
from sim.bench import runner                                     # noqa: E402
from sim.bench.lib import coherent                              # noqa: E402
from sim.bench.lib import convergence                           # noqa: E402
from sim.tools.verify_pdk import sha256                         # noqa: E402

BENCH = "v5-design-cg"
NOMINAL_DBM = -40.0
DRIVES_DBM = (NOMINAL_DBM, NOMINAL_DBM - 6.0)
STEP_MAX_DB = 0.2
CAP_MINUTES = 20
VDD_V = 1.80
# An enabled cell converts within a few dB of the first design cell's -21.1 dB
# reading (every gate passing). Far below it the mixer is off, not converting.
CG_FLOOR_DB = -30.0
LO_COMMON_MODE_V = 1.74
LO_OC_SIDE_V = math.sqrt(0.2)
CORNER = {"hbt": "hbt_typ", "mos": "mos_tt", "res": "res_typ", "cap": "cap_typ",
          "temp_c": 27, "vdd_v": VDD_V}
MODEL_WINDOW = {"vce_v": (0.4, 2.0), "vbe_v": (0.65, 0.96), "ic_nx_max_a": 0.003, "nx": (1, 10)}
VCE_RELIABILITY_V = 1.6
IF_SENSE, LO_SENSE = "ifd", "lod"
Plan = namedtuple("Plan", "rf_bin lo_bin")
GRIDS = ("raw", "uni")
WINDOWS = ("w1", "w2")
EXIT_STOPPED = 2


CapExceeded = runner.CapExceeded
run_leg = runner.run_capped


def bins():
    """The IF-output bins read, derived from the runner's protocol plan."""
    return {"if": runner.BIN_IF, "image": runner.BIN_LO - runner.BIN_IF,
            "lofeed": runner.BIN_LO, "rffeed": runner.BIN_RF}


def lo_bins():
    return {"lo": runner.BIN_LO}


def voltage(node):
    """An ngspice node reference inside the DUT fixture (as dc_smoke.py)."""
    if node == "VSS":
        return "0"
    prefix = "" if node in PORTS.split() else "xdut."
    return f"v({prefix}{node})"


def drive_w(dbm):
    return 1e-3 * 10.0 ** (dbm / 10.0)


def rf_open_circuit_v(dbm):
    """Peak open-circuit voltage of the 50 ohm source at ``dbm`` available."""
    return math.sqrt(8.0 * runner.RS_RF * drive_w(dbm))


def power_gain_db(if_peak_v, dbm):
    """Row-R5 conversion gain: IF-tone power in the R9 load over RF available power."""
    p_if = if_peak_v ** 2 / (2.0 * runner.R_LOAD)
    return 10.0 * math.log10(p_if / drive_w(dbm)) if p_if > 0 else None


def relative_dbc(peak, reference):
    """A zero amplitude has no finite dBc representation in the JSON record."""
    return runner.db20(peak / reference) if peak > 0 and reference > 0 else None


def leg_tag(dbm, leg):
    return f"m{abs(dbm):g}-{leg}"


def deck_body(dbm, plan=None, lo_side_v=LO_OC_SIDE_V, vbias_en_v=VBIAS_EN_V):
    """The DUT fixture at one RF/LO bin plan; ``lo_side_v`` of 0 leaves the LO off.

    ``plan`` defaults to the protocol's mid-band point (RF at bin 16 000,
    LO at bin 15 936); B-S11 retunes both to keep f_IF at bin 64.
    """
    plan = Plan(runner.BIN_RF, runner.BIN_LO) if plan is None else plan
    _RF_GHZ = runner.source_frequency(plan.rf_bin * runner.BIN_HZ, 1e9)
    _LO_GHZ = runner.source_frequency(plan.lo_bin * runner.BIN_HZ, 1e9)
    if lo_side_v == 0:
        _LO_COMMENT = f"* LO: off: both pins at the {LO_COMMON_MODE_V} V common mode, no drive.\n"
        _LO_SOURCE = (f"vlop lop 0 {LO_COMMON_MODE_V}\n"
                      f"rlop lop LO_P {runner.RS_RF:g}\n"
                      f"vlon lon 0 {LO_COMMON_MODE_V}\n"
                      f"rlon lon LO_N {runner.RS_RF:g}\n")
    else:
        _LO_COMMENT = (f"* LO: differential, {runner.RS_RF:g} ohm per leg, 0 dBm available total, low-side sine at f_LO =\n"
                       f"*     {_LO_GHZ} GHz (bin {plan.lo_bin}); {lo_side_v:.7g} V peak per side open circuit, common mode {LO_COMMON_MODE_V} V.\n")
        _LO_SOURCE = (f"vlop lop 0 SIN({LO_COMMON_MODE_V} {lo_side_v:.7g} {_LO_GHZ}g)\n"
                      f"rlop lop LO_P {runner.RS_RF:g}\n"
                      f"vlon lon 0 SIN({LO_COMMON_MODE_V} -{lo_side_v:.7g} {_LO_GHZ}g)\n"
                      f"rlon lon LO_N {runner.RS_RF:g}\n")
    return f"""* V5: first design cell, B-CG of design/mixer.spice at the typ corner (simulated; a reading, no row claim).
* RF: {dbm:g} dBm available from {runner.RS_RF:g} ohm single-ended ({rf_open_circuit_v(dbm) * 1e3:.9g} mV peak, open circuit)
*     at f_RF = {_RF_GHZ} GHz (bin {plan.rf_bin}). No balun: the single-ended RF pin drives the
*     on-chip active phase splitter (spec/decision-records/0006).
{_LO_COMMENT}* IF: R9 load {runner.R_LOAD / 1e3:g} kohm || {runner.C_LOAD * 1e12:g} pF across IF_P / IF_N; IF tone at bin {runner.BIN_IF}.
* {IF_SENSE} and {LO_SENSE} are ideal unity-gain VCVS sense nodes; they draw no current from the DUT.
.lib models/cornerHBT.lib {CORNER['hbt']}
.lib models/cornerMOSlv.lib {CORNER['mos']}
.lib models/cornerRES.lib {CORNER['res']}
.lib models/cornerCAP.lib {CORNER['cap']}
.include mixer.spice
.temp {CORNER['temp_c']}
Vsupply VDD 0 {VDD_V}
Venable VBIAS_EN 0 {vbias_en_v:g}
vrf srcrf 0 SIN(0 {rf_open_circuit_v(dbm) * 1e3:.10g}m {_RF_GHZ}g)
rsrf srcrf RF {runner.RS_RF:g}
{_LO_SOURCE}Rload IF_P IF_N {runner.R_LOAD / 1e3:g}k
Cload IF_P IF_N {runner.C_LOAD * 1e12:g}p
Xdut RF LO_P LO_N IF_P IF_N VBIAS_EN VDD 0 sg13g2_mixer
e{IF_SENSE} {IF_SENSE} 0 IF_P IF_N 1
e{LO_SENSE} {LO_SENSE} 0 LO_P LO_N 1
"""


def derived_vectors():
    """(vector, expression) pairs evaluated on the raw transient plot."""
    out = []
    for name, collector, base, emitter, _ in HBTS:
        out.extend([(f"vce_{name}", f"{voltage(collector)}-{voltage(emitter)}"),
                    (f"vbe_{name}", f"{voltage(base)}-{voltage(emitter)}"),
                    (f"ic_{name}", f"@q.xdut.x{name}.qnpn13g2[ic]")])
    for mos, _, _, head, foot in MOSS:
        out.extend([(f"{mos}_vds", f"{voltage(head)}-{voltage(foot)}"),
                    (f"{mos}_vdss", mos_probe(mos, "vdss")),
                    (f"{mos}_margin", f"{mos}_vds - {mos}_vdss")])
    out.append(("isup", "-i(vsupply)"))
    return out


def extrema_specs():
    """(quantity, function, vector): every extremum read on each grid."""
    specs = []
    for name in (hbt[0] for hbt in HBTS):
        specs.extend([(f"vce_max_{name}", "vecmax", f"vce_{name}"),
                      (f"vce_min_{name}", "vecmin", f"vce_{name}"),
                      (f"vbe_max_{name}", "vecmax", f"vbe_{name}"),
                      (f"vbe_min_{name}", "vecmin", f"vbe_{name}"),
                      (f"ic_max_{name}", "vecmax", f"ic_{name}")])
    for mos, _, _, _, _ in MOSS:
        specs.extend([(f"{mos}_vds_min", "vecmin", f"{mos}_vds"), (f"{mos}_vds_max", "vecmax", f"{mos}_vds"),
                      (f"{mos}_vdss_min", "vecmin", f"{mos}_vdss"), (f"{mos}_vdss_max", "vecmax", f"{mos}_vdss"),
                      (f"{mos}_margin_min", "vecmin", f"{mos}_margin")])
    return specs


def extrema_lines(grid, bounds):
    """``let a_<grid>_<quantity> = <fn>(<vector>[<bounds>])`` and one print each.

    ``bounds`` is the bracket text ngspice slices with: ``[i, j]`` selects
    samples by index, ``[[t0, t1]]`` by scale value.
    """
    return "".join(f"let a_{grid}_{quantity} = {call}({vector}{bounds})\n"
                   f"print a_{grid}_{quantity}\n"
                   for quantity, call, vector in extrema_specs())


def post_block(dt_s, lo_samples, isup_samples, lo_read=None):
    """Control lines after the shared record: HBT extrema, tail margin, DC current, LO drive.

    ``lo_read`` names the bins read on the LO sense node; the default is
    V5's LO bin (``lo_bins``). B-S11 retunes the LO and passes its own.

    ``tran1`` is the one transient of this deck, and it keeps the simulator's
    own time points: its analysis-window slice (scale bounds) gives the
    extrema the devices actually reached. The same vectors are then put on
    the uniform record, where the analysis window is the first ``n_window``
    samples, for grid-resolved extrema and the DC average.
    """
    n_full, n_window, _, _ = runner.step_plan(dt_s)
    vectors = derived_vectors()
    window = f"[[{float(runner.DISCARD_S)!r},{float(runner.DISCARD_S + n_window * dt_s)!r}]]"
    lines = ["setplot tran1"]
    lines.extend(f"let {name} = {expression}" for name, expression in vectors)
    lines.append(extrema_lines("raw", window))
    names = [name for name, _ in vectors] + [f"v({LO_SENSE})"]
    lines.append(f"linearize np={n_full} {' '.join(names)}")
    lines.append("set extra = $curplot")
    lines.extend([f"wrdata {lo_samples} v({LO_SENSE})", f"wrdata {isup_samples} isup"])
    lines.append(extrema_lines("uni", f"[0,{n_window - 1}]"))
    lines.append("set uniform = $extra")
    for name, start in (("w1", 0), ("w2", n_window)):
        lines.append(coherent.window_fft(LO_SENSE, lo_bins() if lo_read is None else lo_read,
                                         n_window, name, start).rstrip("\n"))
    return "\n".join(lines) + "\n"


def prelude():
    """Control lines before the transient: the OSDI models and the saved device currents."""
    saved = " ".join([f"@q.xdut.x{name}.qnpn13g2[ic]" for name in (hbt[0] for hbt in HBTS)]
                     + [mos_probe(mos, "vdss") for mos, _, _, _, _ in MOSS])
    return f"pre_osdi osdi/psp103.osdi\npre_osdi osdi/r3_cmc.osdi\nsave all {saved}\n"


def compose_deck(dbm, dt_s, samples, lo_samples=None, isup_samples=None, vbias_en_v=VBIAS_EN_V):
    """The full deck of one leg: DUT fixture, the shared M1 record, the V5 reads."""
    n_full, n_window, tstart, tstop = runner.step_plan(dt_s)
    stem = samples[:-4] if samples.endswith(".txt") else samples
    control = coherent.DECK_RECIPE.format(
        tstep=runner.step_token(dt_s), tstop=f"{tstop:.9g}", tstart=f"{tstart:.6g}",
        n_full=n_full, vectors=f"v({IF_SENSE})", wrdata=f"wrdata {samples} v({IF_SENSE})")
    reads = (coherent.window_fft(IF_SENSE, bins(), n_window, "w1", 0)
             + coherent.window_fft(IF_SENSE, bins(), n_window, "w2", n_window))
    post = post_block(dt_s, lo_samples or f"{stem}-lo.txt", isup_samples or f"{stem}-isup.txt")
    return f"{deck_body(dbm, vbias_en_v=vbias_en_v)}\n.control\n{prelude()}{control}{reads}{post}.endc\n.end\n"




def run_cell(ngspice, workdir, cap_s, watch=None, vbias_en_v=VBIAS_EN_V):
    """Every leg in order: each drive, the protocol step, then its halving."""
    legs = {}
    for dbm in DRIVES_DBM:
        for leg, dt in runner.leg_steps().items():
            tag = leg_tag(dbm, leg)
            samples = f"samples-{tag}.txt"
            deck = compose_deck(dbm, dt, samples, vbias_en_v=vbias_en_v)
            if watch:
                watch(f"leg {tag}: launching ({dt * 1e12:g} ps, {dbm:g} dBm, cap {cap_s:g} s)")
            try:
                log, wall = run_leg(ngspice, deck, workdir, tag, cap_s)
            except CapExceeded as exc:
                exc.completed_wall_s = {name: run["wall_s"] for name, run in legs.items()}
                raise
            if watch:
                watch(f"leg {tag}: ngspice done in {wall:.1f} s; reading back")
            stem = os.path.join(workdir, f"samples-{tag}")
            legs[tag] = {
                "dbm": dbm, "dt_s": dt, "n_window": runner.step_plan(dt)[1], "wall_s": wall,
                "prints": runner.parse_prints(log),
                "samples": runner.parse_samples(stem + ".txt"),
                "lo_samples": runner.parse_samples(stem + "-lo.txt"),
                "isup": runner.parse_samples(stem + "-isup.txt"),
                "deck_sha256": "sha256:" + hashlib.sha256(deck.encode("utf-8")).hexdigest(),
            }
            if watch:
                watch(f"leg {tag}: read back")
    return legs


def classify(nx, vce_min, vce_max, vbe_min, vbe_max, ic_nx_max):
    """Why one HBT's excursions leave the npn13G2 model-card window; [] when inside."""
    faults = []
    if vce_min < MODEL_WINDOW["vce_v"][0] or vce_max > MODEL_WINDOW["vce_v"][1]:
        faults.append("vce outside 0.4-2.0 V")
    if vbe_min < MODEL_WINDOW["vbe_v"][0] or vbe_max > MODEL_WINDOW["vbe_v"][1]:
        faults.append("vbe outside 0.65-0.96 V")
    if ic_nx_max >= MODEL_WINDOW["ic_nx_max_a"]:
        faults.append("ic/Nx at or above 3 mA")
    if not MODEL_WINDOW["nx"][0] <= nx <= MODEL_WINDOW["nx"][1]:
        faults.append("Nx outside 1-10")
    return faults


def device_report(prints, grid):
    """Per-HBT extrema and the tail-sink margin of one leg on one grid."""
    def value(quantity):
        return prints[f"a_{grid}_{quantity}"]
    hbts = {}
    for name, _, _, _, nx in HBTS:
        entry = {"nx": nx,
                 "vce_min_v": value(f"vce_min_{name}"), "vce_max_v": value(f"vce_max_{name}"),
                 "vbe_min_v": value(f"vbe_min_{name}"), "vbe_max_v": value(f"vbe_max_{name}"),
                 "ic_nx_max_a": value(f"ic_max_{name}") / nx}
        entry["faults"] = classify(nx, entry["vce_min_v"], entry["vce_max_v"], entry["vbe_min_v"],
                                   entry["vbe_max_v"], entry["ic_nx_max_a"])
        entry["vce_above_reliability_limit"] = entry["vce_max_v"] > VCE_RELIABILITY_V
        hbts[name] = entry
    mos = {}
    for name, _, _, _, _ in MOSS:
        entry = {"vds_min_v": value(f"{name}_vds_min"), "vds_max_v": value(f"{name}_vds_max"),
                 "vdss_min_v": value(f"{name}_vdss_min"), "vdss_max_v": value(f"{name}_vdss_max"),
                 "margin_min_v": value(f"{name}_margin_min")}
        entry["saturated_throughout"] = entry["margin_min_v"] > 0
        mos[name] = entry
    return {"hbt": hbts, "mos": mos, "tail": mos["tail"]}


def mean(values):
    return math.fsum(values) / len(values)


def validity_summary(extrema):
    """The four finding lists over every leg and grid of ``device_report`` output.

    Model-window faults, peak ``vce`` above the reliability limit, the tail
    sink leaving saturation, and any other MOS device (the bleed sources)
    leaving saturation. The cell is inside the window when the first list is
    empty; the other three are reported separately.
    """
    findings, reliability, tails, bleeds = [], [], [], []
    for tag, grids in extrema.items():
        for grid, report in grids.items():
            for name, entry in report["hbt"].items():
                findings.extend(f"{tag}/{grid} {name}: {fault}" for fault in entry["faults"])
                if entry["vce_above_reliability_limit"]:
                    reliability.append(f"{tag}/{grid} {name}: peak vce {entry['vce_max_v']:.4f} V "
                                       f"> {VCE_RELIABILITY_V} V")
            for mos, entry in report["mos"].items():
                if not entry["saturated_throughout"]:
                    line = f"{tag}/{grid}: {mos} margin {entry['margin_min_v'] * 1e3:.4f} mV"
                    (tails if mos == "tail" else bleeds).append(line)
    return findings, reliability, tails, bleeds


def model_validity(extrema):
    """The record's model-validity block: the window, and the findings over ``extrema``."""
    findings, reliability, tails, bleeds = validity_summary(extrema)
    return {
        "window": {"vce_v": list(MODEL_WINDOW["vce_v"]), "vbe_v": list(MODEL_WINDOW["vbe_v"]),
                   "ic_nx_max_a": MODEL_WINDOW["ic_nx_max_a"], "nx": list(MODEL_WINDOW["nx"]),
                   "vce_reliability_limit_v": VCE_RELIABILITY_V},
        "grid_note": "raw: the simulator's own time points within the analysis window; "
                     "uni: the uniform protocol grid over the same window. Flags take the worst.",
        "inside": not findings,
        "findings": findings,
        "vce_reliability_findings": reliability,
        "tail_sink_leaves_saturation": tails,
        "bleed_source_leaves_saturation": bleeds,
    }


def keyed(mapping):
    """A drive-keyed mapping with plain dBm string keys, for the record."""
    return {f"{dbm:g}": value for dbm, value in mapping.items()}


def evaluate(legs, *, cap_s, toolchain, vbias_en_v=VBIAS_EN_V):
    """Grade the legs and build the evidence record (pure: no simulator)."""
    drives = sorted({leg["dbm"] for leg in legs.values()})
    deltas = {"step_6db_db": None,
              "dc_power_following_window_db": 0.0, "dc_power_step_halving_db": 0.0}
    failures = []
    cg, other_bins, lo, dc, tone_peaks = {}, {}, {}, {}, {}
    by_tone = {name: {} for name in ("if", "lofeed", "lo")}
    for dbm in drives:
        runs = {leg: legs[leg_tag(dbm, leg)] for leg in runner.leg_steps()}
        readings = runner.tone_readings(runs, bins())
        lo_runs = {leg: {**run, "samples": run["lo_samples"]} for leg, run in runs.items()}
        pin_readings = runner.tone_readings(lo_runs, lo_bins())
        tone_peaks[dbm] = readings
        for leg, windows in readings.items():
            for window, tones in windows.items():
                tones.update(pin_readings[leg][window])
        for name, worst in by_tone.items():
            # Missing tones cannot pass a relative dB test. Preserve a failed
            # record even if one method prints exactly zero.
            if any(value <= 0 for windows in readings.values()
                   for tones in windows.values() for value in tones[name].values()):
                failures.append(f"{dbm:g} dBm {name}: missing positive tone for M1/M4")
                continue
            graded, errors = runner.grade_tones(readings, (name,))
            for metric, delta in graded.items():
                worst[metric] = max(worst.get(metric, 0.0), delta)
            failures.extend(f"{dbm:g} dBm {line}" for line in errors)
        cg[dbm] = {leg: {window: power_gain_db(tones["if"]["python_dft_v"], dbm)
                         for window, tones in windows.items()}
                   for leg, windows in readings.items()}
        other_bins[dbm] = {
            leg: {window: {tone: relative_dbc(tones[tone]["python_dft_v"], tones["if"]["python_dft_v"])
                           for tone in bins() if tone != "if"}
                  for window, tones in windows.items()} for leg, windows in readings.items()
        }
        lo[dbm] = {leg: {window: tones["lo"]["python_dft_v"] for window, tones in windows.items()}
                   for leg, windows in pin_readings.items()}
        dc[dbm] = {}
        for leg, run in runs.items():
            dc[dbm][leg] = {}
            for window, samples in zip(WINDOWS, runner.windows(run["isup"], run["n_window"])):
                dc[dbm][leg][window] = {"supply_current_a": mean(samples),
                                        "power_w": VDD_V * mean(samples)}
    if len(drives) == 2 and all(value is not None for steps in cg.values()
                                for windows in steps.values() for value in windows.values()):
        high, low = drives
        deltas["step_6db_db"] = max(abs(cg[high][leg][window] - cg[low][leg][window])
                                    for leg in cg[high] for window in cg[high][leg])
        for leg in cg[high]:
            for window in cg[high][leg]:
                step = abs(cg[high][leg][window] - cg[low][leg][window])
                if step >= STEP_MAX_DB:
                    failures.append(f"{leg}/{window} 6 dB step moves CG by {step:.4f} dB "
                                    f">= {STEP_MAX_DB} dB: compression, not a linear CG")
    for dbm in drives:
        power = {leg: {window: dc[dbm][leg][window]["power_w"] for window in WINDOWS}
                 for leg in runner.leg_steps()}
        for leg, window in (("s1", "w1"), ("s2", "w2")):
            following = abs(runner.db10(power[leg]["w1"] / power[leg]["w2"]))
            halving = abs(runner.db10(power["s1"][window] / power["s2"][window]))
            deltas["dc_power_following_window_db"] = max(deltas["dc_power_following_window_db"], following)
            deltas["dc_power_step_halving_db"] = max(deltas["dc_power_step_halving_db"], halving)
            failures.extend(convergence.convergence_failures(following, halving,
                                                             name=f"{dbm:g} dBm DC power {leg}/{window}"))
    extrema = {tag: {grid: device_report(leg["prints"], grid) for grid in GRIDS}
               for tag, leg in legs.items()}
    deltas.update(by_tone["if"])
    deltas["lo_deck_vs_python_db"] = by_tone["lo"].get("m1_deck_vs_python_db")
    deltas["by_tone"] = by_tone
    validity = model_validity(extrema)
    nominal = cg[NOMINAL_DBM]["s1"]["w1"] if NOMINAL_DBM in cg else None
    if nominal is not None and nominal < CG_FLOOR_DB:
        failures.append(f"{NOMINAL_DBM:g} dBm CG {nominal:.3f} dB is below the {CG_FLOOR_DB:g} dB floor "
                        "of an enabled cell: conversion gain collapsed")
    control = vbias_en_v != VBIAS_EN_V
    record = {
        "schema": 1,
        "bench": BENCH,
        "validation_step": "V5",
        "kind": "simulated",
        "check": "B-CG: conversion gain of design/mixer.spice at the typical corner, "
                 "with the per-HBT model-validity report",
        "row_claim": ("none: control run at VBIAS_EN "
                      f"{vbias_en_v:g} V (nominal enable {VBIAS_EN_V:g} V), not design evidence"
                      if control else "none: R5 is a typ-corner reading; no row is claimed met"),
        "control": {"vbias_en_v": vbias_en_v, "nominal_enable_v": VBIAS_EN_V, "is_control": control},
        "dut": describe(),
        "corner": CORNER,
        "toolchain": toolchain,
        "protocol": {
            **runner.protocol_common(),
            "window": "rectangular (coherent tones)",
            "ngspice_thread_limit": 1,
            "window_points_by_step": {leg: runner.step_plan(dt)[1] for leg, dt in runner.leg_steps().items()},
            "integration": "ngspice default options, no .options card; the tran tstep is the maximum step",
            "bins": bins(),
            "tones_hz": {"rf": runner.F_RF, "lo": runner.F_LO, "if": runner.F_IF,
                         "image": runner.F_LO - runner.F_IF},
            "ports": {
                "rf_source": f"{runner.RS_RF:.0f} ohm single-ended; "
                             f"{', '.join(f'{d:g}' for d in DRIVES_DBM)} dBm available; no balun "
                             "(the single-ended pin drives the on-chip phase splitter)",
                "lo_source": f"ideal differential sine, {runner.RS_RF:.0f} ohm per leg, 0 dBm available "
                             f"total, low side, {LO_OC_SIDE_V:.7g} V peak per side open circuit, "
                             f"common mode {LO_COMMON_MODE_V} V",
                "load": f"R9: {runner.R_LOAD:.0f} ohm || {runner.C_LOAD * 1e12:g} pF across IF_P and IF_N",
                "enable": f"VBIAS_EN {vbias_en_v:g} V",
            },
            "sideband": "SSB (image tone absent)",
            "sense_nodes": f"{IF_SENSE} = V(IF_P) - V(IF_N) and {LO_SENSE} = V(LO_P) - V(LO_N) "
                           "through ideal unity VCVS (no current drawn)",
        },
        "wall_clock_cap_s_per_leg": cap_s,
        "measured": {
            "cg_db_nominal": nominal,
            "cg_db": keyed(cg),
            "step_6db_delta_db": deltas["step_6db_db"],
            "other_bins_dbc": keyed(other_bins),
            "numerical_floor_bins": ["image", "rffeed"],
            "tone_peak_v": keyed(tone_peaks),
            "lo_pin_diff_peak_v": keyed(lo),
            "dc_power_w": keyed(dc),
        },
        "hbt_extrema": extrema,
        "model_validity": validity,
        "deltas": deltas,
        "tolerances_db": {"step_6db": STEP_MAX_DB, **runner.protocol_tolerances()},
        "pass": not failures,
        "failures": failures,
        "wall_clock_s": {f"ngspice_{tag}_{runner.step_ps(leg['dt_s'])}ps": leg["wall_s"]
                         for tag, leg in legs.items()},
        "deck_sha256": {tag: leg["deck_sha256"] for tag, leg in legs.items()},
        "command": "sim/v5-design-cg/run.sh",
        "date": runner.record_date(),
    }
    return record


def stopped_record(cap_s, exc, toolchain):
    """The record of a run the cap stopped: what finished, and no CG at all."""
    return {
        "schema": 1,
        "bench": BENCH,
        "validation_step": "V5",
        "kind": "simulated",
        "status": "stopped",
        "stopped": {"reason": "wall-clock cap exceeded without a converged leg",
                    "detail": str(exc), "leg": exc.tag, "cap_s_per_leg": cap_s, "cg_reported": False,
                    "note": "no partial number is reported as CG (validation plan, V5 stop condition)"},
        "row_claim": "none",
        "corner": CORNER,
        "toolchain": toolchain,
        "protocol": runner.protocol_common(),
        "pass": False,
        "failures": [str(exc)],
        "wall_clock_s": {**{f"ngspice_{tag}": wall for tag, wall in exc.completed_wall_s.items()},
                         f"ngspice_{exc.tag}": exc.wall_s},
        "command": "sim/v5-design-cg/run.sh",
        "date": runner.record_date(),
    }


def pins(version):
    """Simulator, PDK, model-binary and design pins for the record."""
    with open(os.path.join(ROOT, "sim/pdk-artifact.json"), encoding="utf-8") as fh:
        artifact = json.load(fh)
    with open(runner.TOOLCHAIN_MANIFEST, encoding="utf-8") as fh:
        tool = json.load(fh)
    return {
        "ngspice": version,
        "python": platform.python_version(),
        "pdk": {"repo": artifact["upstream"]["repo"], "tag": artifact["upstream"]["tag"],
                "commit": artifact["upstream"]["commit"]},
        "mixer_osdi": {name: "sha256:" + sha256(os.path.join(ROOT, ".tools/mixer-osdi", name))
                       for name in tool["mixer_osdi"]["files"]},
        "design": {"generate.py": "sha256:" + sha256(os.path.join(ROOT, "design/generate.py")),
                   "mixer.spice": "sha256:" + sha256(NETLIST)},
    }


def summary_line(record):
    measured, validity = record["measured"], record["model_validity"]
    nominal = measured["cg_db"][f"{NOMINAL_DBM:g}"]
    if measured["step_6db_delta_db"] is None:
        return "V5 B-CG: incomplete conversion-gain reading (see failures)"
    return (f"V5 B-CG (simulated, typ corner): CG at {NOMINAL_DBM:g} dBm = {nominal['s1']['w1']:.3f} dB "
            f"(s1/w1; halved step {nominal['s2']['w1']:.3f} dB); 6 dB step "
            f"{measured['step_6db_delta_db']:.4f} dB; DC power "
            f"{measured['dc_power_w'][f'{NOMINAL_DBM:g}']['s1']['w1']['power_w'] * 1e3:.4f} mW; "
            f"model validity: {'inside' if validity['inside'] else 'OUTSIDE'} "
            f"({len(validity['findings'])} findings); no row claimed")


def measure_cell(ngspice, work, cap_s, toolchain, watch=None, vbias_en_v=VBIAS_EN_V):
    """Time all four legs, readback and grading through the final DFT."""
    t0 = time.monotonic()
    try:
        legs = run_cell(ngspice, work, cap_s, watch=watch, vbias_en_v=vbias_en_v)
    except CapExceeded as exc:
        record = stopped_record(cap_s, exc, toolchain)
    else:
        record = evaluate(legs, cap_s=cap_s, toolchain=toolchain, vbias_en_v=vbias_en_v)
    elapsed = time.monotonic() - t0
    times = record["wall_clock_s"]
    times["post_processing"] = elapsed - sum(times.values())
    record["cell_elapsed_s"] = elapsed
    return record


def main(argv=None):
    workdir = os.path.join(ROOT, ".tools", "v5-work")
    ap = argparse.ArgumentParser(description="V5 first design cell: B-CG of design/mixer.spice.")
    runner.add_bench_args(ap, workdir,
                          record_help="output path (default: new UTC-stamped evidence record)")
    ap.add_argument("--discard-windows", type=int, default=0,
                    help="settling discard as K whole analysis windows instead of the runner's "
                         "3.2768 us (lengthen and repeat when the following-window gate fails)")
    ap.add_argument("--cap-minutes", type=float, default=CAP_MINUTES,
                    help="wall-clock cap per ngspice leg in minutes (default: %(default)s)")
    ap.add_argument("--vbias-en", type=float, default=VBIAS_EN_V,
                    help="VBIAS_EN gate bias in V (default: the design's nominal enable, "
                         "%(default)s; 0 disables the tail sink: a negative control)")
    args = ap.parse_args(argv)
    if args.discard_windows < 0:
        ap.error("--discard-windows must be 0 or more")
    if args.cap_minutes <= 0:
        ap.error("--cap-minutes must be positive")
    if args.vbias_en < 0:
        ap.error("--vbias-en must be 0 or more")

    default_discard = runner.DISCARD_S
    try:
        if args.discard_windows:
            runner.DISCARD_S = args.discard_windows * runner.N_WINDOW * runner.DT_S
        return run(args)
    finally:
        runner.DISCARD_S = default_discard


def run(args):
    if args.dump_deck:
        sys.stdout.write(compose_deck(NOMINAL_DBM, runner.DT_S, "samples-m40-s1.txt",
                                      vbias_en_v=args.vbias_en))
        return 0

    check_netlist()
    if not os.environ.get("PDK_ROOT"):
        raise SystemExit("set PDK_ROOT to the directory containing ihp-sg13g2/")
    pdk = Path(os.environ["PDK_ROOT"]).resolve()
    subprocess.run([sys.executable, "-I", os.path.join(ROOT, "sim/tools/verify_pdk.py"),
                    "--pdk-root", pdk, "--profile", "mixer"], check=True)
    osdi = os.path.join(ROOT, ".tools/mixer-osdi")
    with open(runner.TOOLCHAIN_MANIFEST, encoding="utf-8") as fh:
        expected = json.load(fh)["mixer_osdi"]["files"]
    for name, digest in expected.items():
        binary = os.path.join(osdi, name)
        if not os.path.isfile(binary) or sha256(binary) != digest:
            raise SystemExit(f"missing or mismatched OSDI artifact: {binary}")
    version = runner.require_pinned_ngspice(args.ngspice, "V5 B-CG")
    tones = {"rf": runner.F_RF, "lo": runner.F_LO, "if": runner.F_IF,
             "image": runner.F_LO - runner.F_IF}
    if not runner.coherence_gate("V5", tones):
        return 1
    toolchain = pins(version)

    os.makedirs(args.workdir, exist_ok=True)
    work = tempfile.mkdtemp(dir=os.path.abspath(args.workdir), prefix="run-")
    tech = pdk / "ihp-sg13g2/libs.tech/ngspice"
    os.symlink(tech / "models", os.path.join(work, "models"))
    os.symlink(osdi, os.path.join(work, "osdi"))
    os.symlink(NETLIST, os.path.join(work, "mixer.spice"))
    cap_s = args.cap_minutes * 60.0
    print(f"V5 wall-clock cap: {cap_s:g} s per ngspice leg, "
          f"{len(DRIVES_DBM) * len(runner.leg_steps())} legs; scratch {work}", flush=True)
    record = measure_cell(args.ngspice, work, cap_s, toolchain, watch=lambda message: print(message, flush=True),
                          vbias_en_v=args.vbias_en)
    path = runner.save_bench_record(HERE, args.record, record, suffix="v5")
    if record.get("status") == "stopped":
        print(f"STOPPED: {record['stopped']['detail']}")
        print(f"record: {path}  (stopped by the wall-clock cap; no CG reported)")
        return EXIT_STOPPED
    return runner.bench_report(summary_line(record), path, record["failures"])


if __name__ == "__main__":
    sys.exit(main())
