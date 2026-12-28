#!/usr/bin/env python3
"""KA4 -- polynomial IIP3 known answer (spec check 4, V4, behavioural).

Validates the B-IP3 measurement method against a known cubic nonlinearity
preceding the ideal behavioural multiplier:

    v_nl = a1 * v_rf + a3 * v_rf^3
    v_if = k * v_nl * v_lo

with a matched 50 ohm RF input termination (R_in = 50 ohm behind the 50 ohm
Thevenin source) and the stated R9 IF load (1 kohm || 2 pF, single-ended across
the ideal multiplier voltage source). Placing the polynomial ahead of the ideal
multiplier keeps the two-tone input free of sum-frequency cross-terms, so
validation check 4's closed-form intercept applies directly at node ``rf``:

    A_IIP3,in = sqrt(4 * |a1| / (3 * |a3|))        (V peak per tone at node rf)
    V_oc,IIP3 = A_IIP3,in * (R_S + R_in) / R_in    (V peak open-circuit at 50 ohm source)
    P_IIP3,avail = V_oc,IIP3^2 / (8 * R_S)         (W -> dBm per-tone available)

Coherent two-tone stimulus (spec/target-spec.md, B-IP3):
    f1 = 16000 * Delta = 2.44140625 GHz
    f2 = 16050 * Delta = 2.44903564453125 GHz  (f1 + 50 * Delta)
    f_LO = 15936 * Delta = 2.431640625 GHz     (low-side)
    IF fundamentals: bin 64 (if1) and bin 114 (if2)
    IM3 sidebands:   bin 14 (im3l, paired with if1) and bin 164 (im3h, paired with if2)

Reuses the shared ngspice runner, M1 two-half agreement (< 0.05 dB), M2
coherence pre-flight, M4 convergence gate (< 0.1 dB following window and step
halving) across the four reported bins, the stamped M5 slope fit
(``sim/bench/lib/iip3.py``), and the local fixed/free cross-check wrapper
(``sim/bench/lib/iip3_crosscheck.py``). Behavioural elements only (no HBT
models, no PDK), single corner. Scoped to validating B-IP3's measurement
method; not a transistor-level result or tier award.

The record is resampled (``sim/bench/lib/resample.py``, issue #274): the
simulator's own time points are written in binary, put on the protocol grid
by ten-point Lagrange interpolation, and read by the deck FFT in a second,
circuit-less simulator pass as well as by the Python DFT. ``linearize``'s
straight lines moved the IM3 bins by tenths of a dB once the solver cut
steps (``reltol=1e-5``). The IM3 bins are graded against the closed form
on that grid, ``(3/8) |a3| A^3 A_LO`` per tone, within 0.1 dB
(``TOL_CLOSED_FORM_DB``): the sampling path's own check.

Usage: bench.py [--case nominal|corrupt-im3h|missing-im3] [--ngspice PATH]
                [--record PATH] [--workdir DIR]
       bench.py --dump-deck [--case ...] [--pin-dbm DBM]
"""

from __future__ import annotations

import argparse
import math
import os
import platform
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)

from sim.bench import runner
from sim.bench.lib import convergence, iip3_crosscheck

BIN_DELTA = 50
BIN_RF1 = runner.BIN_RF
BIN_RF2 = BIN_RF1 + BIN_DELTA
BIN_LO = runner.BIN_LO
BIN_IM3L = 2 * BIN_RF1 - BIN_RF2 - BIN_LO
BIN_IF1 = BIN_RF1 - BIN_LO
BIN_IF2 = BIN_RF2 - BIN_LO
BIN_IM3H = 2 * BIN_RF2 - BIN_RF1 - BIN_LO
BIN_FLOOR_L = 39
BIN_FLOOR_H = 139

F_RF1 = BIN_RF1 * runner.BIN_HZ
F_RF2 = BIN_RF2 * runner.BIN_HZ
F_LO = BIN_LO * runner.BIN_HZ
F_IM3L = BIN_IM3L * runner.BIN_HZ
F_IF1 = BIN_IF1 * runner.BIN_HZ
F_IF2 = BIN_IF2 * runner.BIN_HZ
F_IM3H = BIN_IM3H * runner.BIN_HZ

REPORT_TONES = ("im3l", "if1", "if2", "im3h")
FLOOR_TONES = ("floor_l", "floor_h")
BINS = {
    "im3l": BIN_IM3L,
    "if1": BIN_IF1,
    "if2": BIN_IF2,
    "im3h": BIN_IM3H,
    "floor_l": BIN_FLOOR_L,
    "floor_h": BIN_FLOOR_H,
}

