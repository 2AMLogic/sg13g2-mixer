# Mixer design

Edit `generate.py` to change the device connections or dimensions. From the
repository root, regenerate the SPICE subcircuit and check its committed bytes.
The current sizing is decided in
[record 0007](../spec/decision-records/0007-pmos-bleed-sizing.md); the load
options it was chosen from are compared in [SIZING.md](SIZING.md). The tail
and bleed gates are set by the cell's on-chip bias with a logic enable,
[record 0010](../spec/decision-records/0010-on-chip-bias.md) (status
`proposed`), which replaces the external 0.63 V of record 0007.

```sh
python3 -I design/generate.py
python3 -I design/generate.py --check
```

### Port order

```spice
.subckt sg13g2_mixer RF LO_P LO_N IF_P IF_N EN VDD VSS
```

| Port | Connection |
|---|---|
| RF | Single-ended 50 Ω source referred to VSS. The on-chip termination precedes the MIM coupling capacitor. |
| LO_P, LO_N | DC-coupled differential sine source, 50 Ω per leg, low-side LO, 0 dBm total available at nominal R3 drive. Set the source common mode to 1.74 V at nominal supply. |
| IF_P, IF_N | Differential collector outputs with internal pull-ups. Connect the external R9 load of 1 kΩ in parallel with 2 pF directly across the pins. |
| EN | Logic enable. Drive EN to VDD to enable the reference or to VSS to disable the tail and bleeds. The pin drives two on-chip resistor dividers. At 1.80 V, 27 °C, the high driver sources 35.25 µA and the low driver sinks 44.01 µA. The nominal disabled cell draws 1.026 mA from VDD. [Bias and enable measurements](../spec/decision-records/0010-on-chip-bias.md#terminal-voltage-and-geometry-checks) |
| VDD, VSS | Nominal 1.80 V supply and substrate/ground reference. |

### Cold start and nominal DC smoke

On x86_64 Linux, follow steps 1 and 2 of the [toolchain cold start](../sim/smoke-hbt/README.md#cold-start-from-a-clean-checkout)
to populate `.tools/pdk` and build ngspice 46. Extract the Verilog-A sources
from the same PDK archive. The model build uses Bash, curl, jq, sha256sum,
GNU tar, dpkg-deb and a system linker (tested with GNU ld 2.42).

```sh
export PDK_ROOT="$PWD/.tools/pdk" NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice"
tar -xzf .tools/dl/pdk.tar.gz -C "$PDK_ROOT" --strip-components=1 --wildcards \
  '*/ihp-sg13g2/libs.tech/verilog-a/psp103/*' \
  '*/ihp-sg13g2/libs.tech/verilog-a/r3_cmc/*'
design/build-osdi.sh
python3 -I design/dc_smoke.py
```

With an existing pinned PDK tree containing the models and Verilog-A inputs,
set `PDK_ROOT` to its parent and run the last two commands. The model build
verifies the compiler and LLVM downloads, then the two compiled binaries.
The smoke rechecks the SPICE library closures, OSDI hashes and simulator
major before running one batch in a temporary directory. The MOS card also
declares unused NQS variants. The tail instance selects the quasi-static
PSP103 model with the PDK default `rfmode=0`.

The DC fixture grounds RF through 50 Ω, sets both LO sources to 1.74 V
through 50 Ω each (zero differential drive), connects the R9 load, and
drives EN with 1.80 V. At 27 °C, 1.80 V and `hbt_typ / mos_tt / res_typ / cap_typ`,
ngspice 46 reports the following simulated terminal voltages and VBIC collector
currents per emitter stripe (the netlist with the on-chip bias, record 0010).

| HBT instances | Nx each | Vce (V) | Vbe (V) | Ic/Nx (mA) | DC state |
|---|---:|---:|---:|---:|---|
| gm_p, gm_n | 8 | 0.53323 | 0.82534 | 0.29564 | Forward active, equal RF leg currents |
| sw_lp, sw_ln, sw_rp, sw_rn | 1 | 0.65781 | 0.80309 | 0.15177 | Forward active, each LO pair splits its leg current equally |

Each IF pin sits at 1.59471 V: the 680 Ω pull-up carries the 0.30 mA that the
PMOS bleed sources leave in each leg, while the tail sinks 4.73629 mA at
Vds = 0.40367 V against PSP's saturation voltage of 0.30404 V. Each bleed
source delivers 2.06117 mA with 0.86310 V from source to drain against
0.46364 V. The driven base sits at 1.229 V and each RF collector at 0.937 V,
so the RF pair's base-collector junction is forward by 0.29 V; its
small-signal conductance is 3 × 10⁻¹⁰ of the transconductance, which is what
"forward active" is tested as here ([record 0007](../spec/decision-records/0007-pmos-bleed-sizing.md)).
The command checks every HBT individually (model window, 1.6 V `Vce` limit,
conduction above 0.05 mA per stripe, base-collector conductance at most 10⁻³
of `gm`), every analog MOS device's saturation headroom (the tail sink, both bleed
sources and the four devices of the bias reference), 1% branch-current balance
and a 1 mV differential IF offset limit, and prints the supply current and
the enable input current. These tolerances apply to the symmetric DC smoke.
The nominal gate voltages are 0.630 V at the tail and 0.804 V at the bleeds.
VDD supplies 5.447 mA and EN supplies 35.25 µA, for 9.869 mW total.
The three pinned-engine spot checks and historical PVT data are in
[`sim/dc-pvt`](../sim/dc-pvt/README.md). The
[topology decision](../spec/decision-records/0006-gilbert-mixer.md) records
the separate LO-on checks required for V5.
