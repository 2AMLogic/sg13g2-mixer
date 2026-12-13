"""Local fixed-slope / free-slope IIP3 cross-check wrapper (record 0002, M5).

Calls the stamped M5 mechanic (:func:`sim.bench.lib.iip3.fit_iip3`) verbatim
and applies the fixed-slope vs. free-slope comparison described in
``spec/decision-records/0002-shared-bench-mechanics.md`` (M5). Kept separate
from ``iip3.py`` so the stamped copy stays byte-identical to its pinned
upstream master.
"""

from __future__ import annotations

import math

from sim.bench.lib import iip3

DEFAULT_FREE_FIXED_TOL_DB = 1.0
DEFAULT_MAX_POINT_SPREAD_DB = 1.0


def fit_iip3_crosschecked(
    points: list[dict],
    *,
    slope_fund=(0.9, 1.1),
    slope_im3=(2.7, 3.3),
    min_points: int = 3,
    floor_margin_db: float = 10.0,
    compression_db: float = 1.0,
    max_residual_db: float = 0.5,
    free_fixed_tol_db: float = DEFAULT_FREE_FIXED_TOL_DB,
    max_point_spread_db: float | None = DEFAULT_MAX_POINT_SPREAD_DB,
) -> dict:
    """Wrap stamped ``iip3.fit_iip3`` with ideal-slope (fixed) cross-check.

    For each sideband where ``iip3.fit_iip3`` finds a qualifying contiguous
    1:3 region, computes the fixed-slope intercept (mean of
    ``pin + (P_fund - P_im3) / 2`` across the selected interval) and compares
    it against the free-slope line intersection returned by ``iip3.fit_iip3``.
    Rejects any sideband whose fixed-slope and free-slope intercepts disagree
    by more than ``free_fixed_tol_db`` or whose per-point IIP3 spread exceeds
    ``max_point_spread_db``.
    """
    if not (isinstance(free_fixed_tol_db, (int, float))
            and math.isfinite(free_fixed_tol_db) and free_fixed_tol_db > 0):
        raise ValueError(f"free_fixed_tol_db must be positive and finite, got {free_fixed_tol_db!r}")
    if max_point_spread_db is not None and not (
        isinstance(max_point_spread_db, (int, float))
        and math.isfinite(max_point_spread_db) and max_point_spread_db > 0
    ):
        raise ValueError(
            f"max_point_spread_db must be positive and finite or None, got {max_point_spread_db!r}"
        )

    raw = iip3.fit_iip3(
        points,
        slope_fund=slope_fund,
        slope_im3=slope_im3,
        min_points=min_points,
        floor_margin_db=floor_margin_db,
        compression_db=compression_db,
        max_residual_db=max_residual_db,
    )
    if "sidebands" not in raw:
        return dict(raw)

    sidebands = {}
    crosscheck_reasons = {}
    for side in ("low", "high"):
        sb = dict(raw["sidebands"][side])
        if sb.get("status") == "ok":
            per_pt = list(sb["per_point_iip3_dbm"])
            iip3_free = float(sb["iip3_dbm"])
            iip3_fixed = math.fsum(per_pt) / len(per_pt)
            delta = abs(iip3_fixed - iip3_free)
            spread = max(per_pt) - min(per_pt)
            sb["iip3_free_dbm"] = iip3_free
            sb["iip3_fixed_dbm"] = iip3_fixed
            sb["free_fixed_delta_db"] = delta
            sb["point_spread_db"] = spread
            if not (math.isfinite(iip3_free) and math.isfinite(iip3_fixed)):
                why = "non-finite fixed or free IIP3 intercept"
            elif delta > free_fixed_tol_db:
                why = (
                    f"fixed-slope IIP3 ({iip3_fixed:.3f} dBm) and free-slope intersection "
                    f"({iip3_free:.3f} dBm) disagree by {delta:.3f} dB > {free_fixed_tol_db:g} dB"
                )
            elif max_point_spread_db is not None and spread > max_point_spread_db:
                why = (
                    f"per-point IIP3 spread {spread:.3f} dB > {max_point_spread_db:g} dB"
                )
            else:
                why = None
            if why is not None:
                sb.pop("iip3_dbm", None)
                sb["status"] = "IIP3 unavailable"
                sb["reason"] = why
                crosscheck_reasons[side] = why
        sidebands[side] = sb

    bad = [side for side in ("low", "high") if sidebands[side].get("status") != "ok"]
    if bad:
        if raw.get("status") != "ok" and not crosscheck_reasons:
            reason = raw["reason"]
        elif raw.get("status") != "ok":
            extra = "; ".join(f"{side}: {msg}" for side, msg in crosscheck_reasons.items())
            reason = f"{raw['reason']}; {extra}"
        else:
            details = "; ".join(f"{side}: {crosscheck_reasons[side]}" for side in bad)
            reason = (
                f"fixed/free IIP3 cross-check failed for the {', '.join(bad)} "
                f"IM3 sideband(s): {details}"
            )
        return {
            "status": "IIP3 unavailable",
            "reason": reason,
            "sidebands": sidebands,
            "free_fixed_tol_db": free_fixed_tol_db,
            "max_point_spread_limit_db": max_point_spread_db,
        }

    iip3_free = min(sidebands[s]["iip3_free_dbm"] for s in ("low", "high"))
    iip3_fixed = min(sidebands[s]["iip3_fixed_dbm"] for s in ("low", "high"))
    return {
        "status": "ok",
        "iip3_dbm": iip3_free,
        "iip3_free_dbm": iip3_free,
        "iip3_fixed_dbm": iip3_fixed,
        "max_free_fixed_delta_db": max(sidebands[s]["free_fixed_delta_db"] for s in ("low", "high")),
        "max_point_spread_db": max(sidebands[s]["point_spread_db"] for s in ("low", "high")),
        "sideband_spread_db": abs(sidebands["low"]["iip3_dbm"] - sidebands["high"]["iip3_dbm"]),
        "free_fixed_tol_db": free_fixed_tol_db,
        "max_point_spread_limit_db": max_point_spread_db,
        "sidebands": sidebands,
        "convention": raw["convention"],
    }
