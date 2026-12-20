#!/usr/bin/env python3
"""KA3 -- ideal-multiplier noise known answer (spec check 3, V4, behavioural).

Validates the B-NF measurement method (spec/target-spec.md "B-NF") against
the ideal behavioural multiplier before the bench touches transistor-level
design:

    v_if = k * v_rf * v_lo

The RF port is one 50 ohm Thevenin source: an explicit transient-noise
voltage source (ngspice ``TRNOISE``) behind its 50 ohm resistance at a stated
physical temperature. Its noise is broadband, so the wanted band around bin
16000 and the image band around bin 15872 (f_LO - f_IF) both convert to the
IF, which is what the SSB definition requires (R6: the image-frequency port is
terminated by the same 50 ohm source at 290 K). The LO is the ideal sinusoid
of row R3; the load is R9. No semiconductor model, no PDK.

Cases (spec/target-spec.md "Known-answer validation" case 3):

    case-a-lossless    source 290 K, no added output noise: SSB NF = 3.01 dB
                       (image noise folds in), DSB NF = 0 dB
    case-b-added-noise as A plus an output noise generator of known PSD in
                       series with the ideal IF source: the closed-form NF
    image-dropped     negative control (accounting): the image band's share
                       is dropped from the measured output noise before the
                       SSB factor is formed; must FAIL the 3.01 dB gate
    dsb-as-ssb         negative control (accounting): the DSB figure is put
                       forward as the SSB answer; must FAIL the 3.01 dB gate

A low record of ``--averages`` is the third control: fewer than 256
independent averages must FAIL the M7 gate whatever the figures read.

Method, all from the shared mechanics:

    M2   coherence pre-flight (runner.coherence_gate)
    M1   both gain legs read on the deck FFT and the Python DFT (< 0.05 dB)
    M4   following window and step halving < 0.1 dB on both conversion gains
    M3   per-window Hann one-sided PSD (one_sided_psd), Parseval per window
         (check_parseval), band power over f_IF +/- 1 MHz (band_power)
    M7   1-sigma Welch error of the band power (welch_sigma_db), >= 256
         independent non-overlapping averages and <= 0.3 dB (stat_failures)
    M6   IEEE SSB/DSB factors (ssb_noise_factor, dsb_noise_factor) with
         t0 = 290 K (row R6; the stamp's default is upstream's 300.15 K)

Both gain and NF must reproduce to < 0.1 dB on the following window and
step halving. M7 also compares NF deltas to their statistical uncertainty.
For NF, the following-window check pools paired intervals from each run
so both estimates are aligned to the same settling discard.
Both nominal noise figures must agree with the 290 K sideband targets to
min(1 sigma, 0.3 dB).

The noise source step (``--noise-step``) is a bench parameter, not the
protocol time step: ngspice's TRNOISE(NA TS) interpolates random values of
rms NA linearly between knots TS apart (a first-order hold), a one-sided PSD
of 2 NA^2 TS sinc^4(pi f TS) V^2/Hz. The bench injects 4 kT R at low
frequency by setting NA = sqrt(2 k T R / TS) and reports the sinc^4 prediction
as a source-calibration diagnostic.

The bias guard additionally flags a suspected systematic bias when both
independent legs miss the known answer by more than 2 sigma on the same side.
The step is held fixed when the time step is halved (the stimulus does not
change with the discretisation). The default is the protocol time step. Its
predicted hold loss is below 0.03 dB at 2.44 GHz. See decision record 0005
for the measured source calibration at this step.

Usage: bench.py [--case CASE] [--averages N] [--noise-step PS] [--ngspice PATH]
                [--record PATH] [--workdir DIR]
       bench.py --dump-deck [--case CASE] [--averages N] [--noise-step PS]
       bench.py --case CONTROL --from-record RECORD [--record PATH]

``--from-record`` runs no simulator: it re-reads the band powers and gains a
record measured and repeats only the evaluation, which is all an accounting
control or a corrected oracle needs.

Needs numpy (stamped M3); sim/bench/mkenv.sh creates the venv.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import re
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)

import numpy as np                                   # noqa: E402

from sim.bench import runner                         # noqa: E402
from sim.bench.lib import convergence, nfcommon, noisefactor, psd   # noqa: E402

T0_R6 = 290.0               # row R6 reference temperature (K); never the stamp default
K_B = nfcommon.K_B
K_MULT = 1.0                # multiplier constant k (as KA1)
A_LO = 0.2236               # LO peak amplitude, row-R3 per-side equivalent (as KA1)
BIN_IMAGE = runner.BIN_LO - runner.BIN_IF         # 15872, f_LO - f_IF
F_IMAGE = BIN_IMAGE * runner.BIN_HZ               # 2.421875 GHz
BAND_HZ = 1.0e6             # B-NF band: f_IF +/- 1 MHz
DEFAULT_AVERAGES = convergence.MIN_INDEPENDENT_AVERAGES
KNOWN_ANSWER_SIGMAS = 1.0   # known-answer gate: min(1 sigma, STAT_ERROR_MAX_DB)
BIAS_GUARD_SIGMAS = 2.0     # both legs beyond this on the same side: not scatter
NOISE_STEP_DEFAULT_PS = runner.DT_S * 1e12        # the protocol time step
# Windows per ngspice run. One vector of the linearized record may not reach
# 2^31 bytes: 256 windows at 6.25 ps are 256 x 2^20 x 8 B = exactly that, and
# ngspice stops with "Setting the output memory is not possible". A leg is
# simulated as consecutive runs of at most this many windows; each repeats the
# settling discard (0.4 % of a 64-window run) and is an independent record.
CHUNK_WINDOWS = 64
LEGACY_CHUNK_WINDOWS = 64   # run size used before records carried explicit boundaries
IDEAL_GAIN = 4.0 * runner.RS_RF * (K_MULT * A_LO / 2.0) ** 2 / runner.R_LOAD
# Case B adds, at the output, one wanted-band k T0 B G of noise:
# S_add [V^2/Hz across R_LOAD] = R_LOAD k T0 G -> F_SSB = 3, F_DSB = 3/2 exactly.
S_ADD_IDEAL = runner.R_LOAD * K_B * T0_R6 * IDEAL_GAIN

CASES = ("case-a-lossless", "case-b-added-noise", "image-dropped", "dsb-as-ssb")
CONTROLS = ("image-dropped", "dsb-as-ssb")

_RF_GHZ = runner.source_frequency(runner.F_RF, 1e9)
_IMAGE_GHZ = runner.source_frequency(F_IMAGE, 1e9)
_LO_GHZ = runner.source_frequency(runner.F_LO, 1e9)


def case_setup(case):
    """Physical source temperature, the added-PSD flag and the accounting
    defect of one bench case. ``figure`` is what the known-answer gate is
    handed: the honest SSB factor, or a control's substitute for it."""
    if case not in CASES:
        raise ValueError(f"unknown KA3 case {case!r}; expected one of {CASES}")
    base = {"t_source_k": T0_R6, "figure": "ssb"}
    if case == "image-dropped":
        return base | {"added": False, "control": "image-dropped",
                       "defect": ("the image band's accounted share is dropped from the "
                                  "measured output noise before the SSB factor is formed "
                                  "(image noise folding omitted from N_out)")}
    if case == "dsb-as-ssb":
        return base | {"added": False, "figure": "dsb", "control": "dsb-as-ssb",
                       "defect": ("the DSB figure is put forward as the SSB answer "
                                  "(DSB substituted for SSB)")}
    return base | {"added": case == "case-b-added-noise", "control": None,
                   "defect": None}


