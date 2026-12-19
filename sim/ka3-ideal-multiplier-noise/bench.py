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

The noise figure is a random estimate, so its own following-window and
step-halving deltas are gated with stat_delta_failures (3 sigma of their own
statistical error), while the fixed 0.1 dB M4 bound stays on the deterministic
gains. The known-answer gate is min(3 sigma, 0.3 dB): the tighter of the
estimate's own 3-sigma bound and the protocol's 0.3 dB statistical-error
ceiling. The independent oracle (wanted + image source noise, both referred
to measured gains) is plain arithmetic, not M6.

The noise source step (``--noise-step``) is a bench parameter, not the
protocol time step: ngspice's TRNOISE(NA TS) interpolates random values of
rms NA linearly between knots TS apart (a first-order hold), a one-sided PSD
of 2 NA^2 TS sinc^4(pi f TS) V^2/Hz. The bench injects 4 kT R at low
frequency by setting NA = sqrt(2 k T R / TS) and puts the sinc^4 response
into the oracle exactly.

Two independent legs that miss the known answer by more than 2 sigma each on
the same side are not scatter: that is the bias guard, and it fails the record
even when each leg is inside the known-answer tolerance.
The step is held fixed when the time step is halved (the stimulus does not
change with the discretisation). The default is the protocol time step, white
to 0.03 dB at 2.44 GHz; it costs about 5x the runtime of a longer step
because ngspice restarts its integration at every knot.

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
import sys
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
KNOWN_ANSWER_SIGMAS = 3.0   # known-answer gate: min(3 sigma, STAT_ERROR_MAX_DB)
BIAS_GUARD_SIGMAS = 2.0     # both legs beyond this on the same side: not scatter
NOISE_STEP_DEFAULT_PS = runner.DT_S * 1e12        # the protocol time step
# Windows per ngspice run. One vector of the linearized record may not reach
# 2^31 bytes: 256 windows at 6.25 ps are 256 x 2^20 x 8 B = exactly that, and
# ngspice stops with "Setting the output memory is not possible". A leg is
# simulated as consecutive runs of at most this many windows; each repeats the
# settling discard (0.4 % of a 64-window run) and is an independent record.
CHUNK_WINDOWS = 64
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

    ngspice holds the knot values with a first-order hold (linear
    interpolation), whose autocorrelation is triangular: the one-sided PSD is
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


def noise_deck(case, step_s, dt_s, n_windows, out_name):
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
save v(if)
tran {runner.step_token(dt_s)} {tstop:.12g} {runner.DISCARD_S:.12g} {runner.step_token(dt_s)}
linearize np={n_full} v(if)
set filetype=binary
write {out_name} v(if)
.endc
.end
"""


def leg_plan(dt_s, n_windows):
    """(n_window, n_full, tstop) of one noise leg at step ``dt_s``."""
    ratio = int(round(runner.DT_S / dt_s))
    n_window = runner.N_WINDOW * ratio
    n_full = n_windows * n_window
    return n_window, n_full, runner.DISCARD_S + n_full * dt_s


def read_raw(path, n_points, dt_s, tstart):
    """``v(if)`` of a binary raw file written by ``linearize``, as a 1-D array.

    Refuses a file that is not the expected real plot of exactly
    ``n_points`` samples of [time, v(if)] starting at ``tstart`` with every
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
            2, n_points, ["time", "v(if)"]):
        raise ValueError(
            f"{path}: expected {n_points} points of [time, v(if)], got "
            f"{header['No. Points']} points of {names}")
    if data.size != 2 * n_points:
        raise ValueError(f"{path}: truncated data block ({data.size} of {2 * n_points} values)")
    data = data.reshape(n_points, 2)
    times = data[:, 0]
    grid_error = float(np.max(np.abs(np.diff(times) - dt_s)) / dt_s)
    if grid_error > 1e-6 or abs(times[0] - tstart) > dt_s * 1e-6:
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
    ratios = list(first["parseval_ratio"])
    for chunk in rest:
        failures.extend(f"window {offset + int(msg.split(':', 1)[0].split()[1])}:"
                        f"{msg.split(':', 1)[1]}" for msg in chunk["parseval_failures"])
        offset += len(chunk["band_powers_w"])
        ratios.extend(chunk["parseval_ratio"])
    psd_sum = [0.0] * len(first["band_psd_mean_v2_per_hz"])
    for chunk, weight in zip(chunks, weights):
        psd_sum = [total + weight * value
                   for total, value in zip(psd_sum, chunk["band_psd_mean_v2_per_hz"])]
    return {
        "band_powers_w": [power for chunk in chunks for power in chunk["band_powers_w"]],
        "bandwidth_hz": first["bandwidth_hz"], "band_bins": first["band_bins"],
        "band_psd_mean_v2_per_hz": [value / sum(weights) for value in psd_sum],
        "meta": first["meta"],
        "parseval_ratio": [min(ratios), max(ratios)] if ratios else None,
        "parseval_failures": failures,
    }


