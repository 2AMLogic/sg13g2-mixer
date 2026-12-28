#!/usr/bin/env python3
"""B-IP3 on ``design/mixer.spice`` -- two-tone IIP3 at the typical corner.

A first reading of row R7 (``spec/target-spec.md``). Simulated, one corner:
no row is claimed met.

Order of a run: the KA4 polynomial known answer (``sim/ka4-polynomial-iip3``,
behavioural) runs first with the KA4 code and fit modules in the tree; if it
does not pass, no design leg is launched. The design legs then use the V5
design fixture (``sim/v5-design-cg``) with its single RF source replaced by
two series tones, one ``ngspice -b`` per drive level and timestep, each under
a wall-clock cap. The fit is the stamped M5 mechanic through its cross-check
wrapper, with KA4's fit policy; there is no second fit here.

The IF record of every leg is sampled the way KA4's is (issue #274,
``sim/bench/lib/resample.py``): the circuit deck writes the simulator's own
time points, the runner resamples them onto the protocol grid, and the deck
half of M1 runs on the resampled record in a second, circuit-less simulator
pass. B-IP3 has no closed form of its own; the path is checked on KA4.

An IIP3 value is recorded only when every gate and every fit path passes.
Otherwise the record's ``iip3.status`` says which of these happened:

``gate-failed``              M1 or M4 (following window, halved step) failed
``compression-contaminated`` a drive level is compressed, or the levels do not
                             hold the 1:3 region (B-IP3's slope check)
``unavailable``              a tone is missing or IM3 is at the floor
``stopped``                  a leg reached the wall-clock cap

Compression is judged against a small-signal gain from outside the drive set
(the passing V5 record of the same netlist), because ``fit_iip3`` measures its
1 dB from the lowest drive step and so cannot see a set that is compressed at
every level.

Usage: bench.py [--ngspice PATH] [--record PATH] [--workdir DIR]
       bench.py [--options NAME=VALUE[,NAME=VALUE]]
                                    (solver settings of every deck in place of
                                    SOLVER_OPTIONS; the command records them)
       bench.py [--refine 1]      (halve both steps when the halved-step gate fails)
       bench.py --probe DBM [DBM ...]     (12.5 ps legs, printout only)
       bench.py --solver-sweep SETTING [SETTING ...]
                                    (diagnostic: both steps at --pin-dbm under each
                                    solver setting; deltas recorded, no IIP3)
       bench.py --dump-deck [--pin-dbm DBM]

Solver settings: every deck a reading runs (``SOLVER_OPTIONS``, or the
``--options`` given) carries one ``.options`` card, the KA4 known answer
included, and the bench refuses a reading unless KA4 ran with it.
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)

from sim.bench import runner, sibling                            # noqa: E402
from sim.bench.lib import convergence, iip3_crosscheck          # noqa: E402

BENCH = "ip3-design"
# Per-tone available drive levels, chosen from the probe the README reports.
PIN_SWEEP_DBM = (-48.0, -44.0, -40.0)
CAP_MINUTES = 20
EXIT_STOPPED = 2
WINDOWS = ("w1", "w2")
METHODS = ("deck_fft_v", "python_dft_v")
SIDES = ("low", "high")
# The solver settings of every deck a reading runs: the design legs, and the
# KA4 known answer before them. At ngspice's defaults the step-halving change
# of IM3 is 0.16-0.19 dB at the three drive levels; at reltol 1e-4 it is
# 0.055, 0.080 and 0.122 dB ("Solver settings" in the README; record 0008).
# An empty mapping is the defaults.
SOLVER_OPTIONS = {"reltol": "1e-4"}
# The one solver-sweep token that runs with no .options card.
DEFAULT_SETTING = "default"
# Every source file the KA4 known answer runs through: hashed into the record.
KA4_SOURCES = ("sim/ka4-polynomial-iip3/bench.py", "sim/bench/runner.py", "sim/bench/lib/coherent.py",
               "sim/bench/lib/coherence.py", "sim/bench/lib/convergence.py", "sim/bench/lib/iip3.py",
               "sim/bench/lib/iip3_crosscheck.py", "sim/bench/lib/resample.py")


v5 = sibling.v5
design_preflight = sibling.design_preflight


def ka4():
    return sibling.load("ka4-polynomial-iip3")


def file_sha256(relative):
    with open(os.path.join(ROOT, relative), "rb") as fh:
        return "sha256:" + hashlib.sha256(fh.read()).hexdigest()


def leg_steps(refine=0):
    """The protocol's step pair, or both halved ``refine`` times (a tightening)."""
    return {leg: dt / 2 ** refine for leg, dt in runner.leg_steps().items()}


# --- deck ----------------------------------------------------------------------


