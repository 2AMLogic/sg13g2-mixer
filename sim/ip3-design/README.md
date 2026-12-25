# ip3-design

**B-IP3** ([target-spec.md](../../spec/target-spec.md), "B-IP3 — IIP3") on
`design/mixer.spice`: two tones into the RF port, IIP3 referred to the
per-tone available power at 50 Ω. Row **R7** asks for > 0 dBm (fallback
> −5 dBm). **Simulated, one corner: a reading of R7, not a verdict.** No row
is claimed met.

## Method

- **Known answer first.** Every run executes the KA4 polynomial bench
  ([ka4-polynomial-iip3](../ka4-polynomial-iip3/README.md)) with the code in
  the tree before any PDK leg, and stops if it does not pass. The record
  carries its result and the source hashes of KA4 and the fit modules.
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

## Cold start (from a clean checkout)

The mixer cold start
([design/README.md](../../design/README.md#cold-start-and-nominal-dc-smoke))
provides `.tools/pdk`, ngspice 46 and the pinned OSDI binaries. Then:

```bash
export PDK_ROOT="$PWD/.tools/pdk" NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice"
sim/ip3-design/run.sh --refine 1
```

Standard library only. Scratch lands in `.tools/ip3-work/`. To inspect a deck:
`python3 sim/ip3-design/bench.py --dump-deck [--pin-dbm -44]`. The unit tests
need neither a PDK nor a simulator:
`python3 -m unittest discover -s sim/ip3-design/tests -v`.

## Recorded runs

**No IIP3 reading: both runs are `gate-failed` on the halved-step gate.**
Simulated, typ corner, 2026-12-25, ngspice 46, PDK commit `5cccb161f749`,
`design/mixer.spice` at `sha256:64db115b…`. KA4 passed before each run (worst
error 0.0936 dB against 0.5 dB).

| Record | Step / check | IF tones, halved step | IM3 slope, low / high | Failures |
|---|---|---|---|---|
| [first](records/2026-12-25T110142473865Z-ip3.json) | 12.5 / 6.25 ps | 0.16–0.19 dB | 2.916 / 2.917 | 24 |
| [refined](records/2026-12-25T121035187298Z-ip3.json) | 6.25 / 3.125 ps | 0.07–0.13 dB | 2.914 / 2.915 | 10 |

The "IF tones" column is the worst change over the four IF bins, which is set
by the two IM3 bins. Refined, −48 and −44 dBm are inside 0.1 dB (0.096 and
0.074 dB); −40 dBm is at 0.120–0.131 dB, and the low-sideband intercept moves
0.111 dB. The change does not fall by the factor of four a second-order
discretisation error would give, and the record does not say why. Everything
else passed on both runs: M1 (below 3e−6 dB), the following window (below
3e−4 dB), the LO pin swing, the fundamental slopes (0.990) and the IM3 slopes
(inside 3 ± 0.3), with no level compressed.

**Model validity: outside** (96 findings). The switching quad is cut off for
part of every LO cycle (`vbe` 0.37–0.86 V, `vce` down to 0.338 V); the RF
pair stays inside. No bleed source or tail sink leaves saturation and no peak
`vce` reaches 1.6 V. A reading from this cell would claim no row even with
every gate passing.

**Measured run time per leg** (shared 16 vCPU host, load average about 8–50):

| Per tone | 12.5 ps | 6.25 ps | 6.25 ps (refined run) | 3.125 ps |
|---|---|---|---|---|
| −48 dBm | 225 s | 383 s | 288 s | 575 s |
| −44 dBm | 227 s | 392 s | 303 s | 615 s |
| −40 dBm | 166 s | 306 s | 319 s | 639 s |

KA4 adds about 2–5 minutes. The first run took about 29 min of PDK simulator
time and the refined run about 46 min.