def independent_oracle(gain_wanted, gain_image, bandwidth_hz, step_s, *,
                       t_wanted_k=T0_R6, t_image_k=T0_R6, s_add_v2_hz=0.0, t0=T0_R6):
    """Closed-form delivered IF noise and noise factors, without M6.

    Each port delivers k T B G through its measured gain, reduced by the
    TRNOISE first-order-hold (sinc^4) response at its own sideband; the added generator
    delivers S_add B at the IF. Plain arithmetic on purpose: the oracle the
    stamped M6 estimator is checked against must not be M6.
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


def evaluate(legs, case, step_s):
    """Grade one case from the measured band powers and gains of both legs.

    ``legs[leg]`` carries ``band_powers_w``, ``bandwidth_hz`` and the linear
    ``gain_wanted`` / ``gain_image``. Returns (measured, deltas, failures).
    The honest SSB and DSB factors are always formed from the measured total
    with the stamped M6; a control then puts something else forward to the
    known-answer gate (its accounting defect) and must fail on that alone.
    """
    setup = case_setup(case)
    figure, control = setup["figure"], setup["control"]
    added_share = S_ADD_IDEAL / (runner.R_LOAD * K_B) if setup["added"] else 0.0
    measured, deltas = {"legs": {}, "following_window": {}}, {}
    failures, sigmas = [], {}
    for leg in runner.leg_steps():
        data = legs[leg]
        powers = data["band_powers_w"]
        g_w, g_i = data["gain_wanted"], data["gain_image"]
        bw = data["bandwidth_hz"]
        failures.extend(f"{leg} Parseval: {msg}" for msg in data.get("parseval_failures", []))
        sigma = convergence.welch_sigma_db(powers)
        n_out = math.fsum(powers) / len(powers)
        # The measured total is apportioned over the accounted parts with the
        # stated injection: k T B G sinc^4 per sideband, S_add B for the generator.
        shares = {"source_wanted": g_w * T0_R6 * hold_response(runner.F_RF, step_s),
                  "source_image": g_i * T0_R6 * hold_response(F_IMAGE, step_s),
                  "dut": added_share}
        share_sum = sum(shares.values())
        contributions = {key: n_out * value / share_sum for key, value in shares.items()}
        contributions["load"] = 0.0
        factors = noise_factors(contributions, bw, g_w, g_i)
        db = {key: noisefactor.db(value) for key, value in factors.items()}
        forward = {"ssb": db["ssb"], "dsb": db["dsb"]}
        if control == "image-dropped":
            without_image = contributions | {"source_image": 0.0}
            forward["ssb"] = noisefactor.db(noise_factors(without_image, bw, g_w, g_i)["ssb"])
        oracle = independent_oracle(g_w, g_i, bw, step_s,
                                    s_add_v2_hz=S_ADD_IDEAL if setup["added"] else 0.0)
        expected_db = {"ssb": noisefactor.db(oracle["f_ssb"]),
                       "dsb": noisefactor.db(oracle["f_dsb"])}
        tolerance = min(KNOWN_ANSWER_SIGMAS * sigma, convergence.STAT_ERROR_MAX_DB)
        error = forward[figure] - expected_db["ssb"]
        honest_error = db["ssb"] - expected_db["ssb"]
        measured["legs"][leg] = {
            "n_out_w": n_out, "contributions_w": contributions,
            "gain_wanted": g_w, "gain_image": g_i,
            "nf_ssb_db": db["ssb"], "nf_dsb_db": db["dsb"],
            "expected_ssb_db": expected_db["ssb"], "expected_dsb_db": expected_db["dsb"],
            "figure_under_test": figure, "nf_under_test_db": forward[figure],
            "honest_ssb_error_db": honest_error, "error_db": error,
            "error_sigmas": error / max(sigma, 1e-12),
            "sigma_1sigma_db": sigma, "n_independent": len(powers),
            "known_answer_tolerance_db": tolerance,
        }
        sigmas[leg] = sigma
        failures.extend(convergence.stat_failures(len(powers), sigma, name=f"{leg} band power"))
        if control and abs(honest_error) >= tolerance:
            failures.append(
                f"{leg} control is not clean: the honest SSB figure {db['ssb']:.4f} dB is "
                f"already {honest_error:+.4f} dB from {expected_db['ssb']:.4f} dB "
                f"(>= {tolerance:.4f} dB) before the defect is applied")
        if abs(error) >= tolerance:
            failures.append(
                f"{leg} {figure.upper()} known answer: put forward {forward[figure]:.4f} dB vs "
                f"expected {expected_db['ssb']:.4f} dB, error {error:+.4f} dB >= "
                f"tolerance {tolerance:.4f} dB")
    s1, s2 = measured["legs"]["s1"], measured["legs"]["s2"]
    # The two legs are independent noise records: a same-sign miss beyond
    # BIAS_GUARD_SIGMAS on both is a bias, not scatter, whatever the tolerance.
    guard = [abs(leg["error_db"]) / max(leg["sigma_1sigma_db"], 1e-12) for leg in (s1, s2)]
    deltas["known_answer_sigmas"] = guard
    deltas["known_answer_bias_db"] = (s1["error_db"] + s2["error_db"]) / 2.0
    if (not control and s1["error_db"] * s2["error_db"] > 0.0
            and min(guard) > BIAS_GUARD_SIGMAS):
        failures.append(
            "bias guard: both legs miss the known answer on the same side by more than "
            f"{BIAS_GUARD_SIGMAS:g} sigma ({guard[0]:.2f} and {guard[1]:.2f}): a systematic "
            f"bias of {deltas['known_answer_bias_db']:+.4f} dB is suspected, not scatter")
    # F_DSB is F_SSB times a fixed gain ratio, so one band power carries both.
    deltas["nf_step_halving_db"] = abs(s1["nf_ssb_db"] - s2["nf_ssb_db"])
    deltas["nf_step_halving_sigma_db"] = math.hypot(sigmas["s1"], sigmas["s2"])
    failures.extend(convergence.stat_delta_failures(
        deltas["nf_step_halving_db"], deltas["nf_step_halving_sigma_db"],
        name="NF step halving (s1/s2)"))
    deltas["nf_following_window_db"] = {}
    for leg in runner.leg_steps():
        powers = legs[leg]["band_powers_w"]
        half = len(powers) // 2
        if len(powers) % 2 or half < 2:
            failures.append(f"{leg}: {len(powers)} windows do not split into two halves of >= 2")
            continue
        data = legs[leg]
        halves, sigma_halves = {}, {}
        for name, part in (("w1", powers[:half]), ("w2", powers[half:])):
            n_part = math.fsum(part) / half
            factors = noise_factors({"source_wanted": n_part, "source_image": 0.0,
                                     "dut": 0.0, "load": 0.0},
                                    data["bandwidth_hz"], data["gain_wanted"], data["gain_image"])
            halves[name] = noisefactor.db(factors["ssb"])
            sigma_halves[name] = convergence.welch_sigma_db(part)
        delta = abs(halves["w1"] - halves["w2"])
        sigma_delta = math.hypot(*sigma_halves.values())
        deltas["nf_following_window_db"][leg] = delta
        measured["following_window"][leg] = {
            "nf_ssb_db": halves, "sigma_1sigma_db": sigma_halves,
            "delta_db": delta, "sigma_delta_db": sigma_delta,
            "n_independent": half}
        failures.extend(convergence.stat_delta_failures(
            delta, sigma_delta, name=f"{leg} NF following window (w1/w2)"))
    deltas["max_nf_error_db"] = max(
        abs(measured["legs"][leg]["error_db"]) for leg in runner.leg_steps())
    deltas["max_honest_ssb_error_db"] = max(
        abs(measured["legs"][leg]["honest_ssb_error_db"]) for leg in runner.leg_steps())
    return measured, deltas, failures


def measure_gains(ngspice, workdir):
    """Both gain ports on the shared two-step runner: readings, M1/M4 gates."""
    gains, readings, deltas, failures = {}, {}, {}, []
    for port in ("wanted", "image"):
        port_dir = os.path.join(workdir, f"gain-{port}")
        os.makedirs(port_dir, exist_ok=True)
        runs = runner.two_step_run(ngspice, gain_deck(port), {"if": runner.BIN_IF}, "if",
                                   port_dir)
        readings[port] = runner.tone_readings(runs, {"if": runner.BIN_IF})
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
        gains[port]["wall_s"] = {leg: runs[leg]["wall_s"] for leg in runs}
    return gains, readings, deltas, failures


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
    """The measurements of one passing KA3 record, without a simulator.

    An accounting control (a dropped image term, a DSB figure put forward as
    SSB) changes how measured numbers are accounted, not how they are
    measured, so it re-evaluates a measured record. ``windows`` keeps only the
    first that many windows of each leg: the under-averaged control on
    measured data. A control requires a measurement whose honest figure is
    already inside the known-answer tolerance (``control is not clean``
    otherwise), so a record that failed is still usable, for a re-evaluation
    under a corrected oracle as well as for controls. Returns the noise step, the independent-average count, the
    source record and the measurement bundle ``main`` builds from a
    simulation.
    """
    with open(path, encoding="utf-8") as fh:
        source = json.load(fh)
    if source.get("bench") != "ka3-ideal-multiplier-noise" or "legs" not in source.get("measured", {}):
        raise SystemExit(f"KA3: {path} is not a KA3 evidence record")
    step_s = check_step(source["protocol"]["noise_step_ps"])
    legs, noise_walls = {}, {}
    for leg in runner.leg_steps():
        data = source["measured"]["legs"][leg]
        clock = data["wall_clock_s"]
        legs[leg] = {
            "band_powers_w": data["band_powers_w"], "bandwidth_hz": data["bandwidth_hz"],
            "gain_wanted": data["gain_wanted"], "gain_image": data["gain_image"],
            "band_bins": data["band_bins"], "meta": data["psd"],
            "band_psd_mean_v2_per_hz": data["band_psd_mean_v2_per_hz"],
            "parseval_ratio": data["parseval_ratio"], "parseval_failures": [],
        }
        noise_walls[leg] = {"ngspice_s": None, "read_welch_s": None,
                            "noise_samples": clock["noise_samples"],
                            "time_grid_max_error_steps": clock["time_grid_max_error_steps"]}
    gains = {port: dict(source["measured"]["gains_db"][port]) for port in ("wanted", "image")}
    for port in gains:
        gains[port]["wall_s"] = {leg: None for leg in runner.leg_steps()}
    gain_deltas = {key: source["deltas"][key] for key in (
        "m1_deck_vs_python_db", "following_window_db", "step_halving_db")}
    averages = len(legs["s1"]["band_powers_w"])
    if averages != source["protocol"]["independent_averages"]:
        raise SystemExit(f"KA3: {path} carries {averages} band powers per leg, not the "
                         f"{source['protocol']['independent_averages']} it declares")
    if windows is not None:
        if not (4 <= windows <= averages and windows % 2 == 0):
            raise SystemExit(f"KA3: --averages {windows} with --from-record keeps that many "
                             f"windows per leg: an even count from 4 to the record's {averages}")
        for leg in legs:
            legs[leg]["band_powers_w"] = legs[leg]["band_powers_w"][:windows]
        averages = windows
    return (step_s, averages, source, gains, source["measured"]["gain_tone_amplitudes_v"],
            gain_deltas, legs, noise_walls)


def parse_args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", choices=CASES, default="case-a-lossless",
                    help="nominal case (case-a-lossless, case-b-added-noise) or "
                         "negative control (image-dropped, dsb-as-ssb)")
    ap.add_argument("--averages", type=int, default=DEFAULT_AVERAGES,
                    help=f"independent Welch averages per leg (protocol minimum "
                         f"{DEFAULT_AVERAGES}; fewer must FAIL the M7 gate)")
    ap.add_argument("--noise-step", type=float, default=NOISE_STEP_DEFAULT_PS,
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
    step_s = check_step(args.noise_step)
    if args.averages < 4 or args.averages % 2:
        raise SystemExit("KA3: --averages must be an even integer >= 4 (two halves)")
    if args.dump_deck:
        sys.stdout.write(noise_deck(args.case, step_s, runner.DT_S, args.averages,
                                    "ka3-noise-s1.raw"))
        return 0

    failures, replayed = [], None
    if args.from_record:
        (source_step, averages, replayed, gains, gain_readings, gain_deltas, legs,
         noise_walls) = replay(args.from_record,
                               args.averages if args.averages != DEFAULT_AVERAGES else None)
        noise_step_ps = replayed["protocol"]["noise_step_ps"]
        if args.noise_step != NOISE_STEP_DEFAULT_PS and args.noise_step != noise_step_ps:
            raise SystemExit(f"KA3: --noise-step {args.noise_step:g} ps contradicts the "
                             f"{noise_step_ps:g} ps of {args.from_record}")
        if args.averages != DEFAULT_AVERAGES and args.averages != averages:
            raise SystemExit(f"KA3: --averages {args.averages} contradicts the {averages} of "
                             f"{args.from_record}")
        step_s, version = source_step, replayed["toolchain"]["ngspice"]
    else:
        averages, noise_step_ps = args.averages, args.noise_step
        if not runner.coherence_gate("KA3", coherence_tones_hz()):
            return 1
        version = runner.require_pinned_ngspice(args.ngspice, "KA3")

        os.makedirs(args.workdir, exist_ok=True)
        gains, gain_readings, gain_deltas, gain_failures = measure_gains(args.ngspice, args.workdir)
        failures.extend(gain_failures)

        legs, noise_walls = {}, {}
        for leg, dt in runner.leg_steps().items():
            n_window = runner.N_WINDOW * int(round(runner.DT_S / dt))
            workdir = os.path.join(args.workdir, f"noise-{leg}")
            os.makedirs(workdir, exist_ok=True)
            t0 = time.monotonic()
            chunks, walls, grid_error = [], [], 0.0
            for first in range(0, averages, CHUNK_WINDOWS):
                count = min(CHUNK_WINDOWS, averages - first)
                run = f"noise-{leg}-{len(chunks)}"
                raw = f"ka3-{run}.raw"
                deck = noise_deck(args.case, step_s, dt, count, raw)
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
            legs[leg]["gain_wanted"] = db_to_lin(gains["wanted"][leg]["w1"]["python_dft_v"])
            legs[leg]["gain_image"] = db_to_lin(gains["image"][leg]["w1"]["python_dft_v"])
            noise_walls[leg] = {"ngspice_s": math.fsum(walls),
                                "read_welch_s": time.monotonic() - t0 - math.fsum(walls),
                                "noise_samples": averages * n_window,
                                "ngspice_runs": len(chunks),
                                "time_grid_max_error_steps": grid_error}
    expected_gain_db, gain_error_db, gain_failures = closed_form_gain_checks(gains)
    failures.extend(gain_failures)

    t_post = time.monotonic()
    measured, deltas, eval_failures = evaluate(legs, args.case, step_s)
    failures.extend(eval_failures)
    post_s = time.monotonic() - t_post
    total_s = time.monotonic() - t_total_start

    setup = case_setup(args.case)
    figure, control = setup["figure"], setup["control"]
    legs_out = {}
    for leg in runner.leg_steps():
        data = legs[leg]
        legs_out[leg] = {
            **measured["legs"][leg],
            "bandwidth_hz": data["bandwidth_hz"], "band_bins": data["band_bins"],
            "band_powers_w": data["band_powers_w"],
            "psd": data["meta"],
            "band_psd_mean_v2_per_hz": data["band_psd_mean_v2_per_hz"],
            "parseval_ratio": data["parseval_ratio"],
            "wall_clock_s": noise_walls[leg],
        }
    headline_leg = measured["legs"]["s1"]
    record = {
        "schema": 1,
        "bench": "ka3-ideal-multiplier-noise",
        "case": args.case,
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
            "noise_windows": ("each noise leg is --averages non-overlapping protocol windows, "
                              "simulated as consecutive runs of at most "
                              f"{CHUNK_WINDOWS} windows (an ngspice vector cannot hold all "
                              "256 at once), each after the settling discard; w1/w2 are the "
                              "first and second half; the gain legs use the two protocol "
                              "windows w1 (analysis) and w2 (following)"),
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
            "added_output_noise": {
                "present": setup["added"],
                "s_add_v2_per_hz": S_ADD_IDEAL if setup["added"] else 0.0,
                "calibration": ("S_add = R_LOAD k_B 290 G of the ideal closed-form gain, in "
                                "series with the ideal IF source; NA_add = sqrt(S_add / (2 TS))")
                if setup["added"] else None,
            },
            "reference_temperature_k": T0_R6,
            "sideband": "SSB noise figure graded (row R6); DSB reported beside it, labelled",
        },
        "expected": {
            "formula": ("N_out = k_B T B G_w sinc^4(pi f_w TS) + k_B T B G_i sinc^4(pi f_i TS) "
                        "+ S_add B for a source at T; F_SSB = N_out / (k_B 290 B G_w); "
                        "F_DSB = N_out / (k_B 290 B (G_w + G_i)), gains measured"),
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
                "nf_under_test_db": headline_leg["nf_under_test_db"],
                "expected_ssb_db": headline_leg["expected_ssb_db"],
                "nf_ssb_db": headline_leg["nf_ssb_db"],
                "nf_dsb_db": headline_leg["nf_dsb_db"],
                "error_db": headline_leg["error_db"],
                "honest_ssb_error_db": headline_leg["honest_ssb_error_db"],
                "sigma_1sigma_db": headline_leg["sigma_1sigma_db"],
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
                "rule": "min(3 sigma, 0.3 dB): the tighter of 3 x the recorded 1-sigma error and the protocol statistical-error ceiling",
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
                           "the conversion gains"),
        },
        "wall_clock_s": {
            "per_leg": {leg: {"gain_wanted_ngspice_s": gains["wanted"]["wall_s"][leg],
                              "gain_image_ngspice_s": gains["image"]["wall_s"][leg],
                              **noise_walls[leg]} for leg in runner.leg_steps()},
            "post_processing": post_s,
            "total": total_s,
        },
        "command": (f"sim/ka3-ideal-multiplier-noise/run.sh --case {args.case}"
                    + (f" --from-record {args.from_record}" if replayed else "")
                    + (f" --averages {averages}" if averages != DEFAULT_AVERAGES else "")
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
            "note": ("no simulator ran: band powers and gains are re-read from the source "
                     "record and only the evaluation is repeated"),
            "source_independent_averages": replayed["protocol"]["independent_averages"],
            "windows_kept_per_leg": averages,
            "source_pass": replayed["pass"],
            "source_failures": replayed.get("failures", []),
        }
    # The default record name carries whatever departs from the protocol run.
    suffix = f"v4-{args.case}"
    if replayed:
        suffix += "-replay"
    if averages != DEFAULT_AVERAGES:
        suffix += f"-avg{averages}"
    if noise_step_ps != NOISE_STEP_DEFAULT_PS:
        suffix += f"-ts{noise_step_ps:g}ps"
    path = runner.save_bench_record(HERE, args.record, record, suffix=suffix)
    headline = (f"KA3 ({args.case}, {averages} averages, noise step "
                f"{noise_step_ps:g} ps) expected SSB NF "
                f"{headline_leg['expected_ssb_db']:.4f} dB, {figure} put forward "
                f"{headline_leg['nf_under_test_db']:.4f} dB "
                f"(SSB {headline_leg['nf_ssb_db']:.4f}, DSB {headline_leg['nf_dsb_db']:.4f}; "
                f"1-sigma {headline_leg['sigma_1sigma_db']:.4f} dB)")
    return runner.bench_report(headline, path, failures)


if __name__ == "__main__":
    sys.exit(main())
