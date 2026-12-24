#!/usr/bin/env python3
"""B-S11 -- RF input match from a single-tone transient (``spec/target-spec.md``).

The method is validated before it touches the design, on the shared bench
mechanics (record 0002): M1 (the coherent single-bin DFT, here through its
phase path), M2 (tone placement) and M4 (settling and step halving).

Known answers, passive loads only (no PDK): a 50 ohm load reads |S11| below
-40 dB; a 100 ohm load reads -9.54 dB; an RC load reads its closed form in
magnitude and phase; and a resistor switched at the LO frequency reads the
time-average reflection coefficient, which checks the method with an LO
present. Tolerances are stated below. A negative control repeats the four
with a deliberate error in the reference impedance and again with one in
the wave definition; each must fail the known-answer check.

Design reading (``--design``: the typ corner of ``design/mixer.spice``):
S11 with the LO at the row-R3 level at band low, middle and high, and the
LO-off S11 beside it, which does not satisfy R2. **Simulated, one corner:
a reading of row R2; no row is claimed met.** A mixer S11 above -10 dB is
recorded as measured and does not fail the bench. The per-HBT
model-validity report is the V5 bench's own (``sim/v5-design-cg``).

Wave definition. The RF pin is driven by the R2 source: an ideal voltage
source behind ``Rs = Z0 = 50 ohm``. With traveling waves at that real
reference impedance the incident wave is ``a = V_source / 2`` whatever the
load, the reflected wave is ``b = V_RF - a``, and S11 is ``b / a`` read at
the RF bin on one FFT. The deck forms both waves as ideal nodes, so the
deck FFT and the Python DFT read the same quantity and are compared (M1).

Gates on S11 itself. M4's 0.1 dB is a relative bound, which is noise as
|S11| approaches zero (the 50 ohm load). Both halves of S11 are therefore
graded as a complex difference: ``|dS11| < (10^(0.1/20) - 1) *
max(|S11|, 0.01)``. Above -40 dB that is the protocol's 0.1 dB bound on
|S11| (and the same relative change in phase, 0.66 deg); at or below it
the bound is absolute, 1.16e-4, so a matched load is judged by its
distance from zero. Below -40 dB the phase of S11 is a numerical-floor
diagnostic and is not graded (as KA1's zero-amplitude bins are).

Every leg is one ``ngspice -b`` under a wall-clock cap stated in the README
before launch (V5's rule). A leg that reaches the cap is killed, the bench
stops and writes a record that says so.

Usage: bench.py [--ngspice PATH] [--record PATH] [--workdir DIR] [--design]
        bench.py [--discard-windows K] [--cap-minutes M]
        bench.py --dump-deck [--design | --fixture NAME [--fault FAULT]]
"""

from __future__ import annotations

import argparse
import cmath
import hashlib
import importlib.util
import json
import math
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)

from sim.bench import runner                                     # noqa: E402
from sim.bench.lib import coherent, convergence                 # noqa: E402

_v5 = None


def v5():
    """The V5 bench module, loaded on first use.

    Only the design stage needs it (the fixture, the capped-leg reads, the
    model-validity report); the known-answer stage runs on the shared
    mechanics alone, so that stage's dependency closure stays free of the
    design files.
    """
    global _v5
    if _v5 is None:
        spec = importlib.util.spec_from_file_location(
            "v5_design_cg_bench", os.path.join(ROOT, "sim", "v5-design-cg", "bench.py"))
        _v5 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_v5)
    return _v5

BENCH = "s11-design"
Z0 = runner.RS_RF             # reference impedance: the R2 source resistance, 50 ohm
DRIVE_DBM = runner.P_AVAIL_DBM   # B-S11: one tone at -40 dBm available
R2_MAX_DB = -10.0             # row R2 target, LO at the row-R3 level
BAND_BINS = (("low", 15729), ("mid", 16000), ("high", 16275))   # in-band extremes and centre
MATCHED_MAX_DB = -40.0        # known answer: the 50 ohm load reads below this
KA_DB_TOL = 0.1               # known-answer tolerance on |S11|: the protocol's convergence bound
KA_PHASE_TOL_DEG = math.degrees(math.asin(10 ** (KA_DB_TOL / 20.0) - 1.0))   # the same bound as an angle
M1_PHASE_MAX_DEG = 0.05       # deck FFT vs Python DFT, phase (the dB bound is M1's own)
GAMMA_FLOOR = 10 ** (MATCHED_MAX_DB / 20.0)   # below -40 dB, S11 is judged by its distance from zero
REL_0_1_DB = 10 ** (convergence.STEP_HALVING_MAX_DB / 20.0) - 1.0   # the 0.1 dB bound, relative
CAP_MINUTES = 20
EDGE_S = 1.0e-12              # switched-resistor LO edges (stated on the figure)
R_A, R_B = 25.0, 200.0        # switched resistor: its two states
RC_R, RC_C = 100.0, 0.5e-12   # RC load
FAULT_Z0 = 75.0               # negative control: the reference impedance mistaken for this
FIXTURES = ("matched", "open100", "rc", "switched")
FAULTS = ("z0", "wave")
HALVES = ("deck", "python")
LO_STATES = (("on", True), ("off", False))
EXIT_STOPPED = 2


