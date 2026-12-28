# ip3-design

**B-IP3** ([target-spec.md](../../spec/target-spec.md), "B-IP3 — IIP3") on
`design/mixer.spice`: two tones into the RF port, IIP3 referred to the
per-tone available power at 50 Ω. Row **R7** asks for > 0 dBm (fallback
> −5 dBm). **Simulated, one corner: a reading of R7, not a verdict.** No row
is claimed met. There is no reading yet: all three runs are `gate-failed`
([Recorded runs](#recorded-runs)). What the gate is measuring and what the
bench's solver setting does about it is under
[Solver settings](#solver-settings).

## Method

- **Known answer first.** Every run executes the KA4 polynomial bench
  ([ka4-polynomial-iip3](../ka4-polynomial-iip3/README.md)) with the code in
  the tree before any PDK leg, and stops if it does not pass. It runs with
  this bench's solver setting (`--options`), and a run also stops if the
  known answer did not carry that setting. The record carries its result,
  that setting and the source hashes of KA4 and the fit modules.
- **Solver settings.** Every deck a reading runs carries the same
  `.options` card, `SOLVER_OPTIONS` in `bench.py`: at present
  `.options reltol=1e-4`, in place of ngspice's defaults. The record states
  it (`protocol.solver_options`). What it changes and costs is under
  [Solver settings](#solver-settings).
- **Sampling.** The IF record of every leg is the simulator's own time
  points, resampled onto the protocol grid and read by the deck FFT in a
  second, circuit-less simulator pass — the path KA4 validates against
  its closed form ([ka4-polynomial-iip3, Sampling](../ka4-polynomial-iip3/README.md#sampling-issue-274),
  issue #274). `linearize`'s straight lines moved KA4's IM3 bins by
  tenths of a dB at `reltol=1e-5`. `resample.py` is in `KA4_SOURCES`, so
  the record hashes the module the path ran with.
- **Fixture.** The V5 design fixture (`sim/v5-design-cg`) with its single RF
  source replaced by two series tones: bins 16 000 and 16 050, LO at bin
  15 936 at the R3 level, R9 load. IF tones at bins 64 and 114, IM3 at 14
  and 164, extraction floor from the empty bins 39 and 139.
- **Fit.** KA4's policy through `sim/bench/lib/iip3_crosscheck.py` (the
  stamped `iip3.py` underneath): three drive levels, fundamental slope
  1 ± 0.1, IM3 slope 3 ± 0.3, fixed/free intercepts and per-point spread
  within 1 dB, on all eight paths (two steps × two windows × two methods).
  The headline is the 12.5 ps leg, analysis window, Python DFT; the lower of
  the two sidebands.
- **Gates.** M1 (deck FFT against DFT, < 0.05 dB) and M4 (following window
  and halved step, < 0.1 dB) on the four IF tones, on the LO pin swing and on
  the intercepts.
- **Small-signal reference.** `fit_iip3` measures its 1 dB compression from
  the lowest drive step, so it cannot see a set compressed at every level.
  Each fundamental's gain is also compared with the conversion gain of the
  newest passing V5 record of the same netlist hash. Without such a record
  the bench refuses to run.

## Outcomes

`iip3.status` in the record. Only `ok` carries an intercept.

| Status | Meaning |
|---|---|
| `ok` | every gate and every fit path passed |
| `gate-failed` | M1 or M4 failed |
| `compression-contaminated` | a level is 1 dB or more below the small-signal gain, or the levels do not hold the 1:3 region |
| `unavailable` | a tone is missing or IM3 is within 10 dB of the floor |
| `stopped` | a leg reached the wall-clock cap |

## Drive levels (chosen from a probe, stated before the recorded run)

**−48, −44 and −40 dBm available per tone.** The probe
(`run.sh --probe -40 -32 -24`, 12.5 ps legs, no record) on 2026-12-25 read:

| Per tone | IF tone gain (small signal 6.804 dB) | IM3, low sideband (floor) |
|---|---|---|
| −40 dBm | 6.740 dB | −73.9 dBm (−192 dBm) |
| −32 dBm | 6.159 dB | −53.6 dBm (−185 dBm) |
| −24 dBm | 3.508 dB | −40.6 dBm (−177 dBm) |

IM3 sits far above the floor at every level and the gain falls as drive rises,
so the levels sit at and below the lowest probed one.

## Wall-clock cap (stated before the first launch)

**20 minutes per `ngspice -b` leg** (`CAP_MINUTES`; `--cap-minutes` overrides
it and the record states the value used). A reading is six PDK legs (three
levels, two steps) after KA4's six behavioural legs. A leg that reaches the
cap is killed, the bench writes a `stopped` record naming it, exits 2 and
reports no IIP3.

## Solver settings

**Every deck a reading runs carries `.options reltol=1e-4`** (`SOLVER_OPTIONS`):
the six design legs and the KA4 known answer before them, which the bench
hands the same setting and checks for in the known answer's record. Nothing
in the protocol moved: the steps, windows and the 0.1 dB gates are the
spec's, and the card is this bench's alone (the V5 and B-S11 decks keep
none). [Record 0008](../../spec/decision-records/0008-b-ip3-halved-step-gate.md)
holds the decision, and why the −40 dBm level still fails the gate.

**Why.** The first two runs failed the halved-step gate on IM3 alone,
0.16–0.19 dB at 12.5 / 6.25 ps and 0.07–0.13 dB at 6.25 / 3.125 ps while the
IF tones moved 0.005 dB, and the fall was not the factor of four a
second-order discretisation error gives. `--solver-sweep` separates what a
solver setting can move: both protocol steps at one drive level under one
setting at a time, KA4 first as for a reading, the deltas recorded and no
IIP3 fitted. A sweep record is evidence about the bench, not a reading.
Simulated, typ corner, 2026-12-25, ngspice 46, PDK commit `5cccb161f749`,
`design/mixer.spice` at `sha256:64db115b…`, −48 dBm per tone; within a
record the decks differ only in their `.options` card. Signed change of the
IM3 reading, 12.5 ps leg against 6.25 ps leg:

| `.options` | What it changes | Time points cut by the truncation check, 12.5 ps leg | IM3 low, 12.5 → 6.25 ps (dBm) | IM3 step-halving, low / high | IF tones | Record |
|---|---|---|---|---|---|---|
| none (ngspice defaults) | — | 0 | −97.193 → −97.018 | −0.175 / −0.177 dB | 0.0025 dB | [a](records/2026-12-25T203413692122Z-solver.json) |
| `reltol=1e-4,trtol=70` | the Newton tolerance only | 0 | −97.229 → −97.061 | −0.168 / −0.170 dB | 0.0026 dB | [d](records/2026-12-25T211412696322Z-solver.json) |
| `method=gear` | the integrator only | 0 | −97.443 → −97.094 | −0.349 / −0.338 dB | 0.0150 dB | [c](records/2026-12-25T204901861324Z-solver.json) |
| `reltol=1e-4` | the Newton and the truncation tolerance | 2 384 of 1 048 576 (0 in the 6.25 ps leg) | −97.015 → −97.061 | +0.046 / +0.055 dB | 0.0027 dB | [a](records/2026-12-25T203413692122Z-solver.json) |
| `trtol=0.1` | the truncation tolerance only | 214 948 (14 329 in the 6.25 ps leg) | −96.284 → −97.342 | −1.058 / −1.089 dB | 0.0080 dB | [b](records/2026-12-25T202628582394Z-solver.json) |

**What moves IM3 is the step pattern, not a tolerance.** At the defaults
the transient keeps one point per step of the `tran` line (1 048 577 after
the 3.2768 µs discard; 2 097 153 at 6.25 ps): the truncation-error check
passes everywhere, so both legs are fixed-step integrations and halving the
step changes only the step.

- The Newton tolerance is not the lever. Tightened tenfold with the
  truncation tolerance held at its default value (`trtol` 70), it moves both
  legs' IM3 by the same −0.04 dB and leaves the step-halving change at
  0.17 dB.
- The integrator is not the lever: Gear's method at the same time points
  doubles the change.
- The one setting that lowers the change lets the truncation check cut
  0.2 % of the steps of the 12.5 ps leg and none of the 6.25 ps leg.
  Cutting 20 % of them raises the change to 1.09 dB: a step pattern the
  truncation check drives differs between the two legs, and the weak
  products follow it.

The records count the cut steps but not where they fall. A 2.5 µs probe
outside them (not evidence) placed 97 % of the 3 344 shortened steps of a
`reltol=1e-4` leg in the two eighteenths of the LO period around its zero
crossings, where the quad switches.

So the gate is reading how the fixed step samples the switching transitions.
The LO drives the quad through its switching range in a few picoseconds of
each 411 ps period, and a 12.5 ps step places less than one point in that
time; the fundamental does not care (0.003 dB), the third-order products do.

**What it buys, and where it stops.** At `reltol=1e-4` the step-halving
change of IM3 is 0.055, 0.080 and 0.122 dB at −48, −44 and −40 dBm, against
0.177, 0.192 and 0.164 dB at the defaults
([recorded runs](#recorded-runs)): the first two levels pass the gate, the
third does not. At −40 dBm the change is not monotonic in `reltol` either,
both steps under each setting:

| `reltol` | Time points, 12.5 / 6.25 ps | IM3 low, 12.5 → 6.25 ps (dBm) | IM3 step-halving, low / high | Record |
|---|---|---|---|---|
| 1e-3 (defaults) | not recorded | −73.866 → −73.702 | −0.164 / −0.160 dB | [first](records/2026-12-25T110142473865Z-ip3.json) |
| 1e-4 | 1 054 945 / 2 097 153 | −73.856 → −73.734 | −0.122 / −0.120 dB | [reltol](records/2026-12-25T211336899278Z-ip3.json) |
| 3e-5 | 1 126 755 / 2 100 254 | −73.905 → −73.735 | −0.169 / −0.171 dB | [e](records/2026-12-25T214326603311Z-solver.json) |
| 1e-5 | 1 357 635 / 2 135 048 | −73.808 → −73.764 | −0.047 / −0.054 dB | [f](records/2026-12-25T214627316277Z-solver.json) |

`reltol=1e-5` passes the −40 dBm level where `1e-4` and `3e-5` do not;
every other gate passes under all four. At −48 and −44 dBm the setting is untried. A reading at `reltol=1e-5` has
not been run: the bench keeps `1e-4`, the setting of its latest record, and
[record 0008](../../spec/decision-records/0008-b-ip3-halved-step-gate.md)
says what the next run is.

The setting costs little: in record [a] the legs took 205 and 439 s against
184 and 342 s at the defaults, both pairs sharing the host with one other
leg. KA4 passes with it (worst error 0.0932 dB against 0.5 dB; 0.0936 dB at
the defaults).

## Step refinement

The first run, at the protocol's 12.5 ps with its 6.25 ps check, **failed the
halved-step gate on IM3** (0.16–0.19 dB against 0.1 dB; the IF tones moved
0.005 dB) and recorded no IIP3. `--refine 1` halves both steps: 6.25 ps
reported, 3.125 ps check. The protocol lets a bench tighten it; no tolerance
changes. The 20 min cap per leg is unchanged.

The deck sets `no_mem_check`: ngspice otherwise refuses to build its output
when `MemFree`, which leaves out reclaimable cache, is below the output size.
The first attempt at the 3.125 ps leg exited that way (864 MB required, host
with 55 GB available); it produced no reading and no record. A 3.125 ps leg
needs a few GB of memory.

Both runs were made at ngspice's default solver settings. The third run,
at `reltol=1e-4`, passes the gate at −48 and −44 dBm on the protocol's own
12.5 / 6.25 ps and fails it at −40 dBm, where `reltol=1e-5` passes it alone
([Solver settings](#solver-settings)). `--refine 1` is untried with either
setting ([record 0008](../../spec/decision-records/0008-b-ip3-halved-step-gate.md)).

## Cold start (from a clean checkout)

The mixer cold start
([design/README.md](../../design/README.md#cold-start-and-nominal-dc-smoke))
provides `.tools/pdk`, ngspice 46 and the pinned OSDI binaries. Then:

```bash
export PDK_ROOT="$PWD/.tools/pdk" NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice"
sim/ip3-design/run.sh                                    # the reading
sim/ip3-design/run.sh --solver-sweep default reltol=1e-4  # the diagnostic, no IIP3
```

Standard library only. Scratch lands in `.tools/ip3-work/`. To inspect a
circuit deck (the first of each leg's two simulator passes):
`python3 sim/ip3-design/bench.py --dump-deck [--pin-dbm -44]`. The unit tests
need neither a PDK nor a simulator:
`python3 -m unittest discover -s sim/ip3-design/tests -v`.

## Recorded runs

**No IIP3 reading: all three runs are `gate-failed` on the halved-step gate,
on IM3 alone.** Simulated, typ corner, 2026-12-25, ngspice 46, PDK commit
`5cccb161f749`, `design/mixer.spice` at `sha256:64db115b…`, per-tone drive
−48, −44 and −40 dBm. KA4 passed before each run (worst error 0.0936 dB at
the defaults and 0.0932 dB at `reltol=1e-4`, against 0.5 dB).

| Record | `.options` | Step / check | IM3 step-halving at −48 / −44 / −40 dBm | IM3 slope, low / high | Failures |
|---|---|---|---|---|---|
| [first](records/2026-12-25T110142473865Z-ip3.json) | none | 12.5 / 6.25 ps | 0.177 / 0.192 / 0.164 dB | 2.916 / 2.917 | 24 |
| [refined](records/2026-12-25T121035187298Z-ip3.json) | none | 6.25 / 3.125 ps | 0.096 / 0.074 / 0.131 dB | 2.914 / 2.915 | 10 |
| [reltol](records/2026-12-25T211336899278Z-ip3.json) | `reltol=1e-4` | 12.5 / 6.25 ps | 0.055 / 0.080 / 0.122 dB | 2.916 / 2.917 (6.25 ps leg) | 8 |

The "IM3 step-halving" column is the worst change over the two IM3 bins,
both windows and both methods; the IF tones moved 0.005 dB in the first run
and 0.003 dB in the third. The slopes are those of the analysis window on
the first leg, except in the third run, where the 12.5 ps leg's four paths fail
KA4's fixed-versus-free cross-check (1.20 dB against 1 dB), which withholds
their intercepts as the gate does, and the 6.25 ps leg's are listed.

- **First and refined runs** (defaults). The change does not fall by the
  factor of four a second-order discretisation error would give. In the
  refined run the low-sideband intercept also moves 0.111 dB between the
  steps.
- **Third run** (`reltol=1e-4`). The first two levels are inside 0.1 dB
  (0.055 and 0.080 dB); −40 dBm is at 0.120–0.122 dB and accounts for all
  eight failures. Everything else passed at every level: M1 (below 3e−6 dB),
  the following window (below 1e−4 dB), the LO pin swing (below 0.02 dB),
  the fundamental slopes (0.990) and the IM3 slopes (2.916, inside 3 ± 0.3),
  with no level compressed.

Why the change is there, and what was tried against it, is under
[Solver settings](#solver-settings) and in
[record 0008](../../spec/decision-records/0008-b-ip3-halved-step-gate.md).

**Model validity: outside** (96 findings, in every run). The switching quad
is cut off for part of every LO cycle (`vbe` 0.37–0.86 V, `vce` down to
0.338 V); the RF pair stays inside. No bleed source or tail sink leaves
saturation and no peak `vce` reaches 1.6 V. A reading from this cell would
claim no row even with every gate passing.

**Measured run time per leg** (shared 16 vCPU host; load average about
8–50 for the first two runs and 25–60 for the third):

| Per tone | 12.5 ps | 6.25 ps | 6.25 ps (refined run) | 3.125 ps | 12.5 ps, `reltol=1e-4` | 6.25 ps, `reltol=1e-4` |
|---|---|---|---|---|---|---|
| −48 dBm | 225 s | 383 s | 288 s | 575 s | 190 s | 365 s |
| −44 dBm | 227 s | 392 s | 303 s | 615 s | 286 s | 660 s |
| −40 dBm | 166 s | 306 s | 319 s | 639 s | 318 s | 695 s |

KA4 adds about 2–5 minutes. The first run took about 29 min of PDK simulator
time, the refined run about 46 min and the third about 42 min.
