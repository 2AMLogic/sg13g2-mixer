"""SSB/DSB noise-factor definitions and closed-form known answers (bench mechanic M6).

Stamped copy, taken verbatim from `2AMLogic/sg13g2-sat-rx`
@ 6e5ebaf57ee8ec2288f5bd3048fbfee9b7d41947,
`sim/mixer-nf-method/nfmethod.py`, symbols: [NoiseBudget, _validate_budget,
n_out_at_t0, ssb_noise_factor, dsb_noise_factor, db,
attenuator_ideal_mixer_f_ssb, y_factor_f_ssb].

Upstream licence: Apache-2.0 (its LICENSE at that commit); this repo is
Apache-2.0. Recorded in `reuse.lock.json` (schema 2, entry per dest).
`local_edits: none` -- an improvement belongs upstream or in a local
wrapper, never patched here. Contract: spec/decision-records/0002 (M6);
the shared constants/exceptions it references arrive via the header
import below, which is part of the dest the lock hashes, not an edit.
`T0_K` is upstream's 300.15 K; this repo's R6 reference is 290 K, so the
B-NF call sites pass `t0=290.0` explicitly (the default is never taken).
No numpy.
"""
from __future__ import annotations

import dataclasses
import math
from typing import Mapping

from .nfcommon import ImageAccountingError, K_B, MethodError, NormalizationError, T0_K

@dataclasses.dataclass
class NoiseBudget:
    """Delivered IF noise in bandwidth ``bandwidth_hz`` and its declared parts.

    ``gain_wanted``/``gain_image``: available-power gain (linear) from the
    wanted / image RF sideband to the IF load. ``gain_image`` must be declared
    (0.0 for an image-rejecting front end); ``None`` is an omission and is
    rejected. ``contributions``: W in band, keys ``source_wanted``,
    ``source_image``, ``dut``, ``load`` (others allowed). ``t_source_*_k``: the
    physical temperatures of the source termination in each sideband during
    the run; the estimator re-references them to T0.
    """

    bandwidth_hz: float
    gain_wanted: float
    gain_image: float | None
    n_out_w: float
    contributions: Mapping[str, float]
    t_source_wanted_k: float = T0_K
    t_source_image_k: float = T0_K
    accounting_rtol: float = 1e-3

def _validate_budget(b: NoiseBudget) -> None:
    if not (b.bandwidth_hz > 0 and math.isfinite(b.bandwidth_hz)):
        raise NormalizationError("bandwidth must be positive and finite")
    if not (b.gain_wanted > 0):
        raise MethodError("wanted-sideband gain must be positive")
    if b.gain_image is None:
        raise ImageAccountingError(
            "image-sideband gain not declared: SSB F needs the image term "
            "(declare 0.0 explicitly for an image-rejecting front end)")
    if b.gain_image < 0:
        raise ImageAccountingError("image-sideband gain must be >= 0")
    for key in ("source_wanted", "dut", "load"):
        if key not in b.contributions:
            raise MethodError(f"noise contribution {key!r} not accounted")
    if b.gain_image > 0 and "source_image" not in b.contributions:
        raise ImageAccountingError(
            "image sideband has gain but its source-noise contribution is missing")
    total = float(sum(b.contributions.values()))
    if not math.isclose(total, b.n_out_w, rel_tol=b.accounting_rtol):
        raise MethodError(
            f"contributions sum {total:.6g} W != measured N_out {b.n_out_w:.6g} W")

def n_out_at_t0(b: NoiseBudget, t0: float = T0_K) -> float:
    """N_out re-referenced to a source termination at T0 in both sidebands."""
    _validate_budget(b)
    kb = K_B * b.bandwidth_hz
    return (b.n_out_w
            - kb * (b.t_source_wanted_k - t0) * b.gain_wanted
            - kb * (b.t_source_image_k - t0) * b.gain_image)

def ssb_noise_factor(b: NoiseBudget, t0: float = T0_K) -> float:
    """IEEE SSB noise factor (wanted-sideband gain, image noise included)."""
    return n_out_at_t0(b, t0) / (K_B * t0 * b.bandwidth_hz * b.gain_wanted)

def dsb_noise_factor(b: NoiseBudget, t0: float = T0_K) -> float:
    """DSB noise factor (signal in both sidebands). Reported only beside, and
    labelled as, DSB; never substituted for the SSB figure."""
    return n_out_at_t0(b, t0) / (K_B * t0 * b.bandwidth_hz * (b.gain_wanted + b.gain_image))

def db(x: float) -> float:
    return 10.0 * math.log10(x)

def attenuator_ideal_mixer_f_ssb(loss: float, t_att_k: float, gain_wanted: float,
                                 gain_image: float, t0: float = T0_K) -> float:
    """Known answer: matched attenuator (loss L >= 1, physical temperature
    T_att) ahead of a noiseless mixer with sideband gains G_w, G_i; source at T0.

    F_SSB = (1 + G_i/G_w) * (1 + (L - 1) T_att / T0)
    (equal sidebands, T_att = T0: F_SSB = 2L, i.e. 3.01 dB + L_dB).
    """
    if loss < 1:
        raise MethodError("attenuator loss must be >= 1")
    return (1.0 + gain_image / gain_wanted) * (1.0 + (loss - 1.0) * t_att_k / t0)

def y_factor_f_ssb(y: float, t_hot_k: float, t_cold_k: float, gain_wanted: float,
                   gain_image: float | None, t0: float = T0_K) -> float:
    """SSB F from a Y-factor whose hot/cold source temperature is applied in
    BOTH sidebands (a broadband termination). The measured equivalent
    temperature is DSB-referred, ``Te = (T_hot - Y T_cold)/(Y - 1)``, and is
    converted to the SSB reference with the declared sideband gain ratio:
    ``F_SSB = (1 + G_i/G_w)(1 + Te/T0)``.
    """
    if gain_image is None:
        raise ImageAccountingError("Y-factor conversion to SSB needs the image gain")
    if not y > 1:
        raise MethodError("Y must exceed 1")
    te = (t_hot_k - y * t_cold_k) / (y - 1.0)
    return (1.0 + gain_image / gain_wanted) * (1.0 + te / t0)