R_IN = 50.0
K_MULT = 1.0
A_LO = 0.2236
POLY_A1 = 1.0
POLY_A3 = -10.0
CASE_A3 = {"nominal": POLY_A3, "corrupt-im3h": POLY_A3, "missing-im3": 0.0}
PIN_SWEEP_DBM = (-34.0, -30.0, -26.0)
CORRUPT_IM3H_V = 1.0e-5

TOL_IIP3_DB = 0.5
TOL_CLOSED_FORM_DB = 0.1    # each IM3 bin against the closed form on the uniform grid
SLOPE_FUND_BOUNDS = (0.9, 1.1)
SLOPE_IM3_BOUNDS = (2.7, 3.3)
MIN_POINTS = 3
FLOOR_MARGIN_DB = 10.0
FREE_FIXED_TOL_DB = 1.0
MAX_POINT_SPREAD_DB = 1.0
ABS_FLOOR_DBM = -220.0

_RF1_GHZ = runner.source_frequency(F_RF1, 1e9)
_RF2_GHZ = runner.source_frequency(F_RF2, 1e9)
_LO_GHZ = runner.source_frequency(F_LO, 1e9)
_IM3H_MHZ = runner.source_frequency(F_IM3H, 1e6)


def expected_iip3(a3: float) -> dict:
    """Refer the polynomial's closed-form input intercept to the RF source."""
    if a3 == 0:
        return {
            "iip3_poly_input_peak_v": None,
            "iip3_source_oc_peak_v": None,
            "iip3_avail_dbm": None,
            "reason": "no finite third-order intercept for a linear polynomial (a3=0)",
        }
    v_in = math.sqrt(4.0 * abs(POLY_A1) / (3.0 * abs(a3)))
    v_oc = v_in * (runner.RS_RF + R_IN) / R_IN
    p_avail_w = v_oc ** 2 / (8.0 * runner.RS_RF)
    return {
        "iip3_poly_input_peak_v": v_in,
        "iip3_source_oc_peak_v": v_oc,
        "iip3_avail_dbm": runner.db10(p_avail_w / 1e-3),
    }


def source_oc_amplitude_v(pin_dbm: float) -> float:
    """Open-circuit per-tone peak source voltage for available power ``pin_dbm``."""
    p_avail_w = 1e-3 * 10.0 ** (pin_dbm / 10.0)
    return math.sqrt(8.0 * runner.RS_RF * p_avail_w)


def closed_form_im3_v(pin_dbm: float, case: str = "nominal") -> dict:
    """Peak volts of each IM3 tone at node ``if``, or ``None`` where there is none.

    With ``A`` the per-tone peak at the polynomial input (``V_oc / 2``),
    the cubic's ``3 a b^2`` term puts ``(3/4) A^3`` at ``2 f2 - f1`` and
    ``3 a^2 b`` as much at ``2 f1 - f2``; the multiplier's product with the
    LO halves it: ``(3/8) |a3| A^3 A_LO``. ``corrupt-im3h`` adds the
    interferer at the same bin in quadrature (its SIN against the cosine
    the product yields), so that bin is their quadrature sum. The linear
    polynomial (``missing-im3``) makes no IM3: nothing to compare.
    """
    a3 = CASE_A3[case]
    if a3 == 0:
        return {"im3l": None, "im3h": None}
    a = source_oc_amplitude_v(pin_dbm) * R_IN / (runner.RS_RF + R_IN)
    tone = 0.375 * abs(a3) * a ** 3 * A_LO
    return {"im3l": tone,
            "im3h": math.hypot(tone, CORRUPT_IM3H_V) if case == "corrupt-im3h" else tone}


def grade_closed_form(readings, closed):
    """(|delta dB| per leg, window, tone and method, worst, failures) against the closed form.

    Every reading of a tone with a closed form is compared, the deck FFT's
    and the Python DFT's alike; a tone without one is absent from the
    result and ``worst`` is ``None`` when nothing was compared. A delta at
    or above ``TOL_CLOSED_FORM_DB`` is a failure, and so is a reading that
    is zero or not finite: it has no delta (``None``) and leaves ``worst``
    to the others.
    """
    deltas, failures, worst = {}, [], None
    for leg, windows_read in readings.items():
        deltas[leg] = {}
        for window, tones in windows_read.items():
            deltas[leg][window] = {}
            for tone in ("im3l", "im3h"):
                if closed[tone] is None:
                    continue
                deltas[leg][window][tone] = {}
                for method, value in tones[tone].items():
                    if not (math.isfinite(value) and value > 0.0):
                        deltas[leg][window][tone][method] = None
                        failures.append(f"{leg}/{window} {tone} {method} closed form: "
                                        f"no delta for amplitude {value}")
                        continue
                    delta = abs(runner.db20(value / closed[tone]))
                    deltas[leg][window][tone][method] = delta
                    worst = delta if worst is None else max(worst, delta)
                    if delta >= TOL_CLOSED_FORM_DB:
                        failures.append(f"{leg}/{window} {tone} {method} closed form: "
                                        f"{delta:.4f} dB >= {TOL_CLOSED_FORM_DB}")
    return deltas, worst, failures


