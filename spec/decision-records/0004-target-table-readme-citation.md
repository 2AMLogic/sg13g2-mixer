# 0004 — Target table README citation

- **Status**: PROPOSED. Approving this PR records a citation repair only.
  It ratifies no row and changes no R1–R15 value or status, protocol number,
  tolerance, or PVT corner.
- **Issue**: [#164](https://github.com/2AMLogic/sg13g2-mixer/issues/164)
- **Date**: 2026-12-02
- **Decided by**: Operator on #37 (README publication), Builder on #164 (citation repair).
- **Supersedes**: Only the README-copy clauses in record 0001’s
  [Decision](0001-target-spec-ratification.md#decision) and
  [Consequences](0001-target-spec-ratification.md#consequences).

## Publication decisions

Record 0001 established the spec as the design and verification target and
called for a README copy of its Fallback, Target, and Stretch columns.
The operator selected option `a` to remove the entire README table and
link to the spec. [Ruling on #37](https://github.com/2AMLogic/sg13g2-mixer/issues/37#issuecomment-7090116459).
Commit `17d6b43` implemented that decision and merged to `main` as
`a98d54d` in [PR #162](https://github.com/2AMLogic/sg13g2-mixer/pull/162).

## Citation repair

The [README](../../README.md#target-specification) leads to the
[target table](../target-spec.md#target-table).

**Before**

> Row ids are stable (`R1`…); the README table is derived from this one. "Status" says whether each row is ratified as a target, INTERFACE, or PROVISIONAL (operator ruling, issue #2, 2026-11-10).

**After**

> Row ids are stable (`R1`…). This is the repository’s single authoritative R1–R15 table, linked from the top-level `README.md`. "Status" says whether each row is ratified as a target, INTERFACE, or PROVISIONAL (operator ruling, issue #2, 2026-11-10).

## Consequences

Record 0001 preserves the original publication decision. The phrases
`(README draft values, unchanged)` and `former README draft` in the spec
identify where the target values originated. Removing the README copy did
not change that provenance.
