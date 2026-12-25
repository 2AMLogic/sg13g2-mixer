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

| Per tone | IF tone gain (small signal 6.804 dB) | IM3 (floor) | Point IIP3, low / high |
|---|---|---|---|
| −40 dBm | 6.740 dB | −73.9 dBm (−192 dBm) | −19.70 / −19.66 dBm |
| −32 dBm | 6.159 dB | −53.6 dBm (−185 dBm) | −18.14 / −18.17 dBm |
| −24 dBm | 3.508 dB | −40.6 dBm (−177 dBm) | −13.93 / −14.00 dBm |

The point intercept rises with drive as the cell compresses, so the levels sit
at and below the lowest probed one.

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

- [First run](records/2026-12-25T110142473865Z-ip3.json), 12.5 / 6.25 ps:
  `gate-failed`, no IIP3.
