#!/usr/bin/env python3
"""B-ISO -- port isolation from transient runs (``spec/target-spec.md``, rows R10-R12).

The method is validated before it touches the design, on the shared bench
mechanics (record 0002): M1 (the coherent single-bin DFT, deck FFT against
Python), M2 (tone placement) and M4 (settling and step halving).

Two runs per network, as the protocol states them: **rfoff** (LO on, the RF
source terminated in its 50 ohm but silent) reads LO-to-RF at the RF port and
LO-to-IF at the IF port; **rfon** (RF at -40 dBm available, LO on) reads
RF-to-IF at the IF port.

Known answers (no PDK): a linear resistive and capacitive network couples
every port into the others, with the two LO sides coupled unequally (equal
coupling of a differential drive cancels). Its isolation is the nodal
solution of that network; the bench must return all three within 0.1 dB.
The negative control refers the same readings to the LO power of a
single-ended 50 ohm reading instead of the 100 ohm differential definition
of row R3, through the one available-power function the design reading uses:
LO-to-RF and LO-to-IF must fail.

Numerical floor (stated before the recorded run): a leakage tone whose peak
amplitude is below ``FLOOR_V`` (1 nV) in every reading -- both halves of M1,
both windows, both steps -- is at the floor. It is reported as a floor, with
no isolation figure, and the relative-dB M1/M4 gates do not apply to it. A
tone with any reading at or above 1 nV is gated like every other tone.

Design reading (``--design``: the typ corner of ``design/mixer.spice`` on the
V5 fixture). **Simulated, one corner, mismatch-free: no row is claimed met.**
R10 and R11 are not gradable until a mismatch-statistical row exists (D8).

Usage: bench.py [--ngspice PATH] [--record PATH] [--workdir DIR] [--design]
       bench.py [--discard-windows K] [--cap-minutes M]
       bench.py --dump-deck [--design] [--run rfoff|rfon]
"""

from __future__ import annotations

import argparse
import importlib.util
import math
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)

from sim.bench import runner                                     # noqa: E402
from sim.bench.lib import coherent, convergence                 # noqa: E402


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "sim", *path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# B-S11's leg runner, preflight and clock; loading it pulls in no design file.
s11 = _load("s11_design_bench", "s11-design", "bench.py")
v5 = s11.v5   # the V5 bench module, loaded on first use (design stage only)

BENCH = "iso-design"
FLOOR_V = 1e-9                 # peak volts: the numerical-floor criterion (module docstring)
KA_DB_TOL = 0.1                # known-answer tolerance: the protocol's convergence bound
CAP_MINUTES = 20
SILENT_MAX_REL = 1e-4         # rfoff: RF-bin residue at the RF port, relative to the driven rfon tone (-80 dB)
LO_OC_SIDE_V = math.sqrt(0.2)  # row R3: each LO side, peak open circuit (the V5 value)
LO_R_DIFF = 2.0 * runner.RS_RF # row R3: 100 ohm differential source
FAULT_LO_R = runner.RS_RF      # negative control: the LO referred as a single-ended 50 ohm reading
# The known answers' own statement of the two available powers, from rows R3
# and B-ISO. Deliberately not computed by available_w, which they check.
KA_AVAIL_W = {"lo": 1e-3, "rf": runner.P_AVAIL_W}
RUNS = ("rfoff", "rfon")
WINDOWS = ("w1", "w2")
HALVES = ("deck_fft_v", "python_dft_v")

# Tones read in each run: name -> (node, frequency).
TONES = {
    "rfoff": {"lo_at_rf": ("rf", "lo"), "lo_at_if": ("ifd", "lo"), "rf_at_rf": ("rf", "rf")},
    "rfon": {"rf_at_if": ("ifd", "rf"), "rf_at_rf": ("rf", "rf"), "if_at_if": ("ifd", "if")},
}
# pair -> (run, tone, resistance the leaked power is taken in, referral, rows)
PAIRS = {
    "lo_to_rf": ("rfoff", "lo_at_rf", runner.RS_RF, "lo", "R10"),
    "lo_to_if": ("rfoff", "lo_at_if", runner.R_LOAD, "lo", "R11"),
    "rf_to_if": ("rfon", "rf_at_if", runner.R_LOAD, "rf", "R12"),
}
STATUS = {"R10": "mismatch-free, not gradable", "R11": "mismatch-free, not gradable",
          "R12": "mismatch-free"}
