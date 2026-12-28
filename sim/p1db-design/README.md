# p1db-design

**B-P1** ([target-spec.md](../../spec/target-spec.md), "B-P1 — P1dB"): input
P1dB from a single-tone drive sweep. Row **R8** asks for > −10 dBm (fallback
> −15 dBm, stretch > −5 dBm) of available source power. The design sweep
measures compression at one simulated corner.

## Method

The IF reading is the Python DFT at bin 64 over the shared coherent window
(2^19 points at 12.5 ps after 3.2768 µs), converted to SSB power gain in the
R9 load over RF available power. RF is a 50 Ω single-ended source at bin
16 000; on the design the LO is the R3 differential source (0 dBm available
total) at bin 15 936. One procedure (`run_sweep`) serves the known answer and
the design:

1. Read −40 and −46 dBm at both steps. In each window at each step, the
   two gains must differ by < 0.2 dB. `reference.low_drive_deltas_db` records
   all four absolute differences by step and window. `low_drive_delta_db`
   gives the largest. On the design, the full-step first window at −40 dBm
   must also reproduce the same-netlist V5 gain within 0.2 dB (the netlist
   hash is compared first). A failed check stops the sweep before any higher
   drive runs and leaves P1dB unset.
2. Step up by 1 dB from −40 dBm. Compare each window’s gain with its own
   −40 dBm reference. The first 1 dB drop in either window sets the candidate
   bracket. Both windows must cross in that bracket. Interpolate linearly in
   (input dBm, drop dB).
3. Before reporting, check step halving (12.5 → 6.25 ps, < 0.1 dB) at both
   bracket endpoints. Recompute the crossing in each window at each step
   using its own −40 dBm gain. All four must bracket the crossing. The
   interpolated input and IF output powers must each agree to < 0.1 dB
   across adjacent windows and across steps. The record retains the
   candidates and deltas when the comparison fails.

Each leg is gated on M1 (deck FFT against Python DFT, < 0.05 dB) and M4
(following window, < 0.1 dB). The outcome is one of `crossing`,
`not_reached` (both windows stayed below a 1 dB drop through the bound), `reference_failed`,
`gate_failed`, `simulator_failed` or `cap_exceeded`. Only `crossing` carries a P1dB; nothing is
extrapolated. With `--jobs N` the drives run N at a time, so a few drives
past the bracket may be evaluated. A simulator failure or timeout at a higher
drive stays in `stopped_legs` as a diagnostic. The bench reads results in
drive order and sends the bracket endpoints to available workers as soon
as it finds the first crossing, even if higher drives are still running.
Each endpoint’s `model_window_at_bracket` label is `outside` if either
timestep reports an excursion. The drive record retains both steps’ device
readings.

**Pin swing convention:** peak swing = (max − min) / 2 over the analysis
window on the simulator's own time points, for IF_P, IF_N and the
differential IF_P − IF_N.

## Known answer (no PDK)

`y = a1·x + a3·x³` ahead of an ideal multiplier, `a1 = 1`, `a3 = −30`. For
`x = A cos ωt` the fundamental of `y` is `(a1 + 3·a3·A²/4)·A cos ωt`, so the
gain is 1 dB down where `1 + 3·a3·A²/(4·a1) = 10^(−1/20)`:

    A² = 4·a1·(1 − 10^(−1/20)) / (3·|a3|)

The fixture's input is 50 Ω behind the 50 Ω source, so the open-circuit peak
is `2A` and the available power `(2A)² / (8·50)`: **−13.16 dBm**. The
tolerance, fixed in `bench.py` before any run, is **0.1 dB** of input power.
The linear control (`a3 = 0`) must return `not_reached` with no value. Both
must pass before a design leg starts.

## Bounds and wall-clock cap (stated before the first launch)

- Sweep bounds: −10 dBm (known answer), 0 dBm (design).
- **20 minutes per `ngspice -b` leg** (`CAP_MINUTES`; `--cap-minutes`
  overrides it and the record states the value). If a required leg hits its
  cap, the record names it in `stopped_leg` and the bench exits 2.
