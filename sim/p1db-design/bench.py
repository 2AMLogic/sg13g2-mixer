#!/usr/bin/env python3
"""B-P1 -- input P1dB from a single-tone drive sweep (``spec/target-spec.md``).

One sweep procedure (:func:`run_sweep`) serves the known answer and the
design. It reads the small-signal gain at -40 dBm, checks it against a
-46 dBm reading, raises the drive in 1 dB steps until the conversion gain
has fallen 1 dB, interpolates the available input power at
``CG_ref - 1 dB`` and checks step halving at both ends of the bracket. No
third-order relation is assumed and nothing is extrapolated.

Known answer (no PDK): ``y = a1*x + a3*x^3`` ahead of an ideal multiplier.
For ``x = A cos(wt)`` the fundamental of ``y`` is
``(a1 + 3*a3*A^2/4) * A cos(wt)``, so the gain is 1 dB down where
``1 + 3*a3*A^2/(4*a1) = 10^(-1/20)``::

    A_1dB^2 = 4 * a1 * (1 - 10^(-1/20)) / (3 * |a3|)

The fixture's RF input is 50 ohm behind a 50 ohm source, so the source's
open-circuit peak is ``2*A`` and the available power ``(2*A)^2 / (8*50)``.
The linear control (``a3 = 0``) must report "not reached". Both must pass
before a design leg starts.

Design (``--design``): the V5 fixture of ``design/mixer.spice`` at the typ
corner. **Simulated, one corner: a reading of R8; no row is claimed met.**

Usage: bench.py [--design] [--jobs N] [--ngspice PATH] [--record PATH]
       bench.py --dump-deck [--design] [--pin-dbm DBM]
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import importlib.util
import json
import math
import os
import platform
import sys
import tempfile
import time
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)

from sim.bench import runner                                     # noqa: E402
from sim.bench.lib import coherent, convergence                 # noqa: E402

BENCH = "p1db-design"
REF_DBM = -40.0               # B-P1 start: the small-signal baseline
REF_LOW_DBM = -46.0           # 6 dB below it: the small-signal check
STEP_DBM = 1.0
DROP_DB = 1.0
BOUND_KA_DBM = -10.0          # sweep bounds, fixed before launch
BOUND_DESIGN_DBM = 0.0
CAP_MINUTES = 20              # per ngspice leg
KA_TOL_DB = 0.1               # known answer: |recovered - closed form| in input dB
REF_MAX_DB = 0.2              # -40 vs -46 dBm, and -40 dBm vs the V5 record
POLY_A1, POLY_A3 = 1.0, -30.0
A_LO, K_MULT, R_IN = 0.2236, 1.0, 50.0
V5_RECORD = "sim/v5-design-cg/records/2026-12-24T114707828947Z-v5.json"
IF_NODE, IF_BIN = "ifd", {"if": runner.BIN_IF}
FULL, HALF = "s1", "s2"
WINDOWS = ("w1", "w2")
EXIT_STOPPED = 2

_v5 = None


def v5():
    """The V5 bench module, loaded only for the design stage (as B-S11 does)."""
    global _v5
    if _v5 is None:
        spec = importlib.util.spec_from_file_location(
            "v5_design_cg_bench", os.path.join(ROOT, "sim", "v5-design-cg", "bench.py"))
        _v5 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_v5)
    return _v5


# --- closed form and conversions --------------------------------------------


def available_w(dbm):
    return 1e-3 * 10.0 ** (dbm / 10.0)


def source_oc_v(dbm):
    """Open-circuit peak voltage of the 50 ohm source at ``dbm`` available."""
    return math.sqrt(8.0 * runner.RS_RF * available_w(dbm))


def expected_p1db_dbm(a1, a3):
    """Available source power at the single-tone 1 dB point; None for a3 = 0."""
    if a3 == 0:
        return None
    amplitude = math.sqrt(4.0 * a1 * (1.0 - 10.0 ** (-DROP_DB / 20.0)) / (3.0 * abs(a3)))
    v_oc = amplitude * (runner.RS_RF + R_IN) / R_IN
    return runner.db10(v_oc ** 2 / (8.0 * runner.RS_RF) / 1e-3)


def if_power_dbm(peak_v):
    return runner.db10(peak_v ** 2 / (2.0 * runner.R_LOAD) / 1e-3)


def cg_db(if_peak_v, dbm):
    """IF-tone power in the R9 load over RF available power (row R5's gain)."""
    return if_power_dbm(if_peak_v) - dbm


# --- decks -------------------------------------------------------------------


def ka_body(dbm, a3):
    rf_ghz = runner.source_frequency(runner.F_RF, 1e9)
    lo_ghz = runner.source_frequency(runner.F_LO, 1e9)
    cubic = "" if a3 == 0 else f" + ({a3:g}) * V(rf) * V(rf) * V(rf)"
    return f"""* B-P1 known answer (simulated, behavioural, no PDK): y = {POLY_A1:g}*x + ({a3:g})*x^3, then an ideal multiplier.
* RF: {dbm:g} dBm available from {runner.RS_RF:g} ohm into {R_IN:g} ohm; LO {A_LO} V peak, low side; R9 load.
vrf src 0 SIN(0 {source_oc_v(dbm):.12g} {rf_ghz}g)
rs src rf {runner.RS_RF:g}
rin rf 0 {R_IN:g}
vlo lo 0 SIN(0 {A_LO} {lo_ghz}g)
bnl nl 0 V = {POLY_A1:g} * V(rf){cubic}
bif {IF_NODE} 0 V = {K_MULT:g} * V(nl) * V(lo)
rl {IF_NODE} 0 {runner.R_LOAD / 1e3:g}k
cl {IF_NODE} 0 {runner.C_LOAD * 1e12:g}p
"""


def ka_deck(dbm, dt_s, samples, a3):
    return runner.render_deck(IF_BIN, ka_body(dbm, a3), IF_NODE, dt_s, samples)


def if_pin_lines(dt_s):
    """IF pin extrema and mean over the analysis window, on the simulator's own points."""
    n_window = runner.step_plan(dt_s)[1]
    bounds = f"[[{float(runner.DISCARD_S)!r},{float(runner.DISCARD_S + n_window * dt_s)!r}]]"
    lines = ["setplot tran1", "let xp = v(IF_P)", "let xn = v(IF_N)", "let xd = v(IF_P)-v(IF_N)"]
    for name in ("p", "n", "d"):
        for fn, label in (("vecmax", "max"), ("vecmin", "min"), ("mean", "mean")):
            lines += [f"let a_if{name}_{label} = {fn}(x{name}{bounds})", f"print a_if{name}_{label}"]
    return "\n".join(lines) + "\n"


def design_deck(dbm, dt_s, samples):
    """The V5 leg deck (fixture, record, device reads) plus the IF pin reads."""
    head, end, tail = v5().compose_deck(dbm, dt_s, samples).rpartition(".endc")
    return f"{head}{if_pin_lines(dt_s)}{end}{tail}"


# --- one leg -----------------------------------------------------------------


def leg_tag(group, dbm, leg):
    return f"{group}-m{abs(dbm):g}-{leg}"


def grade_leg(log_prints, samples, n_window, dbm, where):
    """The IF reading of one leg in both windows: M1 and the following window."""
    peaks, failures = {}, []
    for window, part in zip(WINDOWS, runner.windows(samples, n_window)):
        peaks[window] = {"deck": runner.finite(log_prints[f"a_{window}_if"]),
                         "python": coherent.dft_amplitude(part, runner.BIN_IF)}
    if any(value <= 0 for methods in peaks.values() for value in methods.values()):
        return {"cg_db": None, "if_peak_v": peaks, "failures": [f"{where}: missing positive IF tone"]}
    m1 = max(abs(runner.db20(m["deck"] / m["python"])) for m in peaks.values())
    following = max(abs(runner.db20(peaks["w1"][k] / peaks["w2"][k])) for k in ("deck", "python"))
    if m1 >= coherent.DECK_VS_PYTHON_MAX_DB:
        failures.append(f"{where} deck FFT vs DFT: {m1:.4f} dB >= {coherent.DECK_VS_PYTHON_MAX_DB}")
    failures += convergence.convergence_failures(following, None, name=where)
    return {"cg_db": {w: cg_db(m["python"], dbm) for w, m in peaks.items()}, "if_peak_v": peaks,
            "m1_db": m1, "following_window_db": following, "failures": failures}


def design_diagnostics(prints):
    design = v5()
    extrema = {grid: design.device_report(prints, grid) for grid in design.GRIDS}
    pins = {}
    for name, key in (("IF_P", "p"), ("IF_N", "n"), ("differential", "d")):
        high, low = prints[f"a_if{key}_max"], prints[f"a_if{key}_min"]
        pins[name] = {"max_v": high, "min_v": low, "mean_v": prints[f"a_if{key}_mean"],
                      "peak_swing_v": (high - low) / 2.0}
    outside = any(e["faults"] for report in extrema.values() for e in report["hbt"].values())
    return {"if_pins": pins, "hbt_extrema": extrema,
            "model_window": "outside" if outside else "inside"}


class Legs:
    """Runs legs, up to ``jobs`` at a time, each one ``ngspice -b`` under the cap."""

    def __init__(self, ngspice, workdir, cap_s, jobs, group, deck_for, diagnose=None, say=print,
                 deadline=None):
        self.ngspice, self.workdir, self.cap_s, self.jobs = ngspice, workdir, cap_s, jobs
        self.group, self.deck_for, self.diagnose, self.say = group, deck_for, diagnose, say
        self.deadline = deadline

    def one(self, dbm, leg, cap_s):
        dt = runner.leg_steps()[leg]
        tag = leg_tag(self.group, dbm, leg)
        stem = f"samples-{tag}"
        deck = self.deck_for(dbm, dt, f"{stem}.txt")
        self.say(f"leg {tag}: launching")
        log, wall = runner.run_capped(self.ngspice, deck, self.workdir, tag, cap_s)
        prints = runner.parse_prints(log)
        samples = runner.parse_samples(os.path.join(self.workdir, f"{stem}.txt"))
        out = grade_leg(prints, samples, runner.step_plan(dt)[1], dbm, tag)
        if self.diagnose:
            out.update(self.diagnose(prints))
        for path in Path(self.workdir).glob(f"{stem}*.txt"):
            path.unlink()            # the record keeps the readings, not the traces
        out.update(wall_s=wall, deck_sha256="sha256:" + hashlib.sha256(deck.encode()).hexdigest())
        self.say(f"leg {tag}: {wall:.1f} s, CG {out['cg_db'] and out['cg_db']['w1']}")
        return out

    def attempt(self, request):
        dbm, leg = request
        tag = leg_tag(self.group, dbm, leg)
        start = time.monotonic()
        cap = self.cap_s if self.deadline is None else min(self.cap_s, self.deadline - start)
        try:
            if cap <= 0:
                raise runner.CapExceeded(tag, 0, 0)
            return self.one(dbm, leg, cap)
        except runner.CapExceeded as exc:
            status, reason, wall = "cap_exceeded", str(exc), exc.wall_s
            if cap < self.cap_s:
                reason = f"{tag}: run budget exhausted" + (" before launch" if cap <= 0 else "")
        except (RuntimeError, OSError, ValueError, KeyError) as exc:
            status, reason, wall = "simulator_failed", str(exc), time.monotonic() - start
            # In batch mode ngspice often writes its only diagnostic to -o.
            log = Path(self.workdir, f"run-{tag}.log")
            try:
                lines = log.read_text(errors="replace").splitlines()
            except OSError:
                lines = []
            terms = ("error", "failed", "fatal", "aborted", "timestep too small")
            diagnostics = [line for line in lines if any(term in line.lower() for term in terms)]
            if diagnostics:
                reason += "\n" + "\n".join(diagnostics[-5:])[-2000:]
        self.say(f"leg {tag}: {reason}")
        return {"status": status, "tag": tag, "input_available_dbm": dbm,
                "step": leg, "wall_s": wall, "reason": reason}

    def __call__(self, requests):
        """Measure a standalone batch, returning results in request order."""
        with concurrent.futures.ThreadPoolExecutor(max_workers=self.jobs) as pool:
            return dict(zip(requests, pool.map(self.attempt, requests)))


# --- the sweep (shared by the known answer and the design) --------------------


def interpolate(low_dbm, low_drop, high_dbm, high_drop):
    """Input dBm where the drop reaches DROP_DB, inside one adjacent bracket."""
    if not low_drop < DROP_DB <= high_drop:
        raise ValueError(f"not a bracket: drops {low_drop}, {high_drop}")
    return low_dbm + (DROP_DB - low_drop) / (high_drop - low_drop) * (high_dbm - low_dbm)


def halving_delta_db(full, half):
    return max(abs(runner.db20(full["if_peak_v"][w][k] / half["if_peak_v"][w][k]))
               for w in WINDOWS for k in ("deck", "python"))


def check_reference(readings, v5_cg_db):
    """Validate the small-signal gain used by each crossing calculation."""
    deltas, failures = {}, []
    for step in (FULL, HALF):
        high = readings[REF_DBM, step]["cg_db"]
        low = readings[REF_LOW_DBM, step]["cg_db"]
        deltas[step] = {}
        for window in WINDOWS:
            delta = abs(high[window] - low[window])
            deltas[step][window] = delta
            if not delta < REF_MAX_DB:
                failures.append(f"-40 vs -46 dBm {step}/{window}: {delta:.4f} dB >= {REF_MAX_DB}")

    reference = readings[REF_DBM, FULL]["cg_db"]["w1"]
    v5_delta = None if v5_cg_db is None else abs(reference - v5_cg_db)
    if v5_delta is not None and not v5_delta < REF_MAX_DB:
        failures.append(f"-40 dBm vs V5: {v5_delta:.4f} dB >= {REF_MAX_DB}")
    return {"cg_ref_db": reference, "cg_low_drive_db": readings[REF_LOW_DBM, FULL]["cg_db"]["w1"],
            "low_drive_deltas_db": deltas,
            "low_drive_delta_db": max(max(row.values()) for row in deltas.values()),
            "v5_cg_db": v5_cg_db, "v5_delta_db": v5_delta, "limit_db": REF_MAX_DB}, failures


def check_crossing(readings, low, high):
    """Recompute the bracket against each step and window's own reference."""
    candidates, failures = {}, []
    for leg in (FULL, HALF):
        candidates[leg] = {}
        for window in WINDOWS:
            ref = readings[REF_DBM, leg]["cg_db"][window]
            drops = [ref - readings[d, leg]["cg_db"][window] for d in (low, high)]
            crossing = None
            if drops[0] < DROP_DB <= drops[1]:
                pin = interpolate(low, drops[0], high, drops[1])
                crossing = {"input_available_dbm": pin, "if_output_dbm": pin + ref - DROP_DB}
            else:
                failures.append(f"P1dB {leg}/{window}: no crossing inside [{low:g}, {high:g}] dBm")
            candidates[leg][window] = crossing
    deltas = {}
    if not failures:
        for figure in ("input_available_dbm", "if_output_dbm"):
            following = max(abs(row["w1"][figure] - row["w2"][figure]) for row in candidates.values())
            halving = max(abs(candidates[FULL][w][figure] - candidates[HALF][w][figure])
                          for w in WINDOWS)
            deltas[figure] = {"following_window_db": following, "step_halving_db": halving}
            failures += convergence.convergence_failures(following, halving, name=f"P1dB {figure}")
    return {"candidates": candidates, "max_deltas_db": deltas}, failures


class RequiredLegsStopped(Exception):
    """A leg needed for the current sweep decision did not finish."""

    def __init__(self, legs):
        self.legs = legs


def run_sweep(measure, bound_dbm, *, jobs=None, v5_cg_db=None):
    """B-P1 with simulator legs or a batch function ``measure(requests)``.

    ``status`` is one of ``crossing``, ``not_reached`` (the sweep completed to
    its bound), ``reference_failed``, ``gate_failed``, ``simulator_failed`` or ``cap_exceeded``.
    ``p1db`` is present only for ``crossing``.
    """
    if jobs is None:
        jobs = measure.jobs if isinstance(measure, Legs) else 1
    readings, stopped, pending = {}, {}, {}
    launched = []
    out = {"status": None, "bound_dbm": bound_dbm, "bracket_dbm": None, "p1db": None, "failures": []}

    def store(key, result):
        if "reason" in result:
            stopped[key] = result
        else:
            readings[key] = result

    def launch(requests):
        keys = [key for key in requests if key not in readings]
        launched.extend(keys)
        if isinstance(measure, Legs):
            for key in keys:
                pending[key] = pool.submit(measure.attempt, key)
        else:
            for key, result in measure(keys).items():
                store(key, result)

    def stop(status, failures):
        out.update(status=status, failures=failures)
        return out, readings

    def required_failures(*keys):
        """Check only the legs required for the current decision."""
        for key in keys:
            if key in pending:
                store(key, pending.pop(key).result())
        blocked = [stopped[key] for key in keys if key in stopped]
        if blocked:
            raise RequiredLegsStopped(blocked)
        return [line for key in keys for line in readings[key]["failures"]]

    def gain(dbm, window="w1"):
        return readings[dbm, FULL]["cg_db"][window]

    def halve(*drives):
        """Step halving at ``drives``; records each delta, returns failures."""
        keys = [(dbm, HALF) for dbm in drives]
        launch(keys)
        failures = required_failures(*keys)
        for dbm in drives:
            if readings[dbm, FULL]["cg_db"] and readings[dbm, HALF]["cg_db"]:
                delta = halving_delta_db(readings[dbm, FULL], readings[dbm, HALF])
                readings[dbm, FULL]["step_halving_db"] = delta
                failures += convergence.convergence_failures(0.0, delta, name=f"{dbm:g} dBm")
        return failures

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=jobs)
    try:
        refs = (REF_DBM, REF_LOW_DBM)
        keys = [(dbm, FULL) for dbm in refs]
        launch(keys)
        failures = required_failures(*keys)
        if not failures:
            failures = halve(*refs)
        if failures:
            return stop("reference_failed", failures)
        out["reference"], failures = check_reference(readings, v5_cg_db)
        if failures:
            return stop("reference_failed", failures)

        count = int(round((bound_dbm - REF_DBM) / STEP_DBM))
        drives = [REF_DBM + STEP_DBM * i for i in range(1, count + 1)]
        previous = REF_DBM
        for start in range(0, len(drives), jobs):
            batch = drives[start:start + jobs]
            launch([(dbm, FULL) for dbm in batch])
            for dbm in batch:
                # Consume in drive order. Idle workers can confirm the first
                # bracket while higher drives are still running.
                failures = required_failures((dbm, FULL))
                if failures:
                    return stop("gate_failed", failures)
                # The first threshold reached in either window fixes the candidate bracket.
                if all(gain(REF_DBM, w) - gain(dbm, w) < DROP_DB for w in WINDOWS):
                    previous = dbm
                    continue
                out["bracket_dbm"] = [previous, dbm]
                failures = halve(previous, dbm)
                if failures:
                    return stop("gate_failed", failures)
                check, failures = check_crossing(readings, previous, dbm)
                out["crossing_check"] = check
                if failures:
                    return stop("gate_failed", failures)
                candidates = check["candidates"]
                out["p1db"] = {
                    **candidates[FULL]["w1"], "cg_at_p1db_db": gain(REF_DBM) - DROP_DB,
                    "input_available_dbm_halved_step": candidates[HALF]["w1"]["input_available_dbm"],
                    "local_slope_db_per_db": (gain(previous) - gain(dbm)) / (dbm - previous),
                }
                return stop("crossing", [])
        return stop("not_reached", [])
    except RequiredLegsStopped as exc:
        # Preserve the timeout exit code if any of these required legs hit its cap.
        first = next((leg for leg in exc.legs if leg["status"] == "cap_exceeded"), exc.legs[0])
        out["stopped_leg"] = first["tag"]
        return stop(first["status"], [leg["reason"] for leg in exc.legs])
    except runner.CapExceeded as exc:
        # A measurement provider can also propagate a runner timeout directly.
        out["stopped_leg"] = exc.tag
        out.setdefault("stopped_legs", []).append(
            {"tag": exc.tag, "status": "cap_exceeded", "wall_s": exc.wall_s, "reason": str(exc)})
        return stop("cap_exceeded", [str(exc)])
    finally:
        # Keep every launched leg, including diagnostic results above the bracket.
        pool.shutdown()
        for key, future in pending.items():
            store(key, future.result())
        if stopped:
            out["stopped_legs"] = [stopped[key] for key in launched if key in stopped]