def db_to_lin(db):
    """Power ratio from a figure in dB (10 log10)."""
    return 10.0 ** (db / 10.0)


def noise_amplitude(t_k, step_s, r_ohm):
    """TRNOISE rms amplitude NA giving a one-sided 4 kT R V^2/Hz at low f."""
    return math.sqrt(2.0 * K_B * t_k * r_ohm / step_s)


def hold_response(f_hz, step_s):
    """TRNOISE PSD response relative to its low-f value: sinc^4(pi f TS).

    ngspice linearly interpolates the knots. Each knot contributes a triangular
    pulse with a sinc-squared amplitude response, so the one-sided PSD is
    2 NA^2 TS sinc^4(pi f TS) V^2/Hz and the total power (2/3) NA^2. Measured
    on ngspice-46 at TS = 100 ps against the 10-100 MHz band: 0.6708 at
    2.44 GHz where sinc^4 gives 0.6705 (sinc^2 would give 0.819).
    """
    if step_s == 0.0 or f_hz == 0.0:
        return 1.0
    x = math.pi * f_hz * step_s
    sinc = math.sin(x) / x
    return sinc ** 4


def coherence_tones_hz():
    return {"lo": runner.F_LO, "wanted": runner.F_RF, "image": F_IMAGE, "if": runner.F_IF}


def gain_deck(driven):
    """Noise-free coherent deck driving the RF port at -40 dBm available from
    the wanted band (bin 16000) or the image band (bin 15872)."""
    if driven not in ("wanted", "image"):
        raise ValueError(f"unknown band {driven!r}")
    frequency = {"wanted": _RF_GHZ, "image": _IMAGE_GHZ}[driven]
    return f"""* KA3 gain leg: ideal multiplier, {driven}-band tone, spec check 3 (V4, behavioural).
* RF: {runner.P_AVAIL_DBM:g} dBm available ({runner.V_RF_OC * 1e3:.8g} mV peak open circuit) from
*     {runner.RS_RF:g} ohm at the {driven} frequency {_IMAGE_GHZ if driven == 'image' else _RF_GHZ} GHz.
* LO: sinusoid, {A_LO} V peak at f_LO = {_LO_GHZ} GHz. DUT: v(if) = {K_MULT:g} * V(rw) * V(lo).
* Load: R9 ({runner.R_LOAD / 1e3:g} kohm || {runner.C_LOAD * 1e12:g} pF). No PDK, no HBT models.
vrf src 0 SIN(0 {runner.V_RF_OC:.12g} {frequency}g)
rs src rw {runner.RS_RF:g}
vlo lo 0 SIN(0 {A_LO} {_LO_GHZ}g)
bif if 0 V = {K_MULT:g} * V(rw) * V(lo)
rl if 0 {runner.R_LOAD / 1e3:g}k
cl if 0 {runner.C_LOAD * 1e12:g}p
"""


def gain_noise_amplitudes(case, step_s):
    """TRNOISE rms amplitudes: the source at its physical temperature and,
    where the case has one, the added output generator."""
    setup = case_setup(case)
    return {
        "source": noise_amplitude(setup["t_source_k"], step_s, runner.RS_RF),
        "added": (math.sqrt(S_ADD_IDEAL / (2.0 * step_s)) if setup["added"] else 0.0),
    }


def noise_deck(case, step_s, dt_s, n_windows, out_name, *, rf_out_name=None):
    """Transient-noise deck of one leg: ``n_windows`` protocol windows after
    the settling discard, the uniform record written as a binary raw file."""
    setup = case_setup(case)
    amps = gain_noise_amplitudes(case, step_s)
    ratio = int(round(runner.DT_S / dt_s))
    n_full = n_windows * runner.N_WINDOW * ratio
    tstop = runner.DISCARD_S + n_full * dt_s
    source = f"bif if 0 V = {K_MULT:g} * V(rw) * V(lo)"
    added = ""
    if setup["added"]:
        source = f"bif nif 0 V = {K_MULT:g} * V(rw) * V(lo)"
        added = (f"vnadd nif if DC 0 TRNOISE({amps['added']!r} {step_s:.12g})\n")
    probes = "v(if) v(rw)" if rf_out_name else "v(if)"
    # Store the two-probe diagnostic on the requested grid during integration.
    output_options = "set interp\n" if rf_out_name else ""
    rf_write = f"write {rf_out_name} v(rw)\n" if rf_out_name else ""
    return f"""* KA3: ideal-multiplier noise known answer -- spec check 3 (V4, behavioural, case={case}).
* RF port: one explicit TRNOISE voltage source behind {runner.RS_RF:g} ohm at
*     {setup['t_source_k']:g} K, broadband: the wanted (bin {runner.BIN_RF}) and image
*     (bin {BIN_IMAGE}) bands both convert to the IF. TRNOISE(NA TS): NA = sqrt(2 k T R / TS),
*     one-sided PSD 2 NA^2 TS sinc^4(pi f TS) (first-order hold). Noise step TS = {step_s * 1e12:.9g} ps
*     (fixed when the time step is halved).
* LO: sinusoid, {A_LO} V peak at f_LO = {_LO_GHZ} GHz. DUT: v(if) = {K_MULT:g} * V(rw) * V(lo)
*     {'plus the added output noise source vnadd in series' if setup['added'] else 'no added output noise'}.
* Load: R9 ({runner.R_LOAD / 1e3:g} kohm || {runner.C_LOAD * 1e12:g} pF). No PDK, no HBT models.
vnois nw 0 DC 0 TRNOISE({amps['source']!r} {step_s:.12g})
rs nw rw {runner.RS_RF:g}
vlo lo 0 SIN(0 {A_LO} {_LO_GHZ}g)
{added}{source}
rl if 0 {runner.R_LOAD / 1e3:g}k
cl if 0 {runner.C_LOAD * 1e12:g}p
.control
{output_options}save {probes}
tran {runner.step_token(dt_s)} {tstop:.12g} {runner.DISCARD_S:.12g} {runner.step_token(dt_s)}
linearize np={n_full} {probes}
set filetype=binary
write {out_name} v(if)
{rf_write}.endc
.end
"""


