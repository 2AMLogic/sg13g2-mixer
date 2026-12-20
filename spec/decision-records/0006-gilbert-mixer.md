# 0006 — Gilbert switching quad with a single-ended RF differential pair

Selected for the first schematic on 2026-12-20 under [issue #222](https://github.com/2AMLogic/sg13g2-mixer/issues/222).

Use a double-balanced SiGe HBT Gilbert core for the 2.4 GHz low-side
downconverter. Its lower emitter-coupled HBT pair serves as the active
single-to-differential RF stage. A MIM capacitor couples the RF pin to one
base. A second MIM capacitor AC-grounds the other base. With a shared tail
current, increasing the first collector current decreases the second. The
opposite-phase currents feed two LO-driven HBT pairs whose collectors are
cross-connected at IF_P and IF_N. This combines the phase splitter and the RF
transconductor in one pair, saving a gain stage on the 1.80 V supply.

A shunt poly resistor near 50 Ω establishes the first-pass input termination.
It costs signal power and adds thermal noise. The inductorless interface
targets R2 across 2400–2483.5 MHz. Matching the resistor at DC cannot
establish the LO-on input impedance of the coupled transistor network.
B-S11 must measure S11 < −10 dB across the band. [Ratified targets and bench definitions](../target-spec.md)

### Bias, LO and IF interfaces

Matched VDD-to-VSS dividers set the RF bases' DC common mode. A low-voltage
NMOS sinks the tail current from the common emitters. Its external analog
VBIAS_EN sets the operating point and can pull the gate low to disable the
core. The MOS sink uses less voltage headroom than a third stacked HBT
operating inside the HBT card's 0.4 V minimum Vce.

The quad bases take DC-coupled LO_P and LO_N, terminated on chip at about
100 Ω differential. The driver supplies LO common mode (1.74 V at nominal
VDD). R3 specifies a low-side sine, 0 dBm total available from two 50 Ω
source legs, or 894 mV peak differential **open circuit**. The delivered
swing depends on the loaded port. On-chip poly collector loads return both
IF outputs to VDD. The external R9 load spans IF_P to IF_N, 1 kΩ ∥ 2 pF at
the nominal 9.765625 MHz IF. B-CG must use that load to measure delivered
power and average the block supply current for R13. [Port order and DC fixture](../../design/README.md)

### Device eligibility and model selection

Each listed primitive has a matching vendor-cell comparison with the pinned
PDK LVS runset. These reports establish device eligibility. Mixer-level LVS
requires the future layout.

| Primitive | Use in the mixer | Vendor-cell runset report |
|---|---|---|
| npn13G2 | Two Nx=2 RF devices, four Nx=1 switches. Substrates return to VSS. Native ngspice VBIC. | [match](../../layout/lvs-device-coverage/npn13G2/npn13G2.lvs-pdk-runset.2026-11-20.json) |
| rppd | RF and LO terminations, base dividers and IF pull-ups, bodies at VSS. The PDK subcircuit instantiates R3_CMC. | [match](../../layout/lvs-device-coverage/rppd/rppd.lvs-pdk-runset.2026-11-20.json) |
| cap_cmim | RF input coupling and reference-base bypass. Native ngspice capacitor model. | [match](../../layout/lvs-device-coverage/cap_cmim/cap_cmim.lvs-pdk-runset.2026-11-20.json) |
| sg13_lv_nmos | One quasi-static PSP103 tail sink, source and bulk at VSS. This is the only MOS device. | [match](../../layout/lvs-device-coverage/sg13_lv_nmos/sg13_lv_nmos.lvs-pdk-runset.2026-11-20.json) |

The DC run uses the verified HBT, LV MOS, resistor and capacitor libraries
from the same PDK revision. PSP103 and R3_CMC are rebuilt from that revision
and checked against the Linux x86_64 binary hashes. [PDK inputs](../../sim/pdk-artifact.json) · [Compiler and artifact pins](../../sim/toolchain.json)

### Operating limits and V5

At zero differential LO, the switches share current. The smoke requires each
HBT to conduct above 0.05 mA per stripe with its base–collector junction at
zero or reverse bias. The measured nominal point leaves 17 mV of tail-sink
saturation margin and about 26 mV from each IF collector to VDD. That limited
headroom makes large-signal gain, compression and bias over PVT open questions.
[Nominal DC measurements](../../design/README.md#cold-start-and-nominal-dc-smoke)

V5 begins with one typical LO-on B-CG cell. Record each HBT's extrema over
the analysis window, including the low Vbe and Vce excursions as switches
commutate. The npn13G2 model window is Vbe 0.65–0.96 V, Vce 0.4–2.0 V,
Ic/Nx < 3 mA, Nx 1–10 and −40 to +125 °C. Flag excursions outside model
validity and exclude those cells from row credit. Peak Vce above 1.6 V is a
separate reliability finding even inside the measured model range. Recheck
tail compliance under LO drive. Conversion gain, RF match, power, noise and
isolation still require their respective benches. The KA3 stop applies to
B-NF. [Validation plan](../target-spec.md) · [B-NF decision record](0005-b-nf-source-calibration.md)