def plan(rf_bin):
    """One RF bin and its low-side LO bin: f_IF stays at bin 64."""
    return v5().Plan(rf_bin, rf_bin - runner.BIN_IF)


def reflection(z_load, z0=Z0):
    return (z_load - z0) / (z_load + z0)


def expected(name, rf_hz):
    """Closed-form S11 of a fixture at ``rf_hz`` (complex)."""
    if name == "matched":
        return 0j
    if name == "open100":
        return reflection(100.0)
    if name == "rc":
        return reflection(1.0 / (1.0 / RC_R + 1j * 2.0 * math.pi * rf_hz * RC_C))
    if name == "switched":
        # b(t) = Gamma(t) * a(t); the switching products leave the RF bin,
        # so the reflected wave there carries the mean of Gamma(t).
        return 0.5 * (reflection(R_A) + reflection(R_B))
    raise ValueError(f"unknown fixture {name!r}")


# --- decks -------------------------------------------------------------------


def source_lines(rf_bin):
    rf_ghz = runner.source_frequency(rf_bin * runner.BIN_HZ, 1e9)
    return (f"vrf src 0 SIN(0 {runner.V_RF_OC * 1e3:.10g}m {rf_ghz}g)\n"
            f"rs src rf {runner.RS_RF:g}\n")


def load_lines(name):
    if name == "matched":
        return f"rl rf 0 {Z0:g}\n"
    if name == "open100":
        return "rl rf 0 100\n"
    if name == "rc":
        return f"rl rf 0 {RC_R:g}\ncl rf 0 {RC_C * 1e12:g}p\n"
    if name == "switched":
        g_a, g_b = 1.0 / R_A, 1.0 / R_B
        period = 1.0 / runner.F_LO
        pulse = (f"PULSE(-1 1 0 {EDGE_S * 1e12:g}p {EDGE_S * 1e12:g}p "
                 f"{(period / 2.0 - EDGE_S) * 1e12:.11f}p {period * 1e12:.11f}p)")
        return (f"vlo lo 0 {pulse}\n"
                f"bload rf 0 I = V(rf) * ({(g_a + g_b) / 2:.10g} + {(g_a - g_b) / 2:.10g} * V(lo))\n")
    raise ValueError(f"unknown fixture {name!r}")


def wave_lines(src, rf, fault=None):
    """The two wave nodes at the source node ``src`` and the RF pin ``rf``.

    ``fault`` is a negative control's deliberate error.
    """
    scale = FAULT_Z0 / (FAULT_Z0 + runner.RS_RF) if fault == "z0" else 0.5
    sign = "+" if fault == "wave" else "-"
    note = {
        "z0": f"NEGATIVE CONTROL: reference impedance mistaken for {FAULT_Z0:g} ohm",
        "wave": "NEGATIVE CONTROL: reflected wave taken with the wrong sign, b = V(rf) + a",
        None: f"traveling waves at Z0 = {Z0:g} ohm (the {runner.RS_RF:g} ohm source)",
    }[fault]
    return (f"* Waves ({note}).\n"
            f"* a = V({src}) * {scale:.10g} is the incident wave; b = V({rf}) {sign} a the reflected wave;\n"
            f"* S11 = b / a at the RF bin (simulated).\n"
            f"ba a 0 V = V({src}) * {scale:.10g}\n"
            f"bb b 0 V = V({rf}) {sign} V({src}) * {scale:.10g}\n")


def fixture_body(name, rf_bin, fault=None):
    return (f"* S11 known answer: the {name} load at bin {rf_bin} (simulated; passive, no PDK).\n"
            f"* RF: {DRIVE_DBM:g} dBm available from {runner.RS_RF:g} ohm (the R2 source) into the passive load.\n"
            + source_lines(rf_bin) + load_lines(name) + wave_lines("src", "rf", fault))


def control_block(rf_bin, dt_s, stem, prelude="", post=""):
    """The M1 record of both wave nodes, their reads in both windows, and the extras."""
    n_full, n_window, tstart, tstop = runner.step_plan(dt_s)
    record = coherent.DECK_RECIPE.format(
        tstep=runner.step_token(dt_s), tstop=f"{tstop:.9g}", tstart=f"{tstart:.6g}", n_full=n_full,
        vectors="v(a) v(b)", wrdata=f"wrdata {stem}-a.txt v(a)\nwrdata {stem}-b.txt v(b)")
    reads = "".join(coherent.window_fft(node, {node: rf_bin}, n_window, window, start, phase=True)
                    for window, start in (("w1", 0), ("w2", n_window)) for node in ("a", "b"))
    return f".control\nset numdgt=10\n{prelude}{record}{reads}{post}.endc\n"


def fixture_deck(name, rf_bin, dt_s, stem, fault=None):
    return f"{fixture_body(name, rf_bin, fault)}\n{control_block(rf_bin, dt_s, stem)}\n.end\n"