TERMINATIONS = {
    "rf": f"{runner.RS_RF:g} ohm single-ended (the R2 source; silent in rfoff)",
    "lo": f"{LO_R_DIFF:g} ohm differential ({runner.RS_RF:g} ohm per side), driven at the R3 level in both runs",
    "if": f"R9: {runner.R_LOAD:g} ohm || {runner.C_LOAD * 1e12:g} pF across IF_P / IF_N; power in the resistor",
}

# The known-answer network: (element, node, node, value). Ports RF, LO_P,
# LO_N are behind 50 ohm sources; the R9 load sits across IF_P / IF_N.
NETWORK = (
    ("c", "rf", "lo_p", 20e-15),        # LO -> RF, the two sides unequal
    ("c", "rf", "lo_n", 8e-15),
    ("r", "if_p", "lo_p", 2000.0),      # LO -> IF, the two sides unequal
    ("r", "if_p", "lo_n", 5000.0),
    ("c", "if_n", "rf", 30e-15),        # RF -> IF
    ("r", "if_p", "0", 680.0),          # IF output resistance to ground
    ("r", "if_n", "0", 680.0),
)


# --- powers (pure) --------------------------------------------------------------


def available_w(v_oc_peak, r_source):
    """Available power of a source: peak open-circuit voltage behind ``r_source``."""
    return v_oc_peak ** 2 / (8.0 * r_source)


def referral_w(referral, fault=None):
    """The available power a pair is referred to; ``fault`` is the negative control."""
    if referral == "lo":
        return available_w(2.0 * LO_OC_SIDE_V, FAULT_LO_R if fault == "lo-referral" else LO_R_DIFF)
    return available_w(runner.V_RF_OC, runner.RS_RF)


def isolation_db(peak_v, r_load, available):
    """Available power over the power of a ``peak_v`` tone in ``r_load``."""
    return 10.0 * math.log10(available / (peak_v ** 2 / (2.0 * r_load)))


def tone_bins():
    return {"lo": runner.BIN_LO, "rf": runner.BIN_RF, "if": runner.BIN_IF}


# --- closed form of the known-answer network ------------------------------------


def solve(matrix, rhs):
    """Gaussian elimination with partial pivoting over complex numbers."""
    n = len(rhs)
    rows = [list(matrix[i]) + [rhs[i]] for i in range(n)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda i: abs(rows[i][col]))
        rows[col], rows[pivot] = rows[pivot], rows[col]
        for i in range(col + 1, n):
            factor = rows[i][col] / rows[col][col]
            rows[i] = [a - factor * b for a, b in zip(rows[i], rows[col])]
    out = [0j] * n
    for i in reversed(range(n)):
        out[i] = (rows[i][n] - sum(rows[i][j] * out[j] for j in range(i + 1, n))) / rows[i][i]
    return out


def node_voltages(freq_hz, sources):
    """Nodal solution of NETWORK with its terminations at one frequency.

    ``sources`` maps a port node to the peak open-circuit voltage of its 50 ohm
    source at this frequency (absent: silent, still terminated).
    """
    names = ("rf", "lo_p", "lo_n", "if_p", "if_n")
    index = {name: i for i, name in enumerate(names)}
    y = [[0j] * len(names) for _ in names]
    current = [0j] * len(names)

    def stamp(a, b, admittance):
        for p, q in ((a, b), (b, a)):
            if p != "0":
                y[index[p]][index[p]] += admittance
                if q != "0":
                    y[index[p]][index[q]] -= admittance

    jw = 2j * math.pi * freq_hz
    for kind, a, b, value in NETWORK:
        stamp(a, b, 1.0 / value if kind == "r" else jw * value)
    stamp("if_p", "if_n", 1.0 / runner.R_LOAD + jw * runner.C_LOAD)
    for port in ("rf", "lo_p", "lo_n"):
        stamp(port, "0", 1.0 / runner.RS_RF)
        current[index[port]] = sources.get(port, 0.0) / runner.RS_RF
    return dict(zip(names, solve(y, current)))


