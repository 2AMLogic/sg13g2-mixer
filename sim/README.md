# sim

Simulation tooling and benches. Nothing here states a spec-row result; the
spec is owned by `spec/` (issue #2).

| Path | What |
|---|---|
| `pdk.json` | What this block uses from the PDK: fetch method, install layout, devices exercised so far. Carries no pin — it is mutable and no gate reads it |
| `pdk-artifact.json` | Upstream release, commit, install subtree and hashes of the HBT library closure. The mixer profile adds the LV MOS, resistor and capacitor closures. |
| `toolchain.json` | ngspice 46 source tarball and hash, Python floor (3.10), mixer OSDI build and artifact hashes |
| `tools/verify_pdk.py` | Integrity gate: refuses on any mismatch before a simulator starts |
| `tools/tests/` | Negative control: tampered / missing / unlisted model files are rejected |
| `smoke-hbt/` | One `npn13G2` DC op + short transient; cold-start steps in its README |
| `bench/` | Shared known-answer bench mechanics (M1–M7 of [record 0002](../spec/decision-records/0002-shared-bench-mechanics.md)): `lib/coherent.py` and `lib/convergence.py` written here, `lib/coherence.py`, `lib/psd.py`, `lib/nfcommon.py`, `lib/iip3.py`, `lib/noisefactor.py` stamped copies tracked in `reuse.lock.json`; plus the shared runner, the sibling-bench loader `sibling.py`, the numpy venv helper and `preflight.py`, the design-stage PDK/OSDI gate every design entry point shares |
| `ka1-ideal-multiplier/` | V3 check 1: ideal behavioural multiplier, B-CG within 0.05 dB; record + cold start in its README |
| `ka2-switch-mixer/` | V3 check 2: hard-switched ideal mixer, IF = 2/π × RF within 0.1 dB |
| `ka5-window-coherence/` | V3 check 5: one coherent tone, rectangular FFT / Hann FFT / independent DFT within 0.05 dB |
| `ka3-ideal-multiplier-noise/` | V4 check 3: ideal multiplier from a 290 K 50 Ω source, SSB NF 3.01 dB / DSB NF 0 dB within the stated statistical error; added output noise of known PSD returns the closed-form NF |
| `ka4-polynomial-iip3/` | V4 check 4: ideal multiplier behind a cubic, IIP3 within 0.5 dB with the 3:1 slope |
| `v5-design-cg/` | V5 first design cell: B-CG of `design/mixer.spice` at the typ corner (−40 and −46 dBm, 12.5 and 6.25 ps legs) with the per-HBT model-validity report, the LO-on saturation margins of every analog MOS device, the DC power and a gain floor that fails a collapsed cell; `--en` runs a control at another enable level (0 V: the disabled negative control); a reading of R5 at one corner, no row claimed; each `ngspice -b` leg under a wall-clock cap its README states |
| `dc-pvt/` | DC operating point of the mixer core over the PVT corner box (45 points: five LV MOS sets, −40/27/125 °C, 1.62/1.80/1.98 V), for the record-0007 netlist with its external 0.63 V (`fixed-vbias-0v63.spice`) and for the on-chip bias with its logic enable ([record 0010](../spec/decision-records/0010-on-chip-bias.md)): tail and bleed currents, the smallest MOS saturation margin per point, HBT window flags, supply current and power; the disabled point; the enable-step start-up at the cold, slow point with and without the start-up path. Pre-composed decks run by `klt sim` on the batch fleet with the pinned model libraries and OSDI binaries shipped beside them; no row claimed |
| `s11-design/` | B-S11 (R2): RF input match from a single-tone transient. Known answers on passive loads (50 Ω, 100 Ω, RC, a switched resistor) with two negative controls, then `--design` reads `design/mixer.spice` at the typ corner at band low, middle and high with the LO at the R3 level and with it off, with the V5 model-validity report; a reading of R2 at one corner, no row claimed; each leg under the same 20 min cap |
| `iso-design/` | B-ISO (R10–R12): port isolation from two transient runs (RF silent, RF on). Known answers on a linear RC coupling network with an LO-referral negative control, then `--design` reads `design/mixer.spice` at the typ corner at mid band; a tone below 1 nV peak is reported as a numerical floor; mismatch-free, no row claimed; each leg under a 20 min cap |
| `p1db-design/` | B-P1 (R8): single-tone input P1dB. A compressive-cubic known answer and a linear control without the PDK, then `--design` sweeps `design/mixer.spice` at the typ corner from −40 dBm in 1 dB steps with IF pin swing and per-HBT report; both controls passed and the design run reached its wall-clock budget before a crossing. The [record](p1db-design/records/2026-12-26T011157560943Z-p1db.json) gives the completed legs. The R8 reading remains open in [#246](https://github.com/2AMLogic/sg13g2-mixer/issues/246) |
| `ip3-design/` | B-IP3 (R7): two-tone IIP3 of `design/mixer.spice` at the typ corner, three per-tone drive levels with KA4's fit policy. Runs the KA4 known answer first and refuses a design reading if it fails; reports no IIP3 on a failed gate, a compressed drive set or a wall-clock stop; every deck it runs, the KA4 known answer included, carries `.options reltol=1e-4`, the setting its `--solver-sweep` found lowers the IM3 halved-step change the most (a diagnostic that records the step-halving delta per solver setting at one drive level; `--options` runs a reading under another setting, which no setting tried has yet passed at all three levels); a reading of R7 at one corner, no row claimed |

Pins are the reproducibility contract: any recorded result must trace to
`pdk-artifact.json` and `toolchain.json` at the commit it was produced from.