def leg_plan(dt_s, n_windows):
    """(n_window, n_full, tstop) of one noise leg at step ``dt_s``."""
    ratio = int(round(runner.DT_S / dt_s))
    n_window = runner.N_WINDOW * ratio
    n_full = n_windows * n_window
    return n_window, n_full, runner.DISCARD_S + n_full * dt_s


def read_raw(path, n_points, dt_s, tstart, *, vector="v(if)"):
    """Voltage trace of a binary raw file written by ``linearize``, as a 1-D array.

    Refuses a file that is not the expected real plot of exactly
    ``n_points`` samples of [time, voltage] starting at ``tstart`` with every
    spacing equal to ``dt_s`` to better than a millionth of a step, and
    returns the grid error in steps for the record.
    """
    with open(path, "rb") as fh:
        header = {}
        names = []
        while True:
            line = fh.readline()
            if not line:
                raise ValueError(f"{path}: no Binary: marker")
            text = line.decode("ascii", errors="replace").strip()
            if text.startswith("Binary:"):
                break
            if ":" in text and not text.startswith("	"):
                key, value = text.split(":", 1)
                header[key.strip()] = value.strip()
            elif text and text[0].isdigit():
                names.append(text.split()[1])
        data = np.fromfile(fh, dtype="<f8", count=n_points * 2)
    if header.get("Flags") != "real":
        raise ValueError(f"{path}: not a real-valued ngspice binary raw file")
    if (int(header["No. Variables"]), int(header["No. Points"]), names) != (
            2, n_points, ["time", vector]):
        raise ValueError(
            f"{path}: expected {n_points} points of [time, {vector}], got "
            f"{header['No. Points']} points of {names}")
    if data.size != 2 * n_points:
        raise ValueError(f"{path}: truncated data block ({data.size} of {2 * n_points} values)")
    data = data.reshape(n_points, 2)
    times = data[:, 0]
    grid_error = float(np.max(np.abs(np.diff(times) - dt_s)) / dt_s)
    if not math.isfinite(grid_error) or grid_error > 1e-6 or abs(times[0] - tstart) > dt_s * 1e-6:
        raise ValueError(
            f"{path}: time grid is not {dt_s} s from {tstart} s "
            f"(max spacing error {grid_error:g} steps, starts at {times[0]!r})")
    return np.array(data[:, 1]), grid_error


def welch_band_powers(x, n_window, dt_s, f_lo, f_hi):
    """Per-window in-band noise powers from the stamped M3 PSD stack.

    Non-overlapping protocol windows, each a Hann one-sided PSD with its
    own Parseval check and band integration; a window whose Parseval check
    rejects is recorded in ``parseval_failures`` instead of aborting the run.
    The record is v(if) across the R9 load, so the M3 band power in V^2 is
    delivered power in W once divided by that resistance. Returns the powers
    in W, the effective integrated bandwidth, the PSD metadata and the
    averaged PSD over the band bins.
    """
    if x.size % n_window:
        raise ValueError(f"record of {x.size} samples is not whole windows of {n_window}")
    powers, ratios, parseval_failures = [], [], []
    psd_sum = None
    meta = f = None
    for start in range(0, x.size, n_window):
        seg = x[start:start + n_window]
        f, p, meta = psd.one_sided_psd(seg, 1.0 / dt_s, win="hann")
        try:
            ratios.append(float(psd.check_parseval(seg, p, meta)))
        except nfcommon.NormalizationError as exc:
            parseval_failures.append(f"window {start // n_window}: {exc}")
        powers.append(float(psd.band_power(f, p, meta, f_lo, f_hi)[0]) / runner.R_LOAD)
        psd_sum = p if psd_sum is None else psd_sum + p
    sel = (f >= f_lo) & (f <= f_hi)
    return {
        "band_powers_w": powers,
        "bandwidth_hz": float(psd.band_power(f, p, meta, f_lo, f_hi)[1]),
        "band_bins": int(np.count_nonzero(sel)),
        "band_psd_mean_v2_per_hz": (psd_sum[sel] / len(powers)).tolist(),
        "meta": {"fs_hz": meta["fs_hz"], "df_hz": meta["df_hz"],
                 "enbw_bins": meta["enbw_bins"], "enbw_hz": meta["enbw_hz"],
                 "window": meta["window"], "window_points": meta["n"]},
        "parseval_ratio": [float(min(ratios)), float(max(ratios))] if ratios else None,
        "parseval_failures": parseval_failures,
    }


def merge_welch(chunks):
    """One Welch result from the per-run results of one leg, in run order."""
    first, rest = chunks[0], chunks[1:]
    weights = [len(chunk["band_powers_w"]) for chunk in chunks]
    for chunk in rest:
        for key in ("bandwidth_hz", "band_bins", "meta"):
            if chunk[key] != first[key]:
                raise ValueError(f"runs of one leg disagree on {key}")
    offset = len(first["band_powers_w"])
    failures = list(first["parseval_failures"])
    ratios = list(first["parseval_ratio"] or [])
    for chunk in rest:
        failures.extend(f"window {offset + int(msg.split(':', 1)[0].split()[1])}:"
                        f"{msg.split(':', 1)[1]}" for msg in chunk["parseval_failures"])
        offset += len(chunk["band_powers_w"])
        ratios.extend(chunk["parseval_ratio"] or [])
    psd_sum = [0.0] * len(first["band_psd_mean_v2_per_hz"])
    for chunk, weight in zip(chunks, weights):
        psd_sum = [total + weight * value
                   for total, value in zip(psd_sum, chunk["band_psd_mean_v2_per_hz"])]
    return {
        "band_powers_w": [power for chunk in chunks for power in chunk["band_powers_w"]],
        "run_window_counts": weights,
        "bandwidth_hz": first["bandwidth_hz"], "band_bins": first["band_bins"],
        "band_psd_mean_v2_per_hz": [value / sum(weights) for value in psd_sum],
        "meta": first["meta"],
        "parseval_ratio": [min(ratios), max(ratios)] if ratios else None,
        "parseval_failures": failures,
    }