def deck_body(pin_dbm, options=None):
    """The V5 fixture rendered with the two B-IP3 tones in place of its RF source.

    ``options`` (``SOLVER_OPTIONS`` by default) is the deck's ``.options``
    card, placed before ``.temp``; an empty mapping adds no card.
    """
    k = ka4()
    v_oc = k.source_oc_amplitude_v(pin_dbm)
    f1 = runner.source_frequency(k.F_RF1, 1e9)
    f2 = runner.source_frequency(k.F_RF2, 1e9)
    sources = (f"vrf1 srcrf srcmid SIN(0 {v_oc:.12g} {f1}g)\n"
               f"vrf2 srcmid 0 SIN(0 {v_oc:.12g} {f2}g)")
    header = (f"* B-IP3 on design/mixer.spice, typ corner (simulated; a reading, no row claim).\n"
              f"* RF: two series tones, {pin_dbm:g} dBm available per tone from {runner.RS_RF:g} ohm "
              f"({v_oc * 1e3:.9g} mV peak each, open circuit): bins {k.BIN_RF1} and {k.BIN_RF2}.\n"
              f"* LO: R3 differential sine at bin {runner.BIN_LO}. IF: R9 load across IF_P / IF_N.\n")
    return v5().deck_body(pin_dbm, source_lines=sources, header=header,
                          options=SOLVER_OPTIONS if options is None else options)


def compose_deck(pin_dbm, dt_s, samples, options=None):
    """One leg's circuit deck: the two-tone fixture, the raw IF record, V5's device and LO reads.

    The IF record is the simulator's own points of ``IF_SENSE``
    (``<samples>-raw.bin``); ``run_leg`` resamples it and reads its bins
    with ``runner.fft_pass``. The LO read keeps V5's linearised record.
    """
    design = v5()
    stem = samples[:-4] if samples.endswith(".txt") else samples
    record = runner.raw_record_block(dt_s, f"v({design.IF_SENSE})", f"{stem}-raw.bin")[0]
    # The simulator's own time points in the transient plot: how far its
    # truncation-error control cut the step below the tran line's maximum.
    # Print the integer exactly, including records longer than 10 million points.
    count = "set numdgt=15\nsetplot tran1\nlet a_raw_points = length(time)\nprint a_raw_points\n"
    # The raw record starts a margin before the grid, and ``linearize`` starts
    # where the transient's saved points do: pin V5's record to the grid.
    post = design.post_block(dt_s, f"{stem}-lo.txt", f"{stem}-isup.txt")
    pin = f"setplot tran1\nlet lin-tstart = {runner.step_plan(dt_s)[2]}\n"
    assert post.startswith("setplot tran1\n")
    post = pin + post.removeprefix("setplot tran1\n")
    # ngspice refuses to build the output when MemFree (which leaves out reclaimable
    # cache) is below it, which a shared host trips at the halved refined step.
    return (f"{deck_body(pin_dbm, options)}\n.control\nset no_mem_check\n"
            f"{design.prelude()}{record}{post}{count}.endc\n.end\n")


# --- known answer and small-signal reference -----------------------------------


def check_ka4(exit_code, path, options=None):
    """The KA4 summary for the record; SystemExit unless the run just made passed.

    The known answer must also have run with ``options`` (``SOLVER_OPTIONS``
    by default): its record says which settings its deck carried.
    """
    options = SOLVER_OPTIONS if options is None else options
    if exit_code != 0 or not os.path.isfile(path):
        raise SystemExit(f"KA4 known answer failed (exit {exit_code}): no design reading")
    with open(path, "rb") as fh:
        payload = fh.read()
    record = json.loads(payload)
    if record.get("pass") is not True or record.get("case") != "nominal":
        raise SystemExit("KA4 known answer did not pass: no design reading")
    if record.get("protocol", {}).get("solver_options") != options:
        raise SystemExit("KA4 known answer did not run with this bench's solver options: no design reading")
    return {"pass": True, "case": "nominal", "run": "executed by this run, before the design legs",
            "record_sha256": "sha256:" + hashlib.sha256(payload).hexdigest(),
            "expected_iip3_dbm": record["expected"]["iip3_avail_dbm"],
            "iip3_error_db": record["deltas"]["iip3_error_db"],
            "tolerance_db": record["tolerances_db"]["iip3"],
            "source_sha256": {name: file_sha256(name) for name in KA4_SOURCES},
            "solver_options": options}


def run_ka4(ngspice, work, options=None):
    options = SOLVER_OPTIONS if options is None else options
    path = os.path.join(work, "ka4-record.json")
    argv = [sys.executable, os.path.join(ROOT, "sim/ka4-polynomial-iip3/bench.py"),
            "--ngspice", ngspice, "--record", path, "--workdir", os.path.join(work, "ka4")]
    for name, value in options.items():
        argv += ["--options", f"{name}={value}"]
    proc = subprocess.run(argv)
    return check_ka4(proc.returncode, path, options)


def small_signal_reference(netlist_sha256, records_dir=None):
    """The newest passing, non-control V5 record of this netlist: its CG in dB."""
    records_dir = records_dir or os.path.join(ROOT, "sim/v5-design-cg/records")
    for path in sorted(glob.glob(os.path.join(records_dir, "*.json")), reverse=True):
        with open(path, encoding="utf-8") as fh:
            record = json.load(fh)
        if (record.get("pass") is True and not record.get("control", {}).get("is_control", True)
                and record["toolchain"]["design"]["mixer.spice"] == netlist_sha256):
            return {"cg_db": record["measured"]["cg_db_nominal"], "record": os.path.relpath(path, ROOT),
                    "note": "V5 single tone at -40 dBm; its 6 dB step gate shows it is small-signal"}
    raise SystemExit(f"no passing V5 record for netlist {netlist_sha256}: run sim/v5-design-cg first "
                     "(the compression check needs a small-signal gain)")


