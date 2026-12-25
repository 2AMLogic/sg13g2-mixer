# Work Plan

Generated from GitHub label state by the Guide triage role. Everything between the markers is overwritten.

<!-- guide:plan-body:start -->
_Generated: 2026-12-25T13:45:24Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

_None._

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

- **#251**: Simplify: keep the design-stage PDK/OSDI preflight in one place instead of three copies

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

- **#246**: Build the P1dB bench (B-P1) with a compressive known answer and take a first R8 reading — open PR #252 (in review)

## In Progress

Issues currently being built (`loom:building`).

- **#244**: Take a first IIP3 reading of the Gilbert core with the validated two-tone method (bench B-IP3, row R7)

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

- **#252**: sim: add B-P1 input P1dB bench with a compressive known answer (#246)
- **#254**: B-IP3 bench for the Gilbert core; first runs are gate-failed, so no IIP3 reading yet

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

_None._

## Proposed

Issues carrying `loom:curated`.

- **#244**: Take a first IIP3 reading of the Gilbert core with the validated two-tone method (bench B-IP3, row R7) *(curated)*
- **#246**: Build the P1dB bench (B-P1) with a compressive known answer and take a first R8 reading *(curated)*
- **#253**: B-IP3 on the Gilbert core: IM3 fails the halved-step gate, so there is no IIP3 reading yet *(curated)* *(held)*

## Proposed (Architect / Hermit)

- **#251**: Simplify: keep the design-stage PDK/OSDI preflight in one place instead of three copies *(hermit)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 0 |
| Important | 0 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 1 |
| In Progress (`loom:building`) | 1 |
| Held, no other bucket | 2 |
| PRs awaiting review | 2 |
| Approved PRs awaiting merge | 0 |
| Curated | 3 |
| Architect / Hermit proposals | 1 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