def expected_db(pair):
    """Closed-form isolation of the known-answer network for one port pair."""
    _, _, r_load, referral, _ = PAIRS[pair]
    if referral == "lo":
        volts = node_voltages(runner.F_LO, {"lo_p": LO_OC_SIDE_V, "lo_n": -LO_OC_SIDE_V})
    else:
        volts = node_voltages(runner.F_RF, {"rf": runner.V_RF_OC})
    peak = abs(volts["rf"] if pair == "lo_to_rf" else volts["if_p"] - volts["if_n"])
    return 10.0 * math.log10(KA_AVAIL_W[referral] / (peak ** 2 / (2.0 * r_load)))


# --- decks -------------------------------------------------------------------


def fixture_body(run):
    """The known-answer network with the design runs' source arrangement."""
    lo_ghz = runner.source_frequency(runner.F_LO, 1e9)
    rf_ghz = runner.source_frequency(runner.F_RF, 1e9)
    rf = (f"vrf srcrf 0 SIN(0 {runner.V_RF_OC * 1e3:.10g}m {rf_ghz}g)\n" if run == "rfon"
          else "vrf srcrf 0 0\n")
    elements = "".join(f"{kind}{i} {a} {b} {value:.10g}\n" for i, (kind, a, b, value) in enumerate(NETWORK))
    return (f"* B-ISO known answer, run {run} (simulated; linear network, no PDK).\n"
            f"{rf}rsrf srcrf rf {runner.RS_RF:g}\n"
            f"vlop lop 0 SIN(0 {LO_OC_SIDE_V:.10g} {lo_ghz}g)\nrlop lop lo_p {runner.RS_RF:g}\n"
            f"vlon lon 0 SIN(0 -{LO_OC_SIDE_V:.10g} {lo_ghz}g)\nrlon lon lo_n {runner.RS_RF:g}\n"
            f"{elements}rload if_p if_n {runner.R_LOAD:g}\ncload if_p if_n {runner.C_LOAD:g}\n"
            "eifd ifd 0 if_p if_n 1\n")


def design_body(run):
    """The V5 fixture at the protocol plan; ``rfoff`` silences the RF source."""
    design = v5()
    body = design.deck_body(design.NOMINAL_DBM)
    if run == "rfon":
        return body
    lines = body.split("\n")
    hits = [i for i, line in enumerate(lines) if line.startswith("vrf srcrf 0 SIN(")]
    if len(hits) != 1:
        raise RuntimeError("V5 fixture: expected exactly one RF source line to silence")
    lines[hits[0]] = "vrf srcrf 0 0"
    lines.insert(hits[0], "* B-ISO rfoff: the RF source is silent (terminated); the RF drive above is absent.")
    return "\n".join(lines)


def control_block(run, dt_s, stem, prelude="", post=""):
    """The M1 record of the RF port and the IF sense node, and their reads."""
    n_full, n_window, tstart, tstop = runner.step_plan(dt_s)
    record = coherent.DECK_RECIPE.format(
        tstep=runner.step_token(dt_s), tstop=f"{tstop:.9g}", tstart=f"{tstart:.6g}", n_full=n_full,
        vectors="v(rf) v(ifd)", wrdata=f"wrdata {stem}-rf.txt v(rf)\nwrdata {stem}-ifd.txt v(ifd)")
    bins = tone_bins()
    reads = "".join(
        coherent.window_fft(node, {name: bins[tone] for name, (at, tone) in TONES[run].items() if at == node},
                            n_window, window, start)
        for window, start in (("w1", 0), ("w2", n_window)) for node in ("rf", "ifd"))
    return f".control\nset numdgt=10\n{prelude}{record}{reads}{post}.endc\n"


def fixture_deck(run, dt_s, stem):
    return f"{fixture_body(run)}\n{control_block(run, dt_s, stem)}\n.end\n"


def design_deck(run, dt_s, stem):
    design = v5()
    post = design.post_block(dt_s, f"{stem}-lo.txt", f"{stem}-isup.txt")
    return f"{design_body(run)}\n{control_block(run, dt_s, stem, design.prelude(), post)}\n.end\n"


# --- reading and grading (pure) -------------------------------------------------


def run_readings(legs, run):
    """``readings[leg][window][tone]`` = both halves of M1, for one run."""
    bins = tone_bins()
    out = {leg: {window: {} for window in WINDOWS} for leg in legs}
    for node in ("rf", "ifd"):
        names = {name: bins[tone] for name, (at, tone) in TONES[run].items() if at == node}
        node_runs = {leg: {**data, "samples": data[node]} for leg, data in legs.items()}
        for leg, windows in runner.tone_readings(node_runs, names).items():
            for window, tones in windows.items():
                out[leg][window].update(tones)
    return out


