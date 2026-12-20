"""Measure TRNOISE calibration at the RF pin and its transfer to IF in one transient.

This diagnostic uses one uninterrupted lossless KA3 deck. It tests the source
before NF normalisation. See README.md for the calibration and exit criteria.
"""
import argparse
import hashlib
import math
import os
import platform
import tempfile
import time
from pathlib import Path

import numpy as np

import bench as ka3
from sim.bench import runner
from sim.bench.lib import convergence, nfcommon, psd


def sampled_hold(f, ts, dt):
    """Power response of linearly interpolated knots sampled TS/dt times per knot."""
    return (np.sinc(f * ts) / np.sinc(f * dt)) ** 4


def analyse(rf, output, dt, ts):
    n, _, _ = ka3.leg_plan(dt, 1)
    stride = round(ts / dt)
    if (rf.shape != output.shape or rf.ndim != 1 or len(rf) % (2 * n) or len(rf) < 2 * n
            or not np.isfinite(rf).all() or not np.isfinite(output).all()):
        raise ValueError("expected equal finite traces spanning two equal sets of whole windows")
    na = ka3.noise_amplitude(ka3.T0_R6, ts, runner.RS_RF)
    thermal = 2 * na ** 2 * ts
    bands = {
        "rf_low": (1e6, 100e6),
        "rf_near_lo": (runner.F_LO - 100e6, runner.F_LO + 100e6),
        "rf_wanted": (runner.F_RF - ka3.BAND_HZ, runner.F_RF + ka3.BAND_HZ),
        "rf_image": (ka3.F_IMAGE - ka3.BAND_HZ, ka3.F_IMAGE + ka3.BAND_HZ),
        "if_wide": (1e6, 100e6),
        "if_bnf": (runner.F_IF - ka3.BAND_HZ, runner.F_IF + ka3.BAND_HZ),
    }
    freqs = np.fft.rfftfreq(n, dt)
    metadata = {}
    for name, (low, high) in bands.items():
        mask = (freqs >= low) & (freqs <= high)
        f = freqs[mask]
        if name.startswith("rf_"):
            density = thermal * sampled_hold(f, ts, dt)
        else:
            density = thermal * (ka3.K_MULT * ka3.A_LO / 2) ** 2 * (
                sampled_hold(runner.F_LO - f, ts, dt) + sampled_hold(runner.F_LO + f, ts, dt))
        metadata[name] = {"limits_hz": [low, high], "bins": len(f),
                          "effective_bandwidth_hz": len(f) / (dt * n),
                          "expected_mean_v2_per_hz": float(np.mean(density))}
    # All three frequencies are coherent. An integer window advance leaves the LO phase intact.
    lo = ka3.K_MULT * ka3.A_LO * np.sin(
        2 * np.pi * runner.F_LO * (runner.DISCARD_S + np.arange(n) * dt))
    rows, failures = [], []
    for index, (x, y) in enumerate(zip(rf.reshape(-1, n), output.reshape(-1, n))):
        row = {"knot_mean_square_over_na2": float(np.mean((x[::stride] / na) ** 2))}
        for node, samples in (("rf", x), ("if", y), ("product", x * lo)):
            _, spectrum, meta = psd.one_sided_psd(samples, 1 / dt, win="hann")
            try:
                row[node + "_parseval"] = psd.check_parseval(samples, spectrum, meta)
            except nfcommon.NormalizationError as exc:
                failures.append(f"{node} window {index} Parseval: {exc}")
            if node == "product":
                power, bandwidth = psd.band_power(freqs, spectrum, meta, *bands["if_bnf"])
                row["product_bnf_v2_per_hz"] = power / bandwidth
            else:
                for name, limits in bands.items():
                    if name.startswith(node + "_"):
                        power, bandwidth = psd.band_power(freqs, spectrum, meta, *limits)
                        row[name + "_v2_per_hz"] = power / bandwidth
        rows.append(row)

    # Under the specified independent Gaussian knot model, var(mean(x**2)/NA**2) = 2/N.
    # The five-sigma comparison tests that model; it is not an NF uncertainty estimate.
    half = len(rows) // 2
    ratios = [row["knot_mean_square_over_na2"] for row in rows]
    first, last = np.mean(ratios[:half]), np.mean(ratios[half:])
    knots = half * (n // stride)
    sigma_delta = convergence.TEN_LOG10_E * math.sqrt(4 / knots)
    delta = None
    if first > 0 and last > 0:
        delta = runner.db10(last / first)
        if abs(delta) >= max(convergence.FOLLOWING_WINDOW_MAX_DB, 5 * sigma_delta):
            failures.append(f"RF knot mean-square changed {delta:+.4f} dB between halves "
                            f"(repeatability {convergence.FOLLOWING_WINDOW_MAX_DB:g} dB, "
                            f"independent-knot null sigma {sigma_delta:.4f} dB)")
    else:
        failures.append("RF knot mean-square is zero in at least one half")
    # A stationary source can also have the wrong absolute level. The broad band
    # samples the RF sidebands and has much lower sampling error than B-NF.
    values = [r["rf_near_lo_v2_per_hz"] for r in rows]
    rf_mean = np.mean(values)
    rf_expected = metadata["rf_near_lo"]["expected_mean_v2_per_hz"]
    rf_error = runner.db10(rf_mean / rf_expected) if rf_mean > 0 else None
    rf_sigma = None
    if all(value > 0 for value in values):
        rf_sigma = convergence.welch_sigma_db(values)
        if abs(rf_error) >= max(convergence.FOLLOWING_WINDOW_MAX_DB, 5 * rf_sigma):
            failures.append(f"RF neighbourhood PSD differs from calibrated prediction by "
                            f"{rf_error:+.4f} dB (nominal sigma {rf_sigma:.4f} dB)")
    else:
        failures.append("RF neighbourhood PSD is zero in at least one window (Welch uncertainty unavailable)")

    if_mean = np.mean([r["if_bnf_v2_per_hz"] for r in rows])
    product_mean = np.mean([r["product_bnf_v2_per_hz"] for r in rows])
    transfer_error = None
    if if_mean > 0 and product_mean > 0:
        transfer_error = runner.db10(if_mean / product_mean)
        if abs(transfer_error) >= convergence.FOLLOWING_WINDOW_MAX_DB:
            failures.append(f"measured IF versus sampled RF times LO: {transfer_error:+.4f} dB")
    else:
        if if_mean == 0:
            failures.append("IF B-NF band PSD is zero")
        if product_mean == 0:
            failures.append("RF-derived IF B-NF band PSD is zero")
    return {
        "rf_near_lo_error_db": rf_error, "rf_near_lo_nominal_sigma_db": rf_sigma,
        "if_vs_sampled_product_db": transfer_error,
        "source_na_v_rms": na, "source_low_frequency_psd_v2_per_hz": thermal,
        "knot_spacing_in_samples": stride, "bands": metadata, "windows": rows,
        "psd": {"window": "periodic Hann", "df_hz": meta["df_hz"],
                "enbw_hz": meta["enbw_hz"], "enbw_bins": meta["enbw_bins"]},
        "knot_power": {"first_half_over_na2": float(first), "last_half_over_na2": float(last),
                       "last_over_first_db": delta, "knots_per_half": knots,
                       "null_sigma_delta_db": sigma_delta},
    }, failures


def make_record(directory, version, wall, ts_ps, leg, windows):
    start = time.monotonic()
    dt, ts = runner.leg_steps()[leg], ka3.check_step(ts_ps)
    n, points, _ = ka3.leg_plan(dt, windows)
    rf, rf_grid = ka3.read_raw(directory / "rf.raw", points, dt, runner.DISCARD_S, vector="v(rw)")
    output, if_grid = ka3.read_raw(directory / "if.raw", points, dt, runner.DISCARD_S)
    measured, failures = analyse(rf, output, dt, ts)
    analysis_s = time.monotonic() - start
    return {
        "schema": 1, "bench": "ka3-ideal-multiplier-noise", "case": "source-calibration",
        "kind": "simulated", "scope": "RF source calibration diagnostic on the lossless KA3 deck",
        "date": runner.record_date(), "toolchain": {"ngspice": version, "numpy": np.__version__,
                                                   "python": platform.python_version()},
        "protocol": {"source_k": ka3.T0_R6, "source_ohm": runner.RS_RF, "noise_step_ps": ts_ps,
                     "timestep_s": dt, "discard_s": runner.DISCARD_S, "windows": windows,
                     "tones_hz": ka3.coherence_tones_hz(), "lo_peak_v": ka3.A_LO,
                     "load_ohm": runner.R_LOAD, "load_f": runner.C_LOAD,
                     "points_per_window": n, "contiguous_samples_per_node": points,
                     "time_grid_max_error_steps": {"rf": rf_grid, "if": if_grid},
                     "deck_sha256": hashlib.sha256((directory / "deck-calibration.cir").read_bytes()).hexdigest()},
        "measured": measured,
        "tolerances": {"repeatability_db": convergence.FOLLOWING_WINDOW_MAX_DB,
                       "source_sigma_multiple": 5, "transfer_db": convergence.FOLLOWING_WINDOW_MAX_DB},
        "wall_clock_s": {"ngspice": wall, "read_and_analysis": analysis_s, "total": wall + analysis_s},
        "reproduce": (f".tools/bench-venv/bin/python sim/ka3-ideal-multiplier-noise/source_calibration.py "
                      f"--noise-step {ts_ps:g} --leg {leg} --windows {windows}"),
        "pass": not failures, "failures": failures,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--noise-step", type=float, choices=(ka3.NOISE_STEP_DEFAULT_PS, 100.0),
                        default=ka3.NOISE_STEP_DEFAULT_PS)
    parser.add_argument("--leg", choices=runner.leg_steps(), default="s1")
    parser.add_argument("--windows", type=int, default=32)
    runner.add_bench_args(parser, os.path.join(ka3.ROOT, ".tools", "ka3-work"))
    args = parser.parse_args()
    if not (2 <= args.windows <= ka3.CHUNK_WINDOWS and args.windows % 2 == 0):
        parser.error(f"--windows must be even and between 2 and {ka3.CHUNK_WINDOWS}")
    ts, dt = ka3.check_step(args.noise_step), runner.leg_steps()[args.leg]
    deck = ka3.noise_deck("case-a-lossless", ts, dt, args.windows, "if.raw", rf_out_name="rf.raw")
    if args.dump_deck:
        print(deck, end="")
        return 0
    version = runner.require_pinned_ngspice(args.ngspice, "KA3 source calibration")
    os.makedirs(args.workdir, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=os.path.abspath(args.workdir), prefix="source-") as tmp:
        _, wall = runner.run_ngspice(args.ngspice, deck, tmp, "calibration")
        record = make_record(Path(tmp), version, wall, args.noise_step, args.leg, args.windows)
    path = runner.save_bench_record(ka3.HERE, args.record, record,
                                    suffix=f"v4-source-calibration-{args.leg}-ts{args.noise_step:g}ps")
    return runner.bench_report("KA3 RF source calibration", path, record["failures"])


if __name__ == "__main__":
    raise SystemExit(main())