# --- fit and grading (pure: no simulator) ---------------------------------------


def path_points(levels, leg, window, method):
    """``fit_iip3`` points of one (step, window, method) path over the drive levels."""
    k = ka4()
    points = []
    for pin in sorted(levels):
        tones = levels[pin][leg][window]
        points.append({
            "pin_dbm": pin,
            **{f"p_{name}_dbm": k.delivered_power_dbm(tones[name][method]) for name in k.REPORT_TONES},
            "floor_dbm": k._floor_power_dbm({name: tones[name] for name in k.FLOOR_TONES}, method),
            "status": "ok",
        })
    return points


def fit_path(points):
    """The M5 fit with KA4's policy."""
    k = ka4()
    return k._normalize_fit_for_json(iip3_crosscheck.fit_iip3_crosschecked(
        points, slope_fund=k.SLOPE_FUND_BOUNDS, slope_im3=k.SLOPE_IM3_BOUNDS, min_points=k.MIN_POINTS,
        floor_margin_db=k.FLOOR_MARGIN_DB, free_fixed_tol_db=k.FREE_FIXED_TOL_DB,
        max_point_spread_db=k.MAX_POINT_SPREAD_DB))


def compressed_steps(points, reference_cg_db, compression_db=1.0):
    """Drive levels whose fundamental gain is ``compression_db`` below small signal."""
    out = []
    for point in points:
        for tone in ("if1", "if2"):
            gain = point[f"p_{tone}_dbm"] - point["pin_dbm"]
            if gain < reference_cg_db - compression_db:
                out.append(f"{point['pin_dbm']:g} dBm {tone}: gain {gain:.3f} dB is more than "
                           f"{compression_db:g} dB below the small-signal {reference_cg_db:.3f} dB")
    return out


def at_floor(points):
    """Whether any IM3 or fundamental is missing or within the floor margin."""
    k = ka4()
    return any(not math.isfinite(p[f"p_{name}_dbm"])
               or p[f"p_{name}_dbm"] < p["floor_dbm"] + k.FLOOR_MARGIN_DB
               for p in points for name in k.REPORT_TONES)


def assess(levels, reference_cg_db, gate_failures=()):
    """Fit every path and classify the reading.

    ``levels``: {pin_dbm: {leg: {window: {tone: {method: peak_v}}}}}. Returns
    ``(iip3, fits, failures)``. ``iip3`` holds a value only for status ``ok``;
    for every other status the fits are stripped of intercepts too.
    """
    fits, points_by_path = {}, {}
    for leg in ("s1", "s2"):
        for window in WINDOWS:
            for method in METHODS:
                path = f"{leg}/{window}/{method}"
                points_by_path[path] = path_points(levels, leg, window, method)
                fits[path] = fit_path(points_by_path[path])

    floor = [path for path, points in points_by_path.items() if at_floor(points)]
    compressed = [f"{path} {line}" for path, points in points_by_path.items()
                  for line in compressed_steps(points, reference_cg_db)]
    unfit = [f"{path}: {redact(fit.get('reason', 'unknown'))}" for path, fit in fits.items() if fit["status"] != "ok"]
    gates = list(gate_failures)

    # M4 on the intercepts themselves, as KA4 does.
    if not unfit:
        for side in SIDES:
            for method in METHODS:
                value = {(leg, w): fits[f"{leg}/{w}/{method}"]["sidebands"][side]["iip3_free_dbm"]
                         for leg in ("s1", "s2") for w in WINDOWS}
                following = max(abs(value[leg, "w1"] - value[leg, "w2"]) for leg in ("s1", "s2"))
                halving = max(abs(value["s1", w] - value["s2", w]) for w in WINDOWS)
                gates.extend(convergence.convergence_failures(following, halving,
                                                              name=f"{side} {method} IIP3"))

    if gates:
        status, failures = "gate-failed", gates
    elif compressed:
        status, failures = "compression-contaminated", compressed
    elif unfit and floor:
        status, failures = "unavailable", unfit
    elif unfit:
        status, failures = "compression-contaminated", unfit
    else:
        status, failures = "ok", []

    iip3 = {"status": status}
    if status == "ok":
        head = fits["s1/w1/python_dft_v"]
        iip3.update({
            "path": "s1/w1/python_dft_v",
            "iip3_dbm": head["iip3_dbm"],
            "iip3_dbm_by_sideband": {side: head["sidebands"][side]["iip3_dbm"] for side in SIDES},
            "slopes_db_per_db": {side: {"fund": head["sidebands"][side]["slope_fund"],
                                        "im3": head["sidebands"][side]["slope_im3"]} for side in SIDES},
            "convention": head["convention"],
        })
    else:
        iip3["reason"] = f"IIP3 not reported ({status}): {failures[0]}"
        fits = {path: withhold(fit) for path, fit in fits.items()}
    return iip3, fits, failures


