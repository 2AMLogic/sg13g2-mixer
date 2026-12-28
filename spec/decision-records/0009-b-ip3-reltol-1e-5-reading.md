# 0009 — B-IP3 reading at `reltol` 1e-5: −48 and −44 dBm fail the halved-step gate; the bench keeps 1e-4, and what limits linearity in the cell

- Status: proposed
- Date: 2026-12-28
- Issue: [#272](https://github.com/2AMLogic/sg13g2-mixer/issues/272)
- Supersedes: decision 3 of [record 0008](0008-b-ip3-halved-step-gate.md),
  which names the reading at `reltol` 1e-5 as the next run to make and is
  made here. Decisions 1, 2 and 4 of record 0008 stand: the bench keeps
  `.options reltol=1e-4`, the −40 dBm level is recorded as not met at that
  setting, and nothing is loosened.
- Changes no protocol number. The 12.5 ps step and its 6.25 ps halving, the
  windows, the 0.1 dB M4 bounds, the fit policy and the drive levels of
  [`sim/ip3-design/README.md`](../../sim/ip3-design/README.md) are as they
  were.

## Decision

1. The reading at `reltol=1e-5` has been run
   ([record](../../sim/ip3-design/records/2026-12-28T114454623453Z-ip3.json),
   `sim/ip3-design/run.sh --options reltol=1e-5`), KA4 passing first at the
   same setting. It is **`gate-failed`**: the halved-step gate on IM3 is
   missed at **−48 dBm by 1.69–1.73 dB** (1.785–1.832 dB against 0.1 dB) and
   at **−44 dBm by 0.05–0.07 dB** (0.154–0.174 dB), and met at −40 dBm
   (0.046–0.054 dB). The bench reports no IIP3 for the cell and withholds
   every intercept; none is quoted here or in the README. R7 has no reading.
2. The bench keeps `.options reltol=1e-4` (`SOLVER_OPTIONS`), the setting
   at which the most levels pass (−48 and −44 dBm). A reading accepts
   `--options NAME=VALUE[,NAME=VALUE]` in place of the bench's setting; the
   known answer runs with it, the record states it under
   `protocol.solver_options` and `known_answer.solver_options`, and its
   `command` spells it out, so a record made under another setting stays
   reproducible from any later default. A `--solver-sweep` names its own
   settings and takes no `--options`.
3. Nothing is loosened to obtain a number. The gate stays at 0.1 dB, the
   levels stay at −48, −44 and −40 dBm per tone, and the two earlier
   `gate-failed` records stay as they were written.
4. What limits linearity in the cell at these drives is the switching
   quad's commutation, not high-injection in any HBT and not a MOS device
   leaving saturation (below, from the −40 dBm device currents of the
   record).

## The reading

Simulated, typ corner, 2026-12-28, ngspice 46, PDK commit `5cccb161f749`,
`design/mixer.spice` at `sha256:64db115b…`, per-tone drive −48, −44 and
−40 dBm, 12.5 ps reported against its 6.25 ps halving, the resampling path
of issue #274. KA4 ran first with the same card and passed: worst error
0.0935 dB against 0.5 dB, IM3 against the closed form 3.4e−6 dB, its own
step-halving change 8e−6 dB, fixed/free 0.081 dB. The record states
`reltol: 1e-5` under both `protocol.solver_options` and
`known_answer.solver_options`.

Signed change of the IM3 reading, 12.5 ps leg against 6.25 ps leg, low /
high sideband, the range over both windows and both methods; the IF tones
for scale:

| Per tone | IM3 low | IM3 high | IF tones | Time points, 12.5 / 6.25 ps | Gate |
|---|---|---|---|---|---|
| −48 dBm | +1.806 to +1.832 dB | +1.785 to +1.787 dB | −0.011 dB | 1 352 269 / 2 128 862 | **not met**, 1.8 dB |
| −44 dBm | +0.154 to +0.161 dB | +0.171 to +0.174 dB | −0.011 dB | 1 352 921 / 2 131 963 | **not met**, 0.15–0.17 dB |
| −40 dBm | −0.046 to −0.048 dB | −0.052 to −0.054 dB | −0.010 dB | 1 357 675 / 2 135 080 | met, 0.054 dB |

At −48 dBm the 12.5 ps leg reads IM3 at −95.67 / −95.86 dBm (low / high)
and the 6.25 ps leg at −97.51 / −97.64 dBm; the 12.5 ps leg's extraction
floor is −145.7 dBm, so the products stay 50 dB above it. Every other gate
passes at every level: M1 below 4e−6 dB, the following window at most
0.030 dB (IM3 at −48 dBm; 0.008 dB at −44 and 0.003 dB at −40), the LO pin
swing below 0.018 dB, no level compressed. The four 6.25 ps paths fit (fundamental
slope 0.990, IM3 slope 2.968, fixed/free within 0.28 dB, per-point spread
0.19 dB); the four 12.5 ps paths fail the fixed-versus-free cross-check
because their −48 dBm point sits 1.8 dB from the other two (IM3 slope 2.73).
All sixteen failures are the halved-step gate on IM3, eight at each of the
two failing levels.

The step-halving change of IM3 at the three levels, worst over the two IM3
bins, both windows and both methods, under each setting tried on the
protocol's own steps:

| `reltol` | −48 dBm | −44 dBm | −40 dBm | IF record read through | Record |
|---|---|---|---|---|---|
| 1e-3 (defaults) | 0.177 dB | 0.192 dB | 0.164 dB | `linearize` | [first](../../sim/ip3-design/records/2026-12-25T110142473865Z-ip3.json) |
| 1e-4 | 0.055 dB | 0.080 dB | 0.122 dB | `linearize` | [third](../../sim/ip3-design/records/2026-12-25T211336899278Z-ip3.json) |
| 1e-4 | 0.056 dB | 0.077 dB | 0.120 dB | resampled (#274) | [fifth](../../sim/ip3-design/records/2026-12-28T121314432815Z-ip3.json) |
| 1e-5 | 1.832 dB | 0.174 dB | 0.054 dB | resampled (#274) | [fourth](../../sim/ip3-design/records/2026-12-28T114454623453Z-ip3.json) |

At `reltol=1e-5` the truncation check cuts about 29 % more steps than at
1e-4 in the 12.5 ps leg and 2 % in the 6.25 ps leg, at every level alike
(1.35 M and 2.13 M points against 1.05 M and 2.10 M), and the change in IM3
is not monotonic in either the setting or the drive: the level that passes
at 1e-4 fails worst at 1e-5, and the level that fails at 1e-4 passes at
1e-5. This is what record 0008 found on the −40 dBm level alone (0.164,
0.122, 0.169 and 0.054 dB at 1e-3, 1e-4, 3e-5 and 1e-5): the gate is
reading how the step pattern samples the quad's switching transitions, and
no tolerance tried here samples them alike at both steps and every level.

The fourth run read its IF record through the resampling path of issue
#274 and the first and third through `linearize`, so the bench's setting
was run once more on the new path
([fifth](../../sim/ip3-design/records/2026-12-28T121314432815Z-ip3.json),
`sim/ip3-design/run.sh`, same netlist, KA4 at 0.0935 dB): `gate-failed` on
the −40 dBm level alone at 0.118–0.120 dB, 8 failures, −48 dBm at 0.046 /
0.056 dB and −44 dBm at 0.073 / 0.077 dB, the third run's figures within
0.003 dB at every level, with the same four 12.5 ps paths failing the
fixed-versus-free cross-check (IM3 slope 2.895) and the 6.25 ps paths
fitting (2.916). The path did not move the bench's answer, and the 1e-5
reading is compared with it on the same path.

**Measured run time per leg** (16 vCPU host, load average 4–8 through the
run; one `ngspice -b` at a time, thread limit 1):

| Per tone | 12.5 ps | 6.25 ps |
|---|---|---|
| −48 dBm | 256 s | 313 s |
| −44 dBm | 259 s | 312 s |
| −40 dBm | 257 s | 308 s |

KA4 added 128 s (43 and 60 s of simulator time on its two steps over three
drives); the six PDK legs took 28.4 min of simulator time in all, every
leg inside the 20 min cap with more than 14 min to spare. On the loaded
host of record 0008 the two −40 dBm legs had taken 604 and 791 s. The
fifth run, at the bench's setting on the same host, took 152–156 s and
282–292 s a leg (22.1 min of simulator time) with KA4 at 112 s: `1e-5`
cost 65–71 % more simulator time than `1e-4` on the 12.5 ps legs and
7–11 % on the 6.25 ps legs here, where `1e-4` had cost 11–28 % over the
defaults in record [a] of the README's sweep.

**Model validity: outside**, 96 findings as in every run. At −40 dBm the
switching quad is cut off for part of every LO cycle (`vbe` 0.369–0.863 V
against the window's 0.65 V floor) and its `vce` falls to 0.331 V against
the window's 0.4 V; the RF pair stays inside; no peak `vce` reaches 1.6 V
(the highest is 0.808 V); no bleed source or tail sink leaves saturation.
**The switching devices leave the model's valid range for part of each
cycle, so no row is claimed**: a reading from this cell would claim no row
even with every gate passing, and this one claims none twice over.

## What limits linearity in the cell, from the device currents at −40 dBm

The record keeps, per HBT, the peak collector current per emitter stripe
and the `vbe` and `vce` extremes over the analysis window, on the
simulator's own points and on the uniform grid; it keeps no current
waveform, and no tail or bleed drain current. The figures below are the
record's (12.5 ps leg, the simulator's own points; the 6.25 ps leg and the
uniform grid agree to the fourth digit). The DC values are the smoke's
([design/README.md](../../design/README.md#cold-start-and-nominal-dc-smoke)).

| Devices | Nx | Peak Ic per stripe | At DC | Share of the 3 mA window ceiling | `vbe` | `vce` |
|---|---|---|---|---|---|---|
| RF pair `gm_n`, `gm_p` | 8 | 0.319, 0.324 mA | 0.295 mA | 11 % | 0.821–0.828 V | 0.527–0.746 V |
| Quad `sw_lp`, `sw_ln` | 1 | 0.674 mA | 0.145 mA at the LO crossing | 22 % | 0.369–0.863 V | 0.338–0.804 V |
| Quad `sw_rp`, `sw_rn` | 1 | 0.630 mA | 0.145 mA at the LO crossing | 21 % | 0.369–0.860 V | 0.331–0.808 V |

At −48 dBm the same peaks are 0.306 / 0.309 mA (RF pair) and 0.562 /
0.508 mA (quad); the tail sink's saturation margin is 96 mV and each bleed
source's 192–193 mV at both levels (99 and 397 mV in the undriven smoke:
under LO drive the bleed's drain moves by the 0.22 V LO amplitude).

- **No HBT is near its current ceiling.** The RF pair's peak per stripe is
  8–10 % above its DC current at the highest drive, and the quad's peak is
  a fifth of the 3 mA at which the model card ends. High-injection effects
  (Kirk effect, beta roll-off), which would distort the RF pair's
  transconductance, are not reached at −40 dBm per tone, where the pair's
  `vbe` spans 7 mV.
- **The MOS devices stay saturated.** The tail sink, which sets the RF
  pair's bias current, and both bleed sources hold their current with
  their margins throughout; the modulation of the tail current that a
  finite output resistance would add is not excited at these drives.
- **The quad's commutation is the nonlinear operation.** Each switch is
  driven from cutoff (`vbe` 0.37 V) to 0.63–0.67 mA within a few
  picoseconds of every 411 ps LO period, and its `vce` is pulled below
  0.4 V at the LO peaks by the displacement current the bleed source's
  output capacitance sends through it (record 0007). That switching, with
  its finite transition time, is where the third-order products at these
  drives are generated; the halved-step gate's sensitivity (record 0008,
  this record) is the same fact seen from the bench: the weak products
  follow how the step samples the switching transitions.

So the cell's intercept, when a reading passes, is set by the switching
quad and by the bleed sizing that fixes the 0.29 mA the quad carries
([record 0007](0007-pmos-bleed-sizing.md)). Moving it is a design change —
another bleed, another LO drive, or another quad device — and is outside
this reading. These are inferences from extrema, not from a probed current
waveform; a probe of the quad and tail currents over one LO period at
−40 dBm would test them and has not been run.

## What a reading would take

- **A step pair both of whose legs sample the switching transitions
  alike.** Neither `reltol` 1e-4 nor 1e-5 does at all three levels, and the
  miss is not monotonic, so no interpolation between settings is sound.
  `--refine 1` (6.25 ps and 3.125 ps) is untried with either setting; its
  3.125 ps legs took 575–639 s at the defaults on a quiet host, and at
  `reltol=1e-5` the 12.5 and 6.25 ps legs ran 65–71 % and 7–11 % longer
  than at 1e-4 on the same host, so a refined run at 1e-5 would likely
  need a cap above the stated 20 min, which the README must state before
  the launch.
- **Or a known-answer-checked way to read the products off the simulator's
  own points** without a step the truncation check cuts unevenly between
  the two legs — a bench change, validated on KA4 first, as #274 was.
- **A cell inside model validity**, before any reading can claim R7. The
  quad leaves the window by construction (record 0007); the row stays
  open on the T1 tracker (#5) either way.

None is done by this record. Until one is, R7 has no reading.

## Consequences

- The fourth `gate-failed` record joins the three earlier ones: −48 dBm
  at 1.8 dB and −44 dBm at 0.16 dB on the halved-step gate alone, 16
  failures, every intercept withheld. Its `command` is
  `sim/ip3-design/run.sh --options reltol=1e-5`. A fifth, the bench's
  setting on the resampling path, reproduces the third and is the
  bench's latest record at its default.
- `sim/ip3-design/bench.py` accepts `--options` on a reading and a probe;
  `SOLVER_OPTIONS` stays at `reltol` 1e-4; the README, `run.sh` and
  `tb.json` still state 1e-4 as the bench's setting. The unit tests cover
  the override's path to the protocol block, the known answer, the command
  and the deck, and its refusal beside `--solver-sweep`.
- `sim/v5-design-cg` and `sim/s11-design` keep decks without an `.options`
  card; their tests say so.
- The T1 tracker (#5) item for R7 stays open.
