# 0010 — On-chip bias with a logic enable for the tail and bleed gates

Numbering: this record was drafted as 0009 and renumbered when another record
took that number on `main`. Evidence records written before the renumbering
cite it as "record 0009" or `0009-on-chip-bias.md`.

- Status: proposed
- Date: 2026-12-28
- Issue: [#273](https://github.com/2AMLogic/sg13g2-mixer/issues/273)
- Supersedes: the bias statements of [record 0006](0006-gilbert-mixer.md)
  ("Its external analog VBIAS_EN sets the operating point") and of
  [record 0007](0007-pmos-bleed-sizing.md) (the 0.63 V `VBIAS_EN`, the bleed
  gate bias as "a third tap of the `bp` bias string", and the consequence
  "the bleed current … moves with the PMOS threshold over PVT … none is
  recorded here"). The topology, the RF and LO interfaces and the sizing of
  record 0007 are unchanged.

The historical DC tables and start-up comparison document the original fleet
collection. In that collection the bias DC decks drove `EN` at 1.80 V
across the box, and the parser could read the local rerun in place of
fleet output. The corrected collection of the revised netlist with `EN`
at VDD, report-bound and with the pinned-engine comparison, is in
[#281](https://github.com/2AMLogic/sg13g2-mixer/issues/281) and recorded
under [Corrected 45-point grid](#corrected-45-point-grid-en-at-vdd)
below; the historical tables remain evidence of the original circuit.

## Problem, as measured

The core's tail current was set by a fixed 0.63 V applied from outside, and
its bleed current by a tap on the base divider: `Vsg` of the bleed devices
was 0.552 × VDD. Over the corner box of [`target-spec.md`](../target-spec.md)
"LV MOS process × −40/27/125 °C × 1.62/1.80/1.98 V", 45 points, the
simulated DC operating point of that netlist (record 0007 at `f39998a`, kept
as [`fixed-vbias-0v63.spice`](../../sim/dc-pvt/fixed-vbias-0v63.spice))
reads:

- **Tail current:** 3.169–7.089 mA over the 45 points (nominal 4.725 mA); lowest at `ss_125c_1620mv`, highest at `ff_-040c_1980mv`.
- **Bleed currents:** 1.169–3.543 mA and 1.169–3.543 mA (nominal 2.069 mA each).
- **Smallest MOS saturation margin:** -278 mV on `bleed_n` at `sf_125c_1980mv`; 23 of the 45 points have a negative margin on their smallest device (`tt_-040c_1620mv` (tail, -38 mV), `tt_-040c_1980mv` (bleed_n, -132 mV), `tt_027c_1620mv` (tail, -22 mV), `tt_027c_1980mv` (bleed_n, -89 mV), `tt_125c_1980mv` (bleed_n, -123 mV), `ss_-040c_1620mv` (tail, -4 mV), `ss_-040c_1800mv` (bleed_n, -41 mV), `ss_-040c_1980mv` (bleed_n, -235 mV), `ss_027c_1980mv` (bleed_n, -212 mV), `ss_125c_1980mv` (bleed_n, -217 mV), `ff_-040c_1620mv` (tail, -71 mV), `ff_027c_1620mv` (tail, -53 mV), `ff_125c_1620mv` (tail, -24 mV), `sf_-040c_1620mv` (tail, -16 mV), `sf_-040c_1800mv` (bleed_n, -112 mV), `sf_-040c_1980mv` (bleed_n, -266 mV), `sf_027c_1800mv` (bleed_n, -54 mV), `sf_027c_1980mv` (bleed_n, -255 mV), `sf_125c_1800mv` (bleed_n, -80 mV), `sf_125c_1980mv` (bleed_n, -278 mV), `fs_-040c_1620mv` (tail, -59 mV), `fs_027c_1620mv` (tail, -43 mV), `fs_125c_1620mv` (tail, -17 mV)).
- **DC power:** 5.78–15.25 mW (nominal 9.401 mW; largest at `ff_-040c_1980mv`, 15.25 mW, 7.702 mA).
- **HBT flags:** 26 of the 45 points flag at least one HBT (104 device flags: outside model validity: 104); no HBT exceeds the 1.6 V `Vce` limit.
- **Failed checks:** 23 of the 45 points fail a DC smoke check (lost saturation headroom, leg balance or IF offset) — `tt_-040c_1620mv`, `tt_-040c_1980mv`, `tt_027c_1620mv`, `tt_027c_1980mv`, `tt_125c_1980mv`, `ss_-040c_1620mv`, `ss_-040c_1800mv`, `ss_-040c_1980mv`, `ss_027c_1980mv`, `ss_125c_1980mv`, `ff_-040c_1620mv`, `ff_027c_1620mv` ….
- **Method note:** the Newton `op` did not converge at 2 point(s) (`ss_027c_1800mv`, `ff_-040c_1980mv`); those read the settled supply-ramp transient of the same point.

Gain and power at the corners therefore described the test source and the
supply, not the block. The [fixed-circuit record](../../sim/dc-pvt/records/2026-12-28T041700Z-dc-pvt-fixed.json)
holds every point.

## Decision

The tail and bleed gates share an on-chip beta-multiplier. The diode-connected
`Xbn1` and `Xbp2` drive the tail and bleed mirrors. `Xbn2` is four times the
width of `Xbn1` and its source resistor is 3.71 kΩ. The base networks retain
the 2.28 kΩ / 4.96 kΩ divider from the first implementation.

The mirror drains `dn` and `dp` now sit at the inner taps of a three-resistor
string, `pg → dn → dp → ng_tail`. With EN low, the two outer resistors
divide the supply swing with the middle resistor and protect the mirror
drains. When EN rises, the middle resistor (`Xsu_link`) feeds the tail gate
and starts the loop. At nominal bias its terminals settle to 0.7179 V and
0.7176 V, so its DC loading is small. Its current away from nominal depends
on supply, process and temperature.

`Xc_ng`, a 50 × 50 µm `cap_cmim` from the tail gate to ground, sets the
enable order. Without it the protection string charged the tail gate to
0.966 V while the bleed gate was still at 1.956 V (slow, −40 °C, 1.98 V,
2.007 µs). The tail then conducted with both bleeds off, and `|Vds|` reached
1.605 V on `Xbl_p` and `Xbl_n`, above the 1.5 V characterized maximum and the
1.6 V warning threshold. With the capacitor the bleed gate falls first. The
DC operating points do not change.

EN drives two resistor dividers. `en_lo` drives a resistively loaded NMOS
inverter. Its divided output `enb` drives the tail pull-down. `en_hi` drives
the bleed pull-up. Dividing the logic levels bounds the gate and drain
swings. The low EN driver sinks 44.01 µA at nominal supply. With EN high
the driver sources 35.25 µA. This current counts toward whole-block power.

## Terminal voltage and geometry checks

The pinned LV card sets the warning threshold to 1.6 V for all six terminal
pairs. Its characterization header specifies a 1.5 V maximum drain–source
voltage. The regression checks both limits on the tail, both
bleeds, the four reference MOSFETs and the three enable MOSFETs. The
reference and enable MOSFETs have lengths of 0.30–0.50 µm
and per-finger widths of 1.355–8.00 µm, within the model's characterized
ranges of 0.13–10 µm and 0.15–10 µm. The start-up link uses the existing
`rppd` primitive. The vendor-cell LVS evidence for these primitives is in
[record 0007](0007-pmos-bleed-sizing.md#device-eligibility-and-model-selection).

The pinned ngspice 46 regression reads all terminal differences on the
converged operating points and on every accepted sample of a 2 ns rise
and fall, with a 0.5 ns maximum transient step. Results for all ten
MOSFETs are below. [Reproduce the checks](../../sim/dc-pvt/tests/test_bias_limits.py)

| Fixture | Largest absolute terminal difference |
|---|---:|
| Typical, 27 °C, 1.80 V, EN high | 1.082 V, `Xbp1` drain to source |
| Typical, 27 °C, 1.80 V, EN low | 1.123 V, `Xpe` gate to source |
| Slow, −40 °C, 1.98 V, enable and disable | 1.428 V, `Xbp1` drain to source |
| Fast, 125 °C, 1.98 V, enable and disable | 1.349 V, `Xbl_n` drain to source |

## Measurements of the revised cell

| ngspice 46 operating point | Tail (mA) | Each bleed (mA) | Total DC power (mW) |
|---|---:|---:|---:|
| Slow, −40 °C, 1.62 V | 2.918 | 1.271 | 5.697 |
| Typical, 27 °C, 1.80 V | 4.736 | 2.061 | 9.869 |
| Fast, 125 °C, 1.98 V | 6.002 | 2.864 | 13.692 |

The nominal cell adds 0.260 mA including its logic drive, or 0.468 mW,
over record 0007. The fast/hot point has 100 mV of bleed saturation margin and exceeds
the 10 mW power target by 3.692 mW. The new levels and
the resistive link change the corner behavior; the 45-point comparison is
below. These three points were re-collected on the fleet and re-run on the
pinned engine with byte-identical output.
[Bias spot checks](../../sim/dc-pvt/records/2026-12-29T0145Z-crosscheck-bias.json) ·
[Fixed-bias comparison](../../sim/dc-pvt/records/2026-12-28T2054Z-crosscheck-fixed.json)

At nominal supply the disabled tail reads 51.1 nA and each bleed reads
0.139 nA. VDD supplies 1.026 mA (1.847 mW), including the protection
string and enable dividers. In cold/slow start-up trials the reference
reached its conducting operating point at 1.62, 1.80 and 1.98 V. Removing
only `Xsu_link` left it disabled in all three trials. That diagnostic copy
also opens the drain protection string. At 1.98 V its final gate nodes
were −0.011 V and 2.036 V, so its leakage readings are outside the
validated bias configuration.
[Operating point and enable-step records](../../sim/dc-pvt/records/2026-12-29T0146Z-bias-enable.json)

### Corrected 45-point grid, `EN` at VDD

Simulated on the fleet's ngspice 47 with the pinned models and OSDI
binaries, `EN` at each corner's VDD, the LO common mode at VDD − 0.06 V
and the fixed control driven at 0.63 V. Each selected reading matches its
report's deck, include and output digests. Both grids have exactly 45 points, none
missing. [Bias record](../../sim/dc-pvt/records/2027-01-01T181600295720Z-dc-pvt-bias.json) ·
[Fixed record](../../sim/dc-pvt/records/2027-01-01T181254380362Z-dc-pvt-fixed.json) ·
[Tables and method per row](../../sim/dc-pvt/README.md#corrected-45-point-grids)

- **Tail current:** 2.496–8.385 mA over the 45 points (nominal 4.736 mA); lowest at `ss_125c_1620mv`, highest at `ff_-040c_1980mv`. The fixed control reads 3.169–7.089 mA (nominal 4.725 mA).
- **Bleed currents:** 1.243–3.221 mA and 1.243–3.221 mA (nominal 2.061 mA each). The fixed control reads 1.169–3.543 mA.
- **Smallest MOS saturation margin:** -84 mV on `bleed_p` at `ff_125c_1620mv`; 6 of the 45 points have a negative margin on their smallest device (`tt_-040c_1620mv` (tail, -4 mV), `ff_-040c_1620mv` (tail, -21 mV), `ff_125c_1620mv` (bleed_p, -84 mV), `sf_-040c_1620mv` (tail, -5 mV), `fs_-040c_1620mv` (tail, -3 mV), `fs_125c_1620mv` (bleed_p, -32 mV)). The fixed control reads -278 mV with 23 negative points.
- **HBT flags:** 13 of the 45 points flag at least one HBT (52 device flags: outside model validity: 52, all on the switching quad); no HBT exceeds the 1.6 V `Vce` limit (largest `Vce` 0.797 V). The fixed control flags 26 points (104 device flags).
- **Failed checks:** 6 of the 45 points fail a DC smoke check (lost saturation headroom) — `tt_-040c_1620mv`, `ff_-040c_1620mv`, `ff_125c_1620mv`, `sf_-040c_1620mv`, `fs_-040c_1620mv`, `fs_125c_1620mv`. The fixed control fails 23.
- **Method:** all 45 Newton operating points converged; no supply ramp was read. The fixed control read `ss_027c_1800mv` and `ff_-040c_1980mv` from settled supply ramps.
- **Largest terminal difference** over all ten MOSFETs of the grid: 1.231 V, `Xbp1` drain to source at `fs_125c_1980mv`, under the 1.6 V warning threshold.

**Fleet against the pinned engine.** The typical, slow/cold/1.62 V and
fast/hot/1.98 V points were re-run on the pinned ngspice 46 through the
same decks: byte-identical output at all six points (three per circuit),
every tail and bleed difference 0.0 %.

**Bias minus fixed at matched corners.** VDD current alone increases by
0.225 mA at nominal, with extremes of +3.021 mA at `sf_-040c_1980mv` and
−1.524 mA at `fs_-040c_1620mv`. Including each circuit's input driver gives
+0.260 mA at nominal, +3.060 mA and −1.492 mA at the same extremes.
Both current measures rise at 24 points and fall at 21. The bias circuit's
`EN` driver supplies 28.29–43.46 µA (45.83–86.05 µW) over the grid.
The tail current ratio (bias/fixed) spans 0.65× (`fs_125c_1620mv`) to
1.67× (`ss_-040c_1980mv`).

**Temperature.** An ideal beta multiplier with fixed resistance and equal
branch currents predicts a reference current proportional to 1/µ, rising
as mobility falls. In the simulated cell at TT and 1.80 V, the two NMOS
branch currents move in opposite directions. From −40 through 27 to 125 °C,
`Xbn1` falls from 56.01 through 50.11 to 43.20 µA, while `Xbn2` rises from
47.72 through 49.00 to 50.94 µA. The tail follows the direction of
diode-connected `Xbn1`, falling from 5.311 through 4.736 to 4.094 mA
(1.30× range). The fixed tail reads 5.02/4.73/4.28 mA (1.17×).

**Process and supply.** At 1.80 V and 27 °C across ss/tt/ff/sf/fs, tail
current reads 3.47/4.73/6.15/4.08/5.40 mA (fixed, 1.77×) and
3.97/4.74/5.61/4.75/4.74 mA (biased, 1.41×). At TT and 27 °C across
1.62/1.80/1.98 V, each bleed reads 1.47/2.07/2.45 mA (fixed, 1.67×)
and 1.56/2.06/2.60 mA (biased, 1.67×). The revised bleed `Vsg` (`VDD − pg`)
reads 0.915/0.996/1.075 V, a 160 mV swing compared with 36 mV in the
original bias circuit. Across the box the tail spans 3.36× (fixed 2.24×)
and each bleed 2.59× (fixed 3.03×).

### Power against R13 (corrected grid)

[R13](../target-spec.md#target-table) requires whole-block DC power averaged
over the B-CG transient analysis window across the PVT box. It includes
bias and the LO buffer and excludes the LO source. This cell has no LO
buffer yet. The grid compares operating-point power, including the input
driver at its own voltage, with the 10 mW target and 20 mW fallback.
It makes no R13 compliance claim.

At nominal the bias circuit draws 5.447 mA from VDD and 35.25 µA from
`EN`, totaling **9.869 mW**. The fixed control draws 5.223 mA from VDD
and consumes 9.401 mW. Total power increases by 0.468 mW at nominal.
The largest increase is +6.060 mW at `sf_-040c_1980mv` (9.84 → 15.90 mW)
and the largest decrease is −2.417 mW at `fs_-040c_1620mv` (9.37 → 6.95 mW).

Both circuits peak at `ff_-040c_1980mv`, at **18.49 mW** for bias
(9.294 mA from VDD) and **15.25 mW** for fixed. All points are below
20 mW. The fixed control misses the 10 mW target at 15 points in this DC
comparison. The bias circuit misses it at these **20 points**.

| MOS set | Corners at or above 10 mW |
|---|---|
| tt | `tt_-040c_1800mv`, `tt_-040c_1980mv`, `tt_027c_1980mv`, `tt_125c_1980mv` |
| ss | `ss_-040c_1980mv`, `ss_027c_1980mv`, `ss_125c_1980mv` |
| ff | `ff_-040c_1800mv`, `ff_-040c_1980mv`, `ff_027c_1800mv` (11.611 mW), `ff_027c_1980mv`, `ff_125c_1980mv` |
| sf | `sf_-040c_1800mv`, `sf_-040c_1980mv`, `sf_027c_1980mv`, `sf_125c_1980mv` |
| fs | `fs_-040c_1800mv`, `fs_-040c_1980mv`, `fs_027c_1980mv`, `fs_125c_1980mv` |

### Disabled state (corrected grid)

`EN` at 0 V, typical corner, 27 °C, 1.80 V, fleet ngspice 47: tail 51.14 nA, bleed 0.139 / 0.139 nA, VDD 1.0263 mA (1.847 mW) — the protection string and enable dividers; the reference's branches carry 0.042 nA, 2.9 nA, 0.009 nA and 0.002 nA. `pg` sits at 1.7909 V, `ng_tail` at 8.29 mV. The `EN` input sinks 44.01 µA. These equal the pinned-engine readings above.

### Start-up (corrected grid)

Fleet ngspice 47, cold, slow (all sections slow, −40 °C), `EN` stepping 0 V → VDD at 2 µs from the disabled state; the reference column is the corrected DC operating point with `EN` at that supply. All six traces are complete and conclusive.

| Deck | Supply | Before the step: `ng_tail`, `pg`, I_supply | At 12 µs: `ng_tail`, `pg`, I_supply | Corrected DC op: `ng_tail`, `pg`, I_supply | Started |
|---|---:|---|---|---|---|
| `su_ss_-040c_1620mv` | 1.62 V | 0.0065 V, 1.6118 V, 0.849 mA | 0.613 V, 0.731 V, 3.489 mA | 0.613 V, 0.731 V, 3.488 mA | **yes** |
| `sunone_ss_-040c_1620mv` | 1.62 V | 0.0000 V, 1.6200 V, 0.486 mA | -0.008 V, 1.692 V, 0.508 mA | 0.613 V, 0.731 V, 3.488 mA | **no** |
| `su_ss_-040c_1800mv` | 1.80 V | 0.0062 V, 1.7923 V, 0.944 mA | 0.664 V, 0.834 V, 5.091 mA | 0.664 V, 0.834 V, 5.080 mA | **yes** |
| `sunone_ss_-040c_1800mv` | 1.80 V | 0.0000 V, 1.8000 V, 0.540 mA | -0.009 V, 1.873 V, 0.565 mA | 0.664 V, 0.834 V, 5.080 mA | **no** |
| `su_ss_-040c_1980mv` | 1.98 V | 0.0061 V, 1.9725 V, 1.038 mA | 0.713 V, 0.940 V, 6.858 mA | 0.713 V, 0.940 V, 6.865 mA | **yes** |
| `sunone_ss_-040c_1980mv` | 1.98 V | 0.0000 V, 1.9800 V, 0.594 mA | -0.011 V, 2.036 V, 0.622 mA | 0.713 V, 0.940 V, 6.865 mA | **no** |

**With the start-up path the reference starts at all three supplies**: the gate nodes end within 0.01 mV and the supply current within 0.22 % of the corrected operating point (tolerances 10 mV and 5 %). **Without it the copy does not start** at any of the three supplies: the gates stay at the disabled rails, the supply current stays at the base dividers', and the zero-current state is stable, so the start-up path is necessary, not decorative. The control's final `pg` rises above VDD because that copy also opens the drain protection string; at 1.98 V its final gates are −0.011 V and 2.036 V, the same as the pinned-engine record.

### Conversion gain of the revised cell

V5 on the netlist with the capacitor (`sha256:bb5ffe68…`), simulated at the
typical corner on the Spot fleet: the
[enabled run](../../sim/v5-design-cg/records/2026-12-29T221603940428Z-v5.json) passes at
**+6.920 dB** at −40 dBm (+6.930 dB at 6.25 ps), +6.943 dB at −46 dBm and
9.870 mW. That is 0.116 dB above record 0007's +6.804 dB, inside 0.3 dB. The
[EN=0 control](../../sim/v5-design-cg/records/2026-12-29T221406255082Z-v5-negative-control-en-0v.json)
reads −98.669 dB and 1.847 mW; its only failure is the −30 dB gain floor. The
enabled record reports the model validity window as left (64 findings).

The readings in the next paragraph belong to the netlist without `Xc_ng`
(`sha256:c694dd12…`).

The [short gain probe](../../sim/v5-design-cg/records/2026-12-28T2109Z-bias-gain-probe.json)
measured +6.919 dB enabled and −98.663 dB disabled at −40 dBm in the first
409.6 ns window. A second window measured +6.919 dB and −98.669 dB. The full
four-leg [EN=0 control](../../sim/v5-design-cg/records/2026-12-28T222732040030Z-v5-negative-control-en-0v.json)
measured −98.669 dB and 1.847 mW. Its only failure was the −30 dB gain floor.
The [enabled run](../../sim/v5-design-cg/records/2026-12-29T011510408564Z-v5.json)
passed at +6.919 dB. An
[earlier attempt](../../sim/v5-design-cg/records/2026-12-28T223035346558Z-v5.json)
stopped at the unscaled 1,200 s per-leg cap.

## Historical corner box for the original bias circuit

The following grid, disabled-state, start-up and gain readings belong to the
first bias circuit, before the resistor string and divided logic levels.

- **Tail current:** 3.335–7.132 mA over the 45 points (nominal 4.707 mA); lowest at `ss_-040c_1620mv`, highest at `ff_125c_1980mv`.
- **Bleed currents:** 1.443–3.216 mA and 1.443–3.216 mA (nominal 2.057 mA each).
- **Smallest MOS saturation margin:** -52 mV on `tail` at `ff_125c_1620mv`; 15 of the 45 points have a negative margin on their smallest device (`tt_-040c_1620mv` (tail, -5 mV), `tt_027c_1620mv` (tail, -11 mV), `tt_125c_1620mv` (tail, -43 mV), `ss_-040c_1620mv` (tail, -4 mV), `ss_027c_1620mv` (tail, -10 mV), `ss_125c_1620mv` (tail, -42 mV), `ff_-040c_1620mv` (tail, -8 mV), `ff_027c_1620mv` (tail, -16 mV), `ff_125c_1620mv` (tail, -52 mV), `sf_-040c_1620mv` (tail, -10 mV), `sf_027c_1620mv` (tail, -16 mV), `sf_125c_1620mv` (tail, -50 mV), `fs_-040c_1620mv` (tail, -0 mV), `fs_027c_1620mv` (tail, -5 mV), `fs_125c_1620mv` (tail, -36 mV)).
- **DC power:** 6.19–15.61 mW (nominal 9.549 mW; largest at `ff_125c_1980mv`, 15.61 mW, 7.883 mA).
- **HBT flags:** 4 of the 45 points flag at least one HBT (16 device flags: outside model validity: 16); no HBT exceeds the 1.6 V `Vce` limit.
- **Failed checks:** 15 of the 45 points fail a DC smoke check (lost saturation headroom, leg balance or IF offset) — `tt_-040c_1620mv`, `tt_027c_1620mv`, `tt_125c_1620mv`, `ss_-040c_1620mv`, `ss_027c_1620mv`, `ss_125c_1620mv`, `ff_-040c_1620mv`, `ff_027c_1620mv`, `ff_125c_1620mv`, `sf_-040c_1620mv`, `sf_027c_1620mv`, `sf_125c_1620mv` ….

The [bias-circuit record](../../sim/dc-pvt/records/2026-12-28T041700Z-dc-pvt-bias.json) holds
every point, the disabled point and the start-up decks.

### Tail current, bleed currents and saturation margin

Simulated DC readings, each cell the min–max over the points that share that axis value; the full 45 rows per circuit are in the records and in the dc-pvt README.

| Axis | Fixed 0.63 V: tail current | On-chip bias: tail current |
|---|---|---|
| MOS set: ss | 3.169–3.678 mA | 3.335–5.650 mA |
| MOS set: tt | 4.070–5.232 mA | 3.646–6.298 mA |
| MOS set: ff | 5.039–7.089 mA | 4.039–7.132 mA |
| MOS set: sf | 3.620–4.418 mA | 3.767–6.442 mA |
| MOS set: fs | 4.521–6.105 mA | 3.532–6.168 mA |
| Temperature (°C): -40 | 3.297–7.089 mA | 3.335–4.982 mA |
| Temperature (°C): 27 | 3.280–6.395 mA | 3.778–5.736 mA |
| Temperature (°C): 125 | 3.169–5.501 mA | 4.515–7.132 mA |
| Supply (V): 1.62 | 3.169–6.141 mA | 3.335–5.694 mA |
| Supply (V): 1.80 | 3.316–6.791 mA | 3.779–6.526 mA |
| Supply (V): 1.98 | 3.423–7.089 mA | 4.142–7.132 mA |
| **all 45 points** | **3.169–7.089 mA** | **3.335–7.132 mA** |

| Axis | Fixed 0.63 V: bleed current per source | On-chip bias: bleed current per source |
|---|---|---|
| MOS set: ss | 1.169–1.837 mA | 1.443–2.518 mA |
| MOS set: tt | 1.409–2.614 mA | 1.608–2.822 mA |
| MOS set: ff | 1.703–3.543 mA | 1.815–3.216 mA |
| MOS set: sf | 1.547–2.208 mA | 1.652–2.880 mA |
| MOS set: fs | 1.287–2.941 mA | 1.564–2.770 mA |
| Temperature (°C): -40 | 1.318–3.543 mA | 1.443–2.020 mA |
| Temperature (°C): 27 | 1.202–3.155 mA | 1.723–2.456 mA |
| Temperature (°C): 125 | 1.169–2.739 mA | 2.195–3.216 mA |
| Supply (V): 1.62 | 1.169–1.976 mA | 1.443–2.803 mA |
| Supply (V): 1.80 | 1.618–2.746 mA | 1.537–3.049 mA |
| Supply (V): 1.98 | 1.705–3.543 mA | 1.620–3.216 mA |
| **all 45 points** | **1.169–3.543 mA** | **1.443–3.216 mA** |

At fixed conditions the change is clearer than in the box-wide span. Tail current at 1.80 V, typical, over −40/27/125 °C: 5.02/4.73/4.28 mA (fixed, 1.17×) against 4.12/4.71/5.76 mA (biased, 1.40×); at 1.80 V, 27 °C, over the MOS sets ss/tt/ff/sf/fs: 3.47/4.73/6.15/4.08/5.40 mA (fixed, 1.77×) against 4.27/4.71/5.27/4.84/4.58 mA (biased, 1.23×). Bleed current per source at 27 °C, typical, over 1.62/1.80/1.98 V: 1.47/2.07/2.45 mA (fixed, 1.67×) against 1.93/2.06/2.17 mA (biased, 1.12×).

Over the whole box the tail current spans 2.24× vs 2.14× (fixed vs biased) and each bleed current 3.03× vs 2.23×. The total span has not shrunk; its cause has changed. Against the fixed circuit the bias removes the threshold-voltage dependence — the process axis is now the narrowest — and the supply dependence of the bleed, whose gate is no longer a tap on a VDD-referenced divider. What remains is the reference's own law: its current is ∝ 1/µ, so it rises with temperature (at 27 °C, typical, the bleed `Vsg`, `VDD − pg`, reads 0.976 V/0.995 V/1.012 V at 1.62/1.80/1.98 V, so it still moves by 36 mV over the supply range through the mirror's channel-length modulation). For each RF HBT, the ideal small-signal estimate is `gm = Ic / Vt`, with
`Vt = kT/q`. At typical process and 1.80 V the archived RF-leg collector
current rises from 2.060 mA at −40 °C to 2.873 mA at 125 °C. Thermal
voltage rises faster, from 20.09 to 34.31 mV, so the estimated
transconductance per leg falls from 102.5 to 83.7 mS.

| Point | Fixed: smallest MOS margin | Bias: smallest MOS margin |
|---|---|---|
| `tt_-040c_1620mv` | -38 mV (tail) | -5 mV (tail) |
| `tt_-040c_1800mv` | 83 mV (tail) | 109 mV (tail) |
| `tt_-040c_1980mv` | -132 mV (bleed_n) | 225 mV (tail) |
| `tt_027c_1620mv` | -22 mV (tail) | -11 mV (tail) |
| `tt_027c_1800mv` | 99 mV (tail) | 101 mV (tail) |
| `tt_027c_1980mv` | -89 mV (bleed_n) | 215 mV (tail) |
| `tt_125c_1620mv` | 4 mV (tail) | -43 mV (tail) |
| `tt_125c_1800mv` | 125 mV (tail) | 60 mV (tail) |
| `tt_125c_1980mv` | -123 mV (bleed_n) | 139 mV (bleed_n) |
| `ss_-040c_1620mv` | -4 mV (tail) | -4 mV (tail) |
| `ss_-040c_1800mv` | -41 mV (bleed_n) | 110 mV (tail) |
| `ss_-040c_1980mv` | -235 mV (bleed_n) | 225 mV (tail) |
| `ss_027c_1620mv` | 11 mV (tail) | -10 mV (tail) |
| `ss_027c_1800mv` | 132 mV (tail) | 101 mV (tail) |
| `ss_027c_1980mv` | -212 mV (bleed_n) | 214 mV (tail) |
| `ss_125c_1620mv` | 33 mV (tail) | -42 mV (tail) |
| `ss_125c_1800mv` | 154 mV (tail) | 61 mV (tail) |
| `ss_125c_1980mv` | -217 mV (bleed_n) | 168 mV (tail) |
| `ff_-040c_1620mv` | -71 mV (tail) | -8 mV (tail) |
| `ff_-040c_1800mv` | 49 mV (tail) | 106 mV (tail) |
| `ff_-040c_1980mv` | 172 mV (tail) | 222 mV (tail) |
| `ff_027c_1620mv` | -53 mV (tail) | -16 mV (tail) |
| `ff_027c_1800mv` | 68 mV (tail) | 95 mV (tail) |
| `ff_027c_1980mv` | 191 mV (tail) | 209 mV (tail) |
| `ff_125c_1620mv` | -24 mV (tail) | -52 mV (tail) |
| `ff_125c_1800mv` | 98 mV (tail) | 50 mV (tail) |
| `ff_125c_1980mv` | 6 mV (bleed_n) | 99 mV (bleed_n) |
| `sf_-040c_1620mv` | -16 mV (tail) | -10 mV (tail) |
| `sf_-040c_1800mv` | -112 mV (bleed_n) | 105 mV (tail) |
| `sf_-040c_1980mv` | -266 mV (bleed_n) | 221 mV (tail) |
| `sf_027c_1620mv` | 1 mV (tail) | -16 mV (tail) |
| `sf_027c_1800mv` | -54 mV (bleed_n) | 95 mV (tail) |
| `sf_027c_1980mv` | -255 mV (bleed_n) | 209 mV (tail) |
| `sf_125c_1620mv` | 27 mV (tail) | -50 mV (tail) |
| `sf_125c_1800mv` | -80 mV (bleed_n) | 53 mV (tail) |
| `sf_125c_1980mv` | -278 mV (bleed_n) | 140 mV (bleed_n) |
| `fs_-040c_1620mv` | -59 mV (tail) | -0 mV (tail) |
| `fs_-040c_1800mv` | 61 mV (tail) | 114 mV (tail) |
| `fs_-040c_1980mv` | 183 mV (tail) | 230 mV (tail) |
| `fs_027c_1620mv` | -43 mV (tail) | -5 mV (tail) |
| `fs_027c_1800mv` | 78 mV (tail) | 106 mV (tail) |
| `fs_027c_1980mv` | 200 mV (tail) | 220 mV (tail) |
| `fs_125c_1620mv` | -17 mV (tail) | -36 mV (tail) |
| `fs_125c_1800mv` | 104 mV (tail) | 67 mV (tail) |
| `fs_125c_1980mv` | 171 mV (bleed_n) | 140 mV (bleed_n) |

### Power against R13 (historical grid, `EN` at 1.80 V)

The historical grid also compares operating-point power with the R13
thresholds. It covers the core and its bias, with no LO buffer or LO source.
- **Added supply current** at the typical corner: 0.082 mA (0.148 mW), net. The bias itself draws 0.1010 mA — the two reference branches (2 × 49.8 µA) and the start-up pull-up (about 1.5 µA) — offset by the 0.4–0.6 % by which the tail current sits under record 0007's (the bleed current returns to VDD through the tail, so it does not add to the supply).
- **Largest same-corner increase in the archived grids:** +2.670 mA
  (+5.287 mW) at `sf_125c_1980mv` (4.444 → 7.114 mA).
- **Total** at the typical corner: 5.305 mA, **9.549 mW** (fixed circuit: 5.223 mA, 9.401 mW) — under the 10 mW target by 0.45 mW; both cells pass it, the biased one with less room.
- **Worst case over the archived DC points:** 15.61 mW at `ff_125c_1980mv` (7.883 mA); the fixed circuit's worst is 15.25 mW at `ff_-040c_1980mv`. 20 of the 45 biased points read 10 mW or more (`tt_-040c_1980mv`, `tt_027c_1980mv`, `tt_125c_1800mv`, `tt_125c_1980mv`, `ss_027c_1980mv`, `ss_125c_1800mv`, `ss_125c_1980mv`, `ff_-040c_1980mv`, `ff_027c_1800mv`, `ff_027c_1980mv`, `ff_125c_1620mv`, `ff_125c_1800mv`, `ff_125c_1980mv`, `sf_-040c_1980mv`, `sf_027c_1980mv`, `sf_125c_1800mv`, `sf_125c_1980mv`, `fs_027c_1980mv`, `fs_125c_1800mv`, `fs_125c_1980mv`) — **a miss against the R13 target at those points, recorded as a miss**; all are under the 20 mW fallback.

At the archived bias power maximum, `ff_125c_1980mv`, the
pinned-engine spot check of the original circuit draws 7.906 mA
(15.654 mW) with `EN` at 1.98 V.
[Three-point bias record](../../sim/dc-pvt/records/2026-12-28T045904Z-dc-pvt-crosscheck-bias.json)
The revised cell's worst total and largest same-corner increase with
rail-driven enable are in [Power against R13 (corrected grid)](#power-against-r13-corrected-grid).

### Disabled state (historical)

`EN` at 0 V, typical corner, 27 °C, 1.80 V ([record](../../sim/dc-pvt/records/2026-12-28T041700Z-dc-pvt-bias.json)): tail 0.04 µA, bleed 0.111 / 0.111 nA, total supply current 0.5011 mA (0.902 mW) — the two base dividers (0.497 mA) plus the start-up injector's 0.0038 mA flowing through the enable pull-down; the reference carries 4.07 pA. `pg` sits at 1.8000 V, `ng_tail` at 0.88 mV. The enable input draws 0.63 nA (inverter gate leakage). The record-0007 netlist at `VBIAS_EN` = 0 V read 0.500 mA for the same reason (its V5 control record).

### Start-up (historical grid, `EN` at 1.80 V)

Archived cold, slow runs (all sections slow, −40 °C), with `EN`
stepping 0 V → VDD at 2 µs from the disabled state. The initial DC
reference points held `EN` at 1.80 V even at off-nominal supplies.

| Deck | Supply | Before the step: `ng_tail`, `pg`, I_supply | At 12 µs: `ng_tail`, `pg`, I_supply | op at this point: `ng_tail`, `pg`, I_supply | Started |
|---|---:|---|---|---|---|
| `su_ss_-040c_1620mv` | 1.62 V | 0.0007 V, 1.620 V, 0.414 mA | 0.632 V, 0.703 V, 3.820 mA | 0.632 V, 0.703 V, 3.820 mA | **yes** |
| `sunone_ss_-040c_1620mv` | 1.62 V | 0.0000 V, 1.620 V, 0.413 mA | -0.008 V, 1.630 V, 0.413 mA | 0.632 V, 0.703 V, 3.820 mA | **no** |
| `su_ss_-040c_1800mv` | 1.80 V | 0.0008 V, 1.800 V, 0.460 mA | 0.640 V, 0.868 V, 4.314 mA | 0.640 V, 0.868 V, 4.314 mA | **yes** |
| `sunone_ss_-040c_1800mv` | 1.80 V | 0.0000 V, 1.800 V, 0.459 mA | -0.016 V, 1.810 V, 0.459 mA | 0.640 V, 0.868 V, 4.314 mA | **no** |
| `su_ss_-040c_1980mv` | 1.98 V | 0.0010 V, 1.980 V, 0.507 mA | 0.647 V, 1.036 V, 4.727 mA | 0.647 V, 1.036 V, 4.727 mA | **yes** |
| `sunone_ss_-040c_1980mv` | 1.98 V | 0.0000 V, 1.980 V, 0.505 mA | -0.012 V, 1.987 V, 0.505 mA | 0.647 V, 1.036 V, 4.727 mA | **no** |

**With the start-up path the reference starts at all three supplies**: the gate nodes end within 0.0 mV and the supply current within 0.0 % of the op (tolerances 10 mV and 5 %). **Without it the copy does not start** at any of the three supplies: the enable release leaves `ng_tail` and `pg` where the disabled state held them, nothing pulls `pg` down, and the supply current stays at the base dividers' (0.413 mA at 1.62 V) for the whole 12 µs — the zero-current state is stable, so the start-up path is necessary, not decorative. The result is reported as it came out.

## Historical conversion gain of the original bias circuit

The [passing V5 rerun](../../sim/v5-design-cg/records/2026-12-28T051406869291Z-v5.json)
reads **+6.865 dB** at the typical corner, +0.061 dB against record 0007.
With `reltol=1e-5 trtol=1`, the LO-feedthrough step-halving delta is
**0.0184 dB** against the existing 0.1 dB limit. This record remains bound to the original bias netlist.

The first typical-corner V5 run used the default ngspice settings. Its record,
[`2026-12-28T042714602774Z-v5.json`](../../sim/v5-design-cg/records/2026-12-28T042714602774Z-v5.json)
(simulated, `hbt_typ / mos_tt / res_typ / cap_typ`, 27 °C, 1.80 V, `EN` at
1.80 V), reads **+6.875 dB** at −40 dBm (s1/w1; +6.878 dB at the halved step;
+6.899 dB at −46 dBm): +0.071 dB against record 0007's
+6.804 dB, inside the 0.3 dB this issue allows. The 6 dB step is
0.0235 dB (linear, not compression); DC power from the
same run 9.5499 mW; the LO
swing at the pins 0.4447 V peak differential. Under LO drive every MOS
device stays saturated: the tail's minimum margin 99.1 mV,
the bleeds' 205 mV, and the four
bias devices' 338–666 mV. The switching quad
leaves the model window by construction, as on record 0007's cell (`vbe`
0.382–0.856 V, `vce` down to 0.363 V);
the RF pair stays inside it and no HBT reaches the 1.6 V limit.

**The record is a failed record.** It fails the bench's M4 step-halving gate
on the LO-frequency component at the IF output — a −37 dBc tone — by a
hair: the 12.5 ps and 6.25 ps legs differ by 0.1077 dB
against the 0.1 dB limit (record 0007's cell passed this gate at
0.0917 dB, its narrowest margin). Every other gate passes (M1 under
0.00001 dB, the following-window deltas under 0.00001 dB, the IF tone's
step halving 0.0027 dB, the LO at the pins 0.0240 dB, the 6 dB step, the DC
power checks and the gain floor). V5 now uses `reltol=1e-5 trtol=1` to
reduce integration error at both time steps under the existing gates.

**Negative control.** With `--en 0` and the passing run's
`reltol=1e-5 trtol=1`, nominal-drive gain falls to **−100.627 dB** and DC
power to 0.9019 mW. The −30 dB gain floor is the only failed gate.
[Paired control record](../../sim/v5-design-cg/records/2026-12-28T060647933422Z-v5-negative-control-en-0v.json)

The earlier four legs with `--en 0` and default solver settings
([record](../../sim/v5-design-cg/records/2026-12-28T034233297Z-v5-negative-control-en-0v.json)),
marked `control.is_control: true`, read **-100.622 dB** —
the IF bin at the numerical floor — and fail the gain floor as required;
DC power 0.9019 mW, the two base dividers.

## How the grid ran

Both original grids ran on the batch fleet as `klt sim` deck-list jobs
with the pinned model libraries and OSDI binaries shipped beside the
decks. The fleet image publishes ngspice 47 and rejects a request pinned
to 46 before launch. The main fleet jobs were `klt-sim-63bdc353b03a`
(fixed) and `klt-sim-24da59da76ab` (bias). The per-circuit evidence
directories retain the follow-up requests and reports. Those fleet reports
identify deck hashes but carry null output hashes.

The corrected collection (2027-01-01) ran the same way on the fleet's
ngspice 47 with runner klt 0.10.9: `klt-sim-f19cc3c531e1` (fixed, 91
units) and `klt-sim-4d62af530628` (bias, 97 units), each one job, every
unit under 1.6 s. The parser pairs each report with its own output directory.
For every selected reading it checks SHA-256 digests of the deck, included
circuit, models, OSDI binaries and output. The fixed Newton runs at
`ss_027c_1800mv` and `ff_-040c_1980mv` produced no output and have null
output digests. Their selected supply ramps both have valid output digests.
Independent ngspice 46 reruns cover the three specified
points per circuit through the same decks and read byte-identical output.
See the [DC bench records](../../sim/dc-pvt/README.md#corrected-45-point-grids).

## Consequences

- The reference sets both gate voltages on chip. Its resistor link and
  finite switch leakage affect the corner currents. The recorded hot/fast
  power miss belongs to the revised cell.
- The cell's port list changes: `VBIAS_EN` is replaced by `EN`. The V5
  fixture and the benches built on it (B-S11, B-ISO, B-IP3, B-P1) drive the
  logic level; `--en` replaces `--vbias-en` and 0 V is the disabled
  negative control. The records of the record-0007 netlist remain evidence
  of that netlist and are not re-labelled.
- The DC operating point over the corner box is a new bench,
  [`sim/dc-pvt`](../../sim/dc-pvt/README.md): 45 points per circuit plus
  the disabled point and the start-up decks, run as pre-composed decks by
  `klt sim` on the batch fleet.
- An operating point whose Newton `op` does not converge is read from a
  supply-ramp transient of the same point and labelled so; it is not
  dropped.