def redact(text):
    """A fit reason with any intercept value removed."""
    return re.sub(r"-?\d+(\.\d+)? dBm", "(withheld)", text)


def withhold(fit):
    """A fit without any intercept: slopes, residuals and reasons stay as diagnostics."""
    def clean(mapping):
        return {key: redact(value) if key == "reason" else value for key, value in mapping.items()
                if not key.startswith(("iip3_", "per_point_iip3"))}
    out = clean(fit)
    if "sidebands" in out:
        out["sidebands"] = {side: clean(sideband) for side, sideband in out["sidebands"].items()}
    return out


def read_levels(legs):
    """M1 and M4 on the four IF tones and the LO pin: (levels, deltas, gate failures)."""
    k, design = ka4(), v5()
    levels, deltas, failures = {}, {}, []
    for pin in sorted({leg["pin_dbm"] for leg in legs.values()}):
        runs = {leg["leg"]: leg for leg in legs.values() if leg["pin_dbm"] == pin}
        readings = runner.tone_readings(runs, k.BINS)
        lo_runs = {name: {**run, "samples": run["lo_samples"]} for name, run in runs.items()}
        lo_readings = runner.tone_readings(lo_runs, design.lo_bins())
        levels[pin] = readings
        deltas[f"{pin:g}"] = {}
        for label, group, tones in (("if", readings, k.REPORT_TONES), ("lo", lo_readings, ("lo",))):
            if any(value <= 0 for windows in group.values() for read in windows.values()
                   for tone in tones for value in read[tone].values()):
                failures.append(f"{pin:g} dBm {label}: missing positive tone for M1/M4")
                continue
            graded, errors = runner.grade_tones(group, tones)
            deltas[f"{pin:g}"][label] = graded
            failures.extend(f"{pin:g} dBm {line}" for line in errors)
    return levels, deltas, failures


# --- record --------------------------------------------------------------------


def protocol_block(cap_s, levels, steps, options=None):
    design, k = v5(), ka4()
    return {
        **runner.protocol_common(),
        # This run's step pair, over the runner's 12.5 / 6.25 ps defaults.
        "legs": {leg: f"{runner.step_ps(dt)} ps" for leg, dt in steps.items()},
        "step_s": steps["s1"], "step_halved_s": steps["s2"],
        "window_points": runner.step_plan(steps["s1"])[1],
        "window": "rectangular (coherent tones)",
        "sampling": ("the simulator's own IF time points (write, binary raw) resampled onto the protocol grid "
                     "by ten-point Lagrange interpolation (sim/bench/lib/resample.py, issue #274), the path "
                     "KA4 validates against its closed form; the deck FFT reads the resampled record in a "
                     "second, circuit-less ngspice pass"),
        "fft_length_by_step": {leg: runner.step_plan(dt)[1] for leg, dt in steps.items()},
        "ngspice_thread_limit": 1,
        # The .options card of every deck a reading ran, the KA4 deck included.
        "solver_options": SOLVER_OPTIONS if options is None else options,
        "bins": {name: k.BINS[name] for name in k.REPORT_TONES},
        "floor_bins": {name: k.BINS[name] for name in k.FLOOR_TONES},
        "tones_hz": k.coherence_tones_hz(),
        "pin_sweep_dbm_per_tone": list(levels),
        "ports": {
            "rf_source": f"two series tones behind {runner.RS_RF:g} ohm single-ended; per-tone available power",
            "lo_source": f"row R3: differential sine, {runner.RS_RF:g} ohm per leg, 0 dBm available total, low "
                         f"side, {design.LO_OC_SIDE_V:.7g} V peak per side open circuit, common mode "
                         f"{design.LO_COMMON_MODE_V} V",
            "load": f"R9: {runner.R_LOAD:g} ohm || {runner.C_LOAD * 1e12:g} pF across IF_P and IF_N",
            "enable": f"VBIAS_EN {design.VBIAS_EN_V:g} V",
        },
        "sideband": "SSB (no image tone)",
    }


def tolerances():
    k = ka4()
    return {**runner.protocol_tolerances(), "slope_fund": list(k.SLOPE_FUND_BOUNDS),
            "slope_im3": list(k.SLOPE_IM3_BOUNDS), "min_points": k.MIN_POINTS,
            "floor_margin_db": k.FLOOR_MARGIN_DB, "free_fixed_db": k.FREE_FIXED_TOL_DB,
            "per_point_spread_db": k.MAX_POINT_SPREAD_DB, "compression_db": 1.0}


def base_record(cap_s, levels, toolchain, known_answer, reference, steps, options=None):
    options = SOLVER_OPTIONS if options is None else options
    refine = round(math.log2(runner.DT_S / steps["s1"]))
    # A setting other than the bench's is spelled out, so the command reproduces
    # the record from any later default.
    override = "" if options == SOLVER_OPTIONS else "".join(f" --options {name}={value}" for name, value in options.items())
    return {
        "schema": 1,
        "bench": BENCH,
        "validation_step": "B-IP3",
        "kind": "simulated",
        "check": "spec/target-spec.md B-IP3 (row R7): two-tone IIP3 of design/mixer.spice at the typical corner",
        "row_claim": "none: R7 is a typ-corner reading; no row is claimed met",
        "corner": v5().CORNER,
        "toolchain": toolchain,
        "netlist": toolchain.get("design"),
        "known_answer": known_answer,
        "small_signal_reference": reference,
        "protocol": protocol_block(cap_s, levels, steps, options),
        "tolerances": tolerances(),
        "wall_clock_cap_s_per_leg": cap_s,
        "command": "sim/ip3-design/run.sh" + override + (f" --refine {refine}" if refine else ""),
        "date": runner.record_date(),
    }