def source_prediction(gain_wanted, gain_image, bandwidth_hz, step_s, *,
                      t_wanted_k=T0_R6, t_image_k=T0_R6, s_add_v2_hz=0.0, t0=T0_R6):
    """Closed-form delivered IF noise and noise factors, without M6.

    Each port delivers k T B G through its measured gain, reduced by the
    TRNOISE first-order-hold response at its sideband. The added generator
    has the corresponding response at IF. The 290 K targets used for grading
    are independent of knot spacing.
    """
    n_wanted = K_B * t_wanted_k * bandwidth_hz * gain_wanted * hold_response(runner.F_RF, step_s)
    n_image = K_B * t_image_k * bandwidth_hz * gain_image * hold_response(F_IMAGE, step_s)
    n_added = s_add_v2_hz / runner.R_LOAD * bandwidth_hz * hold_response(runner.F_IF, step_s)
    n_out = n_wanted + n_image + n_added
    available = K_B * t0 * bandwidth_hz
    return {
        "source_wanted_w": n_wanted, "source_image_w": n_image, "added_w": n_added,
        "n_out_w": n_out, "f_ssb": n_out / (available * gain_wanted),
        "f_dsb": n_out / (available * (gain_wanted + gain_image)),
    }


def known_answer_db(gain_wanted, gain_image, bandwidth_hz, added_psd):
    """290 K reference for the two cases, independent of the injected stimulus."""
    if added_psd == 0.0:
        return {"ssb": noisefactor.db(2.0), "dsb": 0.0}
    available = K_B * T0_R6 * bandwidth_hz
    target = available * (gain_wanted + gain_image) + added_psd * bandwidth_hz / runner.R_LOAD
    return {"ssb": noisefactor.db(target / (available * gain_wanted)),
            "dsb": noisefactor.db(target / (available * (gain_wanted + gain_image)))}


def noise_factors(contributions_w, bandwidth_hz, gain_wanted, gain_image):
    """Measured SSB and DSB factors through the stamped M6 with t0 = 290 K.

    ``contributions_w`` are the accounted parts of the delivered IF noise
    (keys source_wanted, source_image, dut, load) and must sum to the total
    the figure is formed from: M6 rejects a budget that does not add up.
    """
    budget = noisefactor.NoiseBudget(
        bandwidth_hz=bandwidth_hz, gain_wanted=gain_wanted, gain_image=gain_image,
        n_out_w=math.fsum(contributions_w.values()),
        contributions=contributions_w,
        t_source_wanted_k=T0_R6, t_source_image_k=T0_R6)
    return {"ssb": noisefactor.ssb_noise_factor(budget, t0=T0_R6),
            "dsb": noisefactor.dsb_noise_factor(budget, t0=T0_R6)}


