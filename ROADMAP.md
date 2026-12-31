# Roadmap

`sg13g2-mixer` is a SiGe HBT downconversion mixer for the 2.4 GHz ISM band on
IHP SG13G2, whose real deliverable is a reproducible way to measure a
frequency-translating block with transient-only open tools.

Current status: [`WORK_PLAN.md`](WORK_PLAN.md) (generated from label state)
and tracker item [#5](https://github.com/2AMLogic/sg13g2-mixer/issues/5).

Milestones refreshed 2026-12-31 against `main` at
[`378b5e7`](https://github.com/2AMLogic/sg13g2-mixer/tree/378b5e7). Simulated
figures below are from that revision.

## Done

The spec is ratified as targets ([PR #23](https://github.com/2AMLogic/sg13g2-mixer/pull/23),
[record 0001](spec/decision-records/0001-target-spec-ratification.md), which
names the provisional rows). No row is met.

- **V3** (#97): the known-answer benches on behavioural elements
  (`sim/ka1-ideal-multiplier/`, `sim/ka2-switch-mixer/`,
  `sim/ka5-window-coherence/`), with shared mechanics in `sim/bench/` per
  [record 0002](spec/decision-records/0002-shared-bench-mechanics.md).
- **V4**, complete under the
  [validation plan](spec/target-spec.md#validation-plan-finite-nothing-here-is-authorized-to-run):
  - IIP3 (check 4): the [KA4 polynomial bench](sim/ka4-polynomial-iip3/README.md)
    passed ([PR #204](https://github.com/2AMLogic/sg13g2-mixer/pull/204); worst error 0.0936 dB against 0.5 dB) and is
    bound into T1 item 9 through the
    [testbench inventory](signoff/testbenches/inventory.json)
    ([PR #217](https://github.com/2AMLogic/sg13g2-mixer/pull/217)).
  - Noise (check 3): B-NF took the plan's stop at KA3 after a
    source-calibration shortfall (proposed
    [record 0005](spec/decision-records/0005-b-nf-source-calibration.md),
    [PR #220](https://github.com/2AMLogic/sg13g2-mixer/pull/220)). R6 remains unmeasured.
- **Topology and first schematic** ([PR #224](https://github.com/2AMLogic/sg13g2-mixer/pull/224),
  [record 0006](spec/decision-records/0006-gilbert-mixer.md)): a Gilbert core
  with a single-ended RF differential pair, in `design/`.
- **V5, first design cell** ([V5 bench](sim/v5-design-cg/README.md#recorded-runs)),
  then a re-size for conversion gain
  ([record 0007](spec/decision-records/0007-pmos-bleed-sizing.md)).

### Design benches, first pass

All four ran at the typical corner on the netlist **before the on-chip bias**
(external 0.63 V, or earlier). They are not readings of the current cell, and
none marks a spec row met. The cell is also outside the HBT model-validity
window, because the switching quad leaves it.

| Row | Bench and PRs | Where it stands |
|---|---|---|
| R2 (RF match) | [`sim/s11-design/`](sim/s11-design/README.md), [PR #237](https://github.com/2AMLogic/sg13g2-mixer/pull/237), [PR #241](https://github.com/2AMLogic/sg13g2-mixer/pull/241) | S11 of −26.35 to −26.13 dB on the re-sized core (the earlier record predates the re-size). One corner, outside model validity: no row claim. |
| R10–R12 (isolation) | [`sim/iso-design/`](sim/iso-design/README.md), [PR #250](https://github.com/2AMLogic/sg13g2-mixer/pull/250) | Mismatch-free, one frequency point. R10 and R12 are at the numerical floor, with no isolation figure. R11 failed the step-halving gate (0.1019 dB against 0.1 dB). |
| R8 (input P1dB) | [`sim/p1db-design/`](sim/p1db-design/README.md), [PR #252](https://github.com/2AMLogic/sg13g2-mixer/pull/252) | Known-answer controls passed. The design run used up its time budget before a crossing: no R8 reading. |
| R7 (IIP3) | [`sim/ip3-design/`](sim/ip3-design/README.md#recorded-runs), [PR #254](https://github.com/2AMLogic/sg13g2-mixer/pull/254), [PR #260](https://github.com/2AMLogic/sg13g2-mixer/pull/260), [PR #279](https://github.com/2AMLogic/sg13g2-mixer/pull/279) | All five full B-IP3 measurement attempts failed the halved-step gate, so R7 has no reading. The other six records are solver diagnostics. |

## Next

**Finish validating the on-chip bias.**
[PR #277](https://github.com/2AMLogic/sg13g2-mixer/pull/277) put a logic-enabled bias in `design/`
([record 0010](spec/decision-records/0010-on-chip-bias.md), proposed), with
spot-check evidence in [`sim/dc-pvt/`](sim/dc-pvt/README.md#recorded-runs).
The typical-corner V5 run reads +6.920 dB, below the R5 target of > 10 dB.

*Open:* the corrected 45-point fleet comparison, tracked in
[#281](https://github.com/2AMLogic/sg13g2-mixer/issues/281) and needed to close [#273](https://github.com/2AMLogic/sg13g2-mixer/issues/273).
The [historical 45-point grids](sim/dc-pvt/README.md#earlier-bias-circuit-and-fleet-comparison)
cover the external 0.63 V control (`fixed`) and the first on-chip bias circuit
(`bias`), whose EN stayed at 1.80 V across supplies. Both archives lack output
digests. At this refresh #281 waits on a crew-host submission, an operator
decision in [#289](https://github.com/2AMLogic/sg13g2-mixer/issues/289).
*Done when:* collect fleet results for the fixed control and the shipped
on-chip bias (EN at VDD) at all 45 matched corners, verify the output digests
against the fleet reports, and compare worst-case power against R13, recording
any miss.

The records behind the current cell and benches, all **proposed**:

- [0007](spec/decision-records/0007-pmos-bleed-sizing.md): PMOS current
  bleeding and the re-size that raised conversion gain.
- [0008](spec/decision-records/0008-b-ip3-halved-step-gate.md): why the B-IP3
  halved-step gate fails, and the bench's `reltol=1e-4` solver setting.
- [0009](spec/decision-records/0009-b-ip3-reltol-1e-5-reading.md): the tighter
  `reltol=1e-5` trial did not pass the gate; the bench keeps `1e-4`.
- [0010](spec/decision-records/0010-on-chip-bias.md): the on-chip bias and
  logic enable that replace the external 0.63 V.

## Later

- **V6, the full PVT box** (T1 items 5 and 8). First question: what run budget
  and what coverage (1 or all 11 RF frequencies, nominal or five LO levels)
  does the operator choose? The last estimate predates the re-size and the
  bias: at 999.05 s of simulator time per cell, 27 PVT points cost 7.49 to
  37.46 core-hours at one RF frequency and 82.4 to 412.1 at all 11, nominal to
  five LO levels, before processing and retries (see the
  [measured costs](sim/v5-design-cg/README.md#recorded-runs)).
- **Mismatch row for R10–R12** (D8, T1 item 6). First question: sample count,
  percentile and confidence, set by a decision record; until then the
  isolation rows cannot be graded pass/fail.
- **Layout, DRC, LVS, power structure, post-layout** (T1 items 2–4, 7, 11).
  There is no mixer layout. The
  [LVS device-coverage probe](layout/lvs-device-coverage/README.md) used vendor
  cells only: on the PDK runset engine every probed class, the HBT included,
  reached `status: match` (the curated deck still extracts no HBT). The grader
  refused those reports when the probe ran. That refusal's upstream issue,
  [klayout-tools #6902](https://github.com/2AMLogic/klayout-tools/issues/6902),
  is now closed. First question: what fresh runset LVS evidence, with the
  reference-source fields the current grader reads, does `klt signoff` accept
  for item 4? Vendor cells can answer that for the tool; the item itself needs
  LVS of the future mixer layout.
- **R14 area re-baseline.** First question: what does the schematic imply?
- **On-chip balun (R2 stretch) and zero-IF I/Q (R9 stretch, D5).** Not before
  the single-IF target closes; the balun also waits on D3.

## Not planned

- The LNA, the LO source and anything after the IF output: this repo states
  requirements on them and stops.
- A noise figure from any method other than B-NF without a decision record;
  the spec forbids substituting a different quantity.
