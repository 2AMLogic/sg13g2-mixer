# 0009 — On-chip bias with a logic enable for the tail and bleed gates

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

Replace both external biases with one on-chip reference and a logic enable:

- **Reference: a constant-gm (beta-multiplier) loop.** `xbn1` is a scaled
  finger of the tail sink (`w=1.355u l=0.5u`, 50 µA at `Vgs` 0.63 V) with its
  gate and drain tied at `ng_tail`, the tail gate. `xbn2` is four times
  `xbn1` and hangs from `pg` through `r_nr` (3.71 kΩ) to VSS, its gate at
  `ng_tail`. `xbp2` is a scaled finger of a bleed source (`w=1.5u l=0.5u`)
  with gate and drain tied at `pg`, the bleed gate; `xbp1` mirrors it into
  `ng_tail`. The loop settles where `xbn1` and `xbn2` see the same gate
  voltage apart from the drop `I·r_nr`, so `I = (Vgs1 − Vgs2)/r_nr` depends
  on neither a supply nor a threshold voltage, and both gate voltages follow
  that one current: `ng_tail = Vgs(xbn1 at I)` sets the tail current through
  the same finger geometry, `pg = VDD − Vsg(xbp2 at I)` sets the bleed current
  through the same finger geometry. Two branches of 49.8 µA each.
- **Logic enable.** `EN` drives a CMOS inverter whose output `ENB` gates
  `xne`, an NMOS pull-down on `ng_tail`; `EN` also gates `xpe`, a PMOS
  pull-up on `pg`. `EN` at VDD releases both nodes to the reference; `EN`
  at 0 V pulls the bleed gates to VDD and the tail gate to VSS, which also
  stops the reference: with `pg` at VDD both PMOS of the mirror are off. The
  enable input is an inverter gate (1.6 pA at the typical corner).
- **Start-up path.** The reference has a stable zero-current state (it is
  the disabled state). `xsu_p` (`w=0.5u l=20u`) charges `su` whenever `su`
  is not sunk; `xsu_i`, a PMOS from `su` into `ng_tail` with its gate at
  `ng_tail`, injects a few µA while `su` is high (the disabled cell draws
  3.8 µA more than its two base dividers), which turns `xbn2` on and pulls
  `pg` down until the mirror conducts; once `ng_tail` rises, `xsu_n`
  discharges `su` and `xsu_i` is off with a negative `Vsg`, so the path
  draws only `xsu_p`'s current, about 1.5 µA, once the cell runs.
- **Base networks.** The bleed tap is gone: each base string is the
  2.28 kΩ / 4.96 kΩ divider that record 0007's three-resistor string
  reduced to once its tap carried no current (the same 0.25 mA and the same
  1.56 kΩ Thevenin resistance; the `bn` string no longer repeats a tap).

