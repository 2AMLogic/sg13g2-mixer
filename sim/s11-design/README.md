# s11-design

**B-S11** ([target-spec.md](../../spec/target-spec.md), "B-S11 — RF input
match"): S11 of the RF port from a single-tone transient at −40 dBm
available, read as `a_reflected / a_incident` at the RF frequency on one
FFT. Row **R2** asks for S11 < −10 dB across 2400–2483.5 MHz with the LO at
the row-R3 level. **Simulated, one corner: a reading of R2, not a verdict.**
No row is claimed met.

Decision record [0006](../../spec/decision-records/0006-gilbert-mixer.md)
puts a shunt resistor near 50 Ω at the RF pin and says matching it at DC
"cannot establish the LO-on input impedance". This bench measures that
impedance with the LO on, and reports the LO-off S11 beside it, which does
not satisfy R2.

## Method

The RF pin is driven by the R2 source: an ideal voltage source behind
`Rs` = `Z0` = 50 Ω. With traveling waves at that real reference impedance
the incident wave is `a = V_source / 2` whatever the load, the reflected
wave is `b = V_RF − a`, and S11 = `b / a` at the RF bin. The deck forms
both waves as ideal nodes (`ba`, `bb`), so the deck FFT and the Python DFT
read the same quantity and are compared (M1). Mechanic M1 gains a phase
path for this: `dft_phasor()` in `sim/bench/lib/coherent.py` returns the
complex peak amplitude and `window_fft(phase=True)` prints `ph()` beside
`mag()`. Each window's first sample is the phase reference in both halves;
it cancels in `b / a`.

## Known answers (passive loads, no PDK)

Tolerances are fixed in `bench.py` before any run.

| Fixture | Closed form | Tolerance |
|---|---|---|
| 50 Ω | S11 = 0 | \|S11\| < −40 dB |
| 100 Ω | S11 = 1/3 = −9.54 dB, 0° | 0.1 dB, 0.6635° |
| 100 Ω ‖ 0.5 pF | (Z_L − Z0)/(Z_L + Z0) at the RF bin | 0.1 dB, 0.6635° |
| 25 Ω / 200 Ω switched at f_LO | mean of the two reflection coefficients, 2/15 = −17.50 dB | 0.1 dB, 0.6635° |

0.1 dB is the protocol's convergence tolerance (as KA2 grades 2/π);
0.6635° is the same bound as an angle, `asin(10^(0.1/20) − 1)`. The
switched resistor is the time-varying known answer: `b(t) = Γ(t)·a(t)` with
Γ a square wave at the LO bin (1 ps edges), whose products with the RF tone
land at f_RF ± n·f_LO and leave the RF bin, so the reflected wave there is
the mean Γ — the quantity B-S11 reads from any LO-pumped load.

**Negative controls.** The same four fixtures run twice more, once with the
reference impedance mistaken for 75 Ω (`a = V_source · 75/125`) and once
with the reflected wave's sign wrong (`b = V_RF + a`). Each must fail the
known-answer check; a control that still passes fails the bench.

## What is gated, and what is only reported

- **M1**: deck FFT and Python DFT on both waves, magnitude < 0.05 dB and
  phase < 0.05°. The reflected wave's phase is graded only when |S11| is
  at or above −40 dB; below that it is a numerical-floor diagnostic (as
  KA1's zero-amplitude bins are).
- **M4 on the incident wave**: its amplitude in dB follows every bench's
  rule (following window and halved step < 0.1 dB).
- **M4 on S11**: the protocol's 0.1 dB is a relative bound, which is noise
  as |S11| approaches zero. Both halves of S11 are graded as a complex
  difference, `|ΔS11| < (10^(0.1/20) − 1) · max(|S11|, 0.01)`: above −40 dB
  that is the 0.1 dB bound on |S11| (and the same relative change in
  phase, 0.66°); at or below it the bound is absolute, 1.16 × 10⁻⁴, so a
  matched load is judged by its distance from zero. The dB and phase deltas
  are recorded beside it.
- **Design legs with the LO on**: the LO pin swing is graded like V5's
  (M1 and M4).
- **The mixer's S11 is recorded as measured.** A reading above −10 dB does
  not fail the bench and changes no tolerance or target.
- **Model validity** is the V5 bench's report (`device_report`,
  `model_validity` in `sim/v5-design-cg/bench.py`), on both grids, over
  every design leg. It describes the operating point; it does not gate the
  measurement.

## Wall-clock cap (stated before the first launch)

**20 minutes per `ngspice -b` leg** (`CAP_MINUTES`; `--cap-minutes`
overrides it and the record states the value used). A known-answer run is
24 legs (four fixtures, two negative controls, two steps each); the design
reading adds 12 (three RF bins × LO on/off × two steps). A leg that reaches
the cap is killed, the bench writes a `stopped` record naming it, exits 2
and reports no S11. On the executor's host (2026-12-24) a passive leg took
13–30 s at 12.5 ps and 25–62 s at 6.25 ps.

## Cold start (from a clean checkout)

No PDK is needed for the known-answer stage. Build the pinned ngspice 46
(`sim/toolchain.json`) as `sim/smoke-hbt/README.md` step 2 documents,
worktree-locally, then:

```bash
NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice" sim/s11-design/run.sh
```

The design reading needs the mixer cold start
([design/README.md](../../design/README.md#cold-start-and-nominal-dc-smoke):
`.tools/pdk` and the pinned OSDI binaries). The bench re-verifies the SPICE
library closures, the OSDI hashes and the simulator major before the first
leg starts:

```bash
export PDK_ROOT="$PWD/.tools/pdk" NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice"
sim/s11-design/run.sh --design
```

Standard library only, no numpy. Scratch (decks, samples, logs) lands in
`.tools/s11-work/`; a fresh `run-*` directory per invocation. When the
following-window gate fails, lengthen the discard and repeat with
`--discard-windows K` (K whole analysis windows instead of 3.2768 µs; the
record states the discard). To inspect a deck without running anything:
`python3 sim/s11-design/bench.py --dump-deck --design`, or
`--fixture {matched,open100,rc,switched}` with `--fault {z0,wave}`; add
`--discard-windows K` to inspect the retry deck.

The unit tests under `tests/` need neither a PDK nor a simulator:
`python3 -m unittest discover -s sim/s11-design/tests -v`.

## Recorded runs

The [design reading](records/2026-12-24T162613142313Z-s11.json) on
2026-12-24 passed every gate: the four known answers, both negative controls
and all six design points, with 36 `ngspice -b` legs under the 20 min cap
(the longest took 393 s while sharing the host). ngspice 46, PDK commit
`5cccb161f749`, `design/mixer.spice` at
`sha256:64db115b8bed7a9cf17e9000fed898c65a0cd8375a3b63b09878079ae167926e`:
the cell of decision record
[0007](../../spec/decision-records/0007-pmos-bleed-sizing.md), the `#234`
re-size (RF pair Nx 2 → 8, tail 0.267 → 4.73 mA).

The [earlier record](records/2026-12-24T130959000000Z-s11.json) read the
netlist before that re-size (`sha256:f3829fb4…`). It stays as evidence of
the pre-re-size cell, which read −27.9 dB with the LO on and off alike;
those figures do not describe the cell in the tree (see "Reading"). The
known answers and negative controls use no design netlist: the new record
reproduces them unchanged.

**Known answers** (12.5 ps leg, analysis window, Python half; the deck half
agrees within M1):

| Fixture | Measured S11 | Closed form | Following window / halved step (dB, deg) |
|---|---|---|---|
| 50 Ω | −315.6 dB | 0 (below −40 dB) | complex 2.4e−19 / 3.0e−19 (absolute bound 1.16e−4) |
| 100 Ω | −9.542 dB, 0.000° | −9.542 dB, 0° | 0.00000 dB / 0.00000 dB |
| 100 Ω ‖ 0.5 pF | −7.800 dB, −51.960° | −7.808 dB, −51.829° | 0.00000 dB / 0.00620 dB, 0.0955° |
| 25 / 200 Ω switched at f_LO | −17.533 dB, −0.017° | −17.501 dB, 0° | 0.00709 dB, 0.0030° / 0.00465 dB, 0.0020° |

The RC phase sits 0.127° from its closed form at 12.5 ps and 0.0955° from the
halved step: the trapezoidal rule's frequency warping at the protocol step,
which the step-halving leg bounds.

**Negative controls.** With the reference impedance mistaken for 75 Ω the
four fixtures read −15.56, −19.08, −11.35 and −25.04 dB; with the reflected
wave's sign wrong, +6.02, +7.36, +7.14 and +6.58 dB. Every known answer failed
(8 or 16 failures each) while the M1 and M4 gates still passed: the controls
break the wave definition, not the measurement.

**Reading** (typ corner, 12.5 ps leg, analysis window, Python half;
simulated; **no row is claimed met**):

| Point | f_RF | LO | S11 | Halved step | Following window | LO swing at the pins |
|---|---|---|---|---|---|---|
| band low | 2.400055 GHz | on, R3 level | **−26.349 dB**, −131.534° | −26.366 dB, −131.575° | −26.349 dB, −131.534° | 0.4448 V / 0.4460 V peak differential |
| mid | 2.441406 GHz | on, R3 level | **−26.238 dB**, −131.259° | −26.256 dB, −131.301° | −26.238 dB, −131.260° | 0.4447 V / 0.4460 V |
| band high | 2.483368 GHz | on, R3 level | **−26.125 dB**, −130.992° | −26.144 dB, −131.035° | −26.125 dB, −130.992° | 0.4447 V / 0.4459 V |
| band low | 2.400055 GHz | off (does not satisfy R2) | −27.168 dB, −132.625° | −27.178 dB | −27.168 dB | — |
| mid | 2.441406 GHz | off (does not satisfy R2) | −27.078 dB, −132.307° | −27.089 dB | −27.078 dB | — |
| band high | 2.483368 GHz | off (does not satisfy R2) | −26.987 dB, −131.993° | −26.999 dB | −26.987 dB | — |

Worst step-halving delta of S11 with the LO on: 0.019 dB and 0.043°
(complex 1.14e−4 against a bound of 5.7e−4); worst following-window delta:
0.00003 dB and 0.0002°. With the LO off the step-halving delta is at most
0.012 dB and 0.039°. The LO pin swing's step-halving delta is at most
0.025 dB. Deck FFT and Python DFT agree on S11 to within 3.5e−10 dB and
8e−9° at every point. The incident wave reads 3.1502–3.1510 mV peak against
the 3.1623 mV open-circuit half (the record's uniform-grid interpolation at
12.5 ps, which the ratio cancels).

**Reading.** S11 with the LO at the R3 level is −26.35, −26.24 and −26.13 dB
at band low, middle and high, 16 dB inside the R2 target, and it is
0.82–0.86 dB higher than with the LO off (−27.17, −27.08 and −26.99 dB),
where the pre-re-size cell showed no difference (0.001 dB, earlier record).
At either state the RF pin still sees mostly the shunt `rppd` termination
(Γ ≈ −0.032 − j0.037 with the LO on, about 46.8 − j3.4 Ω at 2.44 GHz), but
the re-sized transistor network behind the coupling capacitor now moves it
measurably, and the LO-pumped quad moves it further. The record does not
decompose that admittance; it does record the RF pair at about four times
the earlier cell's per-stripe current and, with the LO on, its collectors
swinging 0.54–0.73 V at the LO rate (0.52–0.55 V with it off), both
consistent with the shift. Record 0006's question is answered for one
corner: the LO-on input impedance is not the LO-off one. R2 still needs the
PVT box, and the cell is outside model validity (below), so no row is
claimed.

**Model validity** (the V5 report, over the six LO-on and six LO-off legs
on both grids): the RF pair stays inside the window (`vce` 0.525–0.733 V,
`vbe` 0.823–0.827 V, peak `ic/Nx` 0.312 mA); each switch of the LO-on legs
is cut off part of every LO cycle (`vbe` 0.380–0.856 V, `vce` down to
0.358 V; with the LO off they sit inside at `vbe` 0.790–0.811 V), so **the
cell is reported outside model validity** exactly as V5 found. No peak
`vce` reaches 1.6 V (highest 0.810 V); the tail sink keeps at least 97.6 mV
of saturation margin and each bleed source 203 mV.

**Cost.** Known answers and negative controls: 24 passive legs, 431 s of
simulator time. The reading: 12 legs, 3051 s with the LO on and off
(1680 s on, 1371 s off; 170–393 s per leg), 78 s of processing. One
`--design` run is about 59 min on this host (16 vCPUs at a load average of
about 14–25, shared with other simulators); the pre-re-size run took 46 min
on a host sharing the machine with one other simulator.