def make_record(legs, *, cap_s, toolchain, known_answer, reference, steps, options=None):
    design = v5()
    levels, deltas, gate_failures = read_levels(legs)
    iip3, fits, failures = assess(levels, reference["cg_db"], gate_failures)
    extrema = {tag: {grid: design.device_report(leg["prints"], grid) for grid in design.GRIDS}
               for tag, leg in legs.items()}
    validity = design.model_validity(extrema)
    record = base_record(cap_s, levels, toolchain, known_answer, reference, steps, options)
    if not validity["inside"]:
        record["row_claim"] = "none: the cell is outside model validity, so this reading claims no row"
    record.update({
        "iip3": iip3,
        "fits": fits,
        "measured": {
            "tone_peak_v": {f"{pin:g}": value for pin, value in levels.items()},
            "power_dbm_s1_w1": {f"{p['pin_dbm']:g}": {key: value if math.isfinite(value) else None
                                                        for key, value in p.items() if key.startswith(("p_", "floor"))}
                                for p in path_points(levels, "s1", "w1", "python_dft_v")},
        },
        "deltas": deltas,
        "hbt_extrema": extrema,
        "model_validity": validity,
        "pass": not failures,
        "failures": failures,
        "wall_clock_s": {**{f"ngspice_{tag}": leg["wall_s"] for tag, leg in legs.items()},
                         **{f"fft_{tag}": leg["fft_wall_s"] for tag, leg in legs.items()}},
        "raw_time_points": {tag: leg["raw_time_points"] for tag, leg in legs.items()},
        "deck_sha256": {tag: leg["deck_sha256"] for tag, leg in legs.items()},
    })
    return record


def stopped_record(exc, completed, *, cap_s, toolchain, known_answer, reference, steps, levels, options=None):
    record = base_record(cap_s, levels, toolchain, known_answer, reference, steps, options)
    record.update({
        "status": "stopped",
        "iip3": {"status": "stopped", "reason": str(exc)},
        "stopped": {"reason": "wall-clock cap exceeded", "leg": exc.tag, "cap_s_per_leg": cap_s,
                    "note": "no partial number is reported as IIP3"},
        "pass": False,
        "failures": [str(exc)],
        "wall_clock_s": {**{f"ngspice_{tag}": wall for tag, wall in completed.items()},
                         f"ngspice_{exc.tag}": exc.wall_s},
    })
    return record


# --- simulator -----------------------------------------------------------------


def run_leg(ngspice, work, cap_s, pin, leg, dt, options=None):
    """One design leg: the capped transient, then the resampled record and its deck FFT."""
    options = SOLVER_OPTIONS if options is None else options
    tag = f"m{abs(pin):g}-{leg}"
    deck = compose_deck(pin, dt, f"samples-{tag}.txt", options)
    print(f"leg {tag}: launching ({dt * 1e12:g} ps, {pin:g} dBm per tone, {setting_label(options)}, "
          f"cap {cap_s:g} s)", flush=True)
    log, wall = runner.run_capped(ngspice, deck, work, tag, cap_s)
    print(f"leg {tag}: ngspice done in {wall:.1f} s; resampling the IF record", flush=True)
    stem = os.path.join(work, f"samples-{tag}")
    grid, samples, points = runner.resample_file(stem + "-raw.bin", dt)
    prints = runner.parse_prints(log)
    if prints["a_raw_points"] != points:
        raise RuntimeError(f"leg {tag}: {points} raw points written, {prints['a_raw_points']} counted in the deck")
    # The second pass is simulator time too: it gets what the transient left of the leg's cap.
    remaining = cap_s - wall
    if remaining <= 0:
        raise runner.CapExceeded(tag, cap_s, wall)
    try:
        bins, fft_wall = runner.fft_pass(ngspice, work, tag, dt, grid, samples, ka4().BINS, v5().IF_SENSE,
                                         "B-IP3", cap_s=remaining)
    except runner.CapExceeded as exc:
        raise runner.CapExceeded(tag, cap_s, wall + exc.wall_s) from exc
    prints.update(bins)
    return tag, {"pin_dbm": pin, "leg": leg, "dt_s": dt, "n_window": runner.step_plan(dt)[1], "wall_s": wall,
                 "fft_wall_s": fft_wall, "prints": prints, "samples": samples,
                 "lo_samples": runner.parse_samples(stem + "-lo.txt"),
                 "raw_time_points": points,
                 "deck_sha256": "sha256:" + hashlib.sha256(deck.encode("utf-8")).hexdigest()}


