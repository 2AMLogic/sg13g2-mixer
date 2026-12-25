# iso-design

**B-ISO** ([target-spec.md](../../spec/target-spec.md)): LO-to-RF (R10),
LO-to-IF (R11) and RF-to-IF (R12) isolation from transient runs. **Simulated.**
The design reading is mismatch-free, at one corner and one frequency point:
no row is claimed met.

## Method

Two runs, each at the 12.5 ps step and its 6.25 ps halving, with the shared
6.5536 µs rectangular window, the following window, and the 3.2768 µs
settling discard. SSB (no image tone).

| Run | LO | RF | Reads |
|---|---|---|---|
| `rfoff` | R3 level (0 dBm available, 100 Ω differential, low side, bin 15 936) | source terminated, silent | LO-to-RF at the RF port, LO-to-IF at the IF port |
| `rfon` | the same | −40 dBm available, bin 16 000 | RF-to-IF at the IF port |

Terminations: 50 Ω single-ended at RF, 2 × 50 Ω at LO, the R9 load
(1 kΩ ∥ 2 pF) across `IF_P` / `IF_N`. Isolation is the available power over
the power of the leaked tone, V²/(2R) with R = 50 Ω at the RF port and 1 kΩ at
the IF port. The LO pairs refer to the **total differential** LO available
power (1 mW); RF-to-IF refers to the RF available power (0.1 µW).

## Numerical-floor criterion (stated before the recorded run)

A leakage tone whose peak amplitude is below **1 nV** (`FLOOR_V`) in *every*
reading (deck FFT and Python DFT, both windows, both steps) is at the
numerical floor. It is recorded with its amplitudes and `isolation_db: null`,
and the relative-dB M1/M4 gates do not apply to it. A tone with any reading at
or above 1 nV is gated like every other tone, so a tone that straddles the
criterion fails. 1 nV is about 170 dB under the LO drive and 130 dB under the
RF drive, far from any R10-R12 target. The V5 record
`2026-12-24T114707828947Z-v5.json` shows the two populations it separates:
0.42 mV for the LO component at the IF output, and 7 to 230 pV, moving about
tenfold between windows and steps, at the RF bin.

## What is gated

- **Known answers** (no PDK): a linear RC network couples each port into the
  others, the two LO sides unequally (equal coupling cancels). All three pairs
  must be within 0.1 dB of the network's nodal solution in every reading.
- **Negative control**: the same readings with the LO available power referred
  into 50 Ω instead of 100 Ω, in the function the design reading uses.
  LO-to-RF and LO-to-IF must fail; RF-to-IF must still pass.
- **No design leg starts** unless both pass.
- **M1 / M4** on every tone above the floor: deck FFT vs DFT < 0.05 dB;
  following window and halved step < 0.1 dB.
- **Design drive checks**: in `rfoff` the RF bin at the RF port is at most
  10⁻⁴ (−80 dB) of the driven `rfon` tone, which is converged in `rfon`;
  converged LO swing at the pins; conversion gain in `rfon`
  above V5's −30 dB floor (a disabled cell would otherwise read as excellent
  isolation).

The design record also carries the netlist hash and V5's per-HBT
model-validity report.

## Wall-clock cap (stated before the first launch)

**20 minutes per `ngspice -b` leg** (`CAP_MINUTES`; `--cap-minutes` overrides
and is recorded). Four known-answer legs and four design legs. A leg that
reaches the cap is killed, a `stopped` record is written, the exit code is 2
and no isolation is reported.

## Cold start (from a clean checkout)