def tone_values(readings, tone):
    return [readings[leg][window][tone][half] for leg in readings for window in WINDOWS for half in HALVES]


def at_floor(readings, tone):
    """Every reading of the tone is below FLOOR_V."""
    return max(tone_values(readings, tone)) < FLOOR_V


def grade_tone(readings, tone):
    """M1 and M4 on one tone above the floor: (deltas, failures)."""
    if min(tone_values(readings, tone)) <= 0:
        return {}, [f"{tone}: a reading is zero while another is at or above the floor: M1/M4 fail"]
    return runner.grade_tones(readings, (tone,))


def evaluate_pair(readings, pair, fault=None):
    """One port pair: isolation from every reading, or the floor; with its M1/M4 gates."""
    run, tone, r_load, referral, row = PAIRS[pair]
    values = readings[run]
    available = referral_w(referral, fault)
    entry = {"row": row, "status": STATUS[row], "run": run, "available_power_w": available,
             "load_resistance_ohm": r_load,
             "tone_peak_v": {leg: {window: values[leg][window][tone] for window in WINDOWS} for leg in values}}
    if at_floor(values, tone):
        entry.update({"numerical_floor": True, "isolation_db": None, "isolation_readings_db": None,
                      "deltas": None, "failures": [], "gates_pass": True,
                      "note": f"leakage tone below {FLOOR_V:g} V peak in every reading: a numerical floor, "
                              "not an isolation figure"})
        return entry
    deltas, failures = grade_tone(values, tone)
    figures = {leg: {window: {half: (isolation_db(values[leg][window][tone][half], r_load, available)
                                     if values[leg][window][tone][half] > 0 else None)
                              for half in HALVES} for window in WINDOWS} for leg in values}
    entry.update({"numerical_floor": False, "isolation_db": figures["s1"]["w1"]["python_dft_v"],
                  "isolation_readings_db": figures, "deltas": deltas,
                  "failures": [f"{pair}: {line}" for line in failures], "gates_pass": not failures})
    return entry


def known_answer_failures(entry, pair):
    """Every reading of one pair against the closed form; a floor is a failure here."""
    if entry["numerical_floor"]:
        return [f"{pair}: the known-answer leakage reads at the numerical floor"]
    target = expected_db(pair)
    failures = []
    for leg, windows in entry["isolation_readings_db"].items():
        for window, halves in windows.items():
            for half, value in halves.items():
                if value is None or not abs(value - target) < KA_DB_TOL:
                    got = "no reading" if value is None else f"{value:.4f} dB"
                    failures.append(f"{pair} {leg}/{window} {half}: {got} against the closed form "
                                    f"{target:.4f} dB (tolerance {KA_DB_TOL})")
    return failures


def drive_failures(readings):
    """The RF source is where each run says: absent in rfoff, present and converged in rfon."""
    failures = []
    limit = SILENT_MAX_REL * min(tone_values(readings["rfon"], "rf_at_rf"))
    residue = max(tone_values(readings["rfoff"], "rf_at_rf"))
    if not residue <= limit:
        failures.append(f"rfoff: RF tone at the RF port ({residue:.3e} V) above {SILENT_MAX_REL:g} of the "
                        "driven rfon tone")
    if at_floor(readings["rfon"], "rf_at_rf"):
        failures.append("rfon: no RF tone at the RF port")
    else:
        failures.extend(f"rfon RF drive: {line}" for line in grade_tone(readings["rfon"], "rf_at_rf")[1])
    return failures


def evaluate_known_answer(readings):
    pairs, gate, mismatch = {}, drive_failures(readings), []
    for pair in PAIRS:
        entry = evaluate_pair(readings, pair)
        entry["closed_form_db"] = expected_db(pair)
        errors = known_answer_failures(entry, pair)
        entry["known_answer_pass"] = not errors
        pairs[pair] = entry
        gate.extend(entry["failures"])
        mismatch.extend(errors)
    return pairs, gate + mismatch