def evaluate(legs, case, step_s, *, added_psd=S_ADD_IDEAL):
    """Grade one case from the measured band powers and gains of both legs.

    ``legs[leg]`` carries ordered ``band_powers_w``, ``run_window_counts``,
    ``bandwidth_hz`` and the linear ``gain_wanted`` / ``gain_image`` keyed by
    tone window (w1, w2). The nominal NF uses w1 gains on each timestep.
    Returns (measured, deltas, failures).
    The honest SSB and DSB factors are always formed from the measured total
    with the stamped M6; a control then puts something else forward to the
    known-answer gate (its accounting defect) and must fail on that alone.
    """
    setup = case_setup(case)
    figure, control = setup["figure"], setup["control"]
    if not setup["added"]:
        added_psd = 0.0
    measured, deltas = {"legs": {}, "following_window": {}}, {}
    failures, sigmas = [], {}
    for leg in runner.leg_steps():
        data = legs[leg]
        powers = data["band_powers_w"]
        g_w, g_i = data["gain_wanted"]["w1"], data["gain_image"]["w1"]
        bw = data["bandwidth_hz"]
        failures.extend(f"{leg} Parseval: {msg}" for msg in data.get("parseval_failures", []))
        n_out = math.fsum(powers) / len(powers)
        try:
            sigma = convergence.welch_sigma_db(powers)
        except ValueError as exc:
            # An all-zero noise record can fail both Parseval and M7. There
            # is no logarithmic NF to report, but the evidence is still valid.
            failures.append(f"{leg} band power: {exc}")
            measured["legs"][leg] = {"n_out_w": n_out, "n_independent": len(powers),
                                     "gain_wanted": g_w, "gain_image": g_i}
            continue
        # The measured total is apportioned over the accounted parts with the
        # stated injection: k T B G sinc^4 per sideband, S_add B for the generator.
        prediction = source_prediction(g_w, g_i, bw, step_s, s_add_v2_hz=added_psd)
        shares = {"source_wanted": prediction["source_wanted_w"],
                  "source_image": prediction["source_image_w"], "dut": prediction["added_w"]}
        contributions = {key: n_out * (power / prediction["n_out_w"])
                         for key, power in shares.items()}
        contributions["load"] = 0.0
        factors = noise_factors(contributions, bw, g_w, g_i)
        db = {key: noisefactor.db(value) for key, value in factors.items()}
        forward = {"ssb": db["ssb"], "dsb": db["dsb"]}
        if control == "image-dropped":
            without_image = contributions | {"source_image": 0.0}
            forward["ssb"] = noisefactor.db(noise_factors(without_image, bw, g_w, g_i)["ssb"])
        expected_db = known_answer_db(g_w, g_i, bw, added_psd)
        tolerance = min(KNOWN_ANSWER_SIGMAS * sigma, convergence.STAT_ERROR_MAX_DB)
        error = forward[figure] - expected_db["ssb"]
        honest_error = db["ssb"] - expected_db["ssb"]
        measured["legs"][leg] = {
            "n_out_w": n_out, "contributions_w": contributions,
            "gain_wanted": g_w, "gain_image": g_i,
            "nf_ssb_db": db["ssb"], "nf_dsb_db": db["dsb"],
            "expected_ssb_db": expected_db["ssb"], "expected_dsb_db": expected_db["dsb"],
            "source_prediction_ssb_db": noisefactor.db(prediction["f_ssb"]),
            "source_prediction_dsb_db": noisefactor.db(prediction["f_dsb"]),
            "figure_under_test": figure, "nf_under_test_db": forward[figure],
            "honest_ssb_error_db": honest_error, "error_db": error,
            "error_sigmas": error / max(sigma, 1e-12),
            "sigma_1sigma_db": sigma, "n_independent": len(powers),
            "known_answer_tolerance_db": tolerance,
        }
        sigmas[leg] = sigma
        failures.extend(convergence.stat_failures(len(powers), sigma, name=f"{leg} band power"))
        # A lucky output draw cannot qualify a stimulus outside the same
        # error budget as the 290 K answer at either input sideband.
        for port, frequency in (("wanted", runner.F_RF), ("image", F_IMAGE)):
            response_db = noisefactor.db(hold_response(frequency, step_s))
            if abs(response_db) > tolerance:
                failures.append(f"{leg} {port} source calibration: {abs(response_db):.4f} dB "
                                f"below 290 K > tolerance {tolerance:.4f} dB")
        dsb_error = db["dsb"] - expected_db["dsb"]
        if abs(dsb_error) > tolerance:
            failures.append(f"{leg} honest DSB known answer: {db['dsb']:.4f} dB vs "
                            f"expected {expected_db['dsb']:.4f} dB, error {dsb_error:+.4f} dB "
                            f"> tolerance {tolerance:.4f} dB")
        if control and abs(honest_error) > tolerance:
            failures.append(
                f"{leg} control is not clean: the honest SSB figure {db['ssb']:.4f} dB is "
                f"already {honest_error:+.4f} dB from {expected_db['ssb']:.4f} dB "
                f"(> {tolerance:.4f} dB) before the defect is applied")
        if abs(error) > tolerance:
            failures.append(
                f"{leg} {figure.upper()} known answer: put forward {forward[figure]:.4f} dB vs "
                f"expected {expected_db['ssb']:.4f} dB, error {error:+.4f} dB > "
                f"tolerance {tolerance:.4f} dB")
    if len(sigmas) != len(legs):
        return measured, deltas, failures
    s1, s2 = measured["legs"]["s1"], measured["legs"]["s2"]
    # The two legs are independent noise records: a same-sign miss beyond
    # BIAS_GUARD_SIGMAS on both is a bias, not scatter, whatever the tolerance.
    guard = [abs(leg["honest_ssb_error_db"]) / max(leg["sigma_1sigma_db"], 1e-12) for leg in (s1, s2)]
    deltas["known_answer_sigmas"] = guard
    deltas["known_answer_bias_db"] = (s1["honest_ssb_error_db"] + s2["honest_ssb_error_db"]) / 2.0
    if (s1["honest_ssb_error_db"] * s2["honest_ssb_error_db"] > 0.0
            and min(guard) > BIAS_GUARD_SIGMAS):
        failures.append(
            "bias guard: both legs miss the known answer on the same side by more than "
            f"{BIAS_GUARD_SIGMAS:g} sigma ({guard[0]:.2f} and {guard[1]:.2f}): a systematic "
            f"bias of {deltas['known_answer_bias_db']:+.4f} dB is suspected, not scatter")
    step_deltas = {band: abs(s1[f"nf_{band}_db"] - s2[f"nf_{band}_db"])
                   for band in ("ssb", "dsb")}
    deltas["nf_step_halving_db"] = step_deltas["ssb"]
    deltas["nf_dsb_step_halving_db"] = step_deltas["dsb"]
    deltas["nf_step_halving_sigma_db"] = math.hypot(sigmas["s1"], sigmas["s2"])
    step_delta = max(step_deltas.values())
    failures.extend(convergence.stat_delta_failures(
        step_delta, deltas["nf_step_halving_sigma_db"],
        name="NF step halving (s1/s2)"))
    deltas["nf_following_window_db"] = {}
    deltas["nf_dsb_following_window_db"] = {}
    for leg in runner.leg_steps():
        data = legs[leg]
        powers = data["band_powers_w"]
        # Compare successive intervals within each restart. Pool the early
        # intervals together and the later intervals together for Welch
        # averaging. An unpaired tail window still contributes to nominal NF.
        w1, w2 = [], []
        first = 0
        for count in data["run_window_counts"]:
            half = count // 2
            w1.extend(powers[first:first + half])
            w2.extend(powers[first + half:first + 2 * half])
            first += count
        if len(w1) < 2:
            step_check = step_delta if leg == "s1" else None
            failures.extend(convergence.convergence_failures(None, step_check, name=f"{leg} NF"))
            continue
        window_nf = {"ssb": {}, "dsb": {}}
        sigma_halves = {}
        for window, part in (("w1", w1), ("w2", w2)):
            n_part = math.fsum(part) / len(part)
            factors = noise_factors({"source_wanted": n_part, "source_image": 0.0,
                                     "dut": 0.0, "load": 0.0},
                                    data["bandwidth_hz"], data["gain_wanted"][window],
                                    data["gain_image"][window])
            for band, factor in factors.items():
                window_nf[band][window] = noisefactor.db(factor)
            sigma_halves[window] = convergence.welch_sigma_db(part)
        sigma_delta = math.hypot(*sigma_halves.values())
        following = {band: abs(values["w1"] - values["w2"]) for band, values in window_nf.items()}
        for band, delta in following.items():
            name = f"{leg} {band.upper()} NF"
            step_check = step_deltas[band] if leg == "s1" else None
            failures.extend(convergence.convergence_failures(delta, step_check, name=name))
            failures.extend(convergence.stat_delta_failures(
                delta, sigma_delta, name=f"{name} following window (w1/w2)"))
        deltas["nf_following_window_db"][leg] = following["ssb"]
        deltas["nf_dsb_following_window_db"][leg] = following["dsb"]
        measured["following_window"][leg] = {
            "nf_ssb_db": window_nf["ssb"], "nf_dsb_db": window_nf["dsb"],
            "delta_db": following["ssb"], "dsb_delta_db": following["dsb"],
            "sigma_1sigma_db": sigma_halves, "sigma_delta_db": sigma_delta,
            "n_independent": len(w1)}
    deltas["max_nf_error_db"] = max(
        abs(measured["legs"][leg]["error_db"]) for leg in runner.leg_steps())
    deltas["max_honest_ssb_error_db"] = max(
        abs(measured["legs"][leg]["honest_ssb_error_db"]) for leg in runner.leg_steps())
    return measured, deltas, failures


def measure_gains(ngspice, workdir):
    """Acquire the tone amplitudes and simulator timing of both gain ports."""
    readings, walls = {}, {}
    for port in ("wanted", "image"):
        port_dir = os.path.join(workdir, f"gain-{port}")
        os.makedirs(port_dir, exist_ok=True)
        runs = runner.two_step_run(ngspice, gain_deck(port), {"if": runner.BIN_IF}, "if",
                                   port_dir)
        readings[port] = runner.tone_readings(runs, {"if": runner.BIN_IF})
        walls[port] = {leg: run["wall_s"] for leg, run in runs.items()}
    return readings, walls


def grade_gains(readings, walls):
    """Apply the same M1/M4 gates to live and replayed amplitudes."""
    gains, deltas, failures = {}, {}, []
    for port in ("wanted", "image"):
        port_deltas, port_failures = runner.grade_tones(readings[port], ("if",))
        for msg in port_failures:
            failures.append(f"gain {port}: {msg}")
        for key in ("m1_deck_vs_python_db", "following_window_db", "step_halving_db"):
            deltas[key] = max(deltas.get(key, 0.0), port_deltas[key])
        gains[port] = {
            leg: {window: {method: runner.power_gain_db(tones["if"][method])
                           for method in ("deck_fft_v", "python_dft_v")}
                  for window, tones in windows_read.items()}
            for leg, windows_read in readings[port].items()}
        gains[port]["wall_s"] = walls[port]
    return gains, deltas, failures