def delivered_power_dbm(v_peak: float) -> float:
    """Delivered real power in dBm across ``runner.R_LOAD`` from peak voltage."""
    if not (math.isfinite(v_peak) and v_peak > 0.0):
        return math.nan
    return runner.db10((v_peak ** 2 / (2.0 * runner.R_LOAD)) / 1e-3)


def coherence_tones_hz() -> dict[str, float]:
    """All driven and analysed frequencies for the M2 coherence pre-flight."""
    return {
        "rf1": F_RF1,
        "rf2": F_RF2,
        "lo": F_LO,
        "if1": F_IF1,
        "if2": F_IF2,
        "im3l": F_IM3L,
        "im3h": F_IM3H,
    }


def deck_body(pin_dbm: float, *, case: str = "nominal", options=None) -> str:
    """Render the behavioural KA4 netlist body for one per-tone drive level.

    ``options`` is a solver-settings mapping (``{"reltol": "1e-4"}``); it
    becomes the deck's ``.options`` card, so a bench that runs this known
    answer with its own solver settings validates them on the same footing.
    """
    if case not in CASE_A3:
        raise ValueError(f"unknown KA4 case {case!r}; expected one of {tuple(CASE_A3)}")
    v_oc = source_oc_amplitude_v(pin_dbm)
    a3 = CASE_A3[case]
    poly_expr = f"{POLY_A1:g} * V(rf)" if a3 == 0.0 else (
        f"{POLY_A1:g} * V(rf) + ({a3:g}) * V(rf) * V(rf) * V(rf)"
    )
    corrupt_lines = ""
    if_expr = f"{K_MULT:g} * V(nl) * V(lo)"
    if case == "corrupt-im3h":
        corrupt_lines = (
            f"vcorrupt im3bad 0 SIN(0 {CORRUPT_IM3H_V:.12g} {_IM3H_MHZ}meg)\n"
        )
        if_expr = f"{if_expr} + V(im3bad)"
    return f"""* KA4: polynomial IIP3 known answer -- spec check 4 (V4, behavioural, case={case}).
* RF: two coherent tones at {pin_dbm:g} dBm available per tone from {runner.RS_RF:g} ohm
*     (V_oc = {v_oc * 1e3:.8g} mV peak per tone) into matched {R_IN:g} ohm input termination
*     (V_rf = V_oc / 2): f1 = {_RF1_GHZ} GHz (bin {BIN_RF1}), f2 = {_RF2_GHZ} GHz (bin {BIN_RF2}).
* LO: ideal sinusoid, {A_LO} V peak at f_LO = {_LO_GHZ} GHz (bin {BIN_LO}, low-side).
* DUT: cubic y = ({POLY_A1:g})*x + ({a3:g})*x^3 on V(rf), followed by ideal multiplier
*     v(if) = {K_MULT:g}*V(nl)*V(lo) across R9 load ({runner.R_LOAD / 1e3:g} kohm || {runner.C_LOAD * 1e12:g} pF).
* No PDK, no HBT models. SSB (no image tones).
{runner.options_card(options)}vrf1 srcrf mid SIN(0 {v_oc:.12g} {_RF1_GHZ}g)
vrf2 mid 0 SIN(0 {v_oc:.12g} {_RF2_GHZ}g)
rsrf srcrf rf {runner.RS_RF:g}
rin rf 0 {R_IN:g}
vlo lo 0 SIN(0 {A_LO} {_LO_GHZ}g)
bnl nl 0 V = {poly_expr}
{corrupt_lines}bif if 0 V = {if_expr}
rl if 0 {runner.R_LOAD / 1e3:g}k
cl if 0 {runner.C_LOAD * 1e12:g}p
"""


