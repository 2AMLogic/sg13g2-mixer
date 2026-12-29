# spec

- [`target-spec.md`](target-spec.md) — the target specification (rows R1–R15),
  the `sg13g2-lna` interface at a pinned commit, the cascade arithmetic, the requirements
  trace, validation plan, PVT corner box, and the measurement protocol with
  its known-answer validation.
  Status: RATIFIED by operator on issue #2 (2026-11-10), ratifying PR #7, as
  targets; R4, R9 load, R14 and the LNA-IIP3-dependent cascade values are
  provisional.
- [`lna-interface-recheck.md`](lna-interface-recheck.md) — re-check of the pinned
  `sg13g2-lna` interface rows against a later LNA `main` commit, with the git
  object evidence, the "no interface row changed" result, and the answer to
  deferred item D1 (the LNA IIP3 row is still unratified). A record of a
  comparison; it makes no re-pin decision.
- [`decision-records/`](decision-records/) — numbered decision records.
  - [0001 — target spec ratification](decision-records/0001-target-spec-ratification.md)
  - [0002 — shared bench mechanics with `sg13g2-sat-rx`](decision-records/0002-shared-bench-mechanics.md)
  - [0003 — value-preserving citation repairs](decision-records/0003-citation-repairs.md)
  - [0004 — target table README citation](decision-records/0004-target-table-readme-citation.md)
  - [0008 — B-IP3 halved-step gate on IM3: `reltol` 1e-4 in the bench, and why the −40 dBm level still does not pass](decision-records/0008-b-ip3-halved-step-gate.md)
  - [0009 — B-IP3 reading at `reltol` 1e-5: −48 and −44 dBm fail the halved-step gate; the bench keeps 1e-4, and what the device extrema say about linearity](decision-records/0009-b-ip3-reltol-1e-5-reading.md)
  - [0010 — On-chip constant-gm bias with a logic enable for the tail and bleed gates, replacing the external 0.63 V](decision-records/0010-on-chip-bias.md)

Spec changes go through a decision record. Agents do not relax a ratified row to
make a result pass.