def closed_form_gain_checks(gains):
    """The ideal multiplier's gain equals 4 R (k A / 2)^2 / R_L on both ports."""
    expected = runner.db10(IDEAL_GAIN)
    failures, worst = [], 0.0
    for port in ("wanted", "image"):
        for leg in runner.leg_steps():
            for window in ("w1", "w2"):
                value = gains[port][leg][window]["python_dft_v"]
                delta = abs(value - expected)
                worst = max(worst, delta)
                if delta >= 0.05:
                    failures.append(f"gain {port} {leg}/{window}: {value:.4f} dB vs closed "
                                    f"form {expected:.4f} dB, error {delta:.4f} dB >= 0.05")
    return expected, worst, failures


def replay(path, windows=None):
    """Load the measured inputs. Older records kept Parseval failures only
    in the top-level verdict. These checks need the original samples, so
    preserve the failures for retained windows while repeating every gate
    that can use stored readings.
    """
    with open(path, encoding="utf-8") as fh:
        source = json.load(fh)
    if source.get("bench") != "ka3-ideal-multiplier-noise" or "legs" not in source.get("measured", {}):
        raise SystemExit(f"KA3: {path} is not a KA3 evidence record")
    step_s = check_step(source["protocol"]["noise_step_ps"])
    count = source["protocol"]["independent_averages"]
    kept = count if windows is None else windows
    if not (4 <= kept <= count and kept % 2 == 0):
        raise SystemExit(f"KA3: --averages must keep an even count from 4 to {count}")
    legs, noise_walls = {}, {}
    previous = source.get("failures", []) + source.get("replay", {}).get("source_failures", [])
    for leg in runner.leg_steps():
        data = source["measured"]["legs"][leg]
        if len(data["band_powers_w"]) != count:
            raise SystemExit(f"KA3: {path} does not carry the declared {count} band powers for {leg}")
        if "run_window_counts" in data:
            run_counts = data["run_window_counts"]
            if (not isinstance(run_counts, list)
                    or any(type(size) is not int or size <= 0 for size in run_counts)
                    or sum(run_counts) != count):
                raise SystemExit(f"KA3: {path} has invalid simulator run sizes for {leg}")
        else:
            run_counts = [min(LEGACY_CHUNK_WINDOWS, count - first)
                          for first in range(0, count, LEGACY_CHUNK_WINDOWS)]
        retained_runs = []
        remaining = kept
        for size in run_counts:
            if remaining == 0:
                break
            retained = min(size, remaining)
            retained_runs.append(retained)
            remaining -= retained
        clock = data["wall_clock_s"]
        samples = kept * data["psd"]["window_points"]
        # Older truncated replays copied the full input's sample count and
        # summaries. Even a full replay of such a record cannot recover them.
        full_summary = samples == clock["noise_samples"]
        prefix = f"{leg} Parseval: "
        rejected = list(data.get("parseval_failures", []))
        rejected.extend(msg[len(prefix):] for msg in previous if msg.startswith(prefix))
        retained_failures = []
        for msg in dict.fromkeys(rejected):
            match = re.match(r"window (\d+):", msg)
            if match is None or int(match[1]) < kept:
                retained_failures.append(msg)
        legs[leg] = {
            "band_powers_w": data["band_powers_w"][:kept], "bandwidth_hz": data["bandwidth_hz"],
            "run_window_counts": retained_runs,
            "band_bins": data["band_bins"], "meta": data["psd"],
            "band_psd_mean_v2_per_hz": data["band_psd_mean_v2_per_hz"] if full_summary else None,
            "parseval_ratio": data["parseval_ratio"] if full_summary else None,
            "parseval_failures": retained_failures,
        }
        noise_walls[leg] = {"ngspice_s": None, "read_welch_s": None,
                            "noise_samples": samples, "source_noise_samples": clock["noise_samples"],
                            "time_grid_max_error_steps": clock["time_grid_max_error_steps"] if full_summary else None}
    return step_s, kept, source, legs, noise_walls


def parse_args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", choices=CASES,
                    help="nominal case (case-a-lossless, case-b-added-noise) or "
                         "negative control (image-dropped, dsb-as-ssb)")
    ap.add_argument("--averages", type=int,
                    help=f"independent Welch averages per leg (protocol minimum "
                         f"{DEFAULT_AVERAGES}; fewer must FAIL the M7 gate)")
    ap.add_argument("--noise-step", type=float,
                    help="TRNOISE step TS in ps, a whole multiple of the protocol "
                         "time step; fixed when the time step is halved")
    ap.add_argument("--from-record", metavar="PATH",
                    help="re-evaluate the measurements of this record "
                         "(accounting controls, corrected oracle) instead of simulating")
    runner.add_bench_args(ap, os.path.join(ROOT, ".tools", "ka3-work"),
                          record_help="output path (default: new UTC-stamped v4 evidence record)")
    return ap.parse_args(argv)


def check_step(noise_step_ps):
    step_s = noise_step_ps * 1e-12
    ratio = step_s / runner.DT_S
    if not (math.isfinite(ratio) and ratio >= 1.0 and abs(ratio - round(ratio)) < 1e-9):
        raise SystemExit(f"KA3: --noise-step {noise_step_ps:g} ps is not a whole multiple "
                         f"of the {NOISE_STEP_DEFAULT_PS:g} ps protocol time step")
    return step_s