def parse_args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--case",
        choices=CASE_A3,
        default="nominal",
        help="reference case (nominal) or negative control (corrupt-im3h, missing-im3)",
    )
    runner.add_bench_args(
        ap,
        os.path.join(ROOT, ".tools", "ka4-work"),
        record_help="output path (default: new UTC-stamped v4 evidence record)",
    )
    ap.add_argument(
        "--pin-dbm",
        type=float,
        default=PIN_SWEEP_DBM[0],
        help="per-tone available RF drive in dBm used with --dump-deck",
    )
    ap.add_argument(
        "--options",
        action="append",
        default=[],
        metavar="NAME=VALUE[,NAME=VALUE]",
        help="solver settings for the deck's .options card, replacing ngspice's defaults "
             "(repeatable); the record states them",
    )
    args = ap.parse_args(argv)
    try:
        args.solver_options = runner.parse_options(args.options)
    except ValueError as exc:
        ap.error(str(exc))
    return args


def _positive_tones(readings, tones):
    positive = []
    missing_failures = []
    for tone in tones:
        bad = False
        for leg, windows_read in readings.items():
            for window, tone_values in windows_read.items():
                for method, val in tone_values[tone].items():
                    if not (math.isfinite(val) and val > 0.0):
                        bad = True
                        missing_failures.append(
                            f"{leg}/{window} {tone} {method}: missing/non-positive amplitude {val}"
                        )
        if not bad:
            positive.append(tone)
    return tuple(positive), missing_failures


def _floor_power_dbm(floor_tones_read, method):
    vals = [ABS_FLOOR_DBM]
    for name in FLOOR_TONES:
        p = delivered_power_dbm(floor_tones_read[name][method])
        if math.isfinite(p):
            vals.append(p)
    return max(vals)


def _summarize_fit(fit, iip3_exp_dbm):
    def error_db(intercept):
        return intercept - iip3_exp_dbm if iip3_exp_dbm is not None else None

    out = {"status": fit["status"]}
    if "reason" in fit:
        out["reason"] = fit["reason"]
    if "sidebands" in fit:
        sidebands = {}
        for side in ("low", "high"):
            sb = fit["sidebands"][side]
            entry = {"status": sb["status"]}
            if sb["status"] == "ok":
                entry.update({
                    "interval_dbm": list(sb["interval_dbm"]),
                    "n_points": sb["n_points"],
                    "slope_fund_db_per_db": sb["slope_fund"],
                    "slope_im3_db_per_db": sb["slope_im3"],
                    "residual_fund_db": sb["residual_fund_db"],
                    "residual_im3_db": sb["residual_im3_db"],
                    "iip3_free_dbm": sb["iip3_free_dbm"],
                    "iip3_fixed_dbm": sb["iip3_fixed_dbm"],
                    "free_fixed_delta_db": sb["free_fixed_delta_db"],
                    "point_spread_db": sb["point_spread_db"],
                    "error_free_db": error_db(sb["iip3_free_dbm"]),
                    "error_fixed_db": error_db(sb["iip3_fixed_dbm"]),
                })
            else:
                entry["reason"] = sb.get("reason", "unavailable")
                if "free_fixed_delta_db" in sb:
                    entry["free_fixed_delta_db"] = sb["free_fixed_delta_db"]
                if "excluded_steps" in sb:
                    entry["excluded_steps"] = {
                        f"{k:g}" if isinstance(k, (int, float)) else str(k): v
                        for k, v in sb["excluded_steps"].items()
                    }
            sidebands[side] = entry
        out["sidebands"] = sidebands
    if fit["status"] == "ok":
        out.update({
            "fit_interval_dbm": {
                side: list(fit["sidebands"][side]["interval_dbm"]) for side in ("low", "high")
            },
            "slopes_db_per_db": {
                side: {
                    "fund": fit["sidebands"][side]["slope_fund"],
                    "im3": fit["sidebands"][side]["slope_im3"],
                }
                for side in ("low", "high")
            },
            "iip3_free_dbm": fit["iip3_free_dbm"],
            "iip3_fixed_dbm": fit["iip3_fixed_dbm"],
            "iip3_error_free_db": error_db(fit["iip3_free_dbm"]),
            "iip3_error_fixed_db": error_db(fit["iip3_fixed_dbm"]),
            "free_fixed_delta_db": fit["max_free_fixed_delta_db"],
            "sideband_spread_db": fit["sideband_spread_db"],
            "convention": fit["convention"],
        })
    return out


def _normalize_fit_for_json(fit):
    """Ensure all dict keys inside M5 fit output are JSON-safe strings."""
    out = dict(fit)
    if "sidebands" in out:
        sbs = {}
        for side, sb in out["sidebands"].items():
            sb_copy = dict(sb)
            if "excluded_steps" in sb_copy:
                sb_copy["excluded_steps"] = {
                    f"{k:g}" if isinstance(k, (int, float)) else str(k): v
                    for k, v in sb_copy["excluded_steps"].items()
                }
            sbs[side] = sb_copy
        out["sidebands"] = sbs
    return out


