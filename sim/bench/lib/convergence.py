"""Settling / convergence gate (bench mechanic M4) -- written here.

Record 0002 (spec/decision-records/0002-shared-bench-mechanics.md, M4)
decides this mechanic is written here, not stamped: upstream's
``convergence_failures`` is structurally the model (a list of named
failure strings, empty when clean -- that structure is cited, not copied),
but its thresholds are the Ka-band study's methodology-qualification
limits, and a stamp whose load-bearing numbers are locally edited is not
a stamp. The numbers below are this repo's protocol numbers, fixed by
``spec/target-spec.md`` "Measurement protocol"; changing them is a spec
change, not a bench tweak.

M7 (the statistical error of a Welch noise-figure estimate) is written
here for the same reason (record 0002, M7): upstream's ``nf_interval`` is a
Student-t 95 % interval sized for an 8-seed regime, while this repo's B-NF
protocol names a different estimator and quantity -- >= 256 independent
averages with a 1-sigma statistical error <= 0.3 dB. :func:`welch_sigma_db`
is that 1-sigma estimator; :func:`stat_failures` is its gate.

A noise figure is a random estimate, so its own following-window and
step-halving deltas are statistical: two estimates of 0.09 dB 1-sigma differ
by ~0.13 dB without anything being wrong. The M4 gate's fixed 0.1 dB bound
stays on every deterministic figure (the conversion gains a noise figure is
normalised by); the random figures use :func:`stat_delta_failures`, the same
comparison against the stated sigma multiple of their own statistical error.
"""

from __future__ import annotations

import math

FOLLOWING_WINDOW_MAX_DB = 0.1
"""The same analysis on the following window must reproduce every reported
figure to better than this (protocol "Settling"), else the settling discard
is lengthened and the run repeated."""

STEP_HALVING_MAX_DB = 0.1
"""Halving the time step (12.5 ps -> 6.25 ps) must move a reported figure
by less than this before the result is reported (protocol "Time-step
convergence")."""


def convergence_failures(following_window_db, step_halving_db=None,
                         name="figure"):
    """Named convergence failures for one reported figure; [] when clean.

    ``following_window_db`` is |window - following window| in dB for the
    figure; ``step_halving_db`` is |step - step/2| in dB (``None`` when the
    halved-step run has not been made -- the caller then only learns about
    the following-window leg, and a reported result still needs both).
    """
    out = []
    if (following_window_db is None or not math.isfinite(following_window_db)
            or following_window_db < 0):
        out.append(f"{name}: following-window delta missing, non-finite or negative")
    elif following_window_db >= FOLLOWING_WINDOW_MAX_DB:
        out.append(
            f"{name}: following-window delta {following_window_db:.4f} dB "
            f">= {FOLLOWING_WINDOW_MAX_DB} dB: lengthen the settling discard "
            "and repeat the run")
    if step_halving_db is not None:
        if not math.isfinite(step_halving_db) or step_halving_db < 0:
            out.append(f"{name}: step-halving delta non-finite or negative")
        elif step_halving_db >= STEP_HALVING_MAX_DB:
            out.append(
                f"{name}: step-halving delta {step_halving_db:.4f} dB "
                f">= {STEP_HALVING_MAX_DB} dB: fix the bench, do not proceed "
                "(V3 stop condition)")
    return out


MIN_INDEPENDENT_AVERAGES = 256
"""Independent Welch averages a reported B-NF figure needs (protocol B-NF,
"">= 256 independent averages""). Overlapping windows of one record are
correlated: they are not independent averages and are not counted."""

STAT_ERROR_MAX_DB = 0.3
"""Largest 1-sigma statistical error a reported B-NF figure may carry
(protocol B-NF, ""<= 0.3 dB 1-sigma""). Unlike the M4 bounds this one is an
inclusive bound: exactly 0.3 dB passes."""