def main(argv=None):
    t_total_start = time.monotonic()
    args = parse_args(argv)
    case = args.case or "case-a-lossless"
    noise_step_ps = NOISE_STEP_DEFAULT_PS if args.noise_step is None else args.noise_step
    averages = DEFAULT_AVERAGES if args.averages is None else args.averages
    step_s = check_step(noise_step_ps)
    if averages < 4 or averages % 2:
        raise SystemExit("KA3: --averages must be an even integer >= 4 (two halves)")
    if args.dump_deck:
        sys.stdout.write(noise_deck(case, step_s, runner.DT_S, averages,
                                    "ka3-noise-s1.raw"))
        return 0

    failures, replayed = [], None
    if args.from_record:
        source_step, averages, replayed, legs, noise_walls = replay(
            args.from_record, args.averages)
        case = args.case or replayed["case"]
        if case_setup(case)["added"] != case_setup(replayed["case"])["added"]:
            raise SystemExit("KA3: the replay case requires a different output noise source")
        gain_readings = replayed["measured"]["gain_tone_amplitudes_v"]
        gain_walls = {port: {leg: None for leg in runner.leg_steps()} for port in gain_readings}
        noise_step_ps = replayed["protocol"]["noise_step_ps"]
        if args.noise_step is not None and args.noise_step != noise_step_ps:
            raise SystemExit(f"KA3: --noise-step {args.noise_step:g} ps contradicts the "
                             f"{noise_step_ps:g} ps of {args.from_record}")
        step_s, version = source_step, replayed["toolchain"]["ngspice"]
    else:
        if not runner.coherence_gate("KA3", coherence_tones_hz()):
            return 1
        version = runner.require_pinned_ngspice(args.ngspice, "KA3")

        os.makedirs(args.workdir, exist_ok=True)
        run_dir = tempfile.mkdtemp(dir=os.path.abspath(args.workdir), prefix="run-")
        gain_readings, gain_walls = measure_gains(args.ngspice, run_dir)

        legs, noise_walls = {}, {}
        for leg, dt in runner.leg_steps().items():
            n_window = runner.N_WINDOW * int(round(runner.DT_S / dt))
            workdir = os.path.join(run_dir, f"noise-{leg}")
            os.makedirs(workdir)
            t0 = time.monotonic()
            chunks, walls, grid_error = [], [], 0.0
            for first in range(0, averages, CHUNK_WINDOWS):
                count = min(CHUNK_WINDOWS, averages - first)
                run = f"noise-{leg}-{len(chunks)}"
                raw = f"ka3-{run}.raw"
                deck = noise_deck(case, step_s, dt, count, raw)
                _, wall = runner.run_ngspice(args.ngspice, deck, workdir, run)
                raw_path = os.path.join(workdir, raw)
                samples, error = read_raw(raw_path, count * n_window, dt, runner.DISCARD_S)
                os.remove(raw_path)
                chunks.append(welch_band_powers(samples, n_window, dt,
                                                runner.F_IF - BAND_HZ, runner.F_IF + BAND_HZ))
                del samples
                walls.append(wall)
                grid_error = max(grid_error, error)
            legs[leg] = merge_welch(chunks)
            noise_walls[leg] = {"ngspice_s": math.fsum(walls),
                                "read_welch_s": time.monotonic() - t0 - math.fsum(walls),
                                "noise_samples": averages * n_window,
                                "ngspice_runs": len(chunks),
                                "time_grid_max_error_steps": grid_error}
    gains, gain_deltas, gain_failures = grade_gains(gain_readings, gain_walls)
    failures.extend(gain_failures)
    for leg in runner.leg_steps():
        for port in ("wanted", "image"):
            legs[leg][f"gain_{port}"] = {
                window: db_to_lin(gains[port][leg][window]["python_dft_v"])
                for window in ("w1", "w2")}
    expected_gain_db, gain_error_db, gain_failures = closed_form_gain_checks(gains)
    failures.extend(gain_failures)

    setup = case_setup(case)
    if replayed:
        added_source = replayed["protocol"]["added_output_noise"]
        density = added_source["s_add_v2_per_hz"]
        if (added_source["present"] != setup["added"] or not math.isfinite(density)
                or density < 0 or (density > 0) != setup["added"]):
            raise SystemExit("KA3: recorded added-noise calibration contradicts the physical case")
    else:
        added_source = {
            "present": setup["added"],
            "s_add_v2_per_hz": S_ADD_IDEAL if setup["added"] else 0.0,
            "calibration": ("S_add = R_LOAD k_B 290 G of the ideal closed-form gain, in "
                            "series with the ideal IF source; NA_add = sqrt(S_add / (2 TS))")
            if setup["added"] else None,
        }
    t_post = time.monotonic()
    measured, deltas, eval_failures = evaluate(
        legs, case, step_s, added_psd=added_source["s_add_v2_per_hz"])
    failures.extend(eval_failures)
    post_s = time.monotonic() - t_post
    total_s = time.monotonic() - t_total_start

    figure, control = setup["figure"], setup["control"]
    legs_out = {}
    for leg in runner.leg_steps():
        data = legs[leg]
        legs_out[leg] = {
            **measured["legs"][leg],
            "bandwidth_hz": data["bandwidth_hz"], "band_bins": data["band_bins"],
            "band_powers_w": data["band_powers_w"],
            "run_window_counts": data["run_window_counts"],
            "psd": data["meta"],
            "band_psd_mean_v2_per_hz": data["band_psd_mean_v2_per_hz"],
            "parseval_ratio": data["parseval_ratio"], "parseval_failures": data["parseval_failures"],
            "wall_clock_s": noise_walls[leg],
        }
    headline_leg = measured["legs"]["s1"]
    record = {
        "schema": 1,
        "bench": "ka3-ideal-multiplier-noise",
        "case": case,
        "control": control,
        "scope": ("validation of the B-NF measurement method only (not transistor-level "
                  "performance or tier award)"),
        "check": ("spec/target-spec.md 'Known-answer validation' case 3 (noise): ideal "
                  "multiplier fed from the 290 K 50 ohm source has SSB NF 3.01 dB (image "
                  "noise folds in) and DSB NF 0 dB within the stated statistical error; a "
                  "second case adds an output noise generator of known PSD and returns the "
                  "closed-form NF"),
        "kind": "simulated",
        "elements": ("behavioural (multiplier B-source, TRNOISE voltage sources, resistors, "
                     "capacitor; no semiconductor models, no PDK)"),
        "corner": "single corner, nominal (behavioural elements carry no PVT)",
        "toolchain": {"ngspice": version, "python": platform.python_version(),
                      "numpy": np.__version__},
        "protocol": {
            **runner.protocol_common(),
            "noise_windows": ("each noise leg uses non-overlapping protocol windows. "
                              "For settling, w1 and w2 pool the first and following equal "
                              "intervals within each run after its discard. Each interval "
                              "uses the corresponding tone window's wanted and image gains. "
                              "Measured run sizes are in run_window_counts."),
            "bins": {"if": runner.BIN_IF, "wanted": runner.BIN_RF, "image": BIN_IMAGE,
                     "lo": runner.BIN_LO},
            "tones_hz": coherence_tones_hz(),
            "nf_band_hz": [runner.F_IF - BAND_HZ, runner.F_IF + BAND_HZ],
            "psd_window": "periodic Hann (M3 one_sided_psd), per-window Parseval check",
            "independent_averages": averages,
            "noise_step_ps": noise_step_ps,
            "noise_source": {
                "model": "ngspice TRNOISE(NA TS): linear interpolation of Gaussian values of rms NA at knots TS apart",
                "amplitude": "NA = sqrt(2 k_B T R / TS) per port, R = 50 ohm",
                "one_sided_psd": "2 NA^2 TS sinc^4(pi f TS) V^2/Hz (first-order hold) = 4 k_B T R at low f",
                "response_at_wanted": hold_response(runner.F_RF, step_s),
                "response_at_image": hold_response(F_IMAGE, step_s),
                "response_db_at_wanted": runner.db10(hold_response(runner.F_RF, step_s)),
                "fixed_under_step_halving": True,
                "seed": "none: ngspice-46 trnoise is not seed-reproducible (setseed and set rndseed tested; runs differ)",
            },
            "ports": {
                "wanted": f"50 ohm Thevenin source at {T0_R6:g} K, open-circuit at the multiplier",
                "rf": (f"one 50 ohm Thevenin source at {setup['t_source_k']:g} K, "
                       "open-circuit at the multiplier; broadband, so it terminates the "
                       "wanted and the image band alike"),
                "lo": f"ideal sinusoid {A_LO} V peak (row-R3 per-side equivalent), low-side",
                "load": (f"R9: {runner.R_LOAD:.0f} ohm || {runner.C_LOAD * 1e12:g} pF, "
                         "noiseless (an ideal voltage source has no load-noise contribution)"),
            },
            "added_output_noise": added_source,
            "reference_temperature_k": T0_R6,
            "sideband": "SSB and DSB noise figures graded separately at 290 K",
        },
        "expected": {
            "formula": ("Case A: F_SSB = 2, F_DSB = 1. Case B: "
                        "N_out = k_B 290 B (G_w + G_i) + S_add B / R_load; "
                        "F_SSB = N_out / (k_B 290 B G_w); F_DSB = N_out / (k_B 290 B (G_w + G_i))"),
            "figure_under_test": figure,
            "gate": ("the 290 K SSB answer of known-answer check 3, compared with "
                     "nf_under_test_db: the honest SSB figure, or a control's substitute"),
            "source_temperature_k": setup["t_source_k"],
            "lossless_equal_sideband_ssb_db": noisefactor.db(
                noisefactor.attenuator_ideal_mixer_f_ssb(1.0, T0_R6, 1.0, 1.0, t0=T0_R6)),
            "closed_form_gain_db": expected_gain_db,
            "control": setup["defect"],
        },
        "measured": {
            "summary": {
                "figure_under_test": figure,
                "nf_under_test_db": headline_leg.get("nf_under_test_db"),
                "expected_ssb_db": headline_leg.get("expected_ssb_db"),
                "expected_dsb_db": headline_leg.get("expected_dsb_db"),
                "nf_ssb_db": headline_leg.get("nf_ssb_db"),
                "nf_dsb_db": headline_leg.get("nf_dsb_db"),
                "error_db": headline_leg.get("error_db"),
                "honest_ssb_error_db": headline_leg.get("honest_ssb_error_db"),
                "sigma_1sigma_db": headline_leg.get("sigma_1sigma_db"),
                "n_independent": headline_leg["n_independent"],
            },
            "legs": legs_out,
            "following_window": measured["following_window"],
            "gains_db": {port: gains[port] for port in ("wanted", "image")},
            "gain_tone_amplitudes_v": gain_readings,
        },
        "deltas": {
            **gain_deltas,
            "gain_closed_form_db": gain_error_db,
            **{key: value for key, value in deltas.items()},
        },
        "tolerances": {
            "known_answer": {
                "rule": "both sidebands must agree within min(1 sigma, 0.3 dB)",
                "sigma_multiple": KNOWN_ANSWER_SIGMAS,
                "max_db": convergence.STAT_ERROR_MAX_DB,
            },
            "bias_guard": {
                "rule": "both legs beyond this many sigma on the same side: fail (a bias, not scatter)",
                "sigma_multiple": BIAS_GUARD_SIGMAS,
            },
            **runner.protocol_tolerances(),
        },
        "statistical_gate": {
            "min_independent_averages": convergence.MIN_INDEPENDENT_AVERAGES,
            "sigma_max_db": convergence.STAT_ERROR_MAX_DB,
            "delta_sigma_multiple": convergence.STAT_DELTA_SIGMAS,
            "applies_to": ("the band-power estimate of each leg and its following-window "
                           "and step-halving deltas; the fixed 0.1 dB M4 bounds apply to "
                           "each reported NF and both conversion gains"),
        },
        "wall_clock_s": {
            "per_leg": {leg: {"gain_wanted_ngspice_s": gains["wanted"]["wall_s"][leg],
                              "gain_image_ngspice_s": gains["image"]["wall_s"][leg],
                              **noise_walls[leg]} for leg in runner.leg_steps()},
            "post_processing": post_s,
            "total": total_s,
        },
        "command": (f"sim/ka3-ideal-multiplier-noise/run.sh --case {case}"
                    + (f" --from-record {args.from_record}" if replayed else "")
                    + (f" --averages {averages}" if averages != DEFAULT_AVERAGES or
                       (replayed and averages != replayed["protocol"]["independent_averages"]) else "")
                    + (f" --noise-step {noise_step_ps:g}"
                       if noise_step_ps != NOISE_STEP_DEFAULT_PS else "")),
        "date": runner.record_date(),
        "pass": not failures,
        "failures": failures,
    }
    if replayed:
        record["replay"] = {
            "source_record": os.path.basename(args.from_record),
            "source_case": replayed["case"],
            "source_date": replayed["date"],
            "source_command": replayed["command"],
            "note": ("regraded from saved band powers and tone amplitudes; indexed Parseval "
                     "failures are graded only for retained windows. Subsets have no measured "
                     "mean spectrum, Parseval ratio range or maximum grid error of their own."),
            "source_independent_averages": replayed["protocol"]["independent_averages"],
            "windows_kept_per_leg": averages,
            "source_pass": replayed["pass"],
            "source_failures": replayed.get("failures", []),
        }
    # The default record name carries whatever departs from the protocol run.
    suffix = f"v4-{case}"
    if replayed:
        suffix += "-replay"
    if averages != DEFAULT_AVERAGES:
        suffix += f"-avg{averages}"
    if noise_step_ps != NOISE_STEP_DEFAULT_PS:
        suffix += f"-ts{noise_step_ps:g}ps"
    path = runner.save_bench_record(HERE, args.record, record, suffix=suffix)
    if "nf_ssb_db" not in headline_leg:
        return runner.bench_report(f"KA3 ({case}): NF unavailable for s1", path, failures)
    headline = (f"KA3 ({case}, {averages} averages, noise step "
                f"{noise_step_ps:g} ps) expected SSB NF "
                f"{headline_leg['expected_ssb_db']:.4f} dB, {figure} put forward "
                f"{headline_leg['nf_under_test_db']:.4f} dB "
                f"(SSB {headline_leg['nf_ssb_db']:.4f}, DSB {headline_leg['nf_dsb_db']:.4f}; "
                f"1-sigma {headline_leg['sigma_1sigma_db']:.4f} dB)")
    return runner.bench_report(headline, path, failures)


if __name__ == "__main__":
    sys.exit(main())
