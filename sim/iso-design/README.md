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
  10⁻⁴ (−80 dB) of the driven `rfon` tone, which is converged in `rfon`; converged LO swing at the pins; conversion gain in `rfon`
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

Unit tests (no PDK, no simulator):
`python3 -m unittest discover -s sim/iso-design/tests -v`.

## Recorded runs
