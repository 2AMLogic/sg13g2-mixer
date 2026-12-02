# sg13g2-mixer

A SiGe HBT downconversion mixer on
[IHP SG13G2](https://github.com/IHP-GmbH/IHP-Open-PDK), IHP's open-source
130 nm SiGe BiCMOS PDK — the stage after
[sg13g2-lna](https://github.com/2AMLogic/sg13g2-lna) in a receive chain —
designed by AI agents driving
[klayout-tools](https://github.com/2AMLogic/klayout-tools) and the
open-source xschem + ngspice flow.

See the [roadmap](ROADMAP.md) for current project status.

**Built agent-native.** Every specification, decision record, testbench, and
line of documentation here is produced by AI agents working from a ratified
spec and an append-only evidence trail — not human-authored work that agents
merely assisted with. Verification is the product: every claim traces to a
recorded result under PVT corners. Where the agents hit friction with the
open-source tooling — most often
[klayout-tools](https://github.com/2AMLogic/klayout-tools) — that friction is
filed as a public issue against the tool itself, so the fix benefits everyone
using SG13G2, not just this repo.

## Why this block, on this PDK

`sg13g2-lna` amplifies the 2.4 GHz ISM band (2400–2483.5 MHz, 50 Ω ports,
1.8 V supply, per its ratified spec). The next block in the chain translates
that band down to an intermediate frequency. A double-balanced HBT
(Gilbert-cell) mixer is the textbook choice on a SiGe process, and SG13G2's
HBTs have ample fT for a 2.4 GHz LO.

The canary's honest centerpiece is **measuring a frequency-translating
block with open tools**. Conversion gain, single-sideband noise figure,
IIP3 and LO-port isolation are all large-signal, periodically driven
quantities; ngspice has no periodic steady-state analysis, so every number
here comes from transient benches with stated windows, FFT settings and
convergence checks. Getting that methodology right, reproducibly, is as
much the deliverable as the circuit.

## Scope

- **In scope**: the mixer core, its bias, the RF input interface to the LNA,
  the LO input buffer interface, and the IF output stage into a stated load.
- **Not in scope**: the LNA (it comes from `sg13g2-lna`; this repo specifies
  the interface to it and stops), the LO source (an ideal source in every
  bench, with its required drive level and phase noise stated as a
  requirement on whatever supplies it), and anything after the IF output.
- **Related, not consumed**: `sg13g2-sat-rx` carries a Ka-band mixer
  topology study on the same HBTs. It is a different block at a different
  band; its bench methodology is prior art to read, and any shared,
  band-independent bench mechanics have one master.

## Target specification

The [target specification](spec/target-spec.md#target-table) defines R1–R15
and the conditions for measuring each row.
[Decision record 0001](spec/decision-records/0001-target-spec-ratification.md)
explains how the targets were ratified.

## Tool flow

- **Design and simulation**: xschem + ngspice with the SG13G2 VBIC HBT and
  PSP MOS models; transient, FFT-based large-signal benches.
- **Layout, DRC, LVS**: klayout-tools (`klt`).

## Repo layout

```
spec/          ratified spec + decision records
design/        schematics / netlists (xschem)
sim/           testbenches + PVT corner results (ngspice)
layout/        GDS + DRC/LVS reports (klayout-tools driven)
scripts/       CI check scripts (also run locally via package.json) + negative-control fixtures
signoff/       block manifest and T1 attestation inventories/envelopes
measurements/  silicon characterization (empty until tape-out)
```

## Reproducing results

Find the bench in the [simulation guide](sim/README.md) and follow the
**Cold start** instructions in its README. The
[behavioural known-answer benches](sim/bench/README.md#benches-v3-known-answer-checks-1-2-5)
check the measurement methods on circuits with known responses.

The repo-hygiene and evidence-format checks need no PDK or simulator and
reproduce today. They are the same commands CI runs
([`.github/workflows/ci.yml`](.github/workflows/ci.yml)):

```bash
npm run check:ci                      # every check below, via scripts/check-all.sh
BASE=origin/main npm run check:ci     # also the append-only gate against a base ref
scripts/test-checks.sh                # negative and positive controls for each gate
klt signoff --attest 10 --inventory signoff/repo-hygiene/inventory.json \
  --check signoff/repo-hygiene/envelope.json
```

## License

Apache License 2.0 — see [LICENSE](LICENSE).