Nominal DC, `hbt_typ / mos_tt / res_typ / cap_typ`, 27 °C, 1.80 V
([DC smoke](../../design/README.md#cold-start-and-nominal-dc-smoke)): tail
4.707 mA at `ng_tail` 0.629 V, bleed 2.057 mA each at `pg` 0.805 V, IF pins
1.602 V, tail margin 101 mV, bleed margin 399 mV; every device of the
reference is saturated (margins 338, 442, 673 and 498 mV). Record 0007's
point was 4.725 and 2.069 mA: −0.4 % and −0.6 %.

## Device eligibility and model selection

No new primitive: the bias uses `sg13_lv_nmos`, `sg13_lv_pmos` and `rppd`
only, each with the vendor-cell LVS match [record 0007](0007-pmos-bleed-sizing.md#device-eligibility-and-model-selection)
already names. All MOS devices use the quasi-static PSP103 model through
`cornerMOSlv.lib` with the PDK default `rfmode=0`. The cell now holds
6 `sg13_lv_nmos`, 8 `sg13_lv_pmos`, 6 `npn13G2`, `rppd` and `cap_cmim`; the
four analog devices of the reference are in `MOSS` of `design/generate.py`,
so the DC smoke and every bench report their saturation margin; the
inverter, the enable switches and the start-up path are in `SWITCHES` and
are counted in the `dut` text without a headroom reading.

## What the corner box reads with the bias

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

Over the whole box the tail current spans 2.24× vs 2.14× (fixed vs biased) and each bleed current 3.03× vs 2.23×. The total span has not shrunk; its cause has changed. Against the fixed circuit the bias removes the threshold-voltage dependence — the process axis is now the narrowest — and the supply dependence of the bleed, whose gate is no longer a tap on a VDD-referenced divider. What remains is the reference's own law: its current is ∝ 1/µ, so it rises with temperature (at 27 °C, typical, the bleed `Vsg`, `VDD − pg`, reads 0.976 V/0.995 V/1.012 V at 1.62/1.80/1.98 V, so it still moves by 36 mV over the supply range through the mirror's channel-length modulation). For the RF pair, whose `gm` is `Ic/Vt`, a current rising with temperature is the mild case: `gm` moves with the square root of it.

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

### Power against R13

R13 target: whole-block DC power < 10 mW at the typical corner, < 20 mW fallback; the LO source is excluded and the cell has no LO buffer yet, so this is the core plus its bias.
- **Added supply current** at the typical corner: 0.082 mA (0.148 mW), net. The bias itself draws 0.1010 mA — the two reference branches (2 × 49.8 µA) and the start-up pull-up (about 1.5 µA) — offset by the 0.4–0.6 % by which the tail current sits under record 0007's (the bleed current returns to VDD through the tail, so it does not add to the supply).
- **Total** at the typical corner: 5.305 mA, **9.549 mW** (fixed circuit: 5.223 mA, 9.401 mW) — under the 10 mW target by 0.45 mW; both cells pass it, the biased one with less room.
- **Worst case over the DC points:** 15.61 mW at `ff_125c_1980mv` (7.883 mA); the fixed circuit's worst is 15.25 mW at `ff_-040c_1980mv`. 20 of the 45 biased points read 10 mW or more (`tt_-040c_1980mv`, `tt_027c_1980mv`, `tt_125c_1800mv`, `tt_125c_1980mv`, `ss_027c_1980mv`, `ss_125c_1800mv`, `ss_125c_1980mv`, `ff_-040c_1980mv`, `ff_027c_1800mv`, `ff_027c_1980mv`, `ff_125c_1620mv`, `ff_125c_1800mv`, `ff_125c_1980mv`, `sf_-040c_1980mv`, `sf_027c_1980mv`, `sf_125c_1800mv`, `sf_125c_1980mv`, `fs_027c_1980mv`, `fs_125c_1800mv`, `fs_125c_1980mv`) — **a miss against the R13 target at those points, recorded as a miss**; all are under the 20 mW fallback.

### Disabled state

`EN` at 0 V, typical corner, 27 °C, 1.80 V ([record](../../sim/dc-pvt/records/2026-12-28T041700Z-dc-pvt-bias.json)): tail 0.04 µA, bleed 0.111 / 0.111 nA, total supply current 0.5011 mA (0.902 mW) — the two base dividers (0.497 mA) plus the start-up injector's 0.0038 mA flowing through the enable pull-down; the reference carries 4.07 pA. `pg` sits at 1.8000 V, `ng_tail` at 0.88 mV. The enable input draws 0.63 nA (inverter gate leakage). The record-0007 netlist at `VBIAS_EN` = 0 V read 0.500 mA for the same reason (its V5 control record).

### Start-up

Cold, slow point (all sections slow, −40 °C), `EN` stepping 0 V → VDD at 2 µs from the disabled state (every node starts at zero and settles into it), simulated; the op at each supply is the DC record's point.

| Deck | Supply | Before the step: `ng_tail`, `pg`, I_supply | At 12 µs: `ng_tail`, `pg`, I_supply | op at this point: `ng_tail`, `pg`, I_supply | Started |
|---|---:|---|---|---|---|
| `su_ss_-040c_1620mv` | 1.62 V | 0.0007 V, 1.620 V, 0.414 mA | 0.632 V, 0.703 V, 3.820 mA | 0.632 V, 0.703 V, 3.820 mA | **yes** |
| `sunone_ss_-040c_1620mv` | 1.62 V | 0.0000 V, 1.620 V, 0.413 mA | -0.008 V, 1.630 V, 0.413 mA | 0.632 V, 0.703 V, 3.820 mA | **no** |
| `su_ss_-040c_1800mv` | 1.80 V | 0.0008 V, 1.800 V, 0.460 mA | 0.640 V, 0.868 V, 4.314 mA | 0.640 V, 0.868 V, 4.314 mA | **yes** |
| `sunone_ss_-040c_1800mv` | 1.80 V | 0.0000 V, 1.800 V, 0.459 mA | -0.016 V, 1.810 V, 0.459 mA | 0.640 V, 0.868 V, 4.314 mA | **no** |
| `su_ss_-040c_1980mv` | 1.98 V | 0.0010 V, 1.980 V, 0.507 mA | 0.647 V, 1.036 V, 4.727 mA | 0.647 V, 1.036 V, 4.727 mA | **yes** |
| `sunone_ss_-040c_1980mv` | 1.98 V | 0.0000 V, 1.980 V, 0.505 mA | -0.012 V, 1.987 V, 0.505 mA | 0.647 V, 1.036 V, 4.727 mA | **no** |

**With the start-up path the reference starts at all three supplies**: the gate nodes end within 0.0 mV and the supply current within 0.0 % of the op (tolerances 10 mV and 5 %). **Without it the copy does not start** at any of the three supplies: the enable release leaves `ng_tail` and `pg` where the disabled state held them, nothing pulls `pg` down, and the supply current stays at the base dividers' (0.413 mA at 1.62 V) for the whole 12 µs — the zero-current state is stable, so the start-up path is necessary, not decorative. The result is reported as it came out.

## Conversion gain

The new cell's typical-corner V5 record,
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
power checks and the gain floor). The gate was not relaxed and the reading
is not presented as a passing cell. The cause is the integration error of a
small feedthrough tone in a deck that now evaluates twelve more PSP devices
per step; the remedy — a solver-setting decision for V5 like record 0008
made for B-IP3, or a protocol step — is a separate change, left to a
follow-up issue. Until a passing V5 record of this netlist exists, B-IP3 and
B-P1, which take their small-signal reference from one, refuse this netlist
by design.

**Negative control.** The same four legs with `--en 0`
([record](../../sim/v5-design-cg/records/2026-12-28T034233297Z-v5-negative-control-en-0v.json)),
marked `control.is_control: true`, read **-100.622 dB** —
the IF bin at the numerical floor — and fail the gain floor as required;
DC power 0.9019 mW, the two base dividers.

## How the grid ran

A multi-point grid does not run in a local `ngspice` loop here: both grids are `klt sim` deck-list requests (batch fleet, `--wait-for-capacity 600`), with the pinned model libraries and OSDI binaries copied beside the decks and shipped with them (20 files, sha256 in each record's `pins`). `sim/toolchain.json` pins ngspice 46, and the fleet's `ihp-sg13g2` image publishes ngspice 47: a request pinned to 46 was refused before any launch (`engine_version_unmet`), so the grids ran on the fleet's engine — stated in each record's `environment.engine_version` and `engine_note` — and three points per circuit were re-run on the pinned ngspice 46 locally through the same deck path (`crosscheck`). The crosscheck (pinned ngspice 46 vs the fleet's 47) at `tt_027c_1800mv`, `ss_-040c_1620mv`, `ff_125c_1980mv` agrees on the tail and bleed currents to all twelve digits the decks print (largest relative difference 0.0e+00; smallest-margin readings within 0.0 mV), so the fleet's engine reads the pinned models as the pinned simulator does at these points; it is still not the pinned simulator, and the record says so. Main fleet jobs `klt-sim-63bdc353b03a` (fixed) and `klt-sim-24da59da76ab` (bias) on `m6i.4xlarge` spot instances, runner klt 0.10.0, 8 workers; the follow-up jobs are listed in each record's `environment.fleet_jobs`. The first jobs lost their transient decks to the per-unit timeout (those decks began with an `op` of the all-zero or disabled state, which the fleet's engine does not give up on); the corrected decks (`uic`) were re-run by the follow-up requests kept beside the first reports.

## Consequences

- The tail and bleed currents no longer follow a test source or the supply;
  what spread remains is the reference's own: the mobility term of the
  beta-multiplier (its current is ∝ 1/µ, so it rises with temperature), the
  resistor's corner and temperature coefficient, the narrow-width difference
  between a scaled replica and a 5 µm or 21 µm finger, and the mirror's
  channel-length modulation, which makes the bleed `Vsg` move slightly with
  VDD. The spread is recorded above; none of it is a spec row.
- The base strings stay VDD-referenced dividers, so the tail node voltage
  `Vb − Vbe` still scales with VDD: at 1.62 V the tail sink loses saturation
  margin at the cold point in both circuits. That is a property of the base
  network, outside this record's scope (the tail and bleed gates); the DC
  record states it per point.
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