def design_deck(rf_bin, lo_on, dt_s, stem):
    """The V5 fixture (``deck_body`` and ``post_block``) at one plan, with the wave nodes."""
    design = v5()
    body = design.deck_body(DRIVE_DBM, plan(rf_bin), design.LO_OC_SIDE_V if lo_on else 0.0)
    post = design.post_block(dt_s, f"{stem}-lo.txt", f"{stem}-isup.txt", {"lo": plan(rf_bin).lo_bin})
    return f"{body}{wave_lines('srcrf', 'RF')}\n{control_block(rf_bin, dt_s, stem, design.prelude(), post)}\n.end\n"


def dump_deck(args):
    if args.design:
        text = design_deck(runner.BIN_RF, True, runner.DT_S, "samples-mid-on-s1")
    elif args.fixture:
        if args.fixture not in FIXTURES:
            raise SystemExit(f"--fixture must be one of {FIXTURES}")
        text = fixture_deck(args.fixture, runner.BIN_RF, runner.DT_S, f"samples-{args.fixture}", args.fault)
    else:
        text = fixture_deck("rc", runner.BIN_RF, runner.DT_S, "samples-rc", args.fault)
    sys.stdout.write(text)
    return 0


# --- legs ----------------------------------------------------------------------


def leg_tag(group, lo_state, leg):
    return f"{group}-{lo_state}-{leg}"


def run_case(ngspice, workdir, cap_s, group, lo_state, deck_for, channels=("a", "b"), watch=None):
    """Both protocol legs of one case, each one ``ngspice -b`` under the cap."""
    legs = {}
    for leg, dt in runner.leg_steps().items():
        tag = leg_tag(group, lo_state, leg)
        deck = deck_for(leg, dt, f"samples-{tag}")
        if watch:
            watch(f"leg {tag}: launching ({dt * 1e12:g} ps, cap {cap_s:g} s)")
        log, wall = runner.run_capped(ngspice, deck, workdir, tag, cap_s)
        stem = os.path.join(workdir, f"samples-{tag}")
        out = {"dt_s": dt, "n_window": runner.step_plan(dt)[1], "wall_s": wall,
               "prints": runner.parse_prints(log),
               "deck_sha256": "sha256:" + hashlib.sha256(deck.encode("utf-8")).hexdigest()}
        for channel in channels:
            out[channel] = runner.parse_samples(f"{stem}-{channel}.txt")
        legs[leg] = out
        if watch:
            watch(f"leg {tag}: ngspice done in {wall:.1f} s; read back")
    return legs


# --- reading the waves ---------------------------------------------------------


def read(leg, rf_bin, window):
    """Both halves of both waves in one window: deck (magnitude, phase) and Python phasor."""
    start = 0 if window == "w1" else leg["n_window"]
    span = slice(start, start + leg["n_window"])
    out = {}
    for node in ("a", "b"):
        out[node] = {"deck_mag": runner.finite(leg["prints"][f"a_{window}_{node}"]),
                     "deck_ph": runner.finite(leg["prints"][f"a_{window}_{node}_ph"]),
                     "python": coherent.dft_phasor(leg[node][span], rf_bin)}
    return out


def gamma(reading, half):
    """S11 = b / a from one half of one window's reading."""
    a, b = reading["a"], reading["b"]
    if half == "python":
        return b["python"] / a["python"]
    return (b["deck_mag"] / a["deck_mag"]) * cmath.exp(1j * (b["deck_ph"] - a["deck_ph"]))


def wrap(delta_rad):
    """An angle difference folded to (-180, 180] degrees."""
    return (math.degrees(delta_rad) + 180.0) % 360.0 - 180.0


def magnitude_db(value):
    return runner.db20(abs(value)) if value != 0 else None


def serialise(value):
    return {"re": value.real, "im": value.imag, "db": magnitude_db(value),
            "deg": math.degrees(cmath.phase(value)) if value != 0 else None}


# --- gates (pure) --------------------------------------------------------------


def m1_failures(reading, where):
    """Deck FFT vs Python DFT on both waves: magnitude always, phase except S11's below the floor."""
    failures = []
    for node in ("a", "b"):
        value = reading[node]
        if value["deck_mag"] > 0 and value["python"] != 0:
            delta = abs(runner.db20(value["deck_mag"] / abs(value["python"])))
            if delta >= coherent.DECK_VS_PYTHON_MAX_DB:
                failures.append(f"{where} {node} deck FFT vs DFT: {delta:.4f} dB >= "
                                f"{coherent.DECK_VS_PYTHON_MAX_DB}")
        elif node == "a":
            failures.append(f"{where} a: missing positive incident wave for M1/M4")
        if node == "a" or abs(gamma(reading, "python")) >= GAMMA_FLOOR:
            delta = abs(wrap(value["deck_ph"] - cmath.phase(value["python"])))
            if delta >= M1_PHASE_MAX_DEG:
                failures.append(f"{where} {node} deck FFT vs DFT phase: {delta:.4f} deg >= {M1_PHASE_MAX_DEG}")
    return failures


def s11_convergence_failures(first, second, name, kind):
    """M4 on the complex S11: ``|dS11| < REL_0_1_DB * max(|S11|, GAMMA_FLOOR)``.

    ``kind`` is ``"following window"`` or ``"step halving"``; the remedy
    each names is M4's own.
    """
    delta = abs(first - second)
    bound = REL_0_1_DB * max(abs(first), abs(second), GAMMA_FLOOR)
    if not math.isfinite(delta) or delta >= bound:
        remedy = ("lengthen the settling discard and repeat the run" if kind == "following window"
                  else "fix the bench, do not proceed (V3 stop condition)")
        return [f"{name}: S11 complex delta {delta:.3e} >= {bound:.3e} ({kind}): {remedy}"]
    return []