def evaluate_control(readings):
    """The LO-referral fault on the same readings: the two LO pairs must fail, RF-to-IF must not."""
    pairs, failures = {}, []
    for pair in PAIRS:
        entry = evaluate_pair(readings, pair, "lo-referral")
        errors = known_answer_failures(entry, pair)
        pairs[pair] = {"isolation_db": entry["isolation_db"], "available_power_w": entry["available_power_w"],
                       "known_answer_pass": not errors, "known_answer_failures": errors}
        depends = PAIRS[pair][3] == "lo"
        if depends and not errors:
            failures.append(f"negative control: {pair} still passes the known-answer check")
        if not depends and errors:
            failures.append(f"negative control: {pair} does not depend on the LO referral but fails")
    return pairs, failures


def evaluate_design(readings, lo_legs):
    """The three pairs, the drive checks, the LO pin swing and the enabled-cell check."""
    design = v5()
    pairs = {pair: evaluate_pair(readings, pair) for pair in PAIRS}
    failures = drive_failures(readings)
    for entry in pairs.values():
        failures.extend(entry["failures"])
    lo_pin = {}
    for run, legs in lo_legs.items():
        lo_readings = runner.tone_readings(legs, {"lo": runner.BIN_LO})
        deltas, errors = grade_tone(lo_readings, "lo")
        failures.extend(f"{run} LO pins: {line}" for line in errors)
        lo_pin[run] = {"deltas": deltas,
                       "peak_v": {leg: {window: tones["lo"]["python_dft_v"] for window, tones in windows.items()}
                                  for leg, windows in lo_readings.items()}}
    # A disabled cell would read as superb isolation: require the V5 conversion gain.
    if_values = readings["rfon"]
    cg = None
    if at_floor(if_values, "if_at_if"):
        failures.append("rfon: no IF tone: the cell is not converting")
    else:
        failures.extend(f"rfon IF tone: {line}" for line in grade_tone(if_values, "if_at_if")[1])
        cg = design.power_gain_db(if_values["s1"]["w1"]["if_at_if"]["python_dft_v"], design.NOMINAL_DBM)
        if cg is None or cg < design.CG_FLOOR_DB:
            failures.append(f"rfon: CG below the {design.CG_FLOOR_DB:g} dB floor of an enabled cell")
    rf_port = {run: {leg: {window: readings[run][leg][window]["rf_at_rf"] for window in WINDOWS}
                     for leg in readings[run]} for run in RUNS}
    return pairs, {"lo_pin_diff": lo_pin, "rf_port_rf_bin_peak_v": rf_port, "cg_db_rfon": cg}, failures


# --- record --------------------------------------------------------------------


def tolerances():
    return {"m1_deck_vs_python": coherent.DECK_VS_PYTHON_MAX_DB,
            "following_window": convergence.FOLLOWING_WINDOW_MAX_DB,
            "step_halving": convergence.STEP_HALVING_MAX_DB,
            "known_answer_db": KA_DB_TOL, "numerical_floor_peak_v": FLOOR_V,
            "rfoff_residue_relative": SILENT_MAX_REL}


def gates_note():
    return {
        "m1": f"deck FFT vs Python DFT < {coherent.DECK_VS_PYTHON_MAX_DB} dB on every tone above the floor",
        "m4": "following window and halved step < 0.1 dB on every tone above the floor, both halves",
        "floor": f"a tone below {FLOOR_V:g} V peak in every reading (both halves, both windows, both steps) "
                 "is a numerical floor: no isolation figure, exempt from the relative-dB M1/M4",
        "drive": f"rfoff RF-bin residue at the RF port <= {SILENT_MAX_REL:g} of the driven tone; rfon tone converged",
        "known_answers": f"all three pairs within {KA_DB_TOL} dB of the nodal closed form, every reading",
        "negative_control": f"LO available power referred into {FAULT_LO_R:g} ohm instead of "
                            f"{LO_R_DIFF:g} ohm: LO-to-RF and LO-to-IF must fail, RF-to-IF must pass",
    }


