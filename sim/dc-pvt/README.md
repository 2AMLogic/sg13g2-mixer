# dc-pvt

DC operating point of the mixer core over the PVT corner box of
[`spec/target-spec.md`](../../spec/target-spec.md): **45 points** per circuit —
the five LV MOS sections (`mos_tt`, `mos_ss`, `mos_ff`, and the skew corners
`mos_sf` and `mos_fs` with the other models typical) at −40, 27 and 125 °C and
1.62, 1.80 and 1.98 V, the HBT, resistor and capacitor sections applied as the
consistent typ / slow / fast set. Issue [#273](https://github.com/2AMLogic/sg13g2-mixer/issues/273),
scope items 1 and 3; the decision is [record 0010](../../spec/decision-records/0010-on-chip-bias.md).
**Simulated** readings; no row is claimed met.

Two circuits are swept with the same decks' fixture:

- **fixed** — the netlist of record 0007 at `f39998a`, kept here as
  [`fixed-vbias-0v63.spice`](fixed-vbias-0v63.spice), driven by the external
  0.63 V on `VBIAS_EN` and with its bleed gate on the base-string tap. The
  control: what a fixed gate voltage does over the box.
- **bias** — `design/mixer.spice` with the on-chip reference and the logic
  enable (`EN` at VDD), plus one **disabled** point (`EN` at 0 V, typical
  corner) and the **start-up** decks.

## What each point reads

One `op` per point with the DC smoke's fixture: RF grounded through 50 Ω, both
LO sources at the **LO common mode = VDD − 0.06 V** (1.56, 1.74, 1.92 V)
through 50 Ω each, the R9 load across the IF pins, the enable at its level.
The same rule is used for both circuits; it carries record 0006's 1.74 V at
nominal supply and keeps the switch-`Vce` argument of record 0007 at every
supply. Per point: the tail current and its `Vds − Vdss`, both bleed currents
and their `Vsd − Vdss`, the smallest MOS saturation margin with the device
named (every analog MOS device of the cell, the bias reference's included),
every HBT's `Vce`, `Vbe`, `Ic/Nx` with the npn13G2 window flags (`Vce` outside
0.4–2.0 V, `Vbe` outside 0.65–0.96 V, `Ic/Nx` at or above 3 mA) and the
1.6 V `Vce` reliability limit, the supply current, the enable input current
and their combined DC power (`VDD × I_VDD + EN × I_EN`). Failures are recorded, not raised: a point that loses
saturation margin or balance appears in the table with its failure.

**Fallback.** A Newton `op` does not converge at every point (two on the fixed circuit:
`mos_ss` at 27 °C, 1.80 V and `mos_ff` at −40 °C, 1.98 V). Each point therefore
also has a *supply-ramp deck*: every source ramps from zero to its value over
10 µs and the operating point is the settled state at 40 µs, started with
`uic` from the all-zero state. The parse reads the `op` when it is finite and
the ramp otherwise. A ramp must come from a successful unit, reach 40 µs
with finite samples at intervals of at most 5 ns. Every measured column
(`gmu` excepted, below) must stay within 0.1% of its endpoint (absolute tolerance 1e−9 in the
column's units) throughout the final 10 µs. The record identifies the
settling interval and the source of the reading.

The deck names every device parameter it reads in a `save all`
line before `tran`; without it ngspice returns the final value in every row and
the settling test cannot see the devices move. The ramp rows of the
2026-12-28T041700Z records came from decks without that line: their device
readings are endpoint values whose settling was not tested. The transient
`gmu` is not the DC conductance (2.06 µS against 29 pS from `op`, simulated,
ngspice 46, `mos_ss` 27 °C 1.80 V), so it is excluded from the settling test
and a ramp row carries `gbc_over_gm: null`.

Render writes the SHA-256 of each operating-point, ramp and start-up deck
under its point ID. Submission, follow-ups and collection check this mapping,
the circuit and all pinned dependencies. Re-render a legacy stage to obtain
the mapping. Follow-ups select the original, verified decks.

Each successful unit needs a report-bound output digest and the exact included
circuit, model and OSDI hashes. When KLT provides a completion file, its engine,
deck, result and output digest must agree with the report and the collected
bytes. Older local KLT versions put the digest only in `unit.json`. The local
cross-check launches into a fresh output directory, preserves KLT's original
stdout in `klt-crosscheck.json`, and records the completion digests beside the
report rows before collection. A fleet row with a null output digest cannot
supply new evidence.

The first fleet jobs lost their ramp and start-up decks to the per-unit
timeout — they began with an `op` of the all-zero or disabled state, which
the fleet's engine does not give up on — and three small follow-up requests
(`request-f1.json`, `request-f2.json` in each evidence directory) re-ran them
from the corrected decks; every unit's `deck_sha256` is in its report.

**Start-up.** At the cold, slow point (all sections slow, −40 °C) at every
supply, `EN` steps from 0 V to VDD at 2 µs and the trace runs to 12 µs. The
deck runs no `op`: with `uic` every node starts at zero and the circuit
settles into its disabled state — the reference's zero-current state — inside
the first 2 µs, and the "before the step" reading is the sample at 2 µs. It
is run on the netlist and on a copy without its start-up path (the
`Xsu_link` resistor removed). The trace carries the bias's own outputs (both
gate nodes), the tail node, the IF pins and the supply current; PSP's `ide` is
not a live transient quantity and is not read. The last sample at or before
the enable edge must show the disabled gates, with `ng_tail` within 10 mV
of ground and `pg` within 10 mV of VDD. The enabled reference at that
corner must draw more than 1 µA in the tail and each bleed branch, with
both gates driven away from their disabled rails. The nominal disabled
readings are 51.1 nA in the tail and 0.139 nA in each bleed.

With those preconditions, the circuit has started if each final gate
voltage is within 10 mV of the reference and supply current is within 5%.
A complete trace that stays disabled records `started: false`. An
incomplete trace, invalid initial state or unusable reference records
`started: null` and makes parsing exit nonzero.

## Where it runs

The grid is a [`klt sim`](https://github.com/2AMLogic/klayout-tools) deck-list
request: every deck is rendered here and run verbatim by `ngspice -b` on the
batch fleet, never in a local loop. The pinned model libraries
(`sim/pdk-artifact.json`, mixer profile) and the pinned OSDI binaries
(`sim/toolchain.json`) are copied beside the decks and shipped with them, so
the models the fleet runs are the pinned bytes; their sha256 are in the
record's `pins`. `sim/dc-pvt/run.sh` chains the three steps:

```bash
export PDK_ROOT=…            # ihp-sg13g2 at the pinned commit; .tools/mixer-osdi/ built (design/README.md)
sim/dc-pvt/run.sh render bias .tools/dc-pvt-bias --engine-version 47
sim/dc-pvt/run.sh run .tools/dc-pvt-bias
NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice" \
  python3 -I sim/dc-pvt/bench.py crosscheck --dut bias --stage .tools/dc-pvt-bias
sim/dc-pvt/run.sh parse bias .tools/dc-pvt-bias
sim/dc-pvt/run.sh table sim/dc-pvt/records/<record>.json
```

By default parsing pairs `report.json` with `out/` and each
`report-TAG.json` with `out-TAG/` in the stage. With follow-ups, pass
`--report` a comma-separated list in run order. Use `--outdir` with a
matching list for custom directory names. A later report replaces a unit
using only that report's output directory. The parser requires a `batch`
report for the grid and a `local` report for the pinned-engine comparison,
even when their engine versions match. For each reading it checks the
staged deck and any collected deck copy against the report's `deck_sha256`.
The record identifies the report and output by hash. Collection requires a matching output hash from the selected report. Each run needs
its own output directory and its own files. Byte-identical readings from
independent runs are valid.

**Engine.** `sim/toolchain.json` pins ngspice 46; the fleet's `ihp-sg13g2`
image publishes ngspice **47**, and a request pinned to 46 is refused before
launch (`engine_version_unmet`, nothing submitted — seen 2026-12-28). The
grids therefore ran on the fleet's engine (`--engine-version 47`, stated in
the record's `environment.engine_version` and `engine_note`) with the pinned
models and OSDI binaries, and `crosscheck` re-runs three points (typical,
cold/slow/1.62 V, hot/fast/1.98 V) on the pinned ngspice 46 locally through
the same deck path; the record's `crosscheck` block gives the difference. The
DC smoke and the V5 benches still run on the pinned 46 alone.

The unit tests under `tests/` need neither a PDK nor a simulator:
`python3 -m unittest discover -s sim/dc-pvt/tests -v` (`render` needs `PDK_ROOT`).

## Recorded runs

The revised circuit's pinned ngspice 46 cross-check reads 4.736 mA at
the nominal point, 2.918 mA at slow/cold/1.62 V and 6.002 mA at
fast/hot/1.98 V. Total DC power is 9.869, 5.697 and 13.692 mW respectively.
The fast/hot point exceeds the 10 mW power target. The paired archives
contain the three rendered decks, raw KLT report, report with output hashes,
completion metadata and output bytes. [Revised bias](records/2026-12-29T0145Z-crosscheck-bias.json) ·
[Fixed control](records/2026-12-28T2054Z-crosscheck-fixed.json) ·
[Disabled and cold-start checks](records/2026-12-29T0146Z-bias-enable.json)

The `2026-12-28T2109Z` records belong to the netlist without the tail-gate
capacitor `Xc_ng` ([record 0010](../../spec/decision-records/0010-on-chip-bias.md)).

An intermediate 2 µm inverter and 5 µm start-up resistor left the bleed
devices 507 mV below saturation at the fast/hot point and drove `Xbp1`
to 1.589 V on turn-off. The final inverter is 8 µm wide and the start-up
resistor is 2 µm long. [Intermediate DC comparison](records/2026-12-28T2054Z-crosscheck-bias.json)

### Earlier bias circuit and fleet comparison

The first grids ran as `klt sim` deck-list jobs on the fleet's ngspice 47
with the pinned models and OSDI binaries. Each archive keeps the decks,
requests, manifest and fleet reports. The reports include per-unit
`deck_sha256` values. Their `output_sha256` entries are null, so they do
not authenticate the collected output bytes.

**Historical results.** The first bias sweep held `EN` at 1.80 V at every
corner. The original parse could read output from another run, including
the local cross-check. The tables below preserve the archived readings.
Off-nominal bias readings and the claimed fleet/local agreement require a
new fleet collection with the corrected decks and parser, tracked in
[#281](https://github.com/2AMLogic/sg13g2-mixer/issues/281). The first
corrected submissions stopped before upload for lack of the
`batch-runner-submit` AWS profile. A later attempt had the profile, but
supply-ramp decks were killed at 120 s; no record was taken from it.

**Independent pinned-engine reruns.** The
[fixed rerun](records/2026-12-28T045904Z-dc-pvt-crosscheck-fixed.json) and
[bias rerun](records/2026-12-28T045904Z-dc-pvt-crosscheck-bias.json) each
cover exactly three points on ngspice 46. The bias rerun measures `EN` at
1.62, 1.80 and 1.98 V at the corresponding supplies. Each record's
evidence directory contains its request, report, decks and the readings
hashed in `source.output_sha256`. At `ff_125c_1980mv`, driving `EN` to
1.98 V gives a 7.155 mA tail and 15.654 mW on the pinned engine. The
historical fleet row at this corner reads 7.132 mA and 15.607 mW with
`EN` at 1.80 V. The corrected 45-point fleet extrema remain open.

| Circuit | Record | Points | Tail current | Bleed current per source | Smallest MOS margin | Power | Engine |
|---|---|---:|---|---|---|---|---|
| fixed 0.63 V (record 0007 netlist) | [`2026-12-28T041700Z-dc-pvt-fixed.json`](records/2026-12-28T041700Z-dc-pvt-fixed.json) | 45 | 3.169–7.089 mA | 1.169–3.543 mA | -278 mV (`bleed_n`, `sf_125c_1980mv`) | 5.78–15.25 mW | ngspice 47 (fleet) |
| on-chip bias, `EN` fixed at 1.80 V (historical) | [`2026-12-28T041700Z-dc-pvt-bias.json`](records/2026-12-28T041700Z-dc-pvt-bias.json) | 45 | 3.335–7.132 mA | 1.443–3.216 mA | -52 mV (`tail`, `ff_125c_1620mv`) | 6.19–15.61 mW | ngspice 47 (fleet) |

### Historical fixed 0.63 V circuit

| MOS set | T (°C) | VDD (V) | I_tail (mA) | I_bleed,p (mA) | I_bleed,n (mA) | Smallest MOS margin (mV) | I_supply (mA) | P (mW) | HBT flags | Method |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| tt | -40 | 1.62 | 4.638 | 1.613 | 1.613 | -38 (`tail`) | 5.090 | 8.25 | — | op |
| tt | -40 | 1.80 | 5.017 | 2.320 | 2.320 | 83 (`tail`) | 5.519 | 9.93 | — | op |
| tt | -40 | 1.98 | 5.232 | 2.614 | 2.614 | -132 (`bleed_n`) | 5.785 | 11.45 | outside model validity | op |
| tt | 27 | 1.62 | 4.431 | 1.468 | 1.468 | -22 (`tail`) | 4.878 | 7.90 | outside model validity | op |
| tt | 27 | 1.80 | 4.725 | 2.069 | 2.069 | 99 (`tail`) | 5.223 | 9.40 | — | op |
| tt | 27 | 1.98 | 4.906 | 2.450 | 2.450 | -89 (`bleed_n`) | 5.454 | 10.80 | outside model validity | op |
| tt | 125 | 1.62 | 4.070 | 1.409 | 1.409 | 4 (`tail`) | 4.507 | 7.30 | outside model validity | op |
| tt | 125 | 1.80 | 4.276 | 1.904 | 1.904 | 125 (`tail`) | 4.763 | 8.57 | — | op |
| tt | 125 | 1.98 | 4.412 | 2.201 | 2.201 | -123 (`bleed_n`) | 4.950 | 9.80 | outside model validity | op |
| ss | -40 | 1.62 | 3.297 | 1.318 | 1.318 | -4 (`tail`) | 3.708 | 6.01 | — | op |
| ss | -40 | 1.80 | 3.522 | 1.759 | 1.759 | -41 (`bleed_n`) | 3.980 | 7.16 | outside model validity | op |
| ss | -40 | 1.98 | 3.678 | 1.837 | 1.837 | -235 (`bleed_n`) | 4.182 | 8.28 | outside model validity | op |
| ss | 27 | 1.62 | 3.280 | 1.202 | 1.202 | 11 (`tail`) | 3.686 | 5.97 | — | op |
| ss | 27 | 1.80 | 3.471 | 1.731 | 1.731 | 132 (`tail`) | 3.924 | 7.06 | outside model validity | supply ramp |
| ss | 27 | 1.98 | 3.607 | 1.799 | 1.799 | -212 (`bleed_n`) | 4.106 | 8.13 | outside model validity | op |
| ss | 125 | 1.62 | 3.169 | 1.169 | 1.169 | 33 (`tail`) | 3.565 | 5.78 | — | op |
| ss | 125 | 1.80 | 3.316 | 1.618 | 1.618 | 154 (`tail`) | 3.760 | 6.77 | outside model validity | op |
| ss | 125 | 1.98 | 3.423 | 1.705 | 1.705 | -217 (`bleed_n`) | 3.912 | 7.75 | outside model validity | op |
| ff | -40 | 1.62 | 6.141 | 1.976 | 1.976 | -71 (`tail`) | 6.642 | 10.76 | outside model validity | op |
| ff | -40 | 1.80 | 6.791 | 2.746 | 2.746 | 49 (`tail`) | 7.348 | 13.23 | — | op |
| ff | -40 | 1.98 | 7.089 | 3.543 | 3.543 | 172 (`tail`) | 7.702 | 15.25 | — | supply ramp |
| ff | 27 | 1.62 | 5.695 | 1.795 | 1.795 | -53 (`tail`) | 6.190 | 10.03 | outside model validity | op |
| ff | 27 | 1.80 | 6.153 | 2.452 | 2.451 | 68 (`tail`) | 6.704 | 12.07 | — | op |
| ff | 27 | 1.98 | 6.395 | 3.155 | 3.155 | 191 (`tail`) | 7.002 | 13.86 | — | op |
| ff | 125 | 1.62 | 5.039 | 1.703 | 1.703 | -24 (`tail`) | 5.526 | 8.95 | outside model validity | op |
| ff | 125 | 1.80 | 5.326 | 2.244 | 2.244 | 98 (`tail`) | 5.868 | 10.56 | — | op |
| ff | 125 | 1.98 | 5.501 | 2.739 | 2.739 | 6 (`bleed_n`) | 6.098 | 12.07 | outside model validity | op |
| sf | -40 | 1.62 | 3.956 | 1.784 | 1.784 | -16 (`tail`) | 4.409 | 7.14 | — | op |
| sf | -40 | 1.80 | 4.238 | 2.118 | 2.118 | -112 (`bleed_n`) | 4.741 | 8.53 | outside model validity | op |
| sf | -40 | 1.98 | 4.418 | 2.208 | 2.207 | -266 (`bleed_n`) | 4.971 | 9.84 | outside model validity | op |
| sf | 27 | 1.62 | 3.850 | 1.622 | 1.622 | 1 (`tail`) | 4.298 | 6.96 | — | op |
| sf | 27 | 1.80 | 4.079 | 2.037 | 2.037 | -54 (`bleed_n`) | 4.578 | 8.24 | outside model validity | op |
| sf | 27 | 1.98 | 4.233 | 2.114 | 2.113 | -255 (`bleed_n`) | 4.781 | 9.47 | outside model validity | op |
| sf | 125 | 1.62 | 3.620 | 1.547 | 1.547 | 27 (`tail`) | 4.059 | 6.58 | — | op |
| sf | 125 | 1.80 | 3.788 | 1.890 | 1.890 | -80 (`bleed_n`) | 4.277 | 7.70 | outside model validity | op |
| sf | 125 | 1.98 | 3.906 | 1.949 | 1.949 | -278 (`bleed_n`) | 4.444 | 8.80 | outside model validity | op |
| fs | -40 | 1.62 | 5.334 | 1.467 | 1.467 | -59 (`tail`) | 5.785 | 9.37 | outside model validity | op |
| fs | -40 | 1.80 | 5.852 | 2.155 | 2.155 | 61 (`tail`) | 6.354 | 11.44 | — | op |
| fs | -40 | 1.98 | 6.105 | 2.941 | 2.941 | 183 (`tail`) | 6.658 | 13.18 | — | op |
| fs | 27 | 1.62 | 5.017 | 1.335 | 1.335 | -43 (`tail`) | 5.461 | 8.85 | outside model validity | op |
| fs | 27 | 1.80 | 5.399 | 1.918 | 1.918 | 78 (`tail`) | 5.895 | 10.61 | outside model validity | op |
| fs | 27 | 1.98 | 5.610 | 2.580 | 2.580 | 200 (`tail`) | 6.157 | 12.19 | — | op |
| fs | 125 | 1.62 | 4.521 | 1.287 | 1.287 | -17 (`tail`) | 4.955 | 8.03 | outside model validity | op |
| fs | 125 | 1.80 | 4.773 | 1.769 | 1.769 | 104 (`tail`) | 5.258 | 9.46 | outside model validity | op |
| fs | 125 | 1.98 | 4.929 | 2.297 | 2.297 | 171 (`bleed_n`) | 5.466 | 10.82 | — | op |

### Historical on-chip bias with EN held at 1.80 V

| MOS set | T (°C) | VDD (V) | I_tail (mA) | I_bleed,p (mA) | I_bleed,n (mA) | Smallest MOS margin (mV) | I_supply (mA) | P (mW) | HBT flags | Method |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| tt | -40 | 1.62 | 3.646 | 1.608 | 1.608 | -5 (`tail`) | 4.180 | 6.77 | — | op |
| tt | -40 | 1.80 | 4.123 | 1.709 | 1.709 | 109 (`tail`) | 4.712 | 8.48 | — | op |
| tt | -40 | 1.98 | 4.510 | 1.797 | 1.797 | 225 (`tail`) | 5.154 | 10.20 | — | op |
| tt | 27 | 1.62 | 4.175 | 1.931 | 1.931 | -11 (`tail`) | 4.717 | 7.64 | — | op |
| tt | 27 | 1.80 | 4.707 | 2.057 | 2.057 | 101 (`tail`) | 5.305 | 9.55 | — | op |
| tt | 27 | 1.98 | 5.130 | 2.165 | 2.165 | 215 (`tail`) | 5.783 | 11.45 | — | op |
| tt | 125 | 1.62 | 5.045 | 2.464 | 2.464 | -43 (`tail`) | 5.601 | 9.07 | outside model validity | op |
| tt | 125 | 1.80 | 5.759 | 2.669 | 2.669 | 60 (`tail`) | 6.373 | 11.47 | — | op |
| tt | 125 | 1.98 | 6.298 | 2.822 | 2.822 | 139 (`bleed_n`) | 6.968 | 13.80 | — | op |
| ss | -40 | 1.62 | 3.335 | 1.443 | 1.443 | -4 (`tail`) | 3.820 | 6.19 | — | op |
| ss | -40 | 1.80 | 3.779 | 1.537 | 1.537 | 110 (`tail`) | 4.314 | 7.77 | — | op |
| ss | -40 | 1.98 | 4.142 | 1.620 | 1.620 | 225 (`tail`) | 4.727 | 9.36 | — | op |
| ss | 27 | 1.62 | 3.778 | 1.723 | 1.723 | -10 (`tail`) | 4.269 | 6.92 | — | op |
| ss | 27 | 1.80 | 4.269 | 1.839 | 1.839 | 101 (`tail`) | 4.811 | 8.66 | — | op |
| ss | 27 | 1.98 | 4.663 | 1.940 | 1.940 | 214 (`tail`) | 5.254 | 10.40 | — | op |
| ss | 125 | 1.62 | 4.515 | 2.195 | 2.195 | -42 (`tail`) | 5.016 | 8.13 | — | op |
| ss | 125 | 1.80 | 5.159 | 2.377 | 2.377 | 61 (`tail`) | 5.711 | 10.28 | — | op |
| ss | 125 | 1.98 | 5.650 | 2.518 | 2.518 | 168 (`tail`) | 6.253 | 12.38 | — | op |
| ff | -40 | 1.62 | 4.039 | 1.815 | 1.815 | -8 (`tail`) | 4.633 | 7.51 | — | op |
| ff | -40 | 1.80 | 4.563 | 1.924 | 1.924 | 106 (`tail`) | 5.218 | 9.39 | — | op |
| ff | -40 | 1.98 | 4.982 | 2.020 | 2.020 | 222 (`tail`) | 5.699 | 11.28 | — | op |
| ff | 27 | 1.62 | 4.675 | 2.199 | 2.199 | -16 (`tail`) | 5.281 | 8.55 | — | op |
| ff | 27 | 1.80 | 5.271 | 2.337 | 2.337 | 95 (`tail`) | 5.938 | 10.69 | — | op |
| ff | 27 | 1.98 | 5.736 | 2.456 | 2.456 | 209 (`tail`) | 6.465 | 12.80 | — | op |
| ff | 125 | 1.62 | 5.694 | 2.803 | 2.803 | -52 (`tail`) | 6.318 | 10.24 | outside model validity | op |
| ff | 125 | 1.80 | 6.526 | 3.049 | 3.049 | 50 (`tail`) | 7.215 | 12.99 | — | op |
| ff | 125 | 1.98 | 7.132 | 3.216 | 3.216 | 99 (`bleed_n`) | 7.883 | 15.61 | — | op |
| sf | -40 | 1.62 | 3.767 | 1.652 | 1.652 | -10 (`tail`) | 4.303 | 6.97 | — | op |
| sf | -40 | 1.80 | 4.259 | 1.754 | 1.754 | 105 (`tail`) | 4.850 | 8.73 | — | op |
| sf | -40 | 1.98 | 4.653 | 1.843 | 1.843 | 221 (`tail`) | 5.300 | 10.49 | — | op |
| sf | 27 | 1.62 | 4.292 | 1.980 | 1.980 | -16 (`tail`) | 4.837 | 7.84 | — | op |
| sf | 27 | 1.80 | 4.843 | 2.107 | 2.107 | 95 (`tail`) | 5.444 | 9.80 | — | op |
| sf | 27 | 1.98 | 5.275 | 2.216 | 2.216 | 209 (`tail`) | 5.930 | 11.74 | — | op |
| sf | 125 | 1.62 | 5.153 | 2.520 | 2.520 | -50 (`tail`) | 5.713 | 9.25 | outside model validity | op |
| sf | 125 | 1.80 | 5.893 | 2.729 | 2.729 | 53 (`tail`) | 6.509 | 11.72 | — | op |
| sf | 125 | 1.98 | 6.442 | 2.880 | 2.880 | 140 (`bleed_n`) | 7.114 | 14.09 | — | op |
| fs | -40 | 1.62 | 3.532 | 1.564 | 1.564 | -0 (`tail`) | 4.064 | 6.58 | — | op |
| fs | -40 | 1.80 | 3.994 | 1.664 | 1.664 | 114 (`tail`) | 4.581 | 8.25 | — | op |
| fs | -40 | 1.98 | 4.374 | 1.751 | 1.751 | 230 (`tail`) | 5.016 | 9.93 | — | op |
| fs | 27 | 1.62 | 4.065 | 1.884 | 1.884 | -5 (`tail`) | 4.605 | 7.46 | — | op |
| fs | 27 | 1.80 | 4.581 | 2.009 | 2.009 | 106 (`tail`) | 5.177 | 9.32 | — | op |
| fs | 27 | 1.98 | 4.996 | 2.117 | 2.117 | 220 (`tail`) | 5.647 | 11.18 | — | op |
| fs | 125 | 1.62 | 4.944 | 2.413 | 2.413 | -36 (`tail`) | 5.498 | 8.91 | outside model validity | op |
| fs | 125 | 1.80 | 5.639 | 2.617 | 2.617 | 67 (`tail`) | 6.251 | 11.25 | — | op |
| fs | 125 | 1.98 | 6.168 | 2.770 | 2.770 | 140 (`bleed_n`) | 6.835 | 13.53 | — | op |