def main(argv=None):
    t_total_start = time.monotonic()
    args = parse_args(argv)

    if args.dump_deck:
        # The circuit deck of the resampled path: the transient and the raw
        # record. The circuit-less pass that reads it is built per leg by
        # ``runner.fft_pass`` (``coherent.resampled_fft_deck``).
        deck, _ = runner.render_raw_deck(
            deck_body(args.pin_dbm, case=args.case, options=args.solver_options), "if",
            runner.DT_S, "raw-s1.bin")
        sys.stdout.write(deck)
        return 0

    if not runner.coherence_gate("KA4", coherence_tones_hz()):
        return 1

    version = runner.require_pinned_ngspice(args.ngspice, "KA4")

    os.makedirs(args.workdir, exist_ok=True)
    sweep_runs = {}
    for pin_dbm in PIN_SWEEP_DBM:
        step_dir = os.path.join(args.workdir, f"{args.case}-pin_{pin_dbm:g}dbm")
        os.makedirs(step_dir, exist_ok=True)
        body = deck_body(pin_dbm, case=args.case, options=args.solver_options)
        sweep_runs[pin_dbm] = runner.two_step_resampled_run(args.ngspice, body, BINS, "if", step_dir, "KA4")

    t_post = time.monotonic()
    a3 = CASE_A3[args.case]
    expected = expected_iip3(a3)
    iip3_exp_dbm = expected["iip3_avail_dbm"]
    deltas = {
        "m1_deck_vs_python_db": 0.0,
        "following_window_db": 0.0,
        "step_halving_db": 0.0,
        "iip3_error_db": None,
        "iip3_error_free_db": None,
        "iip3_error_fixed_db": None,
        "max_free_fixed_delta_db": None,
        "closed_form_im3_db": None,
    }
    failures = []
    sweep_points = {}
    floor_diag = {}

    for pin_dbm in PIN_SWEEP_DBM:
        runs = sweep_runs[pin_dbm]
        readings = runner.tone_readings(runs, BINS)
        floor_amp = {}
        for leg, windows_read in readings.items():
            floor_amp[leg] = {}
            for window, tones in windows_read.items():
                floor_amp[leg][window] = {name: tones.pop(name) for name in FLOOR_TONES}

        closed = closed_form_im3_v(pin_dbm, args.case)
        closed_deltas, closed_worst, closed_fail = grade_closed_form(readings, closed)
        if closed_worst is not None:
            deltas["closed_form_im3_db"] = (closed_worst if deltas["closed_form_im3_db"] is None
                                            else max(deltas["closed_form_im3_db"], closed_worst))
        for msg in closed_fail:
            failures.append(f"pin={pin_dbm:g} dBm {msg}")
        positive_tones, missing_fail = _positive_tones(readings, REPORT_TONES)
        for msg in missing_fail:
            failures.append(f"pin={pin_dbm:g} dBm {msg}")
        if positive_tones:
            step_deltas, step_failures = runner.grade_tones(readings, positive_tones)
            for key in ("m1_deck_vs_python_db", "following_window_db", "step_halving_db"):
                deltas[key] = max(deltas[key], step_deltas[key])
            for msg in step_failures:
                failures.append(f"pin={pin_dbm:g} dBm {msg}")
        else:
            step_deltas = {}

        powers = {}
        floor_dbm_map = {}
        for leg, windows_read in readings.items():
            powers[leg], floor_dbm_map[leg] = {}, {}
            for window, tones in windows_read.items():
                powers[leg][window] = {}
                floor_dbm_map[leg][window] = {}
                for method in ("deck_fft_v", "python_dft_v"):
                    powers[leg][window][method] = {
                        tone: (
                            delivered_power_dbm(tones[tone][method])
                            if math.isfinite(delivered_power_dbm(tones[tone][method]))
                            else None
                        )
                        for tone in REPORT_TONES
                    }
                    floor_dbm_map[leg][window][method] = _floor_power_dbm(
                        floor_amp[leg][window], method
                    )

        pin_key = f"{pin_dbm:g}"
        sweep_points[pin_key] = {
            "pin_dbm": pin_dbm,
            "v_rf_oc_peak_v": source_oc_amplitude_v(pin_dbm),
            "v_rf_input_peak_v": source_oc_amplitude_v(pin_dbm) * R_IN / (runner.RS_RF + R_IN),
            "tone_amplitudes": readings,
            "delivered_power_dbm": powers,
            "deltas": step_deltas,
            "closed_form_im3_v": closed,
            "closed_form_delta_db": closed_deltas,
            "raw_time_points": {leg: run["raw_time_points"] for leg, run in runs.items()},
        }
        floor_diag[pin_key] = {
            "amplitudes": floor_amp,
            "floor_dbm": floor_dbm_map,
        }

    fits = {}
    failed_paths = []
    for leg in ("s1", "s2"):
        fits[leg] = {}
        for window in ("w1", "w2"):
            fits[leg][window] = {}
            for method in ("deck_fft_v", "python_dft_v"):
                pts = []
                for pin_dbm in PIN_SWEEP_DBM:
                    pin_key = f"{pin_dbm:g}"
                    tones = sweep_points[pin_key]["tone_amplitudes"][leg][window]
                    fl_dbm = floor_diag[pin_key]["floor_dbm"][leg][window][method]
                    pts.append({
                        "pin_dbm": pin_dbm,
                        "p_if1_dbm": delivered_power_dbm(tones["if1"][method]),
                        "p_if2_dbm": delivered_power_dbm(tones["if2"][method]),
                        "p_im3l_dbm": delivered_power_dbm(tones["im3l"][method]),
                        "p_im3h_dbm": delivered_power_dbm(tones["im3h"][method]),
                        "floor_dbm": fl_dbm,
                        "status": "ok",
                    })
                fit = iip3_crosscheck.fit_iip3_crosschecked(
                    pts,
                    slope_fund=SLOPE_FUND_BOUNDS,
                    slope_im3=SLOPE_IM3_BOUNDS,
                    min_points=MIN_POINTS,
                    floor_margin_db=FLOOR_MARGIN_DB,
                    free_fixed_tol_db=FREE_FIXED_TOL_DB,
                    max_point_spread_db=MAX_POINT_SPREAD_DB,
                )
                fits[leg][window][method] = _normalize_fit_for_json(fit)
                if fit["status"] != "ok":
                    failed_paths.append((leg, window, method))
                    failures.append(
                        f"{leg}/{window} {method} B-IP3: {fit['status']} "
                        f"({fit.get('reason', 'unknown')})"
                    )
                elif iip3_exp_dbm is None:
                    failures.append(f"{leg}/{window} {method} B-IP3: unexpected finite fit for a linear polynomial")
                else:
                    err_free = abs(fit["iip3_free_dbm"] - iip3_exp_dbm)
                    err_fixed = abs(fit["iip3_fixed_dbm"] - iip3_exp_dbm)
                    sb_errs = [
                        abs(fit["sidebands"][side][key] - iip3_exp_dbm)
                        for side in ("low", "high")
                        for key in ("iip3_free_dbm", "iip3_fixed_dbm")
                    ]
                    worst_err = max(err_free, err_fixed, *sb_errs)
                    deltas["iip3_error_db"] = (
                        worst_err if deltas["iip3_error_db"] is None
                        else max(deltas["iip3_error_db"], worst_err)
                    )
                    deltas["iip3_error_free_db"] = (
                        err_free if deltas["iip3_error_free_db"] is None
                        else max(deltas["iip3_error_free_db"], err_free)
                    )
                    deltas["iip3_error_fixed_db"] = (
                        err_fixed if deltas["iip3_error_fixed_db"] is None
                        else max(deltas["iip3_error_fixed_db"], err_fixed)
                    )
                    deltas["max_free_fixed_delta_db"] = (
                        fit["max_free_fixed_delta_db"]
                        if deltas["max_free_fixed_delta_db"] is None
                        else max(deltas["max_free_fixed_delta_db"], fit["max_free_fixed_delta_db"])
                    )
                    if worst_err >= TOL_IIP3_DB:
                        failures.append(
                            f"{leg}/{window} {method} B-IP3 error: "
                            f"{worst_err:.4f} dB >= {TOL_IIP3_DB}"
                        )

    following_deltas = []
    halving_deltas = []
    for method in ("deck_fft_v", "python_dft_v"):
        for side in ("low", "high"):
            side_fits = {
                (leg, window): methods[method].get("sidebands", {}).get(side, {})
                for leg, windows in fits.items()
                for window, methods in windows.items()
            }
            if any(sb.get("status") != "ok" for sb in side_fits.values()):
                continue
            for key in ("iip3_free_dbm", "iip3_fixed_dbm"):
                following = max(abs(side_fits[leg, "w1"][key] - side_fits[leg, "w2"][key])
                                for leg in ("s1", "s2"))
                halving = max(abs(side_fits["s1", w][key] - side_fits["s2", w][key])
                              for w in ("w1", "w2"))
                following_deltas.append(following)
                halving_deltas.append(halving)
                failures.extend(convergence.convergence_failures(
                    following, halving, name=f"{side} {method} {key}"))
    deltas["iip3_following_window_db"] = max(following_deltas, default=None)
    deltas["iip3_step_halving_db"] = max(halving_deltas, default=None)

    post_s = time.monotonic() - t_post
    total_s = time.monotonic() - t_total_start

    steps = runner.leg_steps()
    s1_key = f"ngspice_{runner.step_ps(steps['s1'])}ps"
    s2_key = f"ngspice_{runner.step_ps(steps['s2'])}ps"
    per_drive_clock = {
        f"{pin_dbm:g}": {
            s1_key: sweep_runs[pin_dbm]["s1"]["wall_s"],
            s2_key: sweep_runs[pin_dbm]["s2"]["wall_s"],
            f"fft_pass_{runner.step_ps(steps['s1'])}ps": sweep_runs[pin_dbm]["s1"]["fft_wall_s"],
            f"fft_pass_{runner.step_ps(steps['s2'])}ps": sweep_runs[pin_dbm]["s2"]["fft_wall_s"],
        }
        for pin_dbm in PIN_SWEEP_DBM
    }
    wall_clock = {
        "per_drive_dbm": per_drive_clock,
        s1_key: sum(sweep_runs[p]["s1"]["wall_s"] for p in PIN_SWEEP_DBM),
        s2_key: sum(sweep_runs[p]["s2"]["wall_s"] for p in PIN_SWEEP_DBM),
        "post_processing": post_s,
        "total": total_s,
    }

    command = (
        "sim/ka4-polynomial-iip3/run.sh"
        if args.case == "nominal"
        else f"sim/ka4-polynomial-iip3/run.sh --case {args.case}"
    )
    for name, value in args.solver_options.items():
        command += f" --options {name}={value}"
    leg, window, method = failed_paths[0] if failed_paths else ("s1", "w1", "python_dft_v")
    summary = _summarize_fit(fits[leg][window][method], iip3_exp_dbm)
    summary["path"] = f"{leg}/{window}/{method}"
    if failed_paths:
        summary["failed_paths"] = ["/".join(path) for path in failed_paths]
    poly_info = {
        "placement": "preceding ideal multiplier (x = V(rf))",
        "a1": POLY_A1,
        "a3": a3,
        "k_mult": K_MULT,
        "a_lo_v": A_LO,
    }
    if args.case == "corrupt-im3h":
        poly_info["corrupt_im3h_v"] = CORRUPT_IM3H_V

    record = {
        "schema": 2,
        "bench": "ka4-polynomial-iip3",
        "case": args.case,
        "scope": "validation of B-IP3 measurement method only (not transistor-level performance or tier award)",
        "check": (
            "spec/target-spec.md 'Known-answer validation' case 4 (polynomial IIP3): "
            "ideal multiplier preceded by cubic y = a1*x + a3*x^3, B-IP3 within 0.5 dB "
            "with 3 +/- 0.3 IM3 slope"
        ),
        "kind": "simulated",
        "elements": (
            "behavioural (polynomial B-source, multiplier B-source, resistors, "
            "capacitor; no semiconductor models, no PDK)"
        ),
        "corner": "single corner, nominal (behavioural elements carry no PVT)",
        "toolchain": {"ngspice": version, "python": platform.python_version()},
        "protocol": {
            **runner.protocol_common(),
            "window": (
                "rectangular (coherent tones); M1 two-half agreement and M4 "
                "convergence gated on all four reported bins"
            ),
            "sampling": (
                "the simulator's own time points (write, binary raw) resampled onto the protocol "
                "grid by ten-point Lagrange interpolation (sim/bench/lib/resample.py, issue #274); "
                "the deck FFT reads the resampled record in a second, circuit-less ngspice pass, "
                "the Python DFT the same samples; linearize (straight lines) moved the IM3 bins "
                "by tenths of a dB once the solver cut steps"
            ),
            "bins": {tone: BINS[tone] for tone in REPORT_TONES},
            "floor_bins": {tone: BINS[tone] for tone in FLOOR_TONES},
            "sideband_pairing": {
                "low": {"fund": f"if1 (bin {BIN_IF1})", "im3": f"im3l (bin {BIN_IM3L})"},
                "high": {"fund": f"if2 (bin {BIN_IF2})", "im3": f"im3h (bin {BIN_IM3H})"},
            },
            "tones_hz": coherence_tones_hz(),
            "pin_sweep_dbm": list(PIN_SWEEP_DBM),
            "ports": {
                "rf_source": (
                    f"{runner.RS_RF:.0f} ohm single-ended Thevenin source (two series tones at "
                    f"f1, f2), open-circuit per-tone peak V_oc = sqrt(8 * {runner.RS_RF:.0f} * P_avail)"
                ),
                "rf_input_termination": (
                    f"matched {R_IN:.0f} ohm resistor to ground at node rf "
                    f"(V_rf = V_oc / 2 = sqrt(2 * {runner.RS_RF:.0f} * P_avail))"
                ),
                "lo_source": (
                    f"ideal, sinusoidal, {A_LO} V peak (row-R3 per-side equivalent), "
                    f"low-side f_LO = f1 - f_IF1"
                ),
                "load": (
                    f"R9: {runner.R_LOAD:.0f} ohm || {runner.C_LOAD * 1e12:g} pF "
                    "(single-ended across ideal voltage source; real delivered power "
                    f"V_peak^2 / (2 * {runner.R_LOAD:.0f}))"
                ),
            },
            "amplitude_convention": (
                "per-tone available RF source power P_avail in dBm at 50 ohm source; "
                "bin amplitudes are single-sided peak volts (2/N * |DFT|); IF/IM3 powers "
                f"are delivered real powers in dBm into R_load = {runner.R_LOAD:.0f} ohm"
            ),
            "sideband": "SSB (image tones absent)",
            "polynomial": poly_info,
            "solver_options": args.solver_options,
        },
        "expected": {
            **expected,
            "formula": (
                "A_IIP3,in = sqrt(4*|a1|/(3*|a3|)); "
                "V_oc,IIP3 = A_IIP3,in * (R_S + R_in) / R_in; "
                "P_IIP3,avail = V_oc,IIP3^2 / (8*R_S) -> dBm"
            ),
            "derivation_units": {
                "iip3_poly_input_peak_v": "V (peak per tone at polynomial input node rf)",
                "iip3_source_oc_peak_v": "V (open-circuit peak per tone at 50 ohm RF source)",
                "iip3_avail_dbm": "dBm (per-tone available source power)",
            },
        },
        "measured": {
            "summary": summary,
            "fits": fits,
            "sweep_points": sweep_points,
        },
        "numerical_floor_diagnostics": {
            "note": (
                "Nearby empty bins (39 and 139) carry no signal in the ideal cubic + "
                "multiplier and establish each run's extraction floor for M5."
            ),
            "abs_floor_dbm": ABS_FLOOR_DBM,
            "per_drive_dbm": floor_diag,
        },
        "deltas": deltas,
        "tolerances_db": {
            "iip3": TOL_IIP3_DB,
            "closed_form_im3": TOL_CLOSED_FORM_DB,
            "free_fixed_crosscheck": FREE_FIXED_TOL_DB,
            "per_point_spread": MAX_POINT_SPREAD_DB,
            "floor_margin": FLOOR_MARGIN_DB,
            **runner.protocol_tolerances(),
        },
        "slope_tolerances_db_per_db": {
            "fund": list(SLOPE_FUND_BOUNDS),
            "im3": list(SLOPE_IM3_BOUNDS),
        },
        "pass": not failures,
        "failures": failures,
        "wall_clock_s": wall_clock,
        "command": command,
        "date": runner.record_date(),
    }

    suffix = "v4" if args.case == "nominal" else f"v4-{args.case}"
    path = runner.save_bench_record(HERE, args.record, record, suffix=suffix)
    reference = expected["reason"] if iip3_exp_dbm is None else f"{iip3_exp_dbm:.4f} dBm"
    headline = f"KA4 ({args.case}) expected IIP3={reference}, "
    if summary["status"] == "ok":
        headline += (
            f"fitted free={summary['iip3_free_dbm']:.4f} dBm "
            f"fixed={summary['iip3_fixed_dbm']:.4f} dBm"
        )
        if deltas["iip3_error_db"] is not None:
            headline += f", worst error={deltas['iip3_error_db']:.4f} dB"
    else:
        headline += f"{summary['path']} {summary['status']} ({summary['reason']})"
    if deltas["closed_form_im3_db"] is not None:
        headline += f"; IM3 vs closed form worst {deltas['closed_form_im3_db']:.4f} dB"
    return runner.bench_report(headline, path, failures)


if __name__ == "__main__":
    sys.exit(main())