def protocol_block(stage):
    bins = tone_bins()
    return {
        **runner.protocol_common(),
        "window": "rectangular (coherent tones)",
        "fft_length_by_step": {leg: runner.step_plan(dt)[1] for leg, dt in runner.leg_steps().items()},
        "runs": {"rfoff": "LO on, RF source terminated and silent: LO-to-RF, LO-to-IF",
                 "rfon": "LO on, RF tone present: RF-to-IF"},
        "bins": bins,
        "tones_hz": {name: index * runner.BIN_HZ for name, index in bins.items()},
        "lo_drive": f"differential sine, {runner.RS_RF:g} ohm per side, {LO_OC_SIDE_V:.7g} V peak per side "
                    "open circuit: 0 dBm available total (row R3), low side",
        "rf_drive": f"{runner.P_AVAIL_DBM:g} dBm available from {runner.RS_RF:g} ohm (rfon only)",
        "terminations": TERMINATIONS,
        "power_definition": "isolation = 10 log10(available power / (V_peak^2 / (2 R))) at the leaked "
                            "tone's own frequency; SSB (no image tone)",
        **({"ngspice_thread_limit": 1} if stage == "design" else {}),
    }


def make_record(stage, ka, ka_failures, control, control_failures, design, toolchain, cap_s, legs, post_s):
    """``design`` is ``None`` or ``(pairs, checks, failures, model-validity extras)``."""
    failures = ka_failures + control_failures
    record = {
        "schema": 1,
        "bench": BENCH,
        "validation_step": "B-ISO",
        "stage": stage,
        "kind": "simulated",
        "check": "spec/target-spec.md B-ISO: LO-to-RF, LO-to-IF and RF-to-IF isolation at the fundamentals",
        "row_claim": "none: R10 and R11 are mismatch-free and not gradable, R12 is mismatch-free; "
                     "no row is claimed met",
        "corner": v5().CORNER if stage == "design" else "single corner, nominal (a linear network carries no PVT)",
        "toolchain": toolchain,
        "protocol": protocol_block(stage),
        "tolerances": tolerances(),
        "gates": gates_note(),
        "wall_clock_cap_s_per_leg": cap_s,
        "known_answer": {"network": [list(element) for element in NETWORK], "pairs": ka,
                         "failures": ka_failures},
        "negative_control": {"fault": "lo-referral", "pairs": control, "failures": control_failures},
        "wall_clock_s": {**s11.clock(legs, post_s)},
        "deck_sha256": {tag: leg["deck_sha256"] for tag, leg in legs.items()},
        "command": "sim/iso-design/run.sh" + (" --design" if stage == "design" else ""),
        "date": runner.record_date(),
    }
    if design is not None:
        pairs, checks, design_failures, extras = design
        failures = failures + design_failures
        record["measured"] = {"isolation": pairs, **checks}
        record["netlist"] = toolchain["design"]
        record.update(extras)
    elif stage == "design":
        failures = failures + ["design legs not run: the known-answer stage did not pass"]
    record["pass"] = not failures
    record["failures"] = failures
    return record


def model_extras(legs):
    design = v5()
    extrema = {tag: {grid: design.device_report(leg["prints"], grid) for grid in design.GRIDS}
               for tag, leg in legs.items()}
    return {"hbt_extrema": extrema, "model_validity": design.model_validity(extrema)}


def stopped_record(stage, cap_s, exc, toolchain, completed):
    return {
        "schema": 1, "bench": BENCH, "validation_step": "B-ISO", "stage": stage, "kind": "simulated",
        "status": "stopped",
        "stopped": {"reason": "wall-clock cap exceeded without a converged leg", "detail": str(exc),
                    "leg": exc.tag, "cap_s_per_leg": cap_s, "isolation_reported": False,
                    "note": "no partial number is reported as isolation"},
        "row_claim": "none", "toolchain": toolchain, "protocol": protocol_block(stage),
        "pass": False, "failures": [str(exc)],
        "wall_clock_s": {**{f"ngspice_{tag}": wall for tag, wall in completed.items()},
                         f"ngspice_{exc.tag}": exc.wall_s},
        "deck_sha256": {}, "command": "sim/iso-design/run.sh" + (" --design" if stage == "design" else ""),
        "date": runner.record_date(),
    }


def fmt_pair(pair, entry):
    value = "numerical floor" if entry["numerical_floor"] else (
        "no reading" if entry["isolation_db"] is None else
        f"{entry['isolation_db']:.2f} dB" + ("" if entry["gates_pass"] else " [M1/M4 FAILED]"))
    return f"{pair} {value} ({entry['row']}, {entry['status']})"


def summary_line(record):
    design = record.get("measured")
    if not design:
        return ("B-ISO known answers (simulated): " + "; ".join(
            f"{pair} {entry['isolation_db']} dB (closed form {entry['closed_form_db']:.3f})"
            for pair, entry in record["known_answer"]["pairs"].items()))
    return ("B-ISO (simulated, typ corner; no row claimed): "
            + "; ".join(fmt_pair(pair, entry) for pair, entry in design["isolation"].items()))