def incident_convergence_failures(readings, half, prefix):
    """M4 on the incident wave's amplitude in dB, as every bench grades a tone."""
    failures = []
    for leg in readings:
        magnitude = lambda window, leg=leg: (abs(readings[leg][window]["a"]["python"]) if half == "python"
                                             else readings[leg][window]["a"]["deck_mag"])
        first = magnitude("w1")
        second = magnitude("w2")
        if first <= 0 or second <= 0:
            failures.append(f"{prefix}{leg} incident wave {half}: missing positive tone for M4")
            continue
        failures.extend(convergence.convergence_failures(
            abs(runner.db20(first / second)), None, name=f"{prefix}{leg} incident wave {half}"))
    for window in ("w1", "w2"):
        magnitude = lambda leg: (abs(readings[leg][window]["a"]["python"]) if half == "python"
                                 else readings[leg][window]["a"]["deck_mag"])
        first, second = magnitude("s1"), magnitude("s2")
        if first <= 0 or second <= 0:
            continue   # already failed above
        failures.extend(convergence.convergence_failures(
            0.0, abs(runner.db20(first / second)), name=f"{prefix}{window} incident wave {half}"))
    return failures


def s11_deltas(readings, half):
    """Worst following-window and step-halving change of S11: complex, |S11| in dB, and phase."""
    out = {"following_window_complex": 0.0, "step_halving_complex": 0.0,
           "following_window_db": 0.0, "step_halving_db": 0.0,
           "following_window_deg": 0.0, "step_halving_deg": 0.0}
    pairs = [(gamma(readings[leg]["w1"], half), gamma(readings[leg]["w2"], half), "following_window")
             for leg in readings]
    pairs += [(gamma(readings["s1"][window], half), gamma(readings["s2"][window], half), "step_halving")
              for window in ("w1", "w2")]
    for first, second, kind in pairs:
        out[kind + "_complex"] = max(out[kind + "_complex"], abs(first - second))
        if first != 0 and second != 0:
            out[kind + "_db"] = max(out[kind + "_db"], abs(runner.db20(abs(first) / abs(second))))
        if min(abs(first), abs(second)) >= GAMMA_FLOOR:
            out[kind + "_deg"] = max(out[kind + "_deg"], abs(wrap(cmath.phase(first / second))))
    return out


def case_readings(legs, rf_bin):
    """Both halves of both waves, every leg and window of one case."""
    return {leg: {window: read(legs[leg], rf_bin, window) for window in ("w1", "w2")} for leg in legs}


def grade_case(legs, rf_bin, prefix=""):
    """M1 and M4 on one case: (readings, deltas, failures)."""
    readings = case_readings(legs, rf_bin)
    failures, deltas = [], {}
    for leg, windows in readings.items():
        for window, reading in windows.items():
            failures.extend(m1_failures(reading, f"{prefix}{leg}/{window}"))
    for half in HALVES:
        for leg in readings:
            failures.extend(s11_convergence_failures(
                gamma(readings[leg]["w1"], half), gamma(readings[leg]["w2"], half),
                f"{prefix}{leg} {half}", "following window"))
        for window in ("w1", "w2"):
            failures.extend(s11_convergence_failures(
                gamma(readings["s1"][window], half), gamma(readings["s2"][window], half),
                f"{prefix}{window} {half}", "step halving"))
        failures.extend(incident_convergence_failures(readings, half, prefix))
        deltas[half] = s11_deltas(readings, half)
    return readings, deltas, failures


def known_answer(reading, rf_hz, name, where):
    """(measured S11 per half, failures) of one window's reading against the closed form."""
    measured, failures = {}, []
    target = expected(name, rf_hz)
    for half in HALVES:
        value = gamma(reading, half)
        measured[half] = value
        level = magnitude_db(value)
        if name == "matched":
            if level is None or level >= MATCHED_MAX_DB:
                failures.append(f"{where} {half} matched: |S11| {'-inf' if level is None else f'{level:.2f} dB'} "
                                f">= {MATCHED_MAX_DB:g} dB")
            continue
        if value == 0:
            failures.append(f"{where} {half} {name}: S11 reads zero against a non-zero closed form")
            continue
        error_db = abs(runner.db20(abs(value) / abs(target)))
        if error_db >= KA_DB_TOL:
            failures.append(f"{where} {half} {name}: |S11| off the closed form by {error_db:.4f} dB "
                            f">= {KA_DB_TOL}")
        error_deg = abs(wrap(cmath.phase(value / target)))
        if error_deg >= KA_PHASE_TOL_DEG:
            failures.append(f"{where} {half} {name}: S11 phase off the closed form by {error_deg:.4f} deg "
                            f">= {KA_PHASE_TOL_DEG:.4f}")
    return measured, failures


