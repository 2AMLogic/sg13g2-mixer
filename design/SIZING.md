# Sizing note: conversion gain of the Gilbert core

Second sizing of `design/mixer.spice` ([issue #234](https://github.com/2AMLogic/sg13g2-mixer/issues/234)),
decided in [record 0007](../spec/decision-records/0007-pmos-bleed-sizing.md).
**Simulated**, typical corner only (`hbt_typ / mos_tt / res_typ / cap_typ`, 27 °C,
1.80 V). Every gain below is the row-R5 power gain: IF-tone power in the R9 load
(1 kΩ ∥ 2 pF differential) over RF available power, SSB, LO at the R3 level
(0 dBm, common mode 1.74 V), RF at −40 dBm available. No row is claimed met.

Three sources of numbers, kept apart:

- **Hand estimates**: the first-order model below, from the committed device
  sizes and the PDK card values.
- **Probe legs**: scratch runs on this host, not evidence. One 12.5 ps leg of
  the V5 fixture on a 2^15-point window (409.6 ns, same tone frequencies in
  bins 4, 996 and 1000) instead of 2^19. On the control it reproduces the V5
  record to the displayed digit (−21.145 dB), so relative comparisons are
  trustworthy. Scratch files are not committed.
- **V5 records**: the committed evidence under `../sim/v5-design-cg/records/`.

## Hand estimate

With one base driven and the other AC-grounded, the differential IF voltage per
open-circuit source volt is

```
Gv = (2/π) · (gm/2) · R_L,diff · k_in · η        CG [dB] = 20·log10(Gv) − 6.99
```

| Term | Meaning | Where it comes from |
|---|---|---|
| `gm` | transconductance of one RF device at `I_leg = I_tail/2` | `gm = I_leg/(n_F·V_T)`, reduced by the emitter resistance `re = 7.13·4/Nx Ω` (`gm/(1 + gm·re)`) |
| `1/2` | a single-ended drive puts half of the pair's signal current in each leg | probe: the two leg currents are anti-phase, each `gm·v_bp/2` |
| `2/π` | fundamental of the quad's 0/1 steering function | hard switching at ±0.22 V per side |
| `R_L,diff` | differential load | `2 · (R_pullup ∥ 500 Ω)` |
| `k_in` | driven-base voltage over open-circuit source voltage | 0.48: the 50 Ω shunt termination halves it, the 3.75 pF coupling capacitor and the bias string take the rest |
| `η` | share of the leg's signal current that reaches the switches | 1 without bleeding; a bleed of small-signal resistance `R_b` divides against the switch emitter resistance `re_sw = V_T/I_sw` |

Headroom fixes the pull-up. Under LO drive the on-switch's emitter rises to
`V_LO,cm + V_LO,pk − Vbe_sw,on` = 1.74 + 0.222 − 0.81 = 1.15 V. Keeping its
`Vce` at or above the model window's 0.4 V puts the IF pins no lower than
1.55 V, so the DC drop across each pull-up is limited to about 0.25 V:
`I_pin · R_pullup ≤ 0.25 V`. The tail may then take up to
`V_LO,cm − Vbe_sw − 0.4 V` ≈ 0.5 V, far more than a sink needs, which is why
the RF pair keeps `Vce ≥ 0.4 V` at a 4.7 mA tail.

The rppd value at `res_typ` is `260 Ω/sq · l/(w + 6 nm) + 2 · 35 Ω·µm/w`.

## Options compared

All options keep the topology of record 0006, the tail geometry
(`w=120u l=0.5u ng=24`), `V_LO,cm` = 1.74 V and the R9 load.

`VBIAS_EN` below is the interface these options were compared with.
[Record 0010](../spec/decision-records/0010-on-chip-bias.md) replaces it with
the on-chip bias and the logic enable `EN`.

| | Control (as committed) | Plain pull-up, 4.7 mA tail | Resistor bleed | PMOS bleed (chosen) |
|---|---|---|---|---|
| RF pair / quad | Nx=2 / Nx=1 | Nx=8 / Nx=1 | Nx=8 / Nx=1 | Nx=8 / Nx=1 |
| `VBIAS_EN`, tail current | 0.34 V, 0.267 mA | 0.63 V, 4.72 mA | 0.63 V, 4.72 mA | 0.63 V, 4.73 mA |
| Pull-up per pin | 198 Ω (0.5 sq) | 110 Ω | 1.1 kΩ | 680 Ω |
| Bleed | none | none | 400 Ω from VDD to each gm collector | one PMOS source per leg (`w=84u l=0.5u ng=4`, gate at 0.80 V), 2.07 mA each |
| Switch current per leg | 0.133 mA | 2.36 mA | 0.29 mA average | 0.29 mA average |
| DC drop per pull-up | 26 mV | 259 mV | 320 mV | 196 mV |
| `gm` (one RF device) | 4.7 mS | 62 mS | 62 mS | 62 mS |
| `R_L,diff` | 283 Ω | 180 Ω | 691 Ω | 576 Ω |
| `η` (estimate) | 1 | 1 | 0.82 | 0.95 |
| **Hand estimate** | **−20.8 dB** | **−2.4 dB** | 3.5 dB | 5.2 dB |
| **Probe CG, 12.5 ps** | **−21.145 dB** | **−2.69 dB** | +6.21 dB | **+6.80 dB** |
| DC power | 3.137 mW | 9.381 mW | 9.394 mW | 9.402 mW |
| Tail `Vds` − `Vdss`, LO on | 15.1 mV | 94.0 mV | 94.5 mV | 97.6 mV |
| RF pair `Vce`, LO on | 0.806–1.012 V | 0.446–0.619 V | 0.539–0.700 V | 0.541–0.733 V |
| Quad `Vce`, LO on | 0.607–0.815 V | 0.518–0.698 V | **0.072**–0.638 V | 0.364–0.784 V |
| Verdict | control: reproduces −21.1 dB | gain capped by the 0.25 V drop | rejected: the quad saturates | chosen |
| V5 record | [−21.145 dB](../sim/v5-design-cg/records/2026-12-20T230042418439Z-v5.json), 3.1366 mW | not recorded | not recorded | [+6.804 dB](../sim/v5-design-cg/records/2026-12-24T114707828947Z-v5.json), 9.4020 mW |

Reading of the rows:

- **Control.** The V5 records read −21.145 dB and the probe reads the same.
  The estimate in dB: `k_in` −6.4, the single-ended 1/2 −6.0, the 2/π factor
  −3.9, `gm·R_L,diff` (4.7 mS · 283 Ω = 1.34) +2.5, the power-gain offset −7.0;
  total −20.8. Row R5 needs `gm·R_L,diff·η` near 46 where the control has 1.3
  and the chosen cell has 27.
- **Plain pull-up.** `gm` rises 22.4 dB (4.7 → 62 mS), but the pull-up must
  fall from 198 Ω to 110 Ω to stay inside 0.25 V, which gives back 3.9 dB of
  load. Net +18.5 dB. A 220 Ω pull-up at this current was
  checked at DC only: the pins sit at 1.285 V, 0.27 V below the floor, so the
  on-switch would drop under 0.2 V at the LO peaks. Plain resistor loads
  cannot reach 10 dB on this supply: the drop they need grows as fast as the
  load that would give the gain.
- **Resistor bleed.** The probe reads +6.2 dB, but the quad's `Vce` falls to
  0.07 V. A resistor from VDD to the gm collector sees the collector move by
  the full 0.22 V LO amplitude: its current swings by 0.222/400 = 0.56 mA at
  twice the LO frequency, between 0.10 and 0.66 mA per leg. The switch current
  peaks exactly when the on-switch's emitter is highest, so the IF pins drop
  0.6 V and the quad saturates. The gain comes with the switches cutting off
  part of each cycle, and the record would flag `vce` outside the window. A
  larger bleed resistor reduces the swing only by bleeding less.
- **PMOS bleed (chosen).** A saturated PMOS source holds its current against
  the collector's LO swing: 1.98–2.12 mA per leg in the probe against
  0.10–0.66 mA for the resistor. What modulation remains (switch current
  0.24–0.38 mA) is capacitive current at twice the LO frequency, drawn by the
  source's output capacitance and the RF device's collector
  ([Bleed variants](#bleed-variants)), plus a ±8 mV wobble of the source's
  gate, which hangs on the bias string. The quad's `Vce` stays above 0.36 V.

## The chosen design

`design/generate.py` carries the sizes. Changes against the control:

- RF pair Nx=2 → 8 (0.295 mA per stripe), tail 0.267 → 4.73 mA
  (`VBIAS_EN` 0.34 → 0.63 V), the tail sink now in strong inversion with
  99 mV of DC margin instead of 17 mV.
- Pull-ups 198 → 680 Ω, so the pins carry 0.29 mA at 196 mV and sit at
  1.604 V.
- Two `sg13_lv_pmos` bleed sources, 2.07 mA each, from VDD into the gm
  collectors. The quad and the pull-ups carry the remaining 0.29 mA per leg.
- The bias string draws 0.25 mA per base instead of 0.74 mA. The `bp` string
  has a third tap at 0.80 V for the bleed gates; the `bn` string repeats the
  three resistors so both base networks stay identical to the ohm.

DC power at the typical corner is 9.40 mW: 8.5 mW in the tail path (4.73 mA,
of which 4.14 mA is bled to ground) and 0.9 mW in the two bias strings.

## Bleed variants

[Issue #243](https://github.com/2AMLogic/sg13g2-mixer/issues/243). **All
figures in this section are probe legs** (simulated, typical corner, the
method of "Three sources of numbers"), not evidence. The committed design is
unchanged. The probe run on the committed cell, the control, reads
**+6.804 dB**, as its V5 record does. `Vce` ranges here are read on the
simulator's own time points, so the control's quad minimum is 0.359 V (the V5
record's worst), where the table above and the issue quote 0.364 V.

### Variants

| Label | Change to the committed cell |
|---|---|
| control | none: bleed `w=84u l=0.5u ng=4`, gate at 0.80 V |
| narrow, 0.65 V | bleed `w=42u ng=2`; both bias strings re-divided, `l` 6.38/12.27 µm → 8.80/9.85 µm (total unchanged) |
| cap | `cap_cmim` `w=50u l=50u` from the bleed gate node `pg` to VSS |
| both | narrow, 0.65 V, plus cap |
| narrow, 0.55 / 0.52 / 0.50 V | as narrow, strings at 10.35/8.30, 10.83/7.82 and 11.14/7.51 µm, to win back the bleed current |
| ideal | not buildable: a DC current source of 2.047 mA per leg in place of each PMOS, as a bound |

Half the width at 0.65 V delivers 1.57 mA per leg, not the control's
2.05 mA. The difference goes through the quad and the pull-ups, which is why
the lower gate voltages were added.

### Adoption rule

A variant is adopted only if all four hold:

1. its probe gain is higher than the control's;
2. the bleed and tail devices stay saturated throughout, under LO drive;
3. the pull-up drop, averaged under LO drive, is at most 0.25 V;
4. its quad `Vce` minimum is not below the control's (0.359 V). The 0.25 V
   allowance exists to keep the quad at or above 0.4 V, and the control is
   already under that floor, so gain bought by going further under it does
   not count.

The drop under LO drive is used because that is when the headroom matters. On
the control it is 211 mV (196 mV at DC with the LO off), so the rule allows
about 804 Ω, not only the committed 680 Ω.

### At the committed 680 Ω pull-up

DC power is 9.40 mW in every row (R13 target < 10 mW). "Margin" is the
minimum of `Vds` − `Vdss` under LO drive.

| Variant | CG (dB) | Drop (mV) | Quad `Vce` (V) | RF pair `Vce` (V) | Bleed / tail margin (mV) | Bleed mean current (mA) | Switch peak (mA) |
|---|---:|---:|---:|---:|---:|---:|---:|
| control | +6.80 | 211 | 0.359–0.790 | 0.538–0.733 | 203 / 98 | 2.05 | 0.58 |
| narrow, 0.65 V | +7.08 | **535** | **0.116**–0.490 | 0.496–0.685 | 143 / 97 | 1.57 | 1.02 |
| cap | +6.70 | 212 | 0.355–0.793 | 0.535–0.738 | 195 / 98 | 2.05 | 0.66 |
| both | +7.07 | **535** | **0.116**–0.486 | 0.493–0.689 | 134 / 97 | 1.57 | 1.05 |
| narrow, 0.55 V | +7.00 | **290** | 0.298–0.725 | 0.524–0.720 | 38 / 97 | 1.93 | 0.67 |
| narrow, 0.52 V | +6.69 | 216 | 0.358–0.781 | 0.538–0.731 | 5 / 98 | 2.04 | 0.56 |
| narrow, 0.52 V, plus cap | +6.61 | 217 | 0.361–0.780 | 0.533–0.735 | **−6** / 97 | 2.04 | 0.60 |
| narrow, 0.50 V | +6.38 | 169 | 0.396–0.804 | 0.550–0.739 | **−17** / 98 | 2.11 | 0.49 |
| ideal | +7.41 | 211 | 0.410–0.720 | 0.524–0.744 | — / 97 | 2.05 | 0.53 |

### With the pull-up picked by the 0.25 V rule

| Variant | Pull-up (Ω) | Drop (mV) | CG (dB) | Quad `Vce` (V) | RF pair `Vce` (V) | Bleed / tail margin (mV) | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| control | 804 | 250 | +7.39 | 0.302–0.778 | 0.538–0.733 | 203 / 98 | fails 4 |
| narrow, 0.65 V | 316 | 249 | +3.88 | 0.420–0.706 | 0.498–0.693 | 136 / 97 | fails 1 |
| cap | 801 | 250 | +7.28 | 0.295–0.782 | 0.535–0.738 | 195 / 98 | fails 4 |
| both | 316 | 249 | +3.88 | 0.424–0.703 | 0.495–0.695 | 128 / 97 | fails 1 |
| narrow, 0.55 V | 584 | 250 | +6.42 | 0.351–0.745 | 0.524–0.720 | 38 / 97 | fails 1, 4 |
| narrow, 0.52 V | 786 | 249 | +7.20 | 0.311–0.769 | 0.538–0.731 | 5 / 98 | fails 4 |
| narrow, 0.50 V | 1003 | 250 | +7.65 | 0.273–0.784 | 0.550–0.738 | −17 / 98 | fails 2, 4 |
| ideal | 804 | 250 | +8.00 | 0.365–0.693 | 0.524–0.744 | — / 97 | bound, not a device |

### Result

**No variant is adopted.**

- The gate bypass cuts the PMOS channel current's ripple from 0.15 to
  0.06 mA peak to peak, but not the capacitive current at its drain (0.11 →
  0.13 mA peak at 2 f_LO). The gain falls by 0.10 dB and the switch peak rises.
- Half the width has to be driven 0.25–0.3 V harder to carry the same
  current, which leaves the PMOS with 5 mV of saturation margin or none, and
  no usable reduction of the switch peak.
- Even the ideal source leaves a switch peak of 0.53 mA, so the peak cannot
  be brought near its average by changing the bleed.
- The 1.2 kΩ pull-up of the earlier estimate does not fit the 0.25 V rule at
  this pin current: 0.31 mA × 1.2 kΩ is about 0.37 V.

One change does raise the gain without touching the bleed: an 804 Ω pull-up
reads +7.39 dB (+0.6 dB) inside the 0.25 V average drop, at a quad `Vce`
minimum of 0.302 V instead of 0.359 V. Condition 4 rejects it. Accepting a
deeper excursion outside model validity for that gain would be a decision
for its own record.

**RF drive and match.** Moving the gate voltage or adding the capacitor
changes what `bp` sees through the bias string. The driven-base voltage over
open-circuit source voltage, `k_in`, is 0.4695 on the control, 0.4692 with
the capacitor and 0.471–0.477 on the narrow variants (at most +0.14 dB of
their gain readings is drive rather than bleed). The RF pin voltage over the
same source voltage moves from 0.482 to at most 0.486. Both `bp` and `bn`
strings were re-divided together, so record 0007's identical base networks
hold in every row; the capacitor sits on `pg` only.

## What limits the gain

The chosen cell converts at +6.804 dB in its V5 record (+6.80 dB in the
probe), 27.9 dB above the control and 3.2 dB under the R5 target of
> 10 dB. Three fixed costs account for it:

1. **IF headroom, 0.25 V.** The 1.74 V LO common mode plus the 0.22 V per-side
   swing puts the on-switch's emitter at 1.15 V. With 0.4 V of `Vce` the pins
   cannot go below 1.55 V. Every load option above is capped by this one
   number: a 1 kΩ pull-up would need the switch current below 0.25 mA.
2. **The 50 Ω shunt termination**, −6.4 dB, and the single-ended drive's
   factor 1/2, −6.0 dB. Both belong to the topology of record 0006.
3. **Current at twice the LO frequency through the quad.** The gm collector
   swings 0.15 V peak to peak at 4.86 GHz, and the capacitance on that node
   draws its current through the quad: the switch current peaks at 0.58 mA
   although its average is near 0.3 mA, the IF pins move, and the quad's `Vce`
   dips to 0.36 V. The bleed source's drain is only part of that capacitance:
   0.11 mA peak of 2 f_LO current (about 50 fF), against 0.07 mA (about 32 fF)
   into the Nx=8 RF device's collector (magnitudes from a probe leg with 0 V
   ammeters in series with each). See [Bleed variants](#bleed-variants).

What would move it. None is done here.

- A different bleed sizing or a gate bypass capacitor was tried and is not
  adopted ([Bleed variants](#bleed-variants)). An ideal current source in
  place of the bleed, which no transistor can beat on capacitance, reads
  only +0.6 dB over the committed cell at the same pull-up.
- A lower LO common mode would trade RF-pair `Vce` for pull-up drop. At
  1.60 V the RF pair keeps 0.4 V at the crossing and the drop allowance
  grows to 0.39 V: by the first-order model about +2 dB from a larger
  pull-up, which the quad's `Vce` under LO drive would have to confirm. This
  changes what the block requires of the LO driver and needs its own record.
- More tail current is the remaining lever on `gm`, and 4.7 mA already costs
  8.5 mW of the 10 mW target.

An earlier estimate here gave about +1.8 dB for the bleed change and about
9 dB with both pull-up levers. The bleed variants do not support the first
figure, so the second is withdrawn. The R5 target of
> 10 dB is therefore not a sizing change away on this supply and LO common
mode: it needs a decision on the load or on the LO interface, which this
record leaves open.

Noise, linearity, match and isolation are not measured here. The bleed adds
a PMOS channel-noise current at the gm collectors, and each bias string
presents 1.56 kΩ to its base against the control's 0.61 kΩ; both are for
B-NF and B-S11 to read.
