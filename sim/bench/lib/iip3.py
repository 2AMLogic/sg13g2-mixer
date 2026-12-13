"""IM3 / IIP3 slope fit (bench mechanic M5).

Stamped copy, taken verbatim from `2AMLogic/sg13g2-sat-rx`
@ 6e5ebaf57ee8ec2288f5bd3048fbfee9b7d41947,
`sim/mixer-topology-feasibility/mixfeas.py`, symbols: [_finite, _linfit,
fit_iip3].

Upstream licence: Apache-2.0 (its LICENSE at that commit); this repo is
Apache-2.0. Recorded in `reuse.lock.json` (schema 2, entry per dest).
`local_edits: none` -- an improvement belongs upstream or in a local
wrapper (`sim/bench/lib/iip3_crosscheck.py`), never patched here.
Contract: spec/decision-records/0002 (M5).
"""
from __future__ import annotations

import math

def _finite(x) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(x)

def _linfit(xs: list[float], ys: list[float]) -> tuple[float, float, float]:
    """Least squares y = a + s x; returns (a, s, max |residual|)."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    s = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    a = my - s * mx
    res = max(abs(y - (a + s * x)) for x, y in zip(xs, ys))
    return a, s, res

def fit_iip3(points: list[dict], *, slope_fund=(0.9, 1.1), slope_im3=(2.7, 3.3), min_points=3,
             floor_margin_db=10.0, compression_db=1.0, max_residual_db=0.5) -> dict:
    """IIP3 only from a verified 1:3-slope region (spec/porting-plan.md 4.1).

    ``points``: per input power step (per-tone available power ``pin_dbm``):
    p_if1_dbm, p_if2_dbm, p_im3l_dbm, p_im3h_dbm, floor_dbm, status.
    Pairing: the low IM3 sideband (2f1-f2) with the f1 fundamental, the high
    sideband (2f2-f1) with f2. For each sideband the LONGEST contiguous run
    (ties: lowest power) of at least ``min_points`` steps is used in which:
    every step is status ok and finite, IM3 is at least ``floor_margin_db``
    above the extraction floor, the conversion gain is within
    ``compression_db`` of the lowest-power step's gain (below compression),
    and the least-squares slopes are 1 +/- 0.1 (fundamental) and 3 +/- 0.3
    (IM3) with residuals <= ``max_residual_db``. The intercept is the
    intersection of the two fitted lines; the reported (conservative) IIP3 is
    the lower of the two sidebands. Otherwise ``IIP3 unavailable`` with the
    reason -- never a single-point or below-floor extrapolation."""
    pts = sorted(points, key=lambda p: p["pin_dbm"])
    if len(pts) < min_points:
        return {"status": "IIP3 unavailable", "reason": f"only {len(pts)} power step(s); need >= {min_points}"}
    ref_gain = None
    for p in pts:
        if p.get("status") == "ok" and _finite(p.get("p_if1_dbm")):
            ref_gain = p["p_if1_dbm"] - p["pin_dbm"]
            break
    sidebands = {}
    for side, fund_key, im3_key in (("low", "p_if1_dbm", "p_im3l_dbm"), ("high", "p_if2_dbm", "p_im3h_dbm")):
        usable = []
        reasons = {}
        for p in pts:
            why = None
            if p.get("status") != "ok":
                why = f"status {p.get('status')}"
            elif not all(_finite(p.get(k)) for k in (fund_key, im3_key, "floor_dbm")):
                why = "nonfinite/missing value"
            elif p[im3_key] < p["floor_dbm"] + floor_margin_db:
                why = "IM3 below extraction floor + margin"
            elif ref_gain is not None and (p[fund_key] - p["pin_dbm"]) < ref_gain - compression_db:
                why = "compressed"
            usable.append(why is None)
            if why:
                reasons[p["pin_dbm"]] = why
        best = None
        n = len(pts)
        for i in range(n):
            for j in range(i + min_points, n + 1):
                if not all(usable[i:j]):
                    break
                seg = pts[i:j]
                xs = [p["pin_dbm"] for p in seg]
                a1, s1, r1 = _linfit(xs, [p[fund_key] for p in seg])
                a3, s3, r3 = _linfit(xs, [p[im3_key] for p in seg])
                if not (slope_fund[0] <= s1 <= slope_fund[1] and slope_im3[0] <= s3 <= slope_im3[1]):
                    continue
                if max(r1, r3) > max_residual_db:
                    continue
                cand = {"interval_dbm": [xs[0], xs[-1]], "n_points": len(seg), "slope_fund": s1,
                        "slope_im3": s3, "residual_fund_db": r1, "residual_im3_db": r3,
                        "iip3_dbm": (a1 - a3) / (s3 - s1),
                        "per_point_iip3_dbm": [x + (p[fund_key] - p[im3_key]) / 2 for x, p in zip(xs, seg)]}
                if best is None or cand["n_points"] > best["n_points"]:
                    best = cand
        if best is None:
            sidebands[side] = {"status": "IIP3 unavailable",
                               "reason": "no contiguous run of >= %d steps with slopes 1+/-0.1 and 3+/-0.3 "
                                         "above the floor and below compression" % min_points,
                               "excluded_steps": reasons}
        else:
            sidebands[side] = dict(best, status="ok", excluded_steps=reasons)
    ok = [s for s in sidebands.values() if s["status"] == "ok"]
    if len(ok) < 2:
        bad = [k for k, s in sidebands.items() if s["status"] != "ok"]
        return {"status": "IIP3 unavailable", "reason": f"no valid 1:3 region for the {', '.join(bad)} "
                f"IM3 sideband(s)", "sidebands": sidebands}
    return {"status": "ok", "iip3_dbm": min(s["iip3_dbm"] for s in ok), "sidebands": sidebands,
            "convention": "per-tone available input power at the 50 ohm RF port; lower of the two "
                          "sidebands' line intersections"}
