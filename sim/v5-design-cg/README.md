# v5-design-cg

Validation step V5: the first design cell. One **B-CG** conversion-gain
measurement of the committed Gilbert mixer (`design/mixer.spice`, topology per
[record 0006](../../spec/decision-records/0006-gilbert-mixer.md)) at the
typical corner, with the per-HBT model-validity report the spec's rule demands
([target-spec.md](../../spec/target-spec.md): "HBT model-card validity
window" and B-CG). **Simulated**, one corner, one mid-band RF point: a reading
of row R5, not a verdict. No row is claimed met.

## Cell and fixture

- **DUT**: `sg13g2_mixer` from `design/mixer.spice` (2 × `npn13G2` Nx=2 RF pair,
  4 × `npn13G2` Nx=1 switching quad, one `sg13_lv_nmos` tail sink, `rppd`,
  `cap_cmim`). Corner `hbt_typ / mos_tt / res_typ / cap_typ`, 27 °C, 1.80 V,
  `VBIAS_EN` 0.34 V: the nominal enabled point of the DC smoke.
- **RF**: the R2 50 Ω single-ended source at −40 dBm available and at the 6 dB
  lower step (−46 dBm), f_RF = 2.44140625 GHz (bin 16 000), the LNA protocol's
  mid-band point. **No balun**: the single-ended pin drives the on-chip active
  phase splitter record 0006 selects (R2 as proposed).
- **LO**: the R3 differential source, 2 × 50 Ω, 0 dBm available total, low-side
  sine at 2.431640625 GHz (bin 15 936), 447.2 mV peak per side open circuit,
  common mode 1.74 V. The swing the pins actually see is measured and recorded
  (`lo_pin_diff_peak_v`); it depends on the loaded port, not on the dBm alone.
- **IF**: the R9 load, 1 kΩ ∥ 2 pF across `IF_P` and `IF_N`; the IF tone is read
  at bin 64 (9.765625 MHz) as the differential voltage through an ideal
  unity-gain VCVS sense node that draws no current. CG is the **power** gain:
  IF-tone power in that load over RF available power (row R5). SSB: no image
  tone is placed, and the level at the image bin (15 872) is recorded.
- **Legs**: each drive at the protocol step (12.5 ps) and its halving (6.25 ps)
  — four sequential `ngspice -b` legs, each with the analysis window and the
  following window of 2^19 points after the 3.2768 µs settling discard.

## What is gated, and what is only reported

Gated (a failure writes a failed record and exits 1): the M2 pre-flight; the
M1 deck-FFT / Python-DFT agreement (< 0.05 dB) on the IF tone and on the LO pin
reading; the M4 convergence on the IF tone (following window and step halving
< 0.1 dB); the same two M4 bounds on the DC power; and the B-CG 6 dB step
(|CG(−40) − CG(−46)| < 0.2 dB, else "compression", never a linear CG).

Reported, not gated: the image, LO-feedthrough and RF-feedthrough bins relative
to the IF tone (no tone is placed there, so they carry no convergence
requirement); the DC power (block supply only: the quad's base current comes
from the LO source and is excluded, as R13 says); the LO pin swing; and the
model-validity flags, which describe the cell rather than the measurement.

**Model validity.** Per HBT over the analysis window: min and max `vce`, min and
max `vbe`, and peak `ic/Nx`, read twice — on the simulator's own time points
(`raw`) and on the uniform protocol grid (`uni`) — with the tail sink's Vds,
its saturation voltage and their minimum margin (record 0006: "recheck tail
compliance under LO drive"). A device is **outside** when `vce` leaves
0.4–2.0 V, `vbe` leaves 0.65–0.96 V or `ic/Nx` reaches 3 mA; the cell is outside
if any device is, on either grid. Peak `vce` above 1.6 V is a separate
reliability finding. A switching quad drives its devices through cut-off every
LO cycle, so the spec expects this cell to be reported outside the window.

## Wall-clock cap (stated before the first launch)

**20 minutes per `ngspice -b` leg** (`CAP_MINUTES` in `bench.py`; `--cap-minutes`
overrides it and the record states the value used). Four legs, so one cell is
bounded by 80 min. A leg that reaches the cap is killed, the bench stops and
writes a `stopped` record naming the leg and the wall clock of every leg that
finished; it exits 2 and reports no CG at all (validation plan, V5 stop
condition). Scratch probes on the executor's host (2026-12-20, not evidence)
measured about 130 µs per 12.5 ps step for this deck, so the expected legs are
about 3 min at 12.5 ps and 6 min at 6.25 ps.

## Cold start (from a clean checkout)

Follow the [mixer cold start](../../design/README.md#cold-start-and-nominal-dc-smoke):
populate `.tools/pdk` with the pinned models and Verilog-A sources, build the
pinned ngspice 46 (`sim/smoke-hbt/README.md` step 2) and run `design/build-osdi.sh`.
The bench then re-verifies the SPICE library closures, the OSDI hashes and the
simulator major before the first leg starts. Everything is worktree-local
(`.tools/`, gitignored); nothing is installed host-wide.

```bash
export PDK_ROOT="$PWD/.tools/pdk" NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice"
sim/v5-design-cg/run.sh
```

Standard library only, no numpy. Scratch (decks, samples, logs) lands in
`.tools/v5-work/`; a fresh `run-*` directory per invocation. When the
following-window gate fails, lengthen the discard and repeat with
`--discard-windows K` (K whole analysis windows instead of 3.2768 µs; the
record states the discard). To inspect the 12.5 ps −40 dBm deck without running
anything: `python3 sim/v5-design-cg/bench.py --dump-deck`.

The unit tests under `tests/` need neither a PDK nor a simulator:
`python3 -m unittest discover -s sim/v5-design-cg/tests -v`.

## Recorded runs

One cell, run once on 2026-12-20 (UTC) on the executor's host, one `ngspice`
core per leg, under the 20 min cap. Exit 0, `pass: true`: every gate passed
with margin ([record](records/2026-12-20T221611715828Z-v5.json)).

| Quantity | Reading |
|---|---|
| **CG at −40 dBm** (s1/w1, 12.5 ps) | **−21.145 dB** |
| CG at −40 dBm, halved step (s2/w1, 6.25 ps) | −21.146 dB |
| CG at −46 dBm (s1/w1) | −21.141 dB |
| 6 dB step, worst over legs and windows | 0.0038 dB (< 0.2 dB: linear, not compression) |
| Following window / step halving, IF tone | 0.0000004 dB / 0.0005 dB (< 0.1 dB) |
| M1, deck FFT vs Python DFT (IF tone / LO pin) | 0.0000024 dB / 0.0000006 dB (< 0.05 dB) |
| DC power from the block supply, same run | 3.1366 mW (1.80 V × 1.74255 mA) |
| LO swing at the pins | 0.4447 V peak differential (12.5 ps), 0.4460 V (6.25 ps) |
| Image bin (15 872) / RF feedthrough (16 000) | −178.7 dBc / −178.7 dBc: no tone is placed there (numerical floor) |
| LO-frequency component at the IF output | −36.9 dBc at −40 dBm and −30.9 dBc at −46 dBm: a fixed 17.7 µV peak |
| Wall clock per leg (`ngspice -b`) | 192.8 s, 304.0 s, 166.0 s, 336.3 s (m40-s1, m40-s2, m46-s1, m46-s2); 5.8 s post-processing |

Model validity over the analysis window, worst over the four legs on the
simulator's own time points (the uniform grid agrees within 7 mV on the
voltages and 4 % on the peak currents):

| Devices | `vce` (V) | `vbe` (V) | peak `ic/Nx` (mA) | Window |
|---|---|---|---|---|
| RF pair `gm_p`, `gm_n` (Nx = 2) | 0.805–1.012 | 0.7766–0.7802 | 0.073 | inside |
| Switching quad `sw_lp`, `sw_ln`, `sw_rp`, `sw_rn` (Nx = 1) | 0.607–0.816 | 0.352–0.810 | 0.181 | **outside**: `vbe` leaves 0.65–0.96 V |

**The cell is reported outside model validity.** Each switch is cut off for
part of every LO cycle (`vbe` falls to 0.352 V), which the spec says a
switching quad does "by construction"; so the cell cannot count toward a row,
and none is claimed: one corner is not a PVT box, and R5 above is a reading.
No peak `vce` reaches the 1.6 V reliability limit. The tail sink stays in
saturation under LO drive: Vds 0.1529–0.1565 V against Vdss 0.1378 V, a
minimum margin of 15.1 mV (the DC smoke's 17 mV).

**Reading.** Row R5 is > 10 dB (target) at −40 dBm available. This first cell
reads −21.1 dB at the typical corner: about 31 dB below the target and 26 dB
below the fallback. That is a finding for the next design iteration, not for
the bench. Every gate passed, the R3 drive arrives at the pins, the tail stays
saturated and the RF pair stays inside its model window; where the 31 dB goes
is not something B-CG measures.

**Cost for V6.** The cell is four legs and took 999 s of simulator time on one
core: about 8.3 min for one drive at both steps, 16.7 min for the full B-CG
cell as run here. The 27 nominal-drive cells of the box are about 4 core-hours
at that cost; running the five LO levels at every corner as well would be 135
cells, about 19 core-hours. Whether either is affordable is the operator's
budget call (the validation plan's V6 stop condition).