- For a time-limited batch slot, `--budget-minutes N` bounds simulator time
  across both stages. Each leg gets the smaller of its usual cap and the
  remaining time. The record distinguishes a depleted run budget from a
  per-leg timeout. Post-processing and record publication finish afterward.
- A simulator or readback failure in a required leg exits 1. The record includes every
  completed sibling plus the tag, reason and elapsed seconds of each
  stopped leg. Model validity is unassessed (`inside: null`) when the
  design produced no device readings.

## Cold start

PDK-free stage, with ngspice 46 built as `sim/smoke-hbt/README.md` step 2
documents:

```bash
NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice" sim/p1db-design/run.sh
```

Design stage, with the mixer cold start
([design/README.md](../../design/README.md#cold-start-and-nominal-dc-smoke):
`.tools/pdk` and the pinned OSDI binaries):

```bash
export PDK_ROOT="$PWD/.tools/pdk" NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice"
sim/p1db-design/run.sh --design
```

### On the batch fleet

Submit the two stages as separate Spot jobs from the PR checkout on a host
with the `batch-runner-submit` profile. Use `repo-script-submit.py` from
`2AMLogic/2am` under `infra/aws/`. It archives the current commit. The first job builds
the pinned ngspice, runs the cubic and linear fixtures, and writes their
record. Pass `--known-answer-only` first.

```bash
repo-script-submit.py --source-dir . --script sim/p1db-design/fleet-job.sh \
  --image-profile sim --timeout 3600 --shard "--known-answer-only --jobs 2" \
  --output sim/p1db-design/records --wait-for-capacity 600
```

The design job also installs the pinned PDK and OSDI models. It rechecks
both fixtures before sweeping the mixer.

```bash
repo-script-submit.py --source-dir . --script sim/p1db-design/fleet-job.sh \
  --image-profile sim --timeout 3600 --shard "--jobs 10" \
  --output sim/p1db-design/records --wait-for-capacity 600
```

Each submission collects its JSON under
`repo-script-<group>/s00/files/sim/p1db-design/records/`.

Standard library only. The unit tests under `tests/` need neither a PDK nor a
simulator: `python3 -m unittest discover -s sim/p1db-design/tests -v`.

## Recorded runs

On 2026-12-26, the pinned ngspice 46 run recovered **-13.166 dBm**
for the cubic in the [-14, -13] dBm bracket. Its error against the
-13.158 dBm closed form was -0.009 dB with a 0.100 dB
tolerance. The linear control reached -10 dBm without a crossing. [Run record](records/2026-12-26T011157560943Z-p1db.json)

The typical-corner design run used one simulator process and the default
20-minute per-leg cap. The 22-minute budget for both stages expired
before a design crossing could be established. The record reports
`cap_exceeded` and omits a design P1dB. The first R8 reading remains open
in [#246](https://github.com/2AMLogic/sg13g2-mixer/issues/246).

| RF available (dBm) | Step (ps) | CG (dB) | IF_P peak swing (mV) | IF_N peak swing (mV) | Minimum quad VCE (V, raw grid) | Leg time (s) |
|---:|---:|---:|---:|---:|---:|---:|
| -46 | 12.5 | 6.828 | 132.73 | 132.73 | 0.372 | 158.7 |
| -40 | 12.5 | 6.804 | 140.97 | 140.97 | 0.359 | 181.6 |

At −40 dBm the full-step gain matches the same-netlist V5 reference to

The reference is pinned to `sim/v5-design-cg/records/2026-12-24T114707828947Z-v5.json`,
a passing record of the record-0007 netlist (the external 0.63 V, kept as
`sim/dc-pvt/fixed-vbias-0v63.spice`). The on-chip-bias netlist of
[record 0009](../../spec/decision-records/0009-on-chip-bias.md) has no passing
V5 record at the time of writing, so `v5_reference()` refuses it and the
design sweep does not run on it; the record below is a reading of the
record-0007 netlist.
0.0001 dB. In the first full-step window the −40 and −46 dBm gains differ
by 0.0234 dB. At both drives, the switching quad drops below the HBT model
window’s 0.4 V VCE limit.

`design-m40-s2` stopped after 91.69 s. `design-m46-s2` had no time left to launch.