# --- record ------------------------------------------------------------------


def sweep_block(out, readings):
    """The sweep outcome plus every evaluated drive, in drive order."""
    reference = out.get("reference", {}).get("cg_ref_db")
    bracket = out["bracket_dbm"]
    drives = []
    for dbm in sorted({dbm for dbm, _ in readings}):
        full = readings.get((dbm, FULL))
        if full is None:
            continue
        cg = full["cg_db"] and full["cg_db"]["w1"]
        entry = {"input_available_dbm": dbm, "cg_db": cg,
                 "if_fundamental_dbm": None if cg is None else cg + dbm,
                 "drop_db": None if cg is None or reference is None else reference - cg,
                 "role": ("low-drive reference check" if dbm == REF_LOW_DBM else
                          "beyond the first bracket" if bracket and dbm > bracket[1] else "sweep"),
                 "full_step": full}
        if (dbm, HALF) in readings:
            entry["halved_step"] = readings[dbm, HALF]
        drives.append(entry)
    return {**out, "drives": drives}


def known_answer(out_cubic, out_linear):
    """Grade the two PDK-free sweeps: (summary, failures)."""
    expected = expected_p1db_dbm(POLY_A1, POLY_A3)
    recovered = out_cubic["p1db"] and out_cubic["p1db"]["input_available_dbm"]
    error = None if recovered is None else recovered - expected
    failures = []
    if out_cubic["status"] != "crossing" or error is None or not abs(error) <= KA_TOL_DB:
        failures.append(f"known answer: status {out_cubic['status']}, error {error} dB, "
                        f"tolerance {KA_TOL_DB} dB")
    if out_linear["status"] != "not_reached" or out_linear["p1db"] is not None:
        failures.append(f"linear control: status {out_linear['status']}, expected not_reached")
    return {"a1": POLY_A1, "a3": POLY_A3, "expected_p1db_dbm": expected,
            "recovered_p1db_dbm": recovered, "error_db": error, "tolerance_db": KA_TOL_DB,
            "linear_control_status": out_linear["status"], "pass": not failures}, failures