def evaluate_fixture(legs, rf_bin, name, fault=None):
    """Gate one known-answer case and grade it against its closed form."""
    prefix = f"{name}{'/' + fault if fault else ''}: "
    readings, deltas, failures = grade_case(legs, rf_bin, prefix)
    rf_hz = rf_bin * runner.BIN_HZ
    measured, ka_failures = {}, []
    for leg, windows in readings.items():
        measured[leg] = {}
        for window, reading in windows.items():
            values, errors = known_answer(reading, rf_hz, name, f"{prefix}{leg}/{window}")
            measured[leg][window] = {half: serialise(value) for half, value in values.items()}
            ka_failures.extend(errors)
    return {"readings": readings, "deltas": deltas, "measured": measured,
            "failures": failures, "known_answer_failures": ka_failures}


def fixture_record(result, name, fault=None):
    closed = expected(name, runner.F_RF)
    entry = {
        "closed_form": serialise(closed) if closed != 0 else {"re": 0.0, "im": 0.0, "db": None, "deg": None,
                                                               "bound_db": MATCHED_MAX_DB},
        "measured": {leg: {window: {half: result["measured"][leg][window][half] for half in HALVES}
                           for window in ("w1", "w2")} for leg in result["measured"]},
        "tolerances": {"matched_max_db": MATCHED_MAX_DB} if name == "matched" else
                      {"db": KA_DB_TOL, "phase_deg": KA_PHASE_TOL_DEG},
        "deltas": result["deltas"],
        "known_answer_pass": not result["known_answer_failures"],
        "known_answer_failures": result["known_answer_failures"],
        "gate_failures": result["failures"],
    }
    if fault:
        entry["fault"] = fault
    return entry


def evaluate_design(legs, rf_bin, lo_on, prefix):
    """Gate one design point and build its reading (the S11 value is not a pass/fail)."""
    readings, deltas, failures = grade_case(legs, rf_bin, prefix)
    point = {"rf_hz": rf_bin * runner.BIN_HZ,
             "lo_hz": (rf_bin - runner.BIN_IF) * runner.BIN_HZ if lo_on else None,
             "if_hz": runner.F_IF if lo_on else None,
             "s11": serialise(gamma(readings["s1"]["w1"], "python")),
             "s11_halved_step": serialise(gamma(readings["s2"]["w1"], "python")),
             "s11_following_window": serialise(gamma(readings["s1"]["w2"], "python")),
             "s11_deck_fft": serialise(gamma(readings["s1"]["w1"], "deck")),
             "incident_wave_peak_v": abs(readings["s1"]["w1"]["a"]["python"]),
             "reflected_wave_peak_v": abs(readings["s1"]["w1"]["b"]["python"]),
             "deltas": deltas}
    if lo_on:
        lo_runs = {leg: {**leg_data, "samples": leg_data["lo"]} for leg, leg_data in legs.items()}
        lo_readings = runner.tone_readings(lo_runs, {"lo": plan(rf_bin).lo_bin})
        if any(value <= 0 for windows in lo_readings.values() for tones in windows.values()
               for value in tones["lo"].values()):
            failures.append(f"{prefix}lo: missing positive LO pin swing for M1/M4")
            graded = {}
        else:
            graded, errors = runner.grade_tones(lo_readings, ("lo",))
            failures.extend(f"{prefix}{line}" for line in errors)
        point["lo_pin_diff_peak_v"] = {leg: {window: tones["lo"]["python_dft_v"]
                                             for window, tones in windows.items()}
                                       for leg, windows in lo_readings.items()}
        point["deltas"]["lo_pin_swing"] = graded
    level = point["s11"]["db"]
    point["r2"] = {"threshold_db": R2_MAX_DB,
                   "below_threshold": level < R2_MAX_DB if level is not None else True,
                   "status": "LO on: compared with the R2 threshold at this point only; one corner is "
                             "not the band-wide PVT box, so no row is claimed" if lo_on else
                             "LO off: the small-signal S11 B-S11 reports alongside; it does not satisfy R2"}
    return point, failures


def r2_summary(points, lo_on):
    levels = [point["s11"]["db"] for point in points.values() if point["s11"]["db"] is not None]
    summary = {"worst_s11_db": max(levels) if levels else None, "r2_threshold_db": R2_MAX_DB}
    if lo_on:
        summary.update({"below_threshold_at_every_point": all(level < R2_MAX_DB for level in levels),
                        "row_claim": "none: R2 is read at one corner; no row is claimed met"})
    else:
        summary["satisfies_r2"] = False
    return summary


# --- record --------------------------------------------------------------------


def tolerances():
    return {"m1_deck_vs_python": coherent.DECK_VS_PYTHON_MAX_DB, "m1_phase_deg": M1_PHASE_MAX_DEG,
            "following_window": convergence.FOLLOWING_WINDOW_MAX_DB,
            "step_halving": convergence.STEP_HALVING_MAX_DB,
            "s11_floor": GAMMA_FLOOR, "s11_floor_db": MATCHED_MAX_DB,
            "s11_complex_relative": REL_0_1_DB, "s11_complex_absolute": REL_0_1_DB * GAMMA_FLOOR,
            "known_answer_db": KA_DB_TOL, "known_answer_phase_deg": KA_PHASE_TOL_DEG,
            "matched_max_db": MATCHED_MAX_DB, "r2_threshold_db": R2_MAX_DB}