def probe(ngspice, work, cap_s, pins, reference, options=None):
    """12.5 ps legs only, for choosing drive levels. Writes no record."""
    k = ka4()
    for pin in pins:
        _, leg = run_leg(ngspice, work, cap_s, pin, "s1", runner.DT_S, options)
        tones = runner.tone_readings({"s1": leg}, k.BINS)["s1"]
        point = path_points({pin: {"s1": tones}}, "s1", "w1", "python_dft_v")[0]
        print(f"probe {pin:g} dBm: " + ", ".join(f"{n} {point[f'p_{n}_dbm']:.3f}" for n in k.REPORT_TONES)
              + f" dBm; floor {point['floor_dbm']:.1f}; gain {point['p_if1_dbm'] - pin:.3f} dB "
              f"(small signal {reference['cg_db']:.3f}); point IIP3 low "
              f"{pin + (point['p_if1_dbm'] - point['p_im3l_dbm']) / 2:.3f}, high "
              f"{pin + (point['p_if2_dbm'] - point['p_im3h_dbm']) / 2:.3f} dBm (probe only)", flush=True)


def reading_options(tokens):
    """Parse B-IP3 overrides before the same settings go to KA4 and the mixer."""
    # ngspice ignores unknown option names and treats case variants as one name.
    options = runner.parse_options(token.lower() for token in tokens)
    for name, value in options.items():
        if name == "method":
            if value not in ("gear", "trap"):
                raise ValueError("method must be gear or trap")
        elif name in ("reltol", "trtol"):
            if not re.fullmatch(r"[+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:e[+-]?[0-9]+)?", value):
                raise ValueError(f"{name} requires a positive decimal tolerance, got {value!r}")
            # ngspice scales the mantissa by the exponent separately: even
            # 0.001e309 overflows there although Python's float("0.001e309") is finite.
            mantissa, _, exponent = value.partition("e")
            tolerance = float(mantissa) * float("1e" + (exponent or "0"))
            if tolerance <= 0 or not math.isfinite(tolerance):
                raise ValueError(f"{name} requires a positive finite tolerance, got {value!r}")
        else:
            raise ValueError(f"unsupported B-IP3 option {name!r}; choose reltol, trtol or method")
    return options


# --- solver sweep (a diagnostic: one drive level, no fit) -----------------------

# The two M4 findings: the sweep's measurement, not a failure of the diagnostic.
CONVERGENCE_MARKS = ("following-window delta", "step-halving delta")


def sweep_settings(tokens):
    """``(name, options)`` for each sweep token; ``default`` is the empty setting."""
    settings = []
    for token in tokens:
        options = {} if token == DEFAULT_SETTING else runner.parse_options([token])
        if any(name == token for name, _ in settings):
            raise ValueError(f"repeated solver setting {token!r}")
        settings.append((token, options))
    return settings


def step_deltas(levels):
    """Change of each IF tone from the protocol step to its halving, in dB
    (positive when the step reads higher), by window and method."""
    (pin,) = levels
    return {name: {window: {method: runner.db20(levels[pin]["s1"][window][name][method]
                                                 / levels[pin]["s2"][window][name][method])
                            for method in METHODS} for window in WINDOWS}
            for name in ka4().REPORT_TONES}


def power_dbm(levels, leg):
    """Delivered power of each reported tone in the analysis window, Python DFT."""
    k = ka4()
    (pin,) = levels
    return {name: k.delivered_power_dbm(levels[pin][leg]["w1"][name]["python_dft_v"]) for name in k.REPORT_TONES}


def worst_db(deltas, tones):
    """The largest |step-halving change| over the tones, windows and methods."""
    return max(abs(value) for tone in tones for window in deltas[tone].values() for value in window.values())


def setting_label(options):
    """A setting as the logs spell it: its card's text, or the defaults."""
    return runner.options_card(options).removeprefix(".options ").strip() or "ngspice defaults"


def sweep_setting(ngspice, work, cap_s, pin, steps, name, options):
    """Both protocol legs of one solver setting at ``pin``, in a directory of their own.

    Each setting keeps its decks, samples and logs: the leg tags repeat
    between settings. The returned block carries the tones, their step
    deltas, the simulator's own time-point count, and the failures of the
    diagnostic itself (M1, a missing tone); the M4 findings are listed apart,
    as the default setting is there to fail them.
    """
    setting_work = tempfile.mkdtemp(dir=work, prefix="setting-")
    # preflight.prepare() (sim/bench/preflight.py) makes these three symlinks;
    # readlink() raises OSError if it ever copies them instead.
    for link in ("models", "osdi", "mixer.spice"):
        os.symlink(os.readlink(os.path.join(work, link)), os.path.join(setting_work, link))
    legs = {}
    for leg, dt in steps.items():
        _, legs[leg] = run_leg(ngspice, setting_work, cap_s, pin, leg, dt, options)
    levels, deltas, failures = read_levels(legs)
    return {"name": name, "options": options, "pin_dbm_per_tone": pin,
            "legs": {leg: {"deck_sha256": data["deck_sha256"], "wall_s": data["wall_s"],
                           "raw_time_points": data["raw_time_points"]} for leg, data in legs.items()},
            "power_dbm": {leg: power_dbm(levels, leg) for leg in ("s1", "s2")},
            "deltas": deltas[f"{pin:g}"], "step_halving_db": step_deltas(levels),
            "failures": [line for line in failures if not any(mark in line for mark in CONVERGENCE_MARKS)],
            "m4_failures": [line for line in failures if any(mark in line for mark in CONVERGENCE_MARKS)]}


