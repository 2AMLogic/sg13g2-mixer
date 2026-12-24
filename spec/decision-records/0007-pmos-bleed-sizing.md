# 0007 — Second sizing of the Gilbert core: PMOS current bleeding

- Status: proposed
- Date: 2026-12-24
- Issue: [#234](https://github.com/2AMLogic/sg13g2-mixer/issues/234)
- Supersedes: the sizing statements of [record 0006](0006-gilbert-mixer.md)
  listed below. The topology, the ports and the RF and LO interfaces of
  record 0006 are unchanged.

## Decision

Keep the Gilbert core of record 0006 and re-size it for conversion gain. The
first cell read −21.145 dB against the R5 target of > 10 dB
([V5 record](../../sim/v5-design-cg/records/2026-12-20T230042418439Z-v5.json)).
The comparison of load options, with hand estimates and simulated gain, DC
power and headroom, is [`design/SIZING.md`](../../design/SIZING.md); this
record states what was chosen and why.

| Element | Record 0006 | This record |
|---|---|---|
| RF pair | 2 × `npn13G2`, Nx = 2 | 2 × `npn13G2`, Nx = 8 |
| Switching quad | 4 × `npn13G2`, Nx = 1 | unchanged |
| Tail sink | 1 × `sg13_lv_nmos` `w=120u l=0.5u ng=24`, `VBIAS_EN` 0.34 V, 0.267 mA | same device at `VBIAS_EN` 0.63 V, 4.73 mA |
| Bleed | none | 2 × `sg13_lv_pmos` `w=84u l=0.5u ng=4`, sources at VDD, drains at the RF-pair collectors, 2.07 mA each |
| Bleed gate bias | none | a third tap of the `bp` bias string, 0.80 V |
| Base bias | VDD-to-VSS dividers, 0.74 mA per base, 0.61 kΩ Thevenin | three-resistor strings, 0.25 mA per base, 1.56 kΩ Thevenin; the `bn` string repeats the tap so both base networks are identical |
| IF pull-ups | 198 Ω per pin | 680 Ω per pin |
| RF termination, LO termination, coupling and reference capacitors | — | unchanged |

Why bleeding, and why a PMOS source. The pull-up drop is limited to about
0.25 V by the 1.74 V LO common mode: under LO drive the on-switch's emitter
rises to 1.15 V and its `Vce` must stay at or above 0.4 V. A plain resistor
load at a 4.7 mA tail then reads −2.7 dB: the pull-up has to be 110 Ω. A
bleed source lets the RF pair run at 2.36 mA per leg for its `gm` while the
quad and the pull-ups carry 0.29 mA. The bleed source must hold its current
while its drain moves by the 0.22 V LO amplitude: a bleed resistor does not
(its current swings between 0.10 and 0.66 mA at twice the LO frequency, the
quad saturates, `Vce` falls to 0.07 V), a saturated PMOS does (1.98–2.12 mA).
The sizing note gives the numbers for all four options.

The enable bias moves from 0.34 V to 0.63 V because the same tail device now
works in strong inversion: 0.40 V of drain-source voltage against PSP's
0.30 V `Vdss`, where the first cell had 17 mV of margin in weak inversion.

## What this supersedes in record 0006

- "Two Nx=2 RF devices, four Nx=1 switches": the RF pair is Nx = 8.
- "One quasi-static PSP103 tail sink … This is the only MOS device": two
  `sg13_lv_pmos` bleed sources join it. All three use the quasi-static PSP103
  model through `cornerMOSlv.lib`.
- "On-chip poly collector loads return both IF outputs to VDD": still true;
  the loads are 680 Ω and carry 0.29 mA per pin, not the whole tail current.
- The nominal `VBIAS_EN` of 0.34 V is 0.63 V.
- The DC smoke's forward-active test. Record 0006 requires each HBT to conduct
  "with its base–collector junction at zero or reverse bias". At a multi-mA
  tail the RF pair's base (tail voltage plus `Vbe`) necessarily sits above its
  collector, which the LO common mode fixes at `V_LO,cm − Vbe_sw`: the BC
  junction is forward by 0.29 V at DC and by 0.10–0.26 V under LO drive. The
  requirement it stood for, a device whose BC junction carries no current,
  is now tested directly: the junction's small-signal conductance (VBIC
  `gmu`) must be at most 10⁻³ of the device transconductance. The RF pair
  reads 3 × 10⁻¹⁰. [DC smoke](../../design/README.md#cold-start-and-nominal-dc-smoke)

## Device eligibility and model selection

Each primitive has a matching vendor-cell comparison with the pinned PDK LVS
runset. [Coverage report](../../layout/lvs-device-coverage/README.md)

| Primitive | Use in the mixer | Vendor-cell runset report |
|---|---|---|
| npn13G2 | Two Nx=8 RF devices (0.295 mA per stripe), four Nx=1 switches (0.145 mA per stripe at the LO crossing). Native ngspice VBIC. | [match](../../layout/lvs-device-coverage/npn13G2/npn13G2.lvs-pdk-runset.2026-11-20.json) |
| rppd | RF and LO terminations, the three bias resistors of each base string and the IF pull-ups, bodies at VSS. | [match](../../layout/lvs-device-coverage/rppd/rppd.lvs-pdk-runset.2026-11-20.json) |
| cap_cmim | RF input coupling and reference-base bypass. | [match](../../layout/lvs-device-coverage/cap_cmim/cap_cmim.lvs-pdk-runset.2026-11-20.json) |
| sg13_lv_nmos | One PSP103 tail sink, source and bulk at VSS. | [match](../../layout/lvs-device-coverage/sg13_lv_nmos/sg13_lv_nmos.lvs-pdk-runset.2026-11-20.json) |
| sg13_lv_pmos | Two PSP103 bleed sources, sources and n-wells at VDD. | [match](../../layout/lvs-device-coverage/sg13_lv_pmos/sg13_lv_pmos.lvs-pdk-runset.2026-11-20.json) |

No other device type is used.

## Operating point and V5

Nominal DC, `hbt_typ / mos_tt / res_typ / cap_typ`, 27 °C, 1.80 V, LO
undriven ([DC smoke](../../design/README.md#cold-start-and-nominal-dc-smoke)):
RF pair `Vce` 0.535 V, `Vbe` 0.825 V; quad `Vce` 0.666 V, `Vbe` 0.802 V; IF
pins at 1.604 V; tail sink `Vds` 0.403 V against `Vdss` 0.304 V; bleed
sources 0.862 V against `Vdss` 0.465 V. DC power 9.40 mW, against the R13
target of < 10 mW at this one corner.

Under LO drive, from the V5 record of the chosen cell:

- The RF pair stays inside the npn13G2 model window (`Vce` 0.54–0.73 V,
  `Vbe` 0.823–0.827 V, 0.31 mA per stripe at peak).
- The switching quad leaves it by construction: `Vbe` falls to 0.38 V when a
  switch is off. Its `Vce` also dips below 0.4 V, to 0.36 V, at the LO peaks,
  because the bleed source's output capacitance drives a displacement current
  through the quad at twice the LO frequency. The cell is therefore reported
  outside model validity and carries no row credit.
- No HBT exceeds 1.6 V peak `Vce`.
- The tail sink stays saturated throughout, with its margin stated in the
  record; so do both bleed sources.

The gain stays under the R5 target. The sizing note names the limits: the
0.25 V pull-up allowance under the 1.74 V LO common mode, the 50 Ω shunt
termination and the single-ended drive, and the bleed modulation. The R5
target is not a sizing change away on this supply and LO common mode.

## Negative control

With `VBIAS_EN` at 0 V the tail sink is off and the cell must not convert.
`sim/v5-design-cg/bench.py --vbias-en 0` runs the same four legs, marks the
record as a control run rather than design evidence, and applies the bench's
gain floor: a nominal-drive conversion gain below −30 dB fails the bench as
a collapsed cell instead of being reported as a reading. The
[control record](../../sim/v5-design-cg/records/2026-12-24T114727402Z-v5-negative-control-vbias-0v.json)
reads −219.8 dB (the IF bin at the numerical floor, 0.14 pV peak) at 0.90 mW
and fails: conversion gain collapses by 226.6 dB against the enabled cell.

## Consequences

- The bench's device report covers every MOS device of `design/generate.py`
  (`MOSS`), and its `dut` text is generated from the same module, so a device
  added to the design cannot go unreported.
- Noise figure, linearity, input match and isolation are unmeasured on this
  cell. The bleed sources add channel noise at the RF-pair collectors, and
  each bias string presents 1.56 kΩ to its base instead of 0.61 kΩ; B-NF and
  B-S11 read both. [#235](https://github.com/2AMLogic/sg13g2-mixer/issues/235) measures
  the match on the re-sized pair.
- The bleed current is set by a resistive tap and one overdrive: it moves
  with the PMOS threshold over PVT, and with it the switch current and the IF
  pin voltage. A PVT box or a mismatch run on this cell would state that
  spread; none is recorded here.
- The LO interface of record 0006 is unchanged: 1.74 V common mode, R3 drive.
