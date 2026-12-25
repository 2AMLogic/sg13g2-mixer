# 0008 — B-IP3 halved-step gate on IM3: `reltol` 1e-4 in the bench, and why the −40 dBm level still does not pass

- Status: proposed
- Date: 2026-12-25
- Issue: [#253](https://github.com/2AMLogic/sg13g2-mixer/issues/253)
- Changes no protocol number. The 12.5 ps step and its 6.25 ps halving,
  the windows, the 0.1 dB M4 bounds and the drive levels of
  [`sim/ip3-design/README.md`](../../sim/ip3-design/README.md) stand as they
  are. This record states what the gate is measuring, why it is not met and
  what the bench does about it; it is not a relaxation.

## Decision

1. `sim/ip3-design` runs every deck with `.options reltol=1e-4`
   (`SOLVER_OPTIONS` in its `bench.py`), the KA4 known answer included, and
   refuses a reading when the known answer did not carry that setting. The
   setting lowers the step-halving change of IM3 at every drive level and
   costs little (below). It is a tightening of the bench, which the protocol
   allows.
2. The halved-step gate on IM3 is recorded as **not met** at the protocol's
   steps on the −40 dBm level: 0.122 dB against 0.1 dB, with every solver
   setting tried within the bench's 20 min cap. The bench therefore reports
   no IIP3 for the cell
   ([third `gate-failed` record](../../sim/ip3-design/records/2026-12-25T211336899278Z-ip3.json)),
   as its contract requires. The cell is outside model validity as well, so a
   passing reading would have claimed no row either.
3. Nothing is loosened to obtain a number. The gate stays at 0.1 dB, the
   levels stay at −48, −44 and −40 dBm per tone, and no intercept from a
   failed record is quoted anywhere.

## What the gate is measuring

The bench's two legs differ only in the `tran` line's maximum step. At
ngspice's defaults the truncation-error check passes at that maximum at
every one of the million-odd time points, the switching transitions of the
quad included: the 12.5 ps leg keeps 1 048 577 points after the settling
discard, which is one per step and no more, and the 6.25 ps leg 2 097 153.
Both legs are therefore fixed-step trapezoidal integrations, and the
step-halving change of IM3 is their discretisation error. It does not fall
like a second-order one: at the defaults it is 0.16–0.19 dB from 12.5 to
6.25 ps and 0.07–0.13 dB from 6.25 to 3.125 ps
([first](../../sim/ip3-design/records/2026-12-25T110142473865Z-ip3.json) and
[refined](../../sim/ip3-design/records/2026-12-25T121035187298Z-ip3.json)
records). The IF tones, more than 40 dB above the IM3 products, move
0.005 dB.

The solver sweep of the bench (`--solver-sweep`: both protocol steps at one
drive level under one setting at a time, KA4 first, no IIP3 fitted) separates
the three things a solver setting can move. Simulated, typ corner, 2026-12-25,
ngspice 46, `design/mixer.spice` at `sha256:64db115b…`, −48 dBm per tone
unless stated; signed change of the IM3 reading, 12.5 ps leg against 6.25 ps
leg, low / high sideband:

| `.options` | What it changes | Time points cut by the truncation check, 12.5 ps leg | IM3 low, 12.5 → 6.25 ps (dBm) | IM3 step-halving, low / high | Record |
|---|---|---|---|---|---|
| none (defaults: `reltol` 1e-3, `trtol` 7) | — | 0 | −97.193 → −97.018 | −0.175 / −0.177 dB | [a](../../sim/ip3-design/records/2026-12-25T203413692122Z-solver.json) |
| `reltol=1e-4,trtol=70` | the Newton tolerance only (its truncation tolerance back at the default product) | 0 | −97.229 → −97.061 | −0.168 / −0.170 dB | [d](../../sim/ip3-design/records/2026-12-25T211412696322Z-solver.json) |
| `method=gear` | the integrator only | 0 | −97.443 → −97.094 | −0.349 / −0.338 dB | [c](../../sim/ip3-design/records/2026-12-25T204901861324Z-solver.json) |
| `reltol=1e-4` | the Newton tolerance and the truncation tolerance | 2 384 of 1 048 576 (0 in the 6.25 ps leg) | −97.015 → −97.061 | +0.046 / +0.055 dB | [a](../../sim/ip3-design/records/2026-12-25T203413692122Z-solver.json) |
| `trtol=0.1` | the truncation tolerance only | 214 948 (14 329 in the 6.25 ps leg) | −96.284 → −97.342 | −1.058 / −1.089 dB | [b](../../sim/ip3-design/records/2026-12-25T202628582394Z-solver.json) |

Reading the table:

- **The Newton tolerance is not the lever.** Tightened tenfold with the
  truncation tolerance held at its default value, it moves both legs' IM3 by
  the same −0.04 dB and leaves the step-halving change at 0.17 dB.
- **The integrator is not the lever.** Gear's second-order method at the same
  time points doubles the change.
- **The step pattern is the lever, and not monotonically.** The one setting
  that lowers the change lets the truncation-error control cut 0.2 % of the
  steps of the 12.5 ps leg, at the sharpest moments of the switching
  transitions, and none of the 6.25 ps leg. Cutting 20 % of them
  (`trtol=0.1`) raises the change to 1.09 dB: a step pattern that the
  truncation check drives differs between the two legs, and the weak
  nonlinear products follow it.

So the gate is reading how the fixed step samples the quad's switching
transitions. The LO drives the quad through its switching range in a few
picoseconds of each 411 ps period, and a 12.5 ps step places less than one
point in that time; the fundamental does not care (0.003 dB), the
third-order products do. Which tolerance shortens the step, and by how much,
then decides the size and the sign of the error, and no setting tried here
shortens it the same way at both legs.

## Why the −40 dBm level does not pass

At `reltol=1e-4` the reading
([record](../../sim/ip3-design/records/2026-12-25T211336899278Z-ip3.json)) has
the step-halving change of IM3 at 0.055 dB (−48 dBm), 0.080 dB (−44 dBm) and
0.122 dB (−40 dBm), against 0.177, 0.192 and 0.164 dB at the defaults. Every
other gate passes at every level: M1 below 3e−6 dB, the following window
below 1e−4 dB, the LO pin swing below 0.02 dB, the fundamental slopes at
0.990 and the IM3 slopes at 2.916 on the paths that fit, no level compressed.
The change grows with drive. Why the −40 dBm level is the most
step-sensitive of the three is not established here; it is the level whose
IF tone gain has started to fall (0.08 dB below the −48 dBm level's).

The first record's levels were chosen from a probe before any reading and are
kept; dropping or moving the −40 dBm level to pass the gate would be choosing
the drive set after seeing the answer.

## What a reading would take

- **A smaller maximum step with the same setting.** `--refine 1` (6.25 ps
  and 3.125 ps) at the defaults left −40 dBm at 0.131 dB; with `reltol=1e-4`
  it is untried. At the halved pair the 3.125 ps legs took 575–639 s at the
  defaults on a quiet host, and the 6.25 ps legs took 660–695 s at
  `reltol=1e-4` on a loaded one, so that run would likely need a cap above
  the stated 20 min, which the README must state before the launch.
- **Or a step pattern that resolves the switching transitions at both
  legs**, which no `.options` tried here gives: the truncation check either
  never cuts or cuts by a pattern of its own.

Neither is done by this record. Until one is, R7 has no reading.

## Consequences

- Every B-IP3 deck, the KA4 known answer included, carries
  `.options reltol=1e-4`; the record states it under
  `protocol.solver_options` and `known_answer.solver_options`. A leg costs
  205 and 439 s against 184 and 342 s at the defaults in the same sweep
  record, both pairs sharing the host with one other leg. KA4 passes with
  the setting (worst error 0.0932 dB against 0.5 dB).
- The two earlier `gate-failed` records stay as they were written. A third
  joins them: `gate-failed` on the −40 dBm level alone, 8 failures, every
  intercept withheld.
- `sim/v5-design-cg` and `sim/s11-design` keep decks without an `.options`
  card; their tests say so.
- The T1 tracker (#5) item for R7 stays open.