# --- entry point ---------------------------------------------------------------


def coherence_gate():
    return runner.coherence_gate("B-ISO", {"rf": runner.F_RF, "lo": runner.F_LO, "if": runner.F_IF})


def main(argv=None):
    workdir = os.path.join(ROOT, ".tools", "iso-work")
    ap = argparse.ArgumentParser(description="B-ISO: port isolation from transient runs.")
    runner.add_bench_args(ap, workdir, record_help="output path (default: new UTC-stamped evidence record)")
    ap.add_argument("--design", action="store_true",
                    help="also read design/mixer.spice at the typ corner (needs PDK_ROOT and the OSDI models)")
    ap.add_argument("--discard-windows", type=int, default=0,
                    help="settling discard as K whole analysis windows instead of the runner's "
                         "3.2768 us (lengthen and repeat when the following-window gate fails)")
    ap.add_argument("--cap-minutes", type=float, default=CAP_MINUTES,
                    help="wall-clock cap per ngspice leg in minutes (default: %(default)s)")
    ap.add_argument("--run", choices=RUNS, default="rfoff", help="--dump-deck only: which run's deck")
    args = ap.parse_args(argv)
    if args.dump_deck:
        deck = design_deck if args.design else fixture_deck
        sys.stdout.write(deck(args.run, runner.DT_S, f"samples-{args.run}-s1"))
        return 0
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
    version = runner.require_pinned_ngspice(args.ngspice, "B-ISO")
    stage = "design" if args.design else "known-answer"
    toolchain = v5().pins(version) if args.design else s11.pins("known-answer", version)
    if not coherence_gate():
        return 1
    cap_s = args.cap_minutes * 60.0
    os.makedirs(args.workdir, exist_ok=True)
    work = tempfile.mkdtemp(dir=os.path.abspath(args.workdir), prefix="run-")
    if args.design:
        s11.design_preflight(args, work)
    watch = lambda message: print(message, flush=True)
    print(f"B-ISO {stage}: wall-clock cap {cap_s:g} s per ngspice leg; scratch {work}", flush=True)
    legs = {}

    def simulate(group, deck, channels):
        readings, cases = {}, {}
        for name in RUNS:
            case = s11.run_case(args.ngspice, work, cap_s, group, name,
                                lambda leg, dt, stem, name=name: deck(name, dt, stem),
                                channels=channels, watch=watch)
            legs.update({s11.leg_tag(group, name, leg): data for leg, data in case.items()})
            cases[name] = case
            readings[name] = run_readings(case, name)
        return readings, cases

    t0 = time.monotonic()
    design = None
    try:
        readings, _ = simulate("ka", fixture_deck, ("rf", "ifd"))
        ka, ka_failures = evaluate_known_answer(readings)
        control, control_failures = evaluate_control(readings)
        # No design leg starts before the known answers and the control pass.
        if args.design and not (ka_failures or control_failures):
            readings, cases = simulate("design", design_deck, ("rf", "ifd", "lo"))
            lo_legs = {name: {leg: {**data, "samples": data["lo"]} for leg, data in case.items()}
                       for name, case in cases.items()}
            pairs, checks, failures = evaluate_design(readings, lo_legs)
            extras = model_extras({tag: leg for tag, leg in legs.items() if tag.startswith("design-")})
            design = (pairs, checks, failures, extras)
    except runner.CapExceeded as exc:
        record = stopped_record(stage, cap_s, exc, toolchain, {tag: leg["wall_s"] for tag, leg in legs.items()})
    else:
        post_s = time.monotonic() - t0 - sum(leg["wall_s"] for leg in legs.values())
        record = make_record(stage, ka, ka_failures, control, control_failures, design, toolchain,
                             cap_s, legs, post_s)
    path = runner.save_bench_record(HERE, args.record, record, suffix="iso")
    if record.get("status") == "stopped":
        print(f"STOPPED: {record['stopped']['detail']}")
        print(f"record: {path}  (stopped by the wall-clock cap; no isolation reported)")
        return s11.EXIT_STOPPED
    return runner.bench_report(summary_line(record), path, record["failures"])


if __name__ == "__main__":
    sys.exit(main())