def gates_note():
    return {
        "m1": f"deck FFT vs Python DFT on both waves: magnitude < {coherent.DECK_VS_PYTHON_MAX_DB} dB; "
              f"phase < {M1_PHASE_MAX_DEG} deg, except the reflected wave when |S11| < {GAMMA_FLOOR:g} "
              "(numerical floor, reported as a diagnostic)",
        "m4_s11": "|dS11| < (10^(0.1/20) - 1) * max(|S11|, 0.01) between the following window and the "
                  "halved step: the protocol's 0.1 dB relative bound above -40 dB (the same relative "
                  "change in phase, 0.66 deg), an absolute 1.16e-4 at or below it",
        "m4_incident": "the incident wave's amplitude in dB follows every bench's M4 (< 0.1 dB)",
        "known_answers": f"50 ohm: |S11| < {MATCHED_MAX_DB:g} dB; 100 ohm, RC and switched: |S11| within "
                         f"{KA_DB_TOL:g} dB and phase within {KA_PHASE_TOL_DEG:.4f} deg of the closed form",
        "negative_control": "the same four fixtures with --fault z0 (reference impedance mistaken for "
                            f"{FAULT_Z0:g} ohm) and --fault wave (reflected-wave sign) must fail the "
                            "known-answer check",
        "design_s11": f"the mixer's S11 is recorded as measured: a reading above {R2_MAX_DB:g} dB does not "
                      "fail the bench and changes no tolerance or target",
    }


def protocol_block(stage, cap_s):
    block = {
        **runner.protocol_common(),
        "window": "rectangular (coherent tones)",
        "fft_length_by_step": {leg: runner.step_plan(dt)[1] for leg, dt in runner.leg_steps().items()},
        "reference_impedance_ohm": Z0,
        "rf_drive": f"{DRIVE_DBM:g} dBm available from {runner.RS_RF:g} ohm single-ended "
                    f"({runner.V_RF_OC * 1e3:.9g} mV peak open circuit)",
        "bins": {"low": 15729, "mid": 16000, "high": 16275, "if": runner.BIN_IF, "lo_fixture": runner.BIN_LO},
        "tones_hz": {name: {"rf": rf_bin * runner.BIN_HZ, "lo": (rf_bin - runner.BIN_IF) * runner.BIN_HZ,
                            "if": runner.F_IF} for name, rf_bin in BAND_BINS},
        "wave_definition": f"a = V_source / 2, b = V_RF - a at Z0 = {Z0:g} ohm; S11 = b / a at the RF bin "
                           "on one FFT of both waves",
        "phase_reference": "each window's first sample (deck ph() and the Python DFT alike); it cancels in b / a",
    }
    if stage == "design":
        design = v5()
        block["ngspice_thread_limit"] = 1
        block["lo_drive"] = (f"row R3: differential sine, {runner.RS_RF:g} ohm per leg, 0 dBm available total, "
                             f"low side, {design.LO_OC_SIDE_V:.7g} V peak per side open circuit, common mode "
                             f"{design.LO_COMMON_MODE_V} V; 'off' = both pins at the common mode, no drive")
    else:
        block["switched_fixture_lo"] = (f"square wave +/-1 at bin {runner.BIN_LO}, {EDGE_S * 1e12:g} ps edges")
    return block


def pins(stage, version):
    if stage != "design":
        return {"ngspice": version, "python": platform.python_version()}
    return v5().pins(version)


def make_record(stage, ka, controls, design, legs, toolchain, cap_s, post_s):
    failures = []
    for name, result in ka.items():
        failures.extend(result["known_answer_failures"])
        failures.extend(result["failures"])
    for fault, results in controls.items():
        failures.extend(f"negative control {fault}: {name} still passes the known-answer check"
                        for name, result in results.items() if not result["known_answer_failures"])
    points, r2, design_failures = {}, {}, []
    for (name, rf_bin, lo_state), (point, errors) in design.items():
        points.setdefault(lo_state, {})[name] = point
        design_failures.extend(errors)
    for lo_state, group in points.items():
        r2[lo_state] = r2_summary(group, lo_state == "on")
    record = {
        "schema": 1,
        "bench": BENCH,
        "validation_step": "B-S11",
        "stage": stage,
        "kind": "simulated",
        "check": "spec/target-spec.md B-S11: RF input match from a single-tone transient, "
                 "S11 = a_reflected / a_incident at the RF frequency",
        "row_claim": "none: R2 is a typ-corner reading; no row is claimed met",
        "corner": v5().CORNER if stage == "design" else "single corner, nominal (passive loads carry no PVT)",
        "toolchain": toolchain,
        "protocol": protocol_block(stage, cap_s),
        "tolerances": tolerances(),
        "gates": gates_note(),
        "wall_clock_cap_s_per_leg": cap_s,
        "known_answer": {name: fixture_record(result, name) for name, result in ka.items()},
        "negative_control": {fault: {name: fixture_record(result, name, fault) for name, result in results.items()}
                             for fault, results in controls.items()},
        "deltas": {"known_answer": {name: result["deltas"] for name, result in ka.items()}},
        "pass": not failures and not design_failures,
        "failures": failures + design_failures,
        "wall_clock_s": legs["wall_clock_s"],
        "deck_sha256": legs["deck_sha256"],
        "command": "sim/s11-design/run.sh" + (" --design" if stage == "design" else ""),
        "date": runner.record_date(),
    }
    record["wall_clock_s"]["post_processing"] = post_s
    if stage == "design":
        record["measured"] = {"lo_on": points.get("on", {}), "lo_off": points.get("off", {})}
        record["r2_comparison"] = r2
        record["deltas"]["design"] = {f"{name}/{state}": point["deltas"]
                                      for (name, rf_bin, state), (point, _) in design.items()}
        design_legs = {tag: leg for tag, leg in legs["legs"].items() if "-on-" in tag or "-off-" in tag}
        extrema = {tag: {grid: v5().device_report(leg["prints"], grid) for grid in v5().GRIDS}
                   for tag, leg in design_legs.items()}
        record["hbt_extrema"] = extrema
        record["model_validity"] = v5().model_validity(extrema)
        record["netlist"] = toolchain["design"]
    return record


