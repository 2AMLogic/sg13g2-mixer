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

Each selected reading needs a report-bound output digest and the exact included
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
record's `pins`. Run these commands from the repository root.

```bash
export PDK_ROOT=…            # ihp-sg13g2 at the pinned commit; .tools/mixer-osdi/ built (design/README.md)
sim/dc-pvt/run.sh render bias .tools/dc-pvt-bias --engine-version 47
sim/dc-pvt/run.sh run .tools/dc-pvt-bias
NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice" \
  python3 -I sim/dc-pvt/bench.py crosscheck --dut bias --stage .tools/dc-pvt-bias
sim/dc-pvt/run.sh parse bias .tools/dc-pvt-bias
# Set record to the path printed by parse.
sim/dc-pvt/run.sh archive bias .tools/dc-pvt-bias \
  "$record" "${record%.json}"
sim/dc-pvt/run.sh table "$record"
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

`archive` expects the standard names in the stage. Each `report-TAG.json`
needs its own `request-TAG.json` and selected readings under `out-TAG/`.
If you used custom paths with `parse`, stage the files under these names
before archiving. Keep the report basenames recorded by `parse`.
The archive includes every deck, the bias control `mixer-nostartup.spice`
when applicable, each request and report, and the selected outputs with
their `unit.json` files when available. Outputs over 1 MiB are stored as
`<name>.dat.gz`. The parser hashes the decompressed bytes.

Before publishing the directory, `archive` replays it with the stage's
`mixer.spice`, `models/` and `osdi/`. Those three inputs stay outside the
archive. Missing files, unresolved mappings or differences from the record
other than the collection date stop publication. To replay, restore those
inputs from a matching render in a scratch copy and pass the reports to
`parse` in the order listed in `environment.fleet_jobs`.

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

### Corrected 45-point grids

Both circuits were collected on 2027-01-01 as `klt sim` deck-list jobs on
the fleet's ngspice 47 (runner klt 0.10.9) with the pinned models and OSDI
binaries shipped beside the decks: `klt-sim-f19cc3c531e1` (fixed, 91 units,
27 s) and `klt-sim-4d62af530628` (bias, 97 units, 52 s), after capacity
waits of 29 s and 166 s. Every unit passed in under 1.6 s, including the
supply-ramp and start-up decks the first jobs had lost to the 120 s
timeout: those decks began with an `op` of the all-zero or disabled state,
which the fleet's engine does not give up on; the rendered decks run no
`op`. Every **selected reading** has a matching `deck_sha256`,
`include_sha256` (circuit, models and OSDI binaries) and non-null
`output_sha256`. Two fixed-circuit Newton runs wrote no output and have
null output digests. Both selected ramps have valid digests. The bias
decks drive `EN` to the corner's VDD (1.62, 1.80, 1.98 V) in the
operating-point and ramp decks; the fixed decks drive 0.63 V; both use the
LO common mode VDD − 0.06 V.

[Fixed record](records/2027-01-01T181254380362Z-dc-pvt-fixed.json) ·
[Bias record](records/2027-01-01T181600295720Z-dc-pvt-bias.json). Each
record has exactly 45 enabled points and an empty `missing_points`. Its
evidence directory holds the decks, manifest, request, fleet report, the
collected output bytes and `unit.json` of every unit read, and the
pinned-engine cross-check (`request-crosscheck.json`,
`report-crosscheck.json`, `klt-crosscheck.json`, outputs and `unit.json`).
For example, to replay the bias archive with the pinned inputs set up
as above, use fresh scratch directories and run the following commands.

```bash
archive=sim/dc-pvt/records/2027-01-01T181600295720Z-dc-pvt-bias
sim/dc-pvt/run.sh render bias .tools/bias-inputs --engine-version 47
cp -R "$archive" .tools/bias-replay
cp -R .tools/bias-inputs/{mixer.spice,models,osdi} .tools/bias-replay/
sim/dc-pvt/run.sh parse bias .tools/bias-replay --record .tools/bias-replay.json
```

**Fleet versus pinned engine.** `crosscheck` re-ran typical/27 °C/1.80 V,
slow/−40 °C/1.62 V and fast/125 °C/1.98 V on the pinned ngspice 46 through
the same decks. At all six points the fleet and pinned outputs are
byte-identical: equal `output_sha256`, every tail and bleed relative
difference 0.0, equal smallest-margin values. The bias points read
4.736 / 2.918 / 6.002 mA tail and 9.869 / 5.697 / 13.692 mW on both
engines; the fixed points 4.725 / 3.297 / 5.501 mA and 9.401 / 6.008 /
12.074 mW.

| Circuit | Record | Points | Tail current | Bleed current per source | Smallest MOS margin | Power | Engine |
|---|---|---|---:|---|---|---|---|
| fixed 0.63 V (record 0007 netlist) | [`2027-01-01T181254380362Z-dc-pvt-fixed.json`](records/2027-01-01T181254380362Z-dc-pvt-fixed.json) | 45 | 3.169–7.089 mA | 1.169–3.543 mA | -278 mV (`bleed_n`, `sf_125c_1980mv`) | 5.78–15.25 mW | ngspice 47 (fleet) |
| on-chip bias, `EN` at VDD | [`2027-01-01T181600295720Z-dc-pvt-bias.json`](records/2027-01-01T181600295720Z-dc-pvt-bias.json) | 45 | 2.496–8.385 mA | 1.243–3.221 mA | -84 mV (`bleed_p`, `ff_125c_1620mv`) | 4.99–18.49 mW | ngspice 47 (fleet) |

**Readings (simulated).** *Fixed:* tail lowest at `ss_125c_1620mv`, highest
at `ff_-040c_1980mv`; 23 points with a negative smallest margin; 26 points
flag an HBT (104 device flags, all outside model validity on the switching
quad; no HBT above the 1.6 V `Vce` limit, largest `Vce` 1.274 V); 23 points
fail a DC check (tail headroom at 10, each bleed device at 13); nominal
4.725 mA tail, 2.069 mA per bleed, 5.223 mA, 9.401 mW; largest power
15.25 mW at `ff_-040c_1980mv` (7.702 mA); 15 points at or above 10 mW, none
at 20 mW. Two operating points came from the settled supply ramp,
`ss_027c_1800mv` and `ff_-040c_1980mv` (8014 samples to 40 µs, every graded
column within 0.1 % over the final 10 µs); their Newton `op` exited 0
without writing output. The readings equal the historical table below.

*Bias:* tail lowest at `ss_125c_1620mv`, highest at `ff_-040c_1980mv`;
6 points with a negative smallest margin (`tt_-040c_1620mv` (tail, -4 mV),
`ff_-040c_1620mv` (tail, -21 mV), `ff_125c_1620mv` (bleed_p, -84 mV),
`sf_-040c_1620mv` (tail, -5 mV), `fs_-040c_1620mv` (tail, -3 mV),
`fs_125c_1620mv` (bleed_p, -32 mV)); 13 points flag an HBT (52 device flags,
all outside model validity on the switching quad; largest `Vce` 0.797 V);
6 points fail a DC check (tail headroom at 4, both bleed devices at 2); all
45 Newton `op`s converged, so no ramp was read; nominal 4.736 mA tail,
2.061 mA per bleed, 5.447 mA from VDD plus 35.25 µA from the `EN` driver,
9.869 mW. Power peaks at 18.49 mW at `ff_-040c_1980mv` (9.294 mA from VDD).
The 20 points at or above 10 mW miss the R13 target in this DC comparison.
All are under 20 mW. [R13](../../spec/target-spec.md#target-table) calls
for whole-block transient averages across the PVT box. These operating
points make no spec-row claim.

**Bias minus fixed at matched corners.** In both grids `I_supply` is VDD
current alone. Total current adds the input driver current. Power includes
each source at its own voltage. The bias circuit's `EN` driver supplies
28.29–43.46 µA (45.83–86.05 µW). Both current measures rise at 24 corners
and fall at 21. Differences use the unrounded readings.

| Corner | VDD current change | Total current change | Total power change |
|---|---:|---:|---:|
| Nominal `tt_027c_1800mv` | +0.225 mA | +0.260 mA | +0.468 mW |
| Largest increase `sf_-040c_1980mv` | +3.021 mA | +3.060 mA | +6.060 mW |
| Largest decrease `fs_-040c_1620mv` | −1.524 mA | −1.492 mA | −2.417 mW |

**Disabled point** (bias, `EN` at 0 V, typical corner): tail 51.14 nA, each
bleed 0.139 nA, VDD 1.0263 mA (1.847 mW); `ng_tail` at 8.29 mV, `pg` at
1.7909 V; the `EN` driver sinks 44.01 µA. These equal the pinned-engine
readings of [record 0010](../../spec/decision-records/0010-on-chip-bias.md).

**Start-up** (bias, cold/slow, fleet). All six traces are complete (12 µs,
2442–2456 samples) and conclusive. With the start-up path the reference
started at all three supplies; without `Xsu_link` it did not start at any.

| Deck | Supply | Before the step: `ng_tail`, `pg`, I_supply | At 12 µs: `ng_tail`, `pg`, I_supply | Corrected DC op: `ng_tail`, `pg`, I_supply | Gate error | Current error | Started |
|---|---:|---|---|---|---:|---:|---|
| `su_ss_-040c_1620mv` | 1.62 V | 0.0065 V, 1.6118 V, 0.849 mA | 0.613 V, 0.731 V, 3.489 mA | 0.613 V, 0.731 V, 3.488 mA | 0.00 mV | 0.023 % | **yes** |
| `sunone_ss_-040c_1620mv` | 1.62 V | 0.0000 V, 1.6200 V, 0.486 mA | -0.008 V, 1.692 V, 0.508 mA | 0.613 V, 0.731 V, 3.488 mA | 962 mV | 85.4 % | **no** |
| `su_ss_-040c_1800mv` | 1.80 V | 0.0062 V, 1.7923 V, 0.944 mA | 0.664 V, 0.834 V, 5.091 mA | 0.664 V, 0.834 V, 5.080 mA | 0.00 mV | 0.215 % | **yes** |
| `sunone_ss_-040c_1800mv` | 1.80 V | 0.0000 V, 1.8000 V, 0.540 mA | -0.009 V, 1.873 V, 0.565 mA | 0.664 V, 0.834 V, 5.080 mA | 1039 mV | 88.9 % | **no** |
| `su_ss_-040c_1980mv` | 1.98 V | 0.0061 V, 1.9725 V, 1.038 mA | 0.713 V, 0.940 V, 6.858 mA | 0.713 V, 0.940 V, 6.865 mA | 0.01 mV | 0.099 % | **yes** |
| `sunone_ss_-040c_1980mv` | 1.98 V | 0.0000 V, 1.9800 V, 0.594 mA | -0.011 V, 2.036 V, 0.622 mA | 0.713 V, 0.940 V, 6.865 mA | 1097 mV | 90.9 % | **no** |

The DC reference of each row is the corrected grid's `ss_-040c_*` operating
point with `EN` at that supply, not the 1.80 V of the archived table. With
the path, both gates end within 0.01 mV and the supply current within
0.22 % of the op (tolerances 10 mV and 5 %). Without it the enable release
leaves the gates at the disabled rails — the final `pg` rises above VDD
because the control copy also opens the drain protection string — and the
supply current stays at the base dividers': the zero-current state is
stable. The control's final gates at 1.98 V, −0.011 V and 2.036 V, match
the pinned-engine record.

#### Fixed 0.63 V circuit (2027-01-01, `VBIAS_EN` 0.63 V)

| MOS set | T (°C) | VDD (V) | I_tail (mA) | I_bleed,p (mA) | I_bleed,n (mA) | Smallest MOS margin (mV) | I_supply (mA) | P (mW) | HBT flags | Failed DC checks | Method |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|
| tt | -40 | 1.62 | 4.638 | 1.613 | 1.613 | -38 (tail) | 5.090 | 8.25 | — | tail headroom | op |
| tt | -40 | 1.80 | 5.017 | 2.320 | 2.320 | 83 (tail) | 5.519 | 9.93 | — | — | op |
| tt | -40 | 1.98 | 5.232 | 2.614 | 2.614 | -132 (bleed_n) | 5.785 | 11.45 | outside model validity | bleed_n headroom; bleed_p headroom | op |
| tt | 27 | 1.62 | 4.431 | 1.468 | 1.468 | -22 (tail) | 4.878 | 7.90 | outside model validity | tail headroom | op |
| tt | 27 | 1.80 | 4.725 | 2.069 | 2.069 | 99 (tail) | 5.223 | 9.40 | — | — | op |
| tt | 27 | 1.98 | 4.906 | 2.450 | 2.450 | -89 (bleed_n) | 5.454 | 10.80 | outside model validity | bleed_n headroom; bleed_p headroom | op |
| tt | 125 | 1.62 | 4.070 | 1.409 | 1.409 | 4 (tail) | 4.507 | 7.30 | outside model validity | — | op |
| tt | 125 | 1.80 | 4.276 | 1.904 | 1.904 | 125 (tail) | 4.763 | 8.57 | — | — | op |
| tt | 125 | 1.98 | 4.412 | 2.201 | 2.201 | -123 (bleed_n) | 4.950 | 9.80 | outside model validity | bleed_n headroom; bleed_p headroom | op |
| ss | -40 | 1.62 | 3.297 | 1.318 | 1.318 | -4 (tail) | 3.708 | 6.01 | — | tail headroom | op |
| ss | -40 | 1.80 | 3.522 | 1.759 | 1.759 | -41 (bleed_n) | 3.980 | 7.16 | outside model validity | bleed_n headroom; bleed_p headroom | op |
| ss | -40 | 1.98 | 3.678 | 1.837 | 1.837 | -235 (bleed_n) | 4.182 | 8.28 | outside model validity | bleed_n headroom; bleed_p headroom | op |
| ss | 27 | 1.62 | 3.280 | 1.202 | 1.202 | 11 (tail) | 3.686 | 5.97 | — | — | op |
| ss | 27 | 1.80 | 3.471 | 1.731 | 1.731 | 132 (tail) | 3.924 | 7.06 | outside model validity | — | supply ramp |
| ss | 27 | 1.98 | 3.607 | 1.799 | 1.799 | -212 (bleed_n) | 4.106 | 8.13 | outside model validity | bleed_n headroom; bleed_p headroom | op |
| ss | 125 | 1.62 | 3.169 | 1.169 | 1.169 | 33 (tail) | 3.565 | 5.78 | — | — | op |
| ss | 125 | 1.80 | 3.316 | 1.618 | 1.618 | 154 (tail) | 3.760 | 6.77 | outside model validity | — | op |
| ss | 125 | 1.98 | 3.423 | 1.705 | 1.705 | -217 (bleed_n) | 3.912 | 7.75 | outside model validity | bleed_n headroom; bleed_p headroom | op |
| ff | -40 | 1.62 | 6.141 | 1.976 | 1.976 | -71 (tail) | 6.642 | 10.76 | outside model validity | tail headroom | op |
| ff | -40 | 1.80 | 6.791 | 2.746 | 2.746 | 49 (tail) | 7.348 | 13.23 | — | — | op |
| ff | -40 | 1.98 | 7.089 | 3.543 | 3.543 | 172 (tail) | 7.702 | 15.25 | — | — | supply ramp |
| ff | 27 | 1.62 | 5.695 | 1.795 | 1.795 | -53 (tail) | 6.190 | 10.03 | outside model validity | tail headroom | op |
| ff | 27 | 1.80 | 6.153 | 2.452 | 2.451 | 68 (tail) | 6.704 | 12.07 | — | — | op |
| ff | 27 | 1.98 | 6.395 | 3.155 | 3.155 | 191 (tail) | 7.002 | 13.86 | — | — | op |
| ff | 125 | 1.62 | 5.039 | 1.703 | 1.703 | -24 (tail) | 5.526 | 8.95 | outside model validity | tail headroom | op |
| ff | 125 | 1.80 | 5.326 | 2.244 | 2.244 | 98 (tail) | 5.868 | 10.56 | — | — | op |
| ff | 125 | 1.98 | 5.501 | 2.739 | 2.739 | 6 (bleed_n) | 6.098 | 12.07 | outside model validity | — | op |
| sf | -40 | 1.62 | 3.956 | 1.784 | 1.784 | -16 (tail) | 4.409 | 7.14 | — | tail headroom | op |
| sf | -40 | 1.80 | 4.238 | 2.118 | 2.118 | -112 (bleed_n) | 4.741 | 8.53 | outside model validity | bleed_n headroom; bleed_p headroom | op |
| sf | -40 | 1.98 | 4.418 | 2.208 | 2.207 | -266 (bleed_n) | 4.971 | 9.84 | outside model validity | bleed_n headroom; bleed_p headroom | op |
| sf | 27 | 1.62 | 3.850 | 1.622 | 1.622 | 1 (tail) | 4.298 | 6.96 | — | — | op |
| sf | 27 | 1.80 | 4.079 | 2.037 | 2.037 | -54 (bleed_n) | 4.578 | 8.24 | outside model validity | bleed_n headroom; bleed_p headroom | op |
| sf | 27 | 1.98 | 4.233 | 2.114 | 2.113 | -255 (bleed_n) | 4.781 | 9.47 | outside model validity | bleed_n headroom; bleed_p headroom | op |
| sf | 125 | 1.62 | 3.620 | 1.547 | 1.547 | 27 (tail) | 4.059 | 6.58 | — | — | op |
| sf | 125 | 1.80 | 3.788 | 1.890 | 1.890 | -80 (bleed_n) | 4.277 | 7.70 | outside model validity | bleed_n headroom; bleed_p headroom | op |
| sf | 125 | 1.98 | 3.906 | 1.949 | 1.949 | -278 (bleed_n) | 4.444 | 8.80 | outside model validity | bleed_n headroom; bleed_p headroom | op |
| fs | -40 | 1.62 | 5.334 | 1.467 | 1.467 | -59 (tail) | 5.785 | 9.37 | outside model validity | tail headroom | op |
| fs | -40 | 1.80 | 5.852 | 2.155 | 2.155 | 61 (tail) | 6.354 | 11.44 | — | — | op |
| fs | -40 | 1.98 | 6.105 | 2.941 | 2.941 | 183 (tail) | 6.658 | 13.18 | — | — | op |
| fs | 27 | 1.62 | 5.017 | 1.335 | 1.335 | -43 (tail) | 5.461 | 8.85 | outside model validity | tail headroom | op |
| fs | 27 | 1.80 | 5.399 | 1.918 | 1.918 | 78 (tail) | 5.895 | 10.61 | outside model validity | — | op |
| fs | 27 | 1.98 | 5.610 | 2.580 | 2.580 | 200 (tail) | 6.157 | 12.19 | — | — | op |
| fs | 125 | 1.62 | 4.521 | 1.287 | 1.287 | -17 (tail) | 4.955 | 8.03 | outside model validity | tail headroom | op |
| fs | 125 | 1.80 | 4.773 | 1.769 | 1.769 | 104 (tail) | 5.258 | 9.46 | outside model validity | — | op |
| fs | 125 | 1.98 | 4.929 | 2.297 | 2.297 | 171 (bleed_n) | 5.466 | 10.82 | — | — | op |

#### On-chip bias, `EN` at VDD (2027-01-01)

| MOS set | T (°C) | VDD (V) | I_tail (mA) | I_bleed,p (mA) | I_bleed,n (mA) | Smallest MOS margin (mV) | I_supply (mA) | P (mW) | HBT flags | Failed DC checks | Method |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|
| tt | -40 | 1.62 | 3.616 | 1.590 | 1.590 | -4 (tail) | 4.251 | 6.94 | — | tail headroom | op |
| tt | -40 | 1.80 | 5.311 | 2.140 | 2.140 | 75 (tail) | 6.033 | 10.92 | — | — | op |
| tt | -40 | 1.98 | 7.181 | 2.731 | 2.731 | 156 (tail) | 7.991 | 15.90 | outside model validity | — | op |
| tt | 27 | 1.62 | 3.321 | 1.559 | 1.559 | 24 (tail) | 3.949 | 6.45 | — | — | op |
| tt | 27 | 1.80 | 4.736 | 2.061 | 2.061 | 100 (tail) | 5.447 | 9.87 | — | — | op |
| tt | 27 | 1.98 | 6.314 | 2.600 | 2.600 | 177 (tail) | 7.109 | 14.15 | — | — | op |
| tt | 125 | 1.62 | 2.990 | 1.492 | 1.492 | 6 (bleed_p) | 3.606 | 5.89 | outside model validity | — | op |
| tt | 125 | 1.80 | 4.094 | 1.992 | 1.992 | 136 (tail) | 4.790 | 8.68 | outside model validity | — | op |
| tt | 125 | 1.98 | 5.328 | 2.463 | 2.463 | 161 (bleed_p) | 6.104 | 12.16 | — | — | op |
| ss | -40 | 1.62 | 2.918 | 1.271 | 1.271 | 12 (tail) | 3.488 | 5.70 | — | — | op |
| ss | -40 | 1.80 | 4.432 | 1.770 | 1.770 | 89 (tail) | 5.080 | 9.20 | — | — | op |
| ss | -40 | 1.98 | 6.136 | 2.313 | 2.313 | 169 (tail) | 6.865 | 13.66 | — | — | op |
| ss | 27 | 1.62 | 2.696 | 1.259 | 1.259 | 40 (tail) | 3.259 | 5.33 | — | — | op |
| ss | 27 | 1.80 | 3.968 | 1.715 | 1.715 | 113 (tail) | 4.606 | 8.35 | — | — | op |
| ss | 27 | 1.98 | 5.410 | 2.211 | 2.211 | 188 (tail) | 6.125 | 12.20 | — | — | op |
| ss | 125 | 1.62 | 2.496 | 1.243 | 1.243 | 67 (bleed_p) | 3.049 | 4.99 | outside model validity | — | op |
| ss | 125 | 1.80 | 3.499 | 1.680 | 1.680 | 145 (tail) | 4.123 | 7.48 | — | — | op |
| ss | 125 | 1.98 | 4.634 | 2.113 | 2.113 | 210 (bleed_p) | 5.331 | 10.62 | — | — | op |
| ff | -40 | 1.62 | 4.422 | 1.969 | 1.969 | -21 (tail) | 5.137 | 8.38 | — | tail headroom | op |
| ff | -40 | 1.80 | 6.330 | 2.576 | 2.576 | 60 (tail) | 7.141 | 12.93 | — | — | op |
| ff | -40 | 1.98 | 8.385 | 3.221 | 3.221 | 143 (tail) | 9.294 | 18.49 | outside model validity | — | op |
| ff | 27 | 1.62 | 4.036 | 1.913 | 1.913 | 8 (tail) | 4.741 | 7.74 | — | — | op |
| ff | 27 | 1.80 | 5.613 | 2.467 | 2.467 | 85 (tail) | 6.411 | 11.61 | — | — | op |
| ff | 27 | 1.98 | 7.339 | 3.055 | 3.055 | 164 (tail) | 8.232 | 16.38 | — | — | op |
| ff | 125 | 1.62 | 3.471 | 1.733 | 1.733 | -84 (bleed_p) | 4.163 | 6.80 | outside model validity | bleed_n headroom; bleed_p headroom | op |
| ff | 125 | 1.80 | 4.674 | 2.326 | 2.326 | 55 (bleed_p) | 5.455 | 9.89 | outside model validity | — | op |
| ff | 125 | 1.98 | 6.002 | 2.864 | 2.864 | 100 (bleed_p) | 6.873 | 13.69 | — | — | op |
| sf | -40 | 1.62 | 3.625 | 1.589 | 1.589 | -5 (tail) | 4.261 | 6.96 | — | tail headroom | op |
| sf | -40 | 1.80 | 5.319 | 2.137 | 2.137 | 74 (tail) | 6.042 | 10.94 | — | — | op |
| sf | -40 | 1.98 | 7.182 | 2.727 | 2.727 | 156 (tail) | 7.993 | 15.90 | outside model validity | — | op |
| sf | 27 | 1.62 | 3.334 | 1.562 | 1.562 | 23 (tail) | 3.962 | 6.47 | — | — | op |
| sf | 27 | 1.80 | 4.751 | 2.064 | 2.064 | 98 (tail) | 5.463 | 9.90 | — | — | op |
| sf | 27 | 1.98 | 6.327 | 2.602 | 2.602 | 176 (tail) | 7.124 | 14.18 | — | — | op |
| sf | 125 | 1.62 | 3.035 | 1.514 | 1.514 | 44 (bleed_n) | 3.651 | 5.97 | outside model validity | — | op |
| sf | 125 | 1.80 | 4.148 | 2.000 | 2.000 | 132 (tail) | 4.844 | 8.78 | outside model validity | — | op |
| sf | 125 | 1.98 | 5.389 | 2.470 | 2.470 | 170 (bleed_p) | 6.165 | 12.28 | — | — | op |
| fs | -40 | 1.62 | 3.625 | 1.596 | 1.596 | -3 (tail) | 4.261 | 6.95 | — | tail headroom | op |
| fs | -40 | 1.80 | 5.328 | 2.149 | 2.149 | 75 (tail) | 6.050 | 10.95 | — | — | op |
| fs | -40 | 1.98 | 7.209 | 2.745 | 2.745 | 157 (tail) | 8.020 | 15.96 | outside model validity | — | op |
| fs | 27 | 1.62 | 3.321 | 1.560 | 1.560 | 25 (tail) | 3.948 | 6.45 | — | — | op |
| fs | 27 | 1.80 | 4.738 | 2.064 | 2.064 | 101 (tail) | 5.450 | 9.87 | — | — | op |
| fs | 27 | 1.98 | 6.322 | 2.605 | 2.605 | 178 (tail) | 7.118 | 14.17 | — | — | op |
| fs | 125 | 1.62 | 2.939 | 1.466 | 1.466 | -32 (bleed_p) | 3.555 | 5.81 | outside model validity | bleed_n headroom; bleed_p headroom | op |
| fs | 125 | 1.80 | 4.036 | 1.986 | 1.986 | 140 (tail) | 4.731 | 8.58 | outside model validity | — | op |
| fs | 125 | 1.98 | 5.264 | 2.461 | 2.461 | 151 (bleed_p) | 6.040 | 12.03 | — | — | op |

### Earlier bias circuit and fleet comparison

The first grids ran as `klt sim` deck-list jobs on the fleet's ngspice 47
with the pinned models and OSDI binaries. Each archive keeps the decks,
requests, manifest and fleet reports. The reports include per-unit
`deck_sha256` values. Their `output_sha256` entries are null, so they do
not authenticate the collected output bytes.

**Historical results.** The first bias sweep held `EN` at 1.80 V at every
corner and ran the netlist without `Xc_ng`. The original parse could read
output from another run, including the local cross-check. The tables below
preserve the archived readings; the corrected collection of the revised
netlist with `EN` at VDD is above ([#281](https://github.com/2AMLogic/sg13g2-mixer/issues/281)).
The first corrected submissions stopped before upload for lack of the
`batch-runner-submit` AWS profile; a later attempt had the profile but ran
decks that opened with an `op`, whose supply ramps were killed at 120 s,
and took no record.

**Independent pinned-engine reruns.** The
[fixed rerun](records/2026-12-28T045904Z-dc-pvt-crosscheck-fixed.json) and
[bias rerun](records/2026-12-28T045904Z-dc-pvt-crosscheck-bias.json) each
cover exactly three points on ngspice 46. The bias rerun measures `EN` at
1.62, 1.80 and 1.98 V at the corresponding supplies. Each record's
evidence directory contains its request, report, decks and the readings
hashed in `source.output_sha256`. At `ff_125c_1980mv`, driving `EN` to
1.98 V gives a 7.155 mA tail and 15.654 mW on the pinned engine. The
historical fleet row at this corner reads 7.132 mA and 15.607 mW with
`EN` at 1.80 V. The corrected 45-point fleet grid of the revised netlist
is above; at this corner it reads 6.002 mA and 13.692 mW with `EN` at
1.98 V.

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