def v5_reference():
    """The same-netlist V5 -40 dBm gain; refuses a record of another netlist."""
    with open(os.path.join(ROOT, V5_RECORD), encoding="utf-8") as fh:
        record = json.load(fh)
    pinned = record["toolchain"]["design"]["mixer.spice"]
    current = "sha256:" + v5().sha256(v5().NETLIST)
    if pinned != current or not record["pass"]:
        raise SystemExit(f"{V5_RECORD} is not a passing record of this netlist ({pinned} vs {current})")
    return {"record": V5_RECORD, "mixer_spice": pinned,
            "cg_db": record["measured"]["cg_db"][f"{REF_DBM:g}"]["s1"]["w1"]}


def protocol(cap_s, jobs, stage):
    block = {
        **runner.protocol_common(),
        "window": "rectangular (coherent tones)",
        "fft_length_by_step": {leg: runner.step_plan(dt)[1] for leg, dt in runner.leg_steps().items()},
        "tones_hz": {"rf": runner.F_RF, "lo": runner.F_LO, "if": runner.F_IF},
        "sideband": "SSB (image tone absent)",
        "rf_port": f"{runner.RS_RF:g} ohm single-ended source; drives quoted as available power",
        "load": f"R9: {runner.R_LOAD:g} ohm || {runner.C_LOAD * 1e12:g} pF",
        "sweep": f"{REF_DBM:g} dBm upward in {STEP_DBM:g} dB steps; reference check at {REF_LOW_DBM:g} dBm; "
                 f"bounds {BOUND_KA_DBM:g} dBm (known answer), {BOUND_DESIGN_DBM:g} dBm (design)",
        "interpolation": "linear in (input dBm, gain drop dB) inside the first adjacent bracket",
        "swing_convention": "peak swing = (max - min) / 2 over the analysis window on the simulator's "
                            "own time points; per IF pin and differential (IF_P - IF_N)",
        "cg_reading": "Python DFT, analysis window, full step",
        "concurrent_legs": jobs,
        "ngspice_thread_limit": 1,
    }
    if stage == "design":
        design = v5()
        block["lo_drive"] = (f"differential sine, {runner.RS_RF:g} ohm per leg, 0 dBm available total, low "
                             f"side, {design.LO_OC_SIDE_V:.7g} V peak per side open circuit, common mode "
                             f"{design.LO_COMMON_MODE_V} V")
    return block