def clock(legs_by_tag, post_s):
    clock_ = {f"ngspice_{tag}_{runner.step_ps(leg['dt_s'])}ps": leg["wall_s"] for tag, leg in legs_by_tag.items()}
    clock_["post_processing"] = post_s
    return clock_


def fmt_db(value):
    """A level for the closing printout; ``None`` (an exactly zero wave) prints as -inf."""
    return "-inf dB" if value is None else f"{value:.2f} dB"


def summary_line(record):
    design = record.get("measured")
    if not design:
        return ("B-S11 known answers (simulated): " + "; ".join(
            f"{name} {fmt_db(entry['measured']['s1']['w1']['python']['db'])}"
            + ("" if entry["measured"]["s1"]["w1"]["python"]["deg"] is None
               else f" / {entry['measured']['s1']['w1']['python']['deg']:.2f} deg")
            for name, entry in record["known_answer"].items())
            + "; negative controls "
            + ", ".join(f"{fault} caught={all(not r['known_answer_pass'] for r in results.values())}"
                        for fault, results in record["negative_control"].items()))
    on = design.get("lo_on", {})
    off = design.get("lo_off", {})
    return (f"B-S11 (simulated, typ corner; no row claimed): LO on -- "
            f"{', '.join(f'{name}: {fmt_db(point['s11']['db'])}' for name, point in on.items())}; "
            f"LO off (does not satisfy R2) -- "
            f"{', '.join(f'{name}: {fmt_db(point['s11']['db'])}' for name, point in off.items())}")


def stopped_record(stage, cap_s, exc, toolchain, completed):
    return {
        "schema": 1, "bench": BENCH, "validation_step": "B-S11", "stage": stage, "kind": "simulated",
        "status": "stopped",
        "stopped": {"reason": "wall-clock cap exceeded without a converged leg", "detail": str(exc),
                    "leg": exc.tag, "cap_s_per_leg": cap_s, "s11_reported": False,
                    "note": "no partial number is reported as S11"},
        "row_claim": "none", "toolchain": toolchain, "protocol": protocol_block(stage, cap_s),
        "pass": False, "failures": [str(exc)],
        "wall_clock_s": {**{f"ngspice_{tag}": wall for tag, wall in completed.items()},
                         f"ngspice_{exc.tag}": exc.wall_s},
        "deck_sha256": {}, "command": "sim/s11-design/run.sh" + (" --design" if stage == "design" else ""),
        "date": runner.record_date(),
    }


# --- entry point ---------------------------------------------------------------


def design_preflight(args, work):
    """The V5 gate chain: netlist bytes, PDK closure, OSDI hashes; then the run directory."""
    design = v5()
    design.check_netlist()
    if not os.environ.get("PDK_ROOT"):
        raise SystemExit("set PDK_ROOT to the directory containing ihp-sg13g2/ (--design)")
    pdk = Path(os.environ["PDK_ROOT"]).resolve()
    subprocess.run([sys.executable, "-I", os.path.join(ROOT, "sim/tools/verify_pdk.py"),
                    "--pdk-root", pdk, "--profile", "mixer"], check=True)
    osdi = os.path.join(ROOT, ".tools/mixer-osdi")
    with open(runner.TOOLCHAIN_MANIFEST, encoding="utf-8") as fh:
        expected = json.load(fh)["mixer_osdi"]["files"]
    for name, digest in expected.items():
        binary = os.path.join(osdi, name)
        if not os.path.isfile(binary) or design.sha256(binary) != digest:
            raise SystemExit(f"missing or mismatched OSDI artifact: {binary}")
    tech = pdk / "ihp-sg13g2/libs.tech/ngspice"
    os.symlink(tech / "models", os.path.join(work, "models"))
    os.symlink(osdi, os.path.join(work, "osdi"))
    os.symlink(design.NETLIST, os.path.join(work, "mixer.spice"))


def coherence_gate(stage):
    tones = {"rf": runner.F_RF, "lo": runner.F_LO, "if": runner.F_IF}
    if stage == "design":
        for name, rf_bin in BAND_BINS:
            tones.update({f"rf_{name}": rf_bin * runner.BIN_HZ, f"lo_{name}": (rf_bin - runner.BIN_IF) * runner.BIN_HZ})
    return runner.coherence_gate("B-S11", tones)


