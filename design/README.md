# Mixer design

Edit `generate.py` to change the device connections or dimensions. From the
repository root, regenerate the SPICE subcircuit and check its committed bytes.
The current sizing is decided in
[record 0007](../spec/decision-records/0007-pmos-bleed-sizing.md); the load
options it was chosen from are compared in [SIZING.md](SIZING.md).

```sh
python3 -I design/generate.py
python3 -I design/generate.py --check
```

### Port order

```spice
.subckt sg13g2_mixer RF LO_P LO_N IF_P IF_N VBIAS_EN VDD VSS
```

| Port | Connection |
|---|---|
| RF | Single-ended 50 Ω source referred to VSS. The on-chip termination precedes the MIM coupling capacitor. |
| LO_P, LO_N | DC-coupled differential sine source, 50 Ω per leg, low-side LO, 0 dBm total available at nominal R3 drive. Set the source common mode to 1.74 V at nominal supply. |
| IF_P, IF_N | Differential collector outputs with internal pull-ups. Connect the external R9 load of 1 kΩ in parallel with 2 pF directly across the pins. |
| VBIAS_EN | Analog gate bias for the LV NMOS tail sink. Use 0.63 V for the nominal enabled operating point (4.73 mA). Pull to VSS to turn off the sink. The base dividers continue to draw current. |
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
enables the sink. At 27 °C, 1.80 V and `hbt_typ / mos_tt / res_typ / cap_typ`,
ngspice 46 reports the following simulated terminal voltages and VBIC collector
currents per emitter stripe.

| HBT instances | Nx each | Vce (V) | Vbe (V) | Ic/Nx (mA) | DC state |
|---|---:|---:|---:|---:|---|
| gm_p, gm_n | 8 | 0.53511 | 0.82525 | 0.29495 | Forward active, equal RF leg currents |
| sw_lp, sw_ln, sw_rp, sw_rn | 1 | 0.66553 | 0.80166 | 0.14503 | Forward active, each LO pair splits its leg current equally |

Each IF pin sits at 1.60385 V: the 680 Ω pull-up carries the 0.29 mA that the
PMOS bleed sources leave in each leg, while the tail sinks 4.72520 mA at
Vds = 0.40322 V against PSP's saturation voltage of 0.30377 V. Each bleed
source delivers 2.06917 mA with 0.86167 V from source to drain against
0.46453 V. The driven base sits at 1.228 V and each RF collector at 0.938 V,
so the RF pair's base-collector junction is forward by 0.29 V; its
small-signal conductance is 3 × 10⁻¹⁰ of the transconductance, which is what
"forward active" is tested as here ([record 0007](../spec/decision-records/0007-pmos-bleed-sizing.md)).
The command checks every HBT individually (model window, 1.6 V `Vce` limit,
conduction above 0.05 mA per stripe, base-collector conductance at most 10⁻³
of `gm`), every MOS device's saturation headroom, 1% branch-current balance
and a 1 mV differential IF offset limit. These tolerances apply to the
symmetric DC smoke. The [topology decision](../spec/decision-records/0006-gilbert-mixer.md)
records the separate LO-on checks required for V5.