def sweep_line(setting):
    """One setting's result: the IM3 and IF-tone step deltas, and what the legs cost."""
    deltas, points = setting["step_halving_db"], setting["legs"]
    first, halved = setting["power_dbm"]["s1"], setting["power_dbm"]["s2"]
    return (f"{setting['name']} ({setting_label(setting['options'])}): IM3 step-halving "
            f"{worst_db(deltas, ('im3l', 'im3h')):.4f} dB, IF tones {worst_db(deltas, ('if1', 'if2')):.4f} dB; "
            f"IM3 low {first['im3l']:.3f} -> {halved['im3l']:.3f} dBm, "
            f"high {first['im3h']:.3f} -> {halved['im3h']:.3f} dBm; "
            f"time points {points['s1']['raw_time_points']:.6g} / {points['s2']['raw_time_points']:.6g}; "
            f"wall {points['s1']['wall_s']:.0f} / {points['s2']['wall_s']:.0f} s")


def sweep_record(settings, *, pin, cap_s, toolchain, known_answer, steps, command):
    """The solver-sweep record: the step deltas of each setting, and no IIP3 anywhere."""
    protocol = protocol_block(cap_s, (pin,), steps)
    # Every setting names its own options under "settings"; one value here would read as theirs.
    del protocol["solver_options"]
    failures = [f"{setting['name']}: {line}" for setting in settings for line in setting["failures"]]
    return {
        "schema": 1,
        "bench": BENCH,
        "kind": "simulated",
        "check": "step-sensitivity diagnostic of sim/ip3-design: the step-halving change of every IF tone of "
                 "design/mixer.spice at one drive level under each solver setting; not a reading",
        "validation_step": "B-IP3",
        "row_claim": "none: a one-level solver diagnostic; no IIP3 is fitted and no row is claimed",
        "iip3": {"status": "diagnostic", "reason": "one drive level per setting: no slope fit, so no IIP3"},
        "corner": v5().CORNER,
        "toolchain": toolchain,
        "netlist": toolchain.get("design"),
        "known_answer": known_answer,
        "protocol": protocol,
        "tolerances": tolerances(),
        "wall_clock_cap_s_per_leg": cap_s,
        "command": command,
        "date": runner.record_date(),
        "settings": settings,
        "pass": not failures,
        "failures": failures,
    }


def solver_sweep(ngspice, work, pin, steps, settings, record_path, *, cap_s, toolchain, known_answer):
    """Run every setting in turn and record their step-halving deltas; no IIP3.

    A leg that reaches the cap ends the sweep: the record names the setting
    and keeps the settings that completed, and the exit code is the stopped
    one. Otherwise the exit code is the record's ``pass``, which is about the
    diagnostic itself (every leg completed, M1 clean), never about M4.
    """
    command = "sim/ip3-design/run.sh --solver-sweep " + " ".join(name for name, _ in settings)
    refine = round(math.log2(runner.DT_S / steps["s1"]))
    command += f" --refine {refine}" if refine else ""
    if pin != PIN_SWEEP_DBM[0]:
        command += f" --pin-dbm {pin:g}"
    results, stopped = [], None
    for name, options in settings:
        try:
            results.append(sweep_setting(ngspice, work, cap_s, pin, steps, name, options))
        except runner.CapExceeded as exc:
            stopped = {"reason": "wall-clock cap exceeded", "setting": name, "leg": exc.tag,
                       "cap_s_per_leg": cap_s, "wall_s": exc.wall_s,
                       "note": "the settings after the one that stopped are absent"}
            print(f"STOPPED: {exc}")
            break
        print(sweep_line(results[-1]), flush=True)
    record = sweep_record(results, pin=pin, command=command, cap_s=cap_s, toolchain=toolchain,
                           known_answer=known_answer, steps=steps)
    if stopped:
        record.update({"stopped": stopped, "pass": False,
                       "failures": [*record["failures"], f"{stopped['setting']}: {stopped['leg']} reached the cap"]})
    path = runner.save_bench_record(HERE, record_path, record, suffix="solver")
    if stopped:
        print(f"record: {path}  (sweep stopped, no IIP3 to report)")
        return EXIT_STOPPED
    summary = ("B-IP3 solver sweep (simulated, typ corner; one drive level, no IIP3): " + "; ".join(
        f"{setting['name']} IM3 step-halving {worst_db(setting['step_halving_db'], ('im3l', 'im3h')):.4f} dB"
        for setting in results))
    return runner.bench_report(summary, path, record["failures"])