def make_record(stage, ka, design, toolchain, cap_s, jobs, elapsed_s, budget_s=None):
    summary, failures = known_answer(ka["cubic"][0], ka["linear"][0])
    record = {
        "schema": 1, "bench": BENCH, "validation_step": "B-P1", "stage": stage, "kind": "simulated",
        "check": "spec/target-spec.md B-P1: single-tone input P1dB",
        "row_claim": "none",
        "corner": v5().CORNER if stage == "design" else "nominal behavioural fixtures (no PDK)",
        "toolchain": toolchain,
        "source_commit": os.environ.get("RS_SOURCE_COMMIT") or None,
        "protocol": protocol(cap_s, jobs, stage),
        "tolerances_db": {**runner.protocol_tolerances(), "known_answer_p1db": KA_TOL_DB,
                          "reference_checks": REF_MAX_DB},
        "wall_clock_cap_s_per_leg": cap_s,
        "wall_clock_budget_s": budget_s,
        "known_answer": {**summary, **{name: sweep_block(*result) for name, result in ka.items()}},
        "command": ("sim/p1db-design/run.sh" + (" --design" if stage == "design" else "")
                    + f" --jobs {jobs} --cap-minutes {cap_s / 60:g}"
                    + (f" --budget-minutes {budget_s / 60:g}" if budget_s is not None else "")),
        "date": runner.record_date(),
    }
    if stage == "design":
        reference, result = design
        record["v5_reference"] = reference
        extrema = {}
        if result is None:
            failures.append("design sweep not started: the known answer did not pass")
        else:
            out, readings = result
            record["design"] = sweep_block(out, readings)
            extrema = {leg_tag("design", dbm, leg): reading["hbt_extrema"]
                       for (dbm, leg), reading in sorted(readings.items())}
            if out["p1db"]:
                labels = []
                for dbm in out["bracket_dbm"]:
                    inside = all(readings[dbm, step]["model_window"] == "inside" for step in (FULL, HALF))
                    labels.append("inside" if inside else "outside")
                record["design"]["p1db"] = {**out["p1db"], "model_window_at_bracket": labels}
            if out["status"] not in ("crossing", "not_reached"):
                failures += out["failures"] or [f"design sweep: {out['status']}"]
        record["model_validity"] = v5().model_validity(extrema)
        if not extrema:
            record["model_validity"]["inside"] = None
    every = [result for result in ka.values()] + ([design[1]] if design and design[1] else [])
    record["wall_clock_s"] = {"total": elapsed_s,
                              "legs": sum(r["wall_s"] for out, readings in every
                                          for r in [*readings.values(), *out.get("stopped_legs", [])])}
    record["pass"] = not failures
    record["failures"] = failures
    return record