STAT_DELTA_SIGMAS = 3.0
"""How many standard deviations of their own difference two statistical
estimates of one figure may differ by across the following window or on
step halving before that difference is not statistical scatter."""

TEN_LOG10_E = 10.0 / math.log(10.0)


def welch_sigma_db(band_powers, n_independent=None):
    """1-sigma statistical error, in dB, of the mean of Welch band powers.

    ``band_powers`` are the per-window in-band noise powers (W) of one
    Welch estimate; their mean is the band power the figure is computed
    from. With ``s`` the sample standard deviation of the powers and ``n``
    the independent count, the standard error of the mean is ``s / sqrt(n)``
    and the 1-sigma error in dB is ``10 log10(e) * s / (mean * sqrt(n))``
    (the first-order, small-relative-error form every NF error budget uses).

    ``n_independent`` defaults to every window: non-overlapping windows of a
    noise record are independent, so that is the count a bench that does not
    overlap its windows passes. A bench that overlaps them must pass the
    count that is independent, which cannot exceed the number of windows.
    """
    values = [float(v) for v in band_powers]
    n_windows = len(values)
    if n_independent is None:
        n_independent = n_windows
    if not (isinstance(n_independent, int) and 2 <= n_independent <= n_windows):
        raise ValueError(
            f"need 2..{n_windows} independent averages, got {n_independent!r}")
    if not all(math.isfinite(v) and v > 0 for v in values):
        raise ValueError("band powers must be finite and positive")
    mean = math.fsum(values) / n_windows
    spread = math.sqrt(math.fsum((v - mean) ** 2 for v in values) / (n_windows - 1))
    return TEN_LOG10_E * spread / (mean * math.sqrt(n_independent))


def stat_failures(n_independent, sigma_db, name="figure"):
    """Named M7 failures for one statistical figure; [] when clean.

    ``n_independent`` is the number of independent averages behind the
    estimate and ``sigma_db`` its 1-sigma statistical error in dB (``None``
    when it was not computed).
    """
    out = []
    if not (isinstance(n_independent, int) and n_independent >= MIN_INDEPENDENT_AVERAGES):
        out.append(
            f"{name}: {n_independent} independent averages < "
            f"{MIN_INDEPENDENT_AVERAGES}: add independent averages (overlapping "
            "windows do not count)")
    if sigma_db is None or not math.isfinite(sigma_db) or sigma_db < 0:
        out.append(f"{name}: 1-sigma statistical error missing, non-finite or negative")
    elif sigma_db > STAT_ERROR_MAX_DB:
        out.append(
            f"{name}: 1-sigma statistical error {sigma_db:.4g} dB > "
            f"{STAT_ERROR_MAX_DB} dB: add independent averages")
    return out


def stat_delta_failures(delta_db, sigma_delta_db, name="figure"):
    """Named failures for one delta between two statistical estimates.

    ``delta_db`` is |first - second| in dB and ``sigma_delta_db`` the
    1-sigma statistical error of that difference (the root-sum-square of the
    two estimates' errors when they are independent). The delta fails when it
    reaches ``STAT_DELTA_SIGMAS`` times that error: a larger difference is
    not scatter and means the record was not stationary or the estimator is
    defective. A missing delta or a missing, non-positive error also fails:
    a statistical figure is never reported without its error.
    """
    out = []
    if delta_db is None or not math.isfinite(delta_db) or delta_db < 0:
        out.append(f"{name}: statistical delta missing, non-finite or negative")
    if (sigma_delta_db is None or not math.isfinite(sigma_delta_db)
            or sigma_delta_db <= 0):
        out.append(f"{name}: statistical error of the delta missing or not positive")
    if not out and delta_db >= STAT_DELTA_SIGMAS * sigma_delta_db:
        out.append(
            f"{name}: delta {delta_db:.4f} dB >= {STAT_DELTA_SIGMAS:g} x "
            f"{sigma_delta_db:.4f} dB statistical error: not scatter -- "
            "lengthen the settling discard or fix the estimator")
    return out