Known answers need only the pinned ngspice 46
([smoke-hbt](../smoke-hbt/README.md#cold-start-from-a-clean-checkout) step 2):

```bash
NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice" sim/iso-design/run.sh
```

The design reading also needs the pinned PDK and OSDI models
([mixer cold start](../../design/README.md#cold-start-and-nominal-dc-smoke)):

```bash
export PDK_ROOT="$PWD/.tools/pdk" NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice"
sim/iso-design/run.sh --design
```

When the following-window gate fails, lengthen the discard and repeat with
`--discard-windows K` (K whole analysis windows instead of 3.2768 µs; the
record states the discard). To inspect a deck without running anything:
`python3 sim/iso-design/bench.py --dump-deck [--design] [--run rfoff|rfon]`,
adding `--discard-windows K` for the retry deck.

Unit tests (no PDK, no simulator):
`python3 -m unittest discover -s sim/iso-design/tests -v`.

## Recorded runs

### Design reading: typ corner, 2026-12-25

[Record](records/2026-12-25T104948911904Z-iso.json), **simulated**,
`hbt_typ / mos_tt / res_typ / cap_typ`, 27 °C, 1.80 V, RF bin 16 000, LO bin
15 936 at the R3 level, ngspice 46. **The record is `pass: false`** (R11,
below). No row is claimed met and no target changes.

| Row | Pair (target) | Reading | Label |
|---|---|---|---|
| R10 | LO-to-RF (> 40 dB) | **numerical floor**: 0.008 to 0.74 nV peak at the RF port; no isolation figure | mismatch-free, not gradable |
| R11 | LO-to-IF (> 30 dB) | 70.08 dB at 12.5 ps, 69.97 dB at 6.25 ps (0.443 / 0.449 mV peak at the IF port); **not converged, fails M4** | mismatch-free, not gradable |
| R12 | RF-to-IF (> 30 dB) | **numerical floor**: 0.0075 to 0.23 nV peak at the IF port; no isolation figure | mismatch-free |

- **R11 fails the step-halving gate**: the tone moves 0.1019 dB against the
  0.1 dB limit. M1 (< 10⁻⁹ dB) and the following window (< 10⁻⁶ dB) pass. The
  limit is unchanged and the figure is not a validated reading. The protocol's
  answer is to fix the bench (a finer pair of steps, or different integration
  settings); that changes the protocol's step and is not done here.
- **The LO-to-IF tone depends on the RF drive.** With RF silent it is 0.443 mV
  peak; the V5 record reads 0.423 mV with RF at −40 dBm and 0.438 mV at
  −46 dBm, where its step-halving delta was 0.0917 dB.
- **The floor margin is thin for R10.** The largest LO-to-RF reading is
  0.74 nV against the 1 nV criterion, and the RF bin in `rfoff` reads up to
  1.05 nV. A run that lands above 1 nV would be gated and would fail M4 on
  solver residue. The criterion is left as stated before the run.
- **Floors are a nominal-symmetry result.** They say nothing about a
  fabricated part, where mismatch sets the leakage (D8).
- Conversion gain in `rfon` is 6.804 dB, the V5 figure. LO swing at the pins
  is 0.445 to 0.446 V peak differential.
- **Model validity: outside** (64 findings). The switching quad leaves the
  window (`vbe` 0.380–0.855 V, `vce` down to 0.359 V), as in the V5 record; the
  RF pair stays inside. Every MOS device stays saturated and no `vce` passes
  1.6 V.

Known answers in the same record (all pass; control fails as required):

| Pair | Bench, 12.5 ps | Closed form | Worst error | With the LO-referral fault |
|---|---:|---:|---:|---|
| LO-to-RF | 36.456 dB | 36.450 dB | 0.006 dB | 39.466 dB, fails |
| LO-to-IF | 57.899 dB | 57.844 dB | 0.055 dB | 60.910 dB, fails |
| RF-to-IF | 48.297 dB | 48.265 dB | 0.033 dB | 48.297 dB, passes (no LO referral) |

Simulator time: 944 s for the four design legs, 38 s for the four
known-answer legs. The run used the `ulimit -v 12582912` and
`SPICE_USERINIT_DIR` / `set no_mem_check` procedure of the
[V5 README](../v5-design-cg/README.md#first-sizing-record-0006-the-control).

### First run: a defect in the silent-source check

[Record](records/2026-12-25T102510700151Z-iso.json). The bench then tested
"RF source silent" against the 1 nV leakage floor, and solver residue of
1.05 nV at the RF bin (129 dB under the driven 3.05 mV) failed it. The check
now grades the residue against the driven tone (−80 dB). That change was made
after seeing this record; the leakage floor and the M1/M4 limits did not
change. All three pairs' tone readings are identical in the two records,
including the R11 failure.