def main(argv=None):
    workdir = os.path.join(ROOT, ".tools", "s11-work")
    ap = argparse.ArgumentParser(description="B-S11: RF input match from a single-tone transient.")
    runner.add_bench_args(ap, workdir, record_help="output path (default: new UTC-stamped evidence record)")
    ap.add_argument("--design", action="store_true",
                    help="also read design/mixer.spice at the typ corner (needs PDK_ROOT and the OSDI models)")
    ap.add_argument("--discard-windows", type=int, default=0,
                    help="settling discard as K whole analysis windows instead of the runner's "
                         "3.2768 us (lengthen and repeat when the following-window gate fails)")
    ap.add_argument("--cap-minutes", type=float, default=CAP_MINUTES,
                    help="wall-clock cap per ngspice leg in minutes (default: %(default)s)")
    ap.add_argument("--fixture", choices=FIXTURES, help="--dump-deck only: which known-answer deck")
    ap.add_argument("--fault", choices=FAULTS, help="--dump-deck only: the negative control's error")
    args = ap.parse_args(argv)
    if args.dump_deck:
        return dump_deck(args)
    if args.discard_windows < 0:
        ap.error("--discard-windows must be 0 or more")
    if args.cap_minutes <= 0:
        ap.error("--cap-minutes must be positive")
    default_discard = runner.DISCARD_S
    try:
        if args.discard_windows:
            runner.DISCARD_S = args.discard_windows * runner.N_WINDOW * runner.DT_S
        return run(args)
    finally:
        runner.DISCARD_S = default_discard


def run(args):
    version = runner.require_pinned_ngspice(args.ngspice, "B-S11")
    stage = "design" if args.design else "known-answer"
    toolchain = pins(stage, version)
    if not coherence_gate(stage):
        return 1
    cap_s = args.cap_minutes * 60.0
    os.makedirs(args.workdir, exist_ok=True)
    work = tempfile.mkdtemp(dir=os.path.abspath(args.workdir), prefix="run-")
    if args.design:
        design_preflight(args, work)
    watch = lambda message: print(message, flush=True)
    legs, ka, controls, design = {}, {}, {}, {}
    t0 = time.monotonic()
    n_design = len(BAND_BINS) * len(LO_STATES)
    print(f"B-S11 {stage}: wall-clock cap {cap_s:g} s per ngspice leg; "
          f"{len(FIXTURES) * (1 + len(FAULTS)) + (n_design if args.design else 0)} cases, two legs each; "
          f"scratch {work}", flush=True)
    stopped = None
    try:
        for name in FIXTURES:
            case = run_case(args.ngspice, work, cap_s, name, "ka",
                            lambda leg, dt, stem, name=name: fixture_deck(name, runner.BIN_RF, dt, stem), watch=watch)
            legs.update({leg_tag(name, "ka", leg): data for leg, data in case.items()})
            ka[name] = evaluate_fixture(case, runner.BIN_RF, name)
        for fault in FAULTS:
            controls[fault] = {}
            for name in FIXTURES:
                case = run_case(args.ngspice, work, cap_s, name, f"fault-{fault}",
                                lambda leg, dt, stem, name=name, fault=fault: fixture_deck(
                                    name, runner.BIN_RF, dt, stem, fault), watch=watch)
                legs.update({leg_tag(name, f"fault-{fault}", leg): data for leg, data in case.items()})
                controls[fault][name] = evaluate_fixture(case, runner.BIN_RF, name, fault)
        if args.design:
            for name, rf_bin in BAND_BINS:
                for lo_state, lo_on in LO_STATES:
                    case = run_case(args.ngspice, work, cap_s, name, lo_state,
                                    lambda leg, dt, stem, rf_bin=rf_bin, lo_on=lo_on: design_deck(
                                        rf_bin, lo_on, dt, stem), channels=("a", "b", "lo"), watch=watch)
                    legs.update({leg_tag(name, lo_state, leg): data for leg, data in case.items()})
                    design[(name, rf_bin, lo_state)] = evaluate_design(
                        case, rf_bin, lo_on, f"{name}/{lo_state}: ")
    except runner.CapExceeded as exc:
        stopped = exc
    post_s = time.monotonic() - t0 - sum(leg["wall_s"] for leg in legs.values())
    if stopped is not None:
        record = stopped_record(stage, cap_s, stopped, toolchain,
                                {tag: leg["wall_s"] for tag, leg in legs.items()})
    else:
        record = make_record(stage, ka, controls, design, {
            "wall_clock_s": clock(legs, post_s),
            "deck_sha256": {tag: leg["deck_sha256"] for tag, leg in legs.items()},
            "legs": legs}, toolchain, cap_s, post_s)
    path = runner.save_bench_record(HERE, args.record, record, suffix="s11")
    if record.get("status") == "stopped":
        print(f"STOPPED: {record['stopped']['detail']}")
        print(f"record: {path}  (stopped by the wall-clock cap; no S11 reported)")
        return EXIT_STOPPED
    return runner.bench_report(summary_line(record), path, record["failures"])


if __name__ == "__main__":
    sys.exit(main())
