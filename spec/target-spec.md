# Target specification

**Status: RATIFIED by operator on issue #2 (2026-11-10), ratifying PR #7**
([#2 ruling](https://github.com/2AMLogic/sg13g2-mixer/issues/2); decision record
[0001](decision-records/0001-target-spec-ratification.md)). Rows R1–R15 are
ratified **as targets** (the target column is the design goal), with these
rows **PROVISIONAL**, not ratified: **R4** (LO phase noise, placeholder),
**R9 load** (1 kΩ ∥ 2 pF, placeholder with no downstream allocation; the rest of
R9, f_IF and the single low IF, is ratified), **R14** (area, placeholder with no
evidence basis), and the **cascade values that depend on the LNA IIP3**, which
is unratified upstream (deferred D1) and become ratifiable when the LNA row is.
R1 and the R13 supply remain INTERFACE rows from the pinned `sg13g2-lna`.
"Ratified as a target" does not mean met: each row still owes its evidence, and
no row is marked met. This revision changed status text and provisional
markings only; no numeric value, fallback/target/stretch cell, bench id or pin
was changed. An agent does not relax a ratified row to make a result pass.

Row status vocabulary:

- **RATIFIED (target)** — ratified by the operator ruling above as the design
  goal. Not evidence of anything; the row still owes a measured result.
- **PROVISIONAL** — a placeholder or dependent value that the ruling named as
  *not* ratified; see §Requirements trace for what would support it.
- **DERIVED** — computed from other rows by the arithmetic shown; changes only
  when its inputs change.
- **INTERFACE** — copied from `sg13g2-lna` at the pinned commit (below); owned
  upstream, not decided here.
- **DEFERRED** — an explicit open item with an owner (decision record §Deferred).

Everything in this document is a *target*. No figure in it is a result; every
result that eventually answers a row is a **simulated** figure, labelled with
its corner and testbench, and lives append-only under `sim/`.

## Interface to `sg13g2-lna`

Source: `2AMLogic/sg13g2-lna` at commit
[`5532789887c6c10abbaba541fb9294ce72b8cf5e`](https://github.com/2AMLogic/sg13g2-lna/tree/5532789887c6c10abbaba541fb9294ce72b8cf5e),
files `spec/target-spec.md` and `spec/ratified-rows.json`, read 2026-10-17.
`sg13g2-lna` `main` has moved since (HEAD `02c5ba2…` at read time); this
document does **not** re-pin silently — a re-pin is its own decision record.
The LNA's current pass/fail standing is not restated here; read its
[spec](https://github.com/2AMLogic/sg13g2-lna/blob/5532789887c6c10abbaba541fb9294ce72b8cf5e/spec/target-spec.md)
("Status vs. the committed evidence" column).

| LNA row | Value copied | LNA status | Used here as |
|---|---|---|---|
| Band | 2400–2483.5 MHz | RATIFIED | the RF band of this block |
| Port convention | 50 Ω ports, T0 = 290 K for NF | RATIFIED (Gain/NF/S11/S22 rows) | the RF-input reference impedance |
| Supply | 1.80 V ± 10 % (1.62–1.98 V), single rail | RATIFIED | this block's supply |
| Gain (S21) | > 15 dB across band | RATIFIED | G1 in the cascade |
| Noise figure | < 1.5 dB across band, T0 = 290 K | RATIFIED | F1 in the cascade |
| Output match (S22) | < −10 dB, 50 Ω reference | RATIFIED | what the mixer RF input must be matched *to* (requirement stated below, not a claim about the LNA) |
| IIP3 numeric | > 0 dBm (former draft) | **NOT RATIFIED** (`status: not-ratified` in `ratified-rows.json`) | an *assumption* in the cascade, provisional |
| IIP3 protocol | two-tone, f1 = 2.44140625 GHz, Δ = 7.62939453125 MHz, FFT N = 65536 at 4 ps, rectangular window, coherent bins, 1 µs discarded, double drive levels with 3:1 IM3 slope check | RATIFIED | the pattern this block's IIP3 bench follows (parameters adapted below) |
| Corner box | process {typ, bcs, wcs} × {−40, 27, 125} °C × {1.62, 1.80, 1.98} V | RATIFIED | the base of this block's PVT box |
| PDK pin | IHP-Open-PDK v0.3.0, `5cccb161f7492697cfa52eb14dc03beb00bdca9e` (tag `v0.3.0` recorded in `sim/pdk.json` in the LNA repo at the pinned commit; tag commit SHA recorded in [`lna-interface-recheck.md`](lna-interface-recheck.md) and this repo's `sim/pdk-artifact.json`) | — | referenced here; the pin is *committed* by [#3](https://github.com/2AMLogic/sg13g2-mixer/issues/3), not this issue |

**Interface requirement placed on this block (and findings that go upstream).**
The mixer RF input must present a 50 Ω single-ended match to the LNA output
(S11 < −10 dB across the band, row R2). The LNA's own S22 row is ratified; its
committed design's standing against that row is the LNA repo's to track. Any
output-match or linearity shortfall found when the two are cascaded is filed on
`sg13g2-lna`, not worked around here.

## Cascade arithmetic

Inputs: G1 = 15 dB (LNA gain, ratified minimum), NF1 = 1.5 dB (LNA NF, ratified
maximum), IIP3_LNA = 0 dBm (**the unratified LNA draft, assumed, provisional**).
All ports 50 Ω, T0 = 290 K. The ratified LNA values are worst-case-direction
bounds (gain a minimum, NF a maximum), so the cascade below is conservative in
gain and in NF; it is not a prediction of the committed LNA.

### Noise

Friis with a single-sideband mixer figure, F = F1 + (F_mix − 1)/G1:

| Mixer SSB NF (row) | F_mix | Cascade NF (Friis, SSB) | Cascade NF (image unrejected, F = 2·F1 + (F_mix − 2)/G1) |
|---|---|---|---|
| 15 dB (fallback) | 31.62 | **3.77 dB** | 5.75 dB |
| 12 dB (target) | 15.85 | **2.75 dB** | 5.14 dB |
| 9 dB (stretch) | 7.94 | **2.13 dB** | 4.79 dB |

The second column matters because the single low IF (1–50 MHz class) puts the
image 2×IF from the signal, inside the LNA band: the LNA's own noise at the
image frequency folds into the IF too. The SSB-Friis column assumes that
image-band noise is absent; the "unrejected" column assumes the LNA presents
the same noise in both sidebands. Which applies is a system fact (image
filtering, or the I/Q stretch), not a mixer property, so **the mixer NF row is
a standalone SSB figure** with the image termination stated in the bench
protocol; the cascade table is the context for choosing it. The 12 dB target
costs 1.25 dB of cascade NF over the LNA alone on the SSB-Friis view
(1.5 → 2.75 dB); every 3 dB of mixer NF improvement buys back less than
0.7 dB of cascade NF at this LNA gain. Gain row R5 matters as much as NF row
R6: the mixer NF is divided by G1 = 15 dB (31.6×).

### Linearity

1/IIP3_tot = 1/IIP3_LNA + G1/IIP3_mix, all in mW and referred to the LNA input:

| Mixer IIP3 (row R7) | Cascade IIP3 at LNA input (IIP3_LNA = 0 dBm, assumed) |
|---|---|
| −5 dBm (fallback) | −20.0 dBm |
| 0 dBm (target) | −15.1 dBm |
| +5 dBm (stretch) | −10.4 dBm |

Reading: the mixer, not the LNA, sets the cascade IIP3 at any LNA gain near
15 dB; the cascade is 15 dB worse than the mixer's own IIP3 plus a small LNA
term. The numeric IIP3 target for the **standalone mixer** is therefore kept at
the former README draft and is **not derived from the cascade**, because the
upstream number it would derive from is itself unratified. Stated inversely
(and provisionally): holding a cascade IIP3 of −10 / −12 / −15 dBm with the
assumed 0 dBm LNA needs a mixer IIP3 of +5.5 / +3.3 / +0.1 dBm. Mixer targets
are standalone; the cascade requirement is recorded here so the system-level
consequence is visible, and it must be re-derived when the LNA IIP3 is
ratified (decision record, Deferred D1).

## PVT corner box

Applies to every recorded result (project rule: PVT corners on every recorded
result). Model files live in
`<PDK_ROOT>/ihp-sg13g2/libs.tech/ngspice/models/`; section names below were
read from the v0.3.0 install on 2026-10-17.

| Axis | Values | File : section |
|---|---|---|
| HBT process | typ, bcs, wcs | `cornerHBT.lib` : `hbt_typ`, `hbt_bcs`, `hbt_wcs` |
| MOS process (LV; only if LV MOS is used) | typ, slow, fast, SF, FS | `cornerMOSlv.lib` : `mos_tt`, `mos_ss`, `mos_ff`, `mos_sf`, `mos_fs` |
| MOS process (HV; only if HV MOS is used) | same | `cornerMOShv.lib` : `mos_tt`, `mos_ss`, `mos_ff`, `mos_sf`, `mos_fs` |
| Resistor | typ, bcs, wcs | `cornerRES.lib` : `res_typ`, `res_bcs`, `res_wcs` |
| Capacitor | typ, bcs, wcs | `cornerCAP.lib` : `cap_typ`, `cap_bcs`, `cap_wcs` |
| Temperature | −40, 27, 125 °C | `.temp` |
| Supply | 1.62, 1.80, 1.98 V | `VDD` |
| LO drive | nominal −6, −3, 0, +3, +6 dB around the row-R3 level (swept; the nominal-drive cell is the recorded one for the process/T/V grid) | bench parameter |

Process sections are applied as a consistent set (all `typ`, all slow, all
fast) unless a result states otherwise. The HBT library ships exactly three
real sections; there is no independent SF/FS HBT corner. Mismatch/`*_stat`
sections exist in the same files and are **not** in this box; Monte Carlo is a
separate stated scope when it is added, and until then no row has statistical
evidence. This spec declares **no statistical row yet**; R10 and R11 (and any
other matching-limited quantity, e.g. R12 and the DC offset at the IF port) are
therefore evaluated mismatch-free only, and a mismatch Monte Carlo row (sample
count, percentile and confidence to be proposed through a decision record,
run as a `klt sim` `monte_carlo` request) is deferred item D8.

**HBT model-card validity window** (`npn13G2`, `sg13g2_hbt_mod.lib` header, read from
the v0.3.0 install 2026-10-17; same statement `sg13g2-lna` records): maximum
collector-to-emitter voltage 1.6 V, `ic < 0.003·Nx A`,
`vbe` 0.65–0.96 V, `vce` 0.4–2.0 V, −40…+125 °C, `NX` = 1–10. A mixer
switching quad drives devices through cut-off and saturation every LO cycle, so
it will leave the `vbe` / `vce` window transiently by construction. **Rule:**
every simulated result reports, per corner, the peak `vce`, `vbe` and `ic/Nx`
seen by each HBT over the analysis window, and flags a
cell that exceeds the window or `vce_max`. Peak `vce` above 1.6 V is a reliability
finding, not a footnote; a cell outside the window is reported as
**outside model validity** and cannot be counted as meeting a row.

Not covered (disclosed, not hidden): there is no inductor SPICE/EM model in
the PDK (per `sg13g2-lna`), so passive-inductor-dependent topologies cannot be
simulated with PDK models; layout/parasitic extraction, pads/package, and
self-heating beyond the VBIC thermal network at ambient.

## Requirements trace (derivation basis vs. ratification status)

**Approved requirements are only the INTERFACE rows** (band, 50 Ω ports,
supply, LNA gain/NF/S22 as bounds), owned and ratified in `sg13g2-lna` at the
pinned commit. Everything else is an assumption of this block. Here "approved"
and the Class column below describe each row's **derivation basis** — what it
rests on — not its ratification status: the operator ruling on issue #2
(2026-11-10) ratified R1–R15 as targets without supplying a derivation, and
ratification is not evidence. The authoritative status of every row is the
Status column of the target table below. No
system-level receive requirement (target standard, sensitivity, blocker
profile, channel bandwidth, ADC/IF-filter allocation) exists in this
repository, so **no numeric mixer row below is derived from a receiver
requirement**. The table says what supports each row and what is missing.

| Rows | Class | Support today | Missing to support it |
|---|---|---|---|
| R1, R13 supply | INTERFACE (approved upstream) | LNA ratified rows at the pin | nothing here; re-pin only by decision record |
| R2 | Assumption, interface-driven | LNA S22 row is a 50 Ω reference; mixer must be matched to it | LNA committed design does not meet its S22 (tracked in `sg13g2-lna`); a real LNA-output impedance to match to |
| R5, R6, R7, R10, R13 power, R15 | Assumption, **from the former README draft, no derivation** | cascade arithmetic shows their *consequence* (NF 2.1–3.8 dB cascade, IIP3 −20…−10 dBm at LNA input), not their origin | a receive-chain budget: sensitivity, SNR_min, channel BW, blocker/IM level |
| R3, R4 | Assumption, R4 explicit **placeholder** | R3 is a bench convenience (0 dBm, low-side); R4 has none | LO source capability (owner: whatever supplies the LO) and a reciprocal-mixing budget from the blocker profile |
| R8 | Assumption, **derived** from R7 by a rule of thumb | P1dB ≈ IIP3 − 9.6 dB (third-order-dominated) | only as sound as R7 |
| R9 | Assumption; load **has no agreed downstream allocation** | f_IF is a bench-coherent bin, not a system choice; 1 kΩ ∥ 2 pF is a placeholder | the following filter/ADC driver input impedance, IF channel BW, and the f_IF its image-rejection/filtering plan wants |
| R11, R12 | Assumption | none beyond bench convenience | IF filtering plan and LO/RF leakage tolerance at the ADC |
| R14 | Placeholder, **no evidence** | none | schematic and floorplan |

### Intended-use and market framing (assumed, to be confirmed)

The LNA's band is the 2.4 GHz ISM band, so plausible downstream targets are
narrowband 2.4 GHz links (Bluetooth LE / BR, IEEE 802.15.4, proprietary ISM)
with channel bandwidths of roughly 1–2 MHz and IF in the low-MHz class.
**This repository has not adopted any of them.** The standards' receiver
clauses (Bluetooth Core Specification RF PHY / test specifications; IEEE
802.15.4 clause on the 2450 MHz PHY receiver sensitivity and interference
rejection) are the primary sources to read for sensitivity, blocking and
intermodulation levels. A web search during this revision did not retrieve
those clauses' numbers, so **no standard's figure is quoted here**; copying
numbers from memory or from vendor datasheets would be exactly the
unsupported assumption this section exists to avoid. Intended-use and market
inputs (who the receiver serves, cost/power class) are likewise open and
need an operator or product statement.

What the arithmetic allows today (no new numbers, only structure):
sensitivity = −174 dBm/Hz + 10·log10(B) + NF_system + SNR_min, so each dB of
cascade NF is a dB of sensitivity, and the mixer's share is
(F_mix − 1)/G1 plus the IF-stage term (F_IF − 1)/(G1·G_mix), which the
cascade table omits. At the fallback CG of 5 dB that IF-stage term is not
negligible and needs an IF-stage noise allocation (missing budget M3 below).

### Alternatives considered, not decided

| Question | Alternatives | State |
|---|---|---|
| Topology | double-balanced Gilbert cell (README choice); passive-style switching quad; single-balanced | Choice is the README's; no trade study exists. Not a spec row. |
| IF | single low IF (target, per project rule); zero-IF I/Q (stretch) | Zero-IF may relax the image problem (cascade NF 5.1 vs 2.75 dB depends on it) but stays a stretch until single-IF closes |
| Image handling | RF image filter; LNA-side filtering; I/Q image rejection | System question (D6), unresolved; sets whether R6 is read as 2.75 dB or 5.14 dB cascade |
| RF input | active single-to-differential; ideal balun at bench; on-chip balun | R2 as proposed; inductor availability is D3 |
| NF target | 12 dB (README) vs a budget-derived value | Cannot be derived until a budget exists |
| LO level | 0 dBm (proposed) vs lower | Trades LO-buffer power (R13) against CG/NF; unexplored |

### Missing budgets (named unknowns)

- **M1** receive-chain sensitivity/SNR/channel-BW budget → R5, R6.
- **M2** blocker and intermodulation profile → R7, R8, R4.
- **M3** IF-stage noise and gain allocation and the IF load (R9).
- **M4** LO source capability and phase noise (R3, R4).
- **M5** image-rejection plan (D6).
- **M6** LNA-side: committed S22 and unratified IIP3 (upstream).

### Review of the pinned LNA interface and cascade assumptions

- The cascade uses the LNA's ratified *bounds* (G ≥ 15 dB, NF ≤ 1.5 dB) as
  if they were values. A higher real LNA gain lowers the mixer's NF weight
  but raises its IIP3 burden (G1/IIP3_mix term); a lower one does the
  opposite. The cascade is therefore a bound in one direction for noise and
  the other for linearity. Treat it as a sensitivity illustration, not a
  budget.
- The pin is `5532789…` read 2026-10-17; `main` has moved. Whether the newer
  LNA changes any interface row has **not** been checked in this revision and
  needs a deliberate re-pin decision.
- LNA IIP3 (0 dBm) is unratified; the cascade IIP3 stays provisional.

### Measurement-feasibility review

- Transient FFT conversion gain, IIP3 and P1dB at N = 2^19 points are routine
  in structure; their risk is runtime, not method.
- **B-NF is unproven.** ngspice transient noise (`trnoise`) sources are
  white/1/f voltage or current sources injected per instance; whether
  per-device shot noise at a time-varying bias can be represented, and
  whether Welch averaging reaches 0.3 dB 1-σ in affordable runtime, is
  unknown. Rough scale: ≥ 256 independent averages at the 6.55 µs window
  is ≥ 1.7 ms of simulated time at 12.5 ps ≈ 1.3·10^8 steps per corner cell
  — a named unknown in cost, probably hours per cell.
- Model validity: switching-quad HBTs leave the card's `vbe`/`vce` window
  transiently; the spec's reporting rule stands.

## Validation plan (finite; nothing here is authorized to run)

**No simulation is authorized by this PR or this revision.** The plan below
is what an executor would need, in order, with stop conditions. Costs are
estimates or named unknowns; none was measured.

| Step | Content | Executor prerequisites | Cost / runtime | Stop condition |
|---|---|---|---|---|
| V0 | Read primary-source receiver clauses; operator/product statement of target use; draft M1–M5 | operator input | human time; unknown | If no target use is named, rows R5–R12 stay assumptions |
| V1 | Independent review of the requirements trace and rows | a reviewer who did not write them | one review pass | Reviewer rejects the trace: revise before any bench |
| V2 | PDK pin and ngspice/OSDI build (#3) | #3 closed | per #3 | Not reproducible: stop |
| V3 | Known-answer benches 1, 2, 5 (CG, 2/π, window) on behavioural elements | V2; no HBT models | one corner each; expected seconds–minutes (unmeasured) | Any check misses its tolerance after step-size halving: fix the bench, do not proceed |
| V4 | Known-answer 3 (noise, 3.01 dB) and 4 (IIP3 polynomial) | V3 | **unknown**: trnoise averaging cost | If ngspice cannot reproduce 3.01 dB SSB / 0 dB DSB within statistical error: record the shortfall in a decision record, stop B-NF, do not substitute another quantity |
| V5 | First design cell, typ corner only, B-CG | V3 passed; a schematic | one cell, bounded by 2^19 steps; unmeasured | > a stated wall-clock cap (set by the executor before launch) with no convergence: stop and report |
| V6 | Full PVT box (3×3×3 plus LO sweep), batch fleet per host rules | V5 and V4 if NF is in scope | box cells × V5 cost: **unknown until V5 measured** | Cost estimate from V5 exceeds a budget the operator states: stop for a decision |

Grid runs go to the batch fleet through `klt sim` requests, never
hand-launched loops. Results are append-only under `sim/`, labelled simulated
with corner and testbench.

## Target table

Columns: **Fallback / Target / Stretch** are the three levels of the
maturity ladder. "Binding conditions" are the conditions every figure must
state. "Bench" names the planned testbench (protocols in the next section).
Row ids are stable (`R1`…). This is the repository’s single authoritative R1–R15 table, linked from the top-level `README.md`. "Status" says whether each row is ratified as a target, INTERFACE, or PROVISIONAL (operator ruling, issue #2, 2026-11-10).

| ID | Parameter | Fallback | Target | Stretch | Binding conditions | Bench | Status |
|---|---|---|---|---|---|---|---|
| R1 | RF band | 2400–2483.5 MHz | 2400–2483.5 MHz | — | LNA band, copied from the pinned `sg13g2-lna` (INTERFACE). In-band sweep ≥ 11 points across the band, LO retuned per point (fixed IF) | B-CG | INTERFACE |
| R2 | RF input | 50 Ω single-ended; ideal balun at the bench boundary, its use stated on every figure | 50 Ω single-ended, S11 < −10 dB across band; single-to-differential conversion by an **active** stage, no inductors | on-chip balun included | S11 from the transient bench's small-signal-at-LO-on mapping (B-S11 below), LO at row-R3 level; 50 Ω source | B-S11 | RATIFIED (target) |
| R3 | LO input | **Power**: 0 dBm *available* (total, differential) from a differential source of 2 × 50 Ω (100 Ω differential, 50 Ω per side), sine, **low-side** LO, f_LO = f_RF − f_IF. Equivalent amplitudes: 447 mV peak differential (223.6 mV peak per side) into a matched 100 Ω differential load; 894 mV peak differential open-circuit (√(8·100 Ω·1 mW)) | same | same, on-chip LO buffer included in power | The level is a power, not an amplitude; the reference is differential 100 Ω, never a single-ended 50 Ω reading of the same dBm (that would be 316 mV peak into 50 Ω, a different drive). Waveform: sinusoid; amplitude swept ±6 dB around nominal (PVT box). Frequency plan: low-side (image at f_LO − f_IF, 2·f_IF below signal). LO source is ideal in every bench; this row is the requirement on whatever supplies it | all | RATIFIED (target) |
| R4 | LO phase noise (requirement on the LO source) | ≤ −100 dBc/Hz @ 1 MHz | ≤ −110 dBc/Hz @ 1 MHz | ≤ −120 dBc/Hz @ 1 MHz | **Provisional placeholder** pending a system blocker/reciprocal-mixing budget that does not exist yet; not verified in simulation by this block (the bench LO is ideal). Deferred D2 | — | PROVISIONAL (placeholder; ruling 2026-11-10) |
| R5 | Conversion gain (**power** gain: IF power delivered to the row-R9 load over RF *available* power from the 50 Ω source) | > 5 dB | > 10 dB | > 15 dB | Defined as power gain only, in dB; it is the quantity B-CG reads. Any voltage ratio (V_IF,diff / V_RF,source-open-circuit) is an unratified bench diagnostic and is not graded against this row; the two differ by the source/load impedance ratio (here 50 Ω vs 1 kΩ differential) and by a fixed offset that the bench states when it reports one. SSB signal (image tone absent), f_IF = 9.765625 MHz, RF at −40 dBm available (small-signal regime verified by a 6 dB lower step differing < 0.2 dB), PVT box | B-CG | RATIFIED (target) (README draft values, unchanged) |
| R6 | SSB noise figure | < 15 dB | < 12 dB | < 9 dB | **SSB**, T0 = 290 K, source 50 Ω at 290 K on the RF port, image-frequency port terminated by the same 50 Ω source at 290 K, noise evaluated at the IF over the B-NF band, LO at row-R3 level, PVT box. Not a DSB number; DSB = SSB − 3 dB is *not* assumed, it is measured | B-NF | RATIFIED (target) (README draft values, unchanged) |
| R7 | IIP3 (input-referred, available source power) | > −5 dBm | > 0 dBm | > +5 dBm | Two-tone, tones as in B-IP3, standalone mixer; cascade value is derived (above) and is provisional because the LNA IIP3 is unratified | B-IP3 | RATIFIED (target; README draft values, unchanged); cascade view DERIVED, **PROVISIONAL** (LNA IIP3 unratified, D1) |
| R8 | Input P1dB (available source power) | > −15 dBm | > −10 dBm | > −5 dBm | Single-tone compression at f_IF, 1 dB below the small-signal conversion gain, PVT box. Consistency: P1dB ≈ IIP3 − 9.6 dB for a third-order-dominated stage (−14.6 / −9.6 / −4.6 dBm, rounded down) — the measured values need not satisfy it | B-P1 | RATIFIED (target) |
| R9 | IF | f_IF = 9.765625 MHz (64 bins of the B-CG window), single low IF; load: differential 1 kΩ ∥ 2 pF (the stated load); IF −1 dB bandwidth ≥ 10 MHz centred on f_IF | same; IF output differential, source impedance reported | zero-IF quadrature (I/Q) pair | f_IF is a bench-coherent value inside the 1–50 MHz class; the load is a placeholder for a following filter/ADC driver and is part of the figure, changing it re-states every R5–R8 figure. Zero-IF I/Q does not drive the core architecture until the single-IF target closes | B-CG | f_IF, single low IF, bandwidth: RATIFIED (target); **load PROVISIONAL** (placeholder, no downstream allocation) |
| R10 | LO-to-RF isolation | > 30 dB | > 40 dB | > 50 dB | Power at the LO fundamental measured at the RF port into 50 Ω, referred to the LO available power, with the RF port terminated in 50 Ω, PVT box. **Mismatch-free (systematic) figure only**: the PVT box excludes the `*_stat` mismatch sections, so this evaluates the nominal-symmetry feed-through. LO leakage in a balanced mixer is dominated by device and layout mismatch, so this row is **not gradable as a pass/fail row until a statistical (Monte Carlo mismatch) row exists** (deferred D8) | B-ISO | RATIFIED (target) (README draft values, unchanged); mismatch coverage DEFERRED (D8) |
| R11 | LO-to-IF isolation | > 20 dB | > 30 dB | > 40 dB | LO-fundamental power at the IF port into the R9 load, referred to the LO available power; measured on the same FFT as B-ISO. **Mismatch-free (systematic) figure only**, same limitation and same deferral (D8) as R10: not gradable as pass/fail until a mismatch-statistical row exists | B-ISO | RATIFIED (target); mismatch coverage DEFERRED (D8) |
| R12 | RF-to-IF isolation | > 20 dB | > 30 dB | > 40 dB | RF-fundamental power at the IF port with LO at row-R3 level, referred to the RF available power | B-ISO | RATIFIED (target) |
| R13 | Supply / DC power | 1.80 V ± 10 %, < 20 mW | 1.80 V ± 10 %, < 10 mW | < 5 mW | Supply is the LNA's (INTERFACE); power is whole block including LO buffer and bias, excluding the LO source, DC from the transient average over the analysis window, PVT box | B-CG (DC) | Supply INTERFACE; power RATIFIED (target) (README draft values, unchanged) |
| R14 | Area | < 0.10 mm² | < 0.05 mm² | < 0.03 mm² | Placeholder with no evidence basis; core only, pads and fill excluded, measured from the layout bounding box. To be re-baselined when a schematic exists, through a decision record | layout | PROVISIONAL (placeholder; ruling 2026-11-10) |
| R15 | Signoff | DRC + LVS clean | DRC + LVS clean, post-layout re-verified | — | `klt` DRC and LVS reports, same corner box re-run on the extracted netlist | layout | RATIFIED (target) (README draft values, unchanged) |

### Evidence status and what the ratification binds

Evidence status per row, as of this revision: `sim/` holds no committed result
and `design/` holds only its README, so **no row has simulation evidence**.

| Rows | Evidence status |
|---|---|
| R1; R13 supply | INTERFACE: copied from `sg13g2-lna` at the pinned commit; no evidence needed here |
| R2–R12, R13 power, R14, R15 | **TARGET, no evidence** (no schematic, no simulation, no layout). Each is ratified as a target (R4, R9 load and R14 provisional, below); none is measured |
| R4, R9 load, R14 | TARGET, **PROVISIONAL** placeholder (see Requirements trace) |
| Cascade values depending on the LNA IIP3 (R7 cascade view) | DERIVED, **PROVISIONAL** until `sg13g2-lna` ratifies IIP3 (D1) |
| R10, R11 (and R12 where mismatch-limited) | TARGET, no evidence, **and** mismatch coverage missing (D8) |

**What the ratification binds: targets only.** The operator ruling on issue #2
(2026-11-10), ratifying PR #7, makes the target column of R1–R15 the design goal
for #3 onward, except the PROVISIONAL rows named in the status header. It does
not assert that any row has been met or measured, and binds no design to a value.
A row becomes a *measured row*
only by a committed, labelled `sim/` result against its bench, which is a later
issue.

## Measurement protocol

There is no periodic steady-state analysis in ngspice. **Every number below
comes from a transient run**, so each states the same set: LO drive, FFT
length and window, discarded settling time, SSB or DSB, port impedances. The
numbers here are the bench contract; a bench may tighten them but may not
loosen them without a decision record.

**Common setup (all benches).**

- Time step 12.5 ps (≥ 33 points per LO period at 2.4 GHz); analysis window
  N = 2^19 = 524 288 points = 6.5536 µs; bin width Δ = 152.587890625 kHz.
- Window: **rectangular**, with all tones placed on exact bin centres
  (coherent sampling) so there is no leakage; a Hann-windowed FFT is the
  cross-check. ngspice `fft` and an independent coherent DFT of the same
  samples must agree to < 0.05 dB on every reported tone (as `sg13g2-lna`
  does).
- Tone placement (bin index × Δ): f_RF = 16 000 Δ = 2.44140625 GHz (the LNA
  protocol's f1); f_IF = 64 Δ = 9.765625 MHz; f_LO = f_RF − f_IF = 15 936 Δ =
  2.431640625 GHz (low-side); image at f_LO − f_IF = 15 872 Δ. In-band points
  of the R1 sweep keep f_IF fixed and retune RF and LO to bins.
- Settling: discard ≥ 2 µs before the window (≥ 10× the slowest IF/bias time
  constant, to be confirmed per design); convergence check — the same
  analysis on the following window must reproduce every reported figure to
  < 0.1 dB, or the discard is lengthened and the run repeated.
- Ports: RF source 50 Ω (single-ended, balun per R2 and stated), LO source
  50 Ω, IF load per R9. Every recorded figure states LO drive, FFT length and
  window, discarded time, SSB/DSB, and these impedances.
- Time-step convergence: a result is reported only if halving the step (6.25 ps)
  moves it < 0.1 dB on a sampled corner.

**B-CG — conversion gain.** One RF tone at −40 dBm available (a 6 dB lower
step must agree within 0.2 dB, else report compression), LO at row-R3 level.
CG = IF-tone power delivered to the R9 load over RF available power, read at
bin 64; the image bin carries no tone. SSB. DC power from the same run.
Sweep: 11 in-band points × PVT box × LO drive sweep.

**B-NF — SSB noise figure.** Direct output-noise method, because there is no
pnoise: noise is injected as explicit transient noise sources (thermal for
the 50 Ω source and each resistor, shot and base-resistance thermal for each
HBT at its instantaneous bias, computed from the simulated operating point
each LO phase), the IF output noise PSD is estimated by Welch averaging over
the B-NF band (f_IF ± 1 MHz) with a Hann window and ≥ 256 independent
averages (statistical error reported; ≤ 0.3 dB 1-σ), and
NF_SSB = N_out,total / N_out,signal-source, where N_out,signal-source is the
IF noise PSD due to the signal-sideband source alone (kT0 · G_c², with G_c the
B-CG conversion gain at the same bias), and the total comes from the run with
all noise sources active. Both sidebands are modelled: the image port is
terminated by a 50 Ω source at 290 K, so its noise folds into N_out,total as
the SSB definition requires. **This method is itself
the main risk in the project and is not assumed to work:** the first work item
under this row is to confirm that ngspice transient noise sources reproduce a
known noise PSD (below) and what injection of per-device noise looks like; if
they cannot, the spec records the shortfall in a decision record rather than
substituting a different quantity. Mixer-flicker noise at IF is included
(f_IF is low) and reported per device class.

**B-IP3 — IIP3.** Two tones f1 = f_RF (bin 16 000), f2 = f1 + 50 Δ
(= f1 + 7.62939453125 MHz, the LNA's tone spacing), LO as above. IF tones at
bins 64 and 114; IM3 at bins 14 and 164 (all distinct from harmonics and
from each other). Drive at two tone levels (2 dB apart or ≥ 6 dB apart,
double levels as in the LNA protocol), **the 3:1 IM3 slope check is
mandatory**; a result that fails slope 3 ± 0.3 is reported as compression-
contaminated and not as an IIP3. IIP3 = P_in,avail + (P_IF − P_IM3)/2.
SSB signal, no image tone; 50 Ω source, R9 load.

**B-P1 — P1dB.** Single tone at bin 16 000, available power swept from −40 dBm
up in 1 dB steps until CG falls 1 dB (interpolated); same window, LO and
load; reported with the compression tolerance.

**B-S11 — RF input match.** S11 of the RF port with the LO on is extracted
by a single-tone transient at −40 dBm available: S11 from the reflected
wave a_reflected / a_incident at the RF frequency on the same FFT. Small-signal
S11 with the LO off is reported alongside but does not satisfy R2.

**B-ISO — isolation.** One run per pair with the third port terminated in
its stated impedance: LO tone present, RF tone absent for LO-to-RF and
LO-to-IF; RF tone present for RF-to-IF. Powers read at the fundamentals on
the same FFT.

**Known-answer validation (before the bench touches the design).** A bench
change or a new corner set re-runs these first; nothing is recorded as a
design result until all pass.

1. *Ideal multiplier, conversion gain.* Behavioural multiplier v_out =
   k · v_RF · v_LO with a sinusoidal LO of amplitude A. The IF amplitude is
   exactly k·A/2 times the RF amplitude (image-free). B-CG must return that
   within 0.05 dB.
2. *Hard-switched ideal mixer.* (A voltage-ratio check; convert to power gain with the stated source and load impedances before comparing with row R5.) A double-balanced ideal-switch mixer
   (switch resistance → 0, square-wave LO) delivers an IF voltage of 2/π ×
   the RF voltage (conversion gain −3.92 dB into a matched load); B-CG must
   match within the stated convergence tolerance.
3. *Noise.* The ideal multiplier fed from the 290 K 50 Ω source with no added
   noise has SSB NF = 3.01 dB (image noise folds in) and DSB NF = 0 dB; B-NF
   must return both within its stated statistical error. A second case adds a
   noise generator of known PSD at the output and must return the closed-form
   NF.
4. *IIP3.* The ideal multiplier followed by (or preceded by) a polynomial
   y = a1·x + a3·x³ with known coefficients has IIP3 amplitude
   √(4·a1/(3·|a3|)) (input-referred, converted to available power); B-IP3 must
   return it within 0.5 dB with the 3:1 slope check passing.
5. *Window/coherence.* A single coherent tone must read the same power on the
   rectangular and Hann FFT and on the independent DFT within 0.05 dB.

The shared, band-independent parts of this bench (tone placement, coherent
DFT, convergence and slope checks) have one master. If `sg13g2-sat-rx`'s
bench code is taken, it comes by a stamped copy tracked in `reuse.lock.json`,
not a second implementation; reading its methodology is not copying its code.
Proposed decision record [0002](decision-records/0002-shared-bench-mechanics.md)
documents the M1–M8 decisions on band-independent bench mechanics (formerly deferred as D4).

## What this specification does not do

- Design the LNA, restate its pass/fail status, or choose its operating point.
- Design the LO source (R3/R4 are requirements on it).
- Pin the PDK, build the OSDI models or run a smoke simulation (#3).
- Contain any simulation result.
