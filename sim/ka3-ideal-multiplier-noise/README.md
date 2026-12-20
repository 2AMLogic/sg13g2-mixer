# ka3-ideal-multiplier-noise

Known-answer bench, spec check 3 (validation step V4): validates the **B-NF
measurement method** against the ideal behavioural multiplier
(`v_if = k * v_rf * v_lo`) fed from a 290 K 50 Ω source, before the bench
touches transistor-level design. It is the primary measurement-feasibility
gate for row R6 (`spec/target-spec.md`, "B-NF" and "Known-answer validation"
case 3).

**Scope:** this bench validates B-NF's measurement method only (explicit
transient-noise injection, Welch band power, statistical error, SSB/DSB noise
factors at 290 K). It uses behavioural elements only (no semiconductor
models, no PDK), single corner, and makes no transistor-level claim and no
tier award. It is not an R6 result.

**B-NF shortfall.** The pinned ngspice 46 source changes power over a transient.
The lossless and added-noise cases both require a calibrated 290 K RF source.
The proposed decision records the V4 stop and the evidence required to resume.
[Decision record 0005](../../spec/decision-records/0005-b-nf-source-calibration.md)

## Circuit, conventions and independent closed-form reference

- **RF port:** one 50 Ω Thevenin source at 290 K: an explicit transient-noise
  voltage source (`vnois … TRNOISE(NA TS)`) in series with `rs = 50 Ω`, open
  circuit at the ideal multiplier's input. The source is broadband, so its
  noise around the wanted band (bin `16000`, 2.44140625 GHz) and around the
  image band (bin `15872`, f_LO − f_IF = 2.421875 GHz) both convert to the
  IF: that folding *is* the SSB definition (R6: "image-frequency port
  terminated by the same 50 Ω source at 290 K").
- **TRNOISE calibration:** ngspice interpolates Gaussian values of rms `NA`
  linearly between knots `TS` apart (a first-order hold), a one-sided PSD of
  `2 NA² TS sinc⁴(π f TS)` V²/Hz and a total power `(2/3) NA²`. The bench sets
  `NA = sqrt(2 k_B T R / TS)`, i.e. `4 k_B T R` at low frequency, and records
  the `sinc⁴` response at the wanted, image and IF frequencies. Measured on ngspice-46 at
  `TS = 100 ps` (16 windows, source node only): 8.02e-19 V²/Hz in 10–100 MHz
  (`4 k_B T R` = 8.01e-19) and 0.6708 of that at 2.39–2.49 GHz, where
  `sinc⁴` gives 0.6705 (`sinc²` would give 0.819).
- **LO:** ideal sinusoid, 0.2236 V peak (row-R3 per-side equivalent) at
  f_LO = 2.431640625 GHz (bin `15936`).
- **DUT:** ideal multiplier `v(if) = k · V(rw) · V(lo)`, k = 1.0, into the R9
  load (1 kΩ ∥ 2 pF, single-ended). The load is noiseless: an ideal voltage
  source has no load-noise contribution.
- **Conversion gains** `G_w`, `G_i` (wanted and image band to the IF load,
  power gain over RF available power) are measured in two noise-free coherent
  legs (tone at bin `16000`, tone at bin `15872`) with the M1 two-half
  agreement (< 0.05 dB) and the M4 following-window / step-halving gates
  (< 0.1 dB). The closed form is `4 R (k A_LO / 2)² / R_L` on both bands.
- **Delivered IF noise:** the IF record of each leg is cut into
  `--averages` non-overlapping protocol windows (6.5536 µs); each window is a
  periodic-Hann one-sided PSD (`psd.one_sided_psd`, M3) with its own Parseval
  check and band integration (`psd.band_power`) over f_IF ± 1 MHz. The band
  power in V² across the 1 kΩ load is delivered power in W. The reported
  `N_out` is the mean of the per-window band powers: a measured total, never
  a sum of expected parts. Its accounted parts (`source_wanted`,
  `source_image`, `dut`, `load`) apportion that total by the stated
  injection; they label it and do not change the figure.
- **Noise factors** are the stamped M6 `ssb_noise_factor` / `dsb_noise_factor`
  with `t0 = 290.0` at every call (row R6; the stamp's default is upstream's
  300.15 K).
- **Case A** requires equal-sideband `F_SSB = 2` (3.0103 dB) and
  `F_DSB = 1` (0 dB) at every source step.
- **Case B** adds a generator of known voltage PSD in series with the IF
  source. Its nominal density is `S_add = R_LOAD · k_B · 290 · G_ideal`.
  The independent 290 K target uses `P = k_B · 290 · B` and
  `N = P (G_w + G_i) + S_add B / R_LOAD`. Then `F_SSB = N / (P G_w)`
  and `F_DSB = N / (P (G_w + G_i))`. At the ideal gain these give 4.7712
  and 1.7609 dB. The first-order-hold prediction appears separately in
  each measured leg as `source_prediction_ssb_db` and `source_prediction_dsb_db`.

## Statistics and gates

- **M7** (`convergence.welch_sigma_db`, `stat_failures`): the 1-σ statistical
  error of the band-power mean is `10 log10(e) · s / (mean · √n)` with `s` the
  sample standard deviation of the `n` independent window powers. A reported
  figure needs `n ≥ 256` independent averages and `σ ≤ 0.3 dB`. The bench
  counts disjoint windows. Interpreting that count as independent averages
  requires a stationary source. The reported σ near 0.1 dB describes scatter
  under that assumption and omits the source drift examined below.
- **Known-answer and source calibration gates.** Each nominal SSB and DSB
  measurement must be within `min(1σ, 0.3 dB)` of its 290 K target.
  Attenuation from the source hold at either input sideband must also fit
  within that error budget. A source outside it produces diagnostic evidence.
- **Bias guard:** the two legs are independent noise records. If both miss
  the answer by more than 2σ *on the same side*, the failed record also
  flags suspected systematic bias.
- **NF convergence.** Step halving and the following-window comparison
  must each move NF by **< 0.1 dB**. After each simulator run's settling
  discard, the first half of the window powers contributes to w1 and
  the next equal interval contributes to w2. Pooling these intervals across
  runs keeps both estimates aligned to the restart. An unpaired final
  window contributes to the nominal mean only. Each interval uses the
  conversion gains from its corresponding tone window. SSB normalises by
  the wanted gain and DSB by the sum of wanted and image gains. Each NF
  must pass the settling and step-halving limits and the comparison with
  three times the statistical uncertainty of the difference.
- **Negative controls.** Each must exit 1 and record the gate that rejected it.
  - `image-dropped` — accounting: the image band's accounted share is removed
    from the measured output noise before the SSB factor is formed (image
    noise folding omitted from `N_out`). The honest figure is 3.01 dB; the
    figure put forward is 0 dB.
  - `dsb-as-ssb` — accounting: the DSB figure is put forward as the SSB answer.
  - `--averages 64` — statistics: a quarter of the protocol minimum, which
    must fail the M7 count gate whatever the figures read.

Replay uses the saved band powers and tone amplitudes, recomputes gain
and NF gates, and retains Parseval failures for the windows being graded.
Both accounting controls require a passing nominal measurement to isolate
their injected defect. Their verdict includes the honest SSB and DSB checks
and the same-sign bias guard.

`--from-record` records the source verdict and the number of retained
windows. With `--averages N` it uses the first N powers per leg to recompute
the means, statistical errors and NF deltas. Indexed Parseval failures
outside that prefix remain part of the source verdict. New records store
the window counts per simulator run. Older records used 64-window runs
with any remainder in the last run, so replay can recover the boundaries
and truncate the last retained run if needed. The source stores per-window
powers and a full-run mean spectrum. For a subset, its mean PSD, Parseval
ratio range and maximum grid error are unavailable and appear as `null`.
The replay records the source and retained sample counts separately.

## The noise-source step and runtime

`--noise-step PS` is the TRNOISE knot spacing `TS`, a whole multiple of the
12.5 ps protocol time step, held fixed when the time step is halved (the
stimulus does not change with the discretisation). The hold response predicts the following diagnostic
figures for a lossless mixer:

| `TS` | `sinc⁴(π f TS)` at 2.44 GHz | predicted SSB NF / DSB NF | cost per case (256 averages, two legs, four 64-window runs per leg) |
|---|---|---|---|
| 12.5 ps (default, the protocol step) | 0.9939 (−0.027 dB) | 2.984 dB / −0.026 dB | ≈ 1.8 h (projected from 4-average probes: 53 + 53 min) |
| 100 ps | 0.6702 (−1.74 dB) | 1.287 dB / −1.724 dB | ≈ 40 min (measured: 2386 s and 2417 s) |

The predicted hold loss is below 0.03 dB at both RF sidebands at the default
step. The finer step costs more because ngspice restarts its integration at
every knot (about five internal steps per 12.5 ps). **The original NF measurements below were recorded at
`--noise-step 100`** to bound the session's compute; the record's `command`
and `protocol.noise_step_ps` say so. At that step the `sinc⁴` term is not a
small correction (1.74 dB), so those runs characterise an underpowered
source. A default-step run is the same
command without the option.

Other facts measured on the way:

- ngspice-46 `trnoise` is **not seed-reproducible**: `setseed N` and
  `set rndseed=N` in the control block were both tried and two runs differ
  from the first sample on. Every record is therefore an independent
  realization and the record says `"seed": "none"`.
- Each noise leg is `--averages` × 6.5536 µs of simulated time, simulated as
  consecutive runs of at most 64 windows (four runs for 256 averages), each
  after the 3.2768 µs settling discard. One run cannot be longer: a 256-window
  6.25 ps linearized record is exactly 2³¹ bytes and ngspice-46 stops with
  "memory required … is more than memory available … Setting the output
  memory is not possible". Each run's record is written by `linearize` as a
  binary raw file (537 MB at 12.5 ps, 1.07 GB at 6.25 ps), read back with
  numpy and deleted; the deck keeps the shared runner's `tran`/`linearize`
  recipe and the samples stay on the 12.5 ps / 6.25 ps grids. The merged
  Welch average uses all disjoint windows from these runs.

## Cold start (from a clean checkout)

No PDK needed (behavioural deck). Build the pinned ngspice 46
(`sim/toolchain.json`) worktree-locally as documented in
`sim/smoke-hbt/README.md` step 2, then run:

```bash
# Case A: lossless 290 K source (exits 0 on pass)
NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice" sim/ka3-ideal-multiplier-noise/run.sh

# Case B: added output noise of known PSD (exits 0 on pass)
NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice" sim/ka3-ideal-multiplier-noise/run.sh --case case-b-added-noise

# Negative controls (each exits 1 and writes a failed record); all re-evaluate
# the Case A record, no simulator (seconds)
NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice" sim/ka3-ideal-multiplier-noise/run.sh --case image-dropped --from-record sim/ka3-ideal-multiplier-noise/records/<case-a-record>.json
NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice" sim/ka3-ideal-multiplier-noise/run.sh --case dsb-as-ssb --from-record sim/ka3-ideal-multiplier-noise/records/<case-a-record>.json
NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice" sim/ka3-ideal-multiplier-noise/run.sh --averages 64 --from-record sim/ka3-ideal-multiplier-noise/records/<case-a-record>.json
```

Without `--from-record` the same commands simulate their own record with the
same case names (`--averages 64 --noise-step 100` takes about 12 min).

`run.sh` creates the numpy venv worktree-locally (`sim/bench/mkenv.sh`,
never a host-wide install). The pinned ngspice major (46) is checked before
any simulation runs. Each live invocation creates a fresh `run-*` scratch
directory under `--workdir` (default `.tools/ka3-work/`, gitignored).
Append-only JSON evidence records go in `records/` by default. A non-default
`--averages` or `--noise-step` is part of the record name.

To inspect the 12.5 ps noise deck without running ngspice:
`python3 sim/ka3-ideal-multiplier-noise/bench.py --dump-deck` (optionally
`--case …`, `--averages N`, `--noise-step PS`).

## Recorded runs

The five December 20 evaluations at 01:11 UTC reuse the two 100 ps measurements. All five
exit 1 and write `pass=false`. The table gives the s1 readings in dB.
Each JSON record includes the replay command, the s2 readings and the
separate SSB and DSB settling deltas. For these measurements, the two
deltas agree to four decimal places on each leg.

| Evaluation | SSB measured / target | DSB measured / target | Additional observation | Record |
|---|---:|---:|---|---|
| `case-a-lossless` | 1.5793 / 3.0103 | -1.4310 / 0.0000 | Following-window deltas of 0.4306 dB (s1) and 0.2806 dB (s2) both fail. | [Replay](records/2026-12-20T011131245827Z-v4-case-a-lossless-replay-ts100ps.json) |
| `case-b-added-noise` | 3.8191 / 4.7712 | 0.8088 / 1.7609 | Step halving fails at 0.1656 dB. Following-window deltas of 0.0772 dB (s1) and 0.0531 dB (s2) pass. | [Replay](records/2026-12-20T011131377349Z-v4-case-b-added-noise-replay-ts100ps.json) |
| `image-dropped` | 1.5793 / 3.0103 | -1.4310 / 0.0000 | Dropping image noise puts −1.4452 dB forward. The nominal measurement already fails. | [Replay](records/2026-12-20T011131541105Z-v4-image-dropped-replay-ts100ps.json) |
| `dsb-as-ssb` | 1.5793 / 3.0103 | -1.4310 / 0.0000 | Substituting DSB puts −1.4310 dB forward. The nominal measurement already fails. | [Replay](records/2026-12-20T011131706730Z-v4-dsb-as-ssb-replay-ts100ps.json) |
| `case-a-lossless --averages 64` | 1.8029 / 3.0103 | -1.2074 / 0.0000 | Both legs fail the 256-average minimum. Each retains the first simulator run. | [Replay](records/2026-12-20T011131836069Z-v4-case-a-lossless-replay-avg64-ts100ps.json) |

At 256 windows the s1 standard error is 0.1033 dB for Case A and 0.0998 dB
for Case B. Against the hold prediction, Case A reads about 0.28 dB high
on average. A 16-window wideband probe agreed with that prediction to
+1.9 % ± 1.2 % over 1–100 MHz. The source calibration diagnostic below
measures both nodes during the same realization.

### Historical measurements and evaluations

The measurements took 2386 s for Case A and 2417 s for Case B. The records
below retain the targets, exit codes and gate decisions of the original
evaluation, in which Case B's replay passed against a step-dependent target.
The five records from 00:36 UTC on December 20 used the fixed 290 K targets
with a 3σ known-answer interval and compared halves of each whole leg for
settling. The 00:57 UTC replays used restart-aligned intervals and the
1σ known-answer gate, but used w1 gains for both intervals. The 01:11 UTC
evaluations use the measured gains from each tone window.

| Case | Invocation (`NGSPICE=<pinned ngspice-46> sim/ka3-ideal-multiplier-noise/`) | Exit / `pass` | Independent averages | SSB NF meas / expected (dB) | DSB NF meas / expected (dB) | 1-σ (dB) | Gate result | Wall clock (s) | Evidence record |
|---|---|---|---|---|---|---|---|---|---|
| `case-a-lossless` (measured) | `run.sh --case case-a-lossless --noise-step 100` | `1` / `false` | 256 | 1.5793 / 2.1484 | -1.4310 / -0.8619 | 0.1033 | FAIL: s1 SSB known answer: put forward 1.5793 dB vs expected 2.1484 dB, error -0.5691 dB >= tolerance 0.3000 dB; s2 SSB known answer: put forward 1.5474 dB vs expected 2.1484 dB, error -0.6010 dB >= tolerance 0.3000 dB | 2386 (noise s1 872 s, s2 1461 s; gains 33 s) | [2026-12-19T233141209106Z-v4-case-a-lossless-ts100ps.json](records/2026-12-19T233141209106Z-v4-case-a-lossless-ts100ps.json) |
| `case-a-lossless` (re-evaluated, sinc^4 oracle) | `run.sh --case case-a-lossless --from-record records/2026-12-19T233141209106Z-v4-case-a-lossless-ts100ps.json` | `1` / `false` | 256 | 1.5793 / 1.2865 | -1.4310 / -1.7238 | 0.1033 | FAIL: bias guard: both legs miss the known answer on the same side by more than 2 sigma (2.83 and 2.54): a systematic bias of +0.2768 dB is suspected, not scatter | none (re-evaluated from `2026-12-19T233141209106Z-v4-case-a-lossless-ts100ps.json`) | [2026-12-19T233931090447Z-v4-case-a-lossless-replay-ts100ps.json](records/2026-12-19T233931090447Z-v4-case-a-lossless-replay-ts100ps.json) |
| `case-b-added-noise` (measured) | `run.sh --case case-b-added-noise --noise-step 100` | `1` / `false` | 256 | 3.8191 / 4.2160 | 0.8088 / 1.2057 | 0.0998 | FAIL: s1 SSB known answer: put forward 3.8191 dB vs expected 4.2160 dB, error -0.3969 dB >= tolerance 0.2993 dB | 2417 (noise s1 869 s, s2 1487 s; gains 33 s) | [2026-12-20T001157867098Z-v4-case-b-added-noise-ts100ps.json](records/2026-12-20T001157867098Z-v4-case-b-added-noise-ts100ps.json) |
| `case-b-added-noise` (re-evaluated) | `run.sh --case case-b-added-noise --from-record records/2026-12-20T001157867098Z-v4-case-b-added-noise-ts100ps.json` | `0` / `true` | 256 | 3.8191 / 3.7010 | 0.8088 / 0.6907 | 0.0998 | pass | none (re-evaluated from `2026-12-20T001157867098Z-v4-case-b-added-noise-ts100ps.json`) | [2026-12-20T001333342909Z-v4-case-b-added-noise-replay-ts100ps.json](records/2026-12-20T001333342909Z-v4-case-b-added-noise-replay-ts100ps.json) |
| `image-dropped` | `run.sh --case image-dropped --from-record records/2026-12-19T233141209106Z-v4-case-a-lossless-ts100ps.json` | `1` / `false` | 256 | 1.5793 / 1.2865 | -1.4310 / -1.7238 | 0.1033 | FAIL: s1 SSB known answer: put forward -1.4452 dB vs expected 1.2865 dB, error -2.7317 dB >= tolerance 0.3000 dB; s2 SSB known answer: put forward -1.4771 dB vs expected 1.2865 dB, error -2.7636 dB >= tolerance 0.3000 dB | none (re-evaluated from `2026-12-19T233141209106Z-v4-case-a-lossless-ts100ps.json`) | [2026-12-19T233931193812Z-v4-image-dropped-replay-ts100ps.json](records/2026-12-19T233931193812Z-v4-image-dropped-replay-ts100ps.json) |
| `dsb-as-ssb` | `run.sh --case dsb-as-ssb --from-record records/2026-12-19T233141209106Z-v4-case-a-lossless-ts100ps.json` | `1` / `false` | 256 | 1.5793 / 1.2865 | -1.4310 / -1.7238 | 0.1033 | FAIL: s1 DSB known answer: put forward -1.4310 dB vs expected 1.2865 dB, error -2.7175 dB >= tolerance 0.3000 dB; s2 DSB known answer: put forward -1.4629 dB vs expected 1.2865 dB, error -2.7494 dB >= tolerance 0.3000 dB | none (re-evaluated from `2026-12-19T233141209106Z-v4-case-a-lossless-ts100ps.json`) | [2026-12-19T233931300559Z-v4-dsb-as-ssb-replay-ts100ps.json](records/2026-12-19T233931300559Z-v4-dsb-as-ssb-replay-ts100ps.json) |
| `case-a-lossless --averages 64` | `run.sh --averages 64 --from-record records/2026-12-19T233141209106Z-v4-case-a-lossless-ts100ps.json` | `1` / `false` | 64 | 1.8029 / 1.2865 | -1.2074 / -1.7238 | 0.2091 | FAIL: s1 band power: 64 independent averages < 256: add independent averages (overlapping windows do not count); s1 SSB known answer: put forward 1.8029 dB vs expected 1.2865 dB, error +0.5164 dB >= tolerance 0.3000 dB; s2 band power: 64 independent averages < 256: add independent averages (overlapping windows do not count) | none (re-evaluated from `2026-12-19T233141209106Z-v4-case-a-lossless-ts100ps.json`) | [2026-12-19T233931423731Z-v4-case-a-lossless-replay-avg64-ts100ps.json](records/2026-12-19T233931423731Z-v4-case-a-lossless-replay-avg64-ts100ps.json) |

## Source calibration diagnostic

The diagnostic saves the RF input `v(rw)` and the delivered IF output `v(if)` from one
uninterrupted lossless transient. It uses ngspice’s `set interp` to store the two voltages
on the requested output grid during integration, then checks the linearized sample count
and spacing. It measures the RF knot mean-square before windowing, the Hann PSD at the
wanted and image bands, and the IF PSD over both 1–100 MHz and the check-3 band. The
records also give the IF-band power obtained by multiplying the observed RF samples by the
ideal LO. Each diagnostic record describes one integration step and includes the number of
samples, the deck digest, ENBW, Parseval and runtime.

For knot interval `TS` equal to an integer number of uniform output steps `dt`, the
sampled triangular hold has amplitude response `[sinc(f TS) / sinc(f dt)]²`, with `sinc(x)
= sin(πx)/(πx)`. The diagnostic averages its squared magnitude over the actual frequency
bins. At one sample per knot the expected discrete source PSD is flat. The nominal 290 K
targets in the NF bench use the independent physical reference.

The calibration exit status tests the RF power change between halves against the larger of
0.1 dB and five standard deviations under the independent Gaussian knot model. It also
checks the mean PSD across the 200 MHz RF neighbourhood against its predicted level with
the same dB floor and a five-standard-error allowance, compares the observed and
reconstructed IF band powers to 0.1 dB, and records Parseval failures. These are source
diagnostics. The 256-window NF, statistical-error and convergence gates remain in the
nominal bench.

After the cold-start setup, run the three captures separately. Each invocation writes a
new record and exits 1 on a calibration failure. Quiet traces retain their measured
zero powers and Parseval failures in the record, with `null` for undefined dB ratios
and Welch uncertainty.

```bash
export NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice"
sim/bench/mkenv.sh
probe=sim/ka3-ideal-multiplier-noise/source_calibration.py
.tools/bench-venv/bin/python "$probe" --noise-step 12.5 --leg s1 --windows 32
.tools/bench-venv/bin/python "$probe" --noise-step 100 --leg s1 --windows 64
.tools/bench-venv/bin/python "$probe" --noise-step 12.5 --leg s2 --windows 32
```

An independent source-level probe prints the mean-square of the unit-amplitude variates
consumed by the pinned `TRNOISE` implementation. It consumes 256 contiguous protocol
window lengths after the settling discard and prints one mean per 32 windows. It requires
the configured, checksum-verified ngspice 46 source tree from the cold start. On Linux
with GCC or Clang and GNU ld, build and run it from the repository root.

```bash
src=.tools/src/ngspice-46/src
cc -std=gnu11 -O2 -DHAVE_CONFIG_H -ffunction-sections -fdata-sections \
  -I"$src/include" sim/ka3-ideal-multiplier-noise/source_moments.c \
  "$src/frontend/trannoise/wallace.c" "$src/maths/misc/randnumb.c" \
  "$src/misc/alloc.c" -Wl,--gc-sections -lm -o .tools/source_moments
.tools/source_moments
```