def summary_line(record):
    ka = record["known_answer"]
    line = (f"B-P1 known answer: expected {ka['expected_p1db_dbm']:.3f} dBm, recovered "
            f"{ka['recovered_p1db_dbm']} dBm; linear control {ka['linear_control_status']}")
    design = record.get("design")
    if design:
        line += f"\nB-P1 design (simulated, typ corner; no row claimed): {design['status']} {design['p1db']}"
    return line


# --- entry point ---------------------------------------------------------------


def design_preflight(work):
    """The design-stage gate, then the run directory (``sim/bench/preflight.py``).

    Imported here, on the design path only: the gate loads the design generator.
    """
    from sim.bench import preflight
    preflight.prepare(work, flag="--design")


def main(argv=None):
    ap = argparse.ArgumentParser(description="B-P1: input P1dB from a single-tone drive sweep.")
    runner.add_bench_args(ap, os.path.join(ROOT, ".tools", "p1db-work"))
    ap.add_argument("--design", action="store_true",
                    help="after the known answer, sweep design/mixer.spice at the typ corner")
    ap.add_argument("--jobs", type=int, default=1,
                    help="ngspice legs run at once (default 1; more only on a dedicated host)")
    ap.add_argument("--cap-minutes", type=float, default=CAP_MINUTES,
                    help="wall-clock cap per ngspice leg in minutes (default: %(default)s)")
    ap.add_argument("--budget-minutes", type=float,
                    help="optional wall-clock budget shared by all simulator legs in this run")
    ap.add_argument("--pin-dbm", type=float, default=REF_DBM, help="--dump-deck only")
    args = ap.parse_args(argv)
    if args.jobs < 1 or not math.isfinite(args.cap_minutes) or args.cap_minutes <= 0:
        ap.error("--jobs and --cap-minutes must be positive and finite")
    if args.budget_minutes is not None and not (0 < args.budget_minutes < math.inf):
        ap.error("--budget-minutes must be positive and finite")
    if args.dump_deck:
        sys.stdout.write(design_deck(args.pin_dbm, runner.DT_S, "samples.txt") if args.design
                         else ka_deck(args.pin_dbm, runner.DT_S, "samples.txt", POLY_A3))
        return 0

    stage = "design" if args.design else "known-answer"
    version = runner.require_pinned_ngspice(args.ngspice, "B-P1")
    if not runner.coherence_gate("B-P1", {"rf": runner.F_RF, "lo": runner.F_LO, "if": runner.F_IF}):
        return 1
    toolchain = v5().pins(version) if args.design else {"ngspice": version,
                                                        "python": platform.python_version()}
    os.makedirs(args.workdir, exist_ok=True)
    work = tempfile.mkdtemp(dir=os.path.abspath(args.workdir), prefix="run-")
    reference = None
    if args.design:
        design_preflight(work)
        reference = v5_reference()
    cap_s = args.cap_minutes * 60.0
    say = lambda message: print(message, flush=True)
    budget_s = args.budget_minutes * 60 if args.budget_minutes is not None else None
    budget_note = f", run budget {budget_s:g} s" if budget_s is not None else ""
    say(f"B-P1 {stage}: cap {cap_s:g} s per leg{budget_note}, {args.jobs} concurrent; scratch {work}")
    t0 = time.monotonic()
    deadline = t0 + budget_s if budget_s is not None else None
    ka = {}
    for name, a3 in (("cubic", POLY_A3), ("linear", 0.0)):
        legs = Legs(args.ngspice, work, cap_s, args.jobs, f"ka-{name}",
                    lambda dbm, dt, samples, a3=a3: ka_deck(dbm, dt, samples, a3), say=say, deadline=deadline)
        ka[name] = run_sweep(legs, BOUND_KA_DBM, jobs=args.jobs)
    design = None
    if args.design:
        result = None
        if not known_answer(ka["cubic"][0], ka["linear"][0])[1]:
            legs = Legs(args.ngspice, work, cap_s, args.jobs, "design", design_deck,
                        design_diagnostics, say=say, deadline=deadline)
            result = run_sweep(legs, BOUND_DESIGN_DBM, jobs=args.jobs, v5_cg_db=reference["cg_db"])
        design = (reference, result)
    record = make_record(stage, ka, design, toolchain, cap_s, args.jobs, time.monotonic() - t0,
                         budget_s=budget_s)
    path = runner.save_bench_record(HERE, args.record, record, suffix="p1db")
    code = runner.bench_report(summary_line(record), path, record["failures"])
    stopped = [out for out, _ in list(ka.values()) + ([design[1]] if design and design[1] else [])
               if out["status"] == "cap_exceeded"]
    return EXIT_STOPPED if stopped else code


if __name__ == "__main__":
    sys.exit(main())