def summary_line(record):
    iip3 = record["iip3"]
    validity = record["model_validity"]
    head = (f"IIP3 = {iip3['iip3_dbm']:.3f} dBm (low {iip3['iip3_dbm_by_sideband']['low']:.3f}, high "
            f"{iip3['iip3_dbm_by_sideband']['high']:.3f})" if iip3["status"] == "ok" else iip3["reason"])
    return (f"B-IP3 (simulated, typ corner; no row claimed): {head}; model validity: "
            f"{'inside' if validity['inside'] else 'OUTSIDE'}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="B-IP3: two-tone IIP3 of design/mixer.spice.")
    runner.add_bench_args(ap, os.path.join(ROOT, ".tools", "ip3-work"))
    ap.add_argument("--cap-minutes", type=float, default=CAP_MINUTES,
                    help="wall-clock cap per ngspice leg in minutes (default: %(default)s)")
    ap.add_argument("--refine", type=int, default=0, choices=(0, 1),
                    help="halve both protocol steps this many times (when the halved-step gate fails)")
    ap.add_argument("--probe", type=float, nargs="+", metavar="DBM",
                    help="12.5 ps legs at these per-tone levels, printout only")
    ap.add_argument("--solver-sweep", nargs="+", metavar="SETTING",
                    help="diagnostic: both steps at --pin-dbm under each solver setting in turn ('default', or "
                         "NAME=VALUE[,NAME=VALUE]); records their step-halving deltas and no IIP3")
    ap.add_argument("--pin-dbm", type=float, default=PIN_SWEEP_DBM[0],
                    help="--dump-deck only, and the drive level of --solver-sweep (default: %(default)s)")
    ap.add_argument("--options", action="append", metavar="NAME=VALUE[,NAME=VALUE]",
                    help="override the solver settings for a reading or probe, including KA4. "
                         "Use reltol, trtol or method (gear/trap), each name once across all flags")
    args = ap.parse_args(argv)
    if args.cap_minutes <= 0:
        ap.error("--cap-minutes must be positive")
    settings = None
    if args.solver_sweep and args.probe:
        ap.error("--solver-sweep and --probe are separate diagnostics; give one of them")
    if args.solver_sweep and args.options is not None:
        ap.error("--solver-sweep names a setting per token; no --options with it")
    if args.solver_sweep:
        try:
            settings = sweep_settings(args.solver_sweep)
        except ValueError as exc:
            ap.error(str(exc))
    options = SOLVER_OPTIONS
    if args.options is not None:
        try:
            options = reading_options(args.options)
        except ValueError as exc:
            ap.error(str(exc))
    if args.dump_deck:
        sys.stdout.write(compose_deck(args.pin_dbm, leg_steps(args.refine)["s1"], "samples-s1.txt", options))
        return 0

    version = runner.require_pinned_ngspice(args.ngspice, "B-IP3")
    if not runner.coherence_gate("B-IP3", ka4().coherence_tones_hz()):
        return 1
    os.makedirs(args.workdir, exist_ok=True)
    work = tempfile.mkdtemp(dir=os.path.abspath(args.workdir), prefix="run-")
    known_answer = run_ka4(args.ngspice, work, options)    # refuses before any PDK leg
    design_preflight(work)                              # netlist, PDK closure and OSDI hashes
    toolchain = v5().pins(version)
    cap_s = args.cap_minutes * 60.0
    steps = leg_steps(args.refine)
    if settings:
        return solver_sweep(args.ngspice, work, args.pin_dbm, steps, settings, args.record,
                            cap_s=cap_s, toolchain=toolchain, known_answer=known_answer)
    reference = small_signal_reference(toolchain["design"]["mixer.spice"])
    if args.probe:
        try:
            probe(args.ngspice, work, cap_s, args.probe, reference, options)
        except runner.CapExceeded as exc:
            print(f"STOPPED: {exc}")
            return EXIT_STOPPED
        return 0

    print(f"B-IP3: wall-clock cap {cap_s:g} s per ngspice leg, {setting_label(options)}, "
          f"{len(PIN_SWEEP_DBM) * len(steps)} legs ({', '.join(f'{dt * 1e12:g} ps' for dt in steps.values())}); "
          f"scratch {work}", flush=True)
    context = {"cap_s": cap_s, "toolchain": toolchain, "known_answer": known_answer, "reference": reference,
               "steps": steps, "options": options}
    legs = {}
    t0 = time.monotonic()
    try:
        for pin in PIN_SWEEP_DBM:
            for leg, dt in steps.items():
                tag, data = run_leg(args.ngspice, work, cap_s, pin, leg, dt, options)
                legs[tag] = data
    except runner.CapExceeded as exc:
        record = stopped_record(exc, {tag: leg["wall_s"] for tag, leg in legs.items()},
                                levels=PIN_SWEEP_DBM, **context)
    else:
        record = make_record(legs, **context)
    record["wall_clock_s"]["post_processing"] = (time.monotonic() - t0
                                                 - sum(record["wall_clock_s"].values()))
    path = runner.save_bench_record(HERE, args.record, record, suffix="ip3")
    if record.get("status") == "stopped":
        print(f"STOPPED: {record['iip3']['reason']}\nrecord: {path}  (no IIP3 reported)")
        return EXIT_STOPPED
    return runner.bench_report(summary_line(record), path, record["failures"])


if __name__ == "__main__":
    sys.exit(main())
