# sim/bench — known-answer bench library (V3, V4)

The shared, band-independent parts of this repo's measurement bench, per
[record 0002](../../spec/decision-records/0002-shared-bench-mechanics.md).
Each mechanic has exactly one master; there is no second implementation of
a stamped mechanic anywhere in this repo.

| Mechanic | Master | Where |
|---|---|---|
| M1 coherent single-bin DFT (both halves; `two_window_fft` renders the protocol's two-window read through `window_fft`; `dft_phasor` / `window_fft(phase=True)` keep the phase for benches that divide two tones) | written here | [`lib/coherent.py`](lib/coherent.py) |
| M2 tone placement / coherence pre-flight | stamped copy | [`lib/coherence.py`](lib/coherence.py) |
| M3 window / PSD normalisation + cross-checks | stamped copy | [`lib/psd.py`](lib/psd.py) |
| shared preamble (constants, exceptions) for M3/M6 | stamped copy | [`lib/nfcommon.py`](lib/nfcommon.py) |
| M4 settling / convergence gate | written here | [`lib/convergence.py`](lib/convergence.py) |
| M5 IM3 / IIP3 slope fit | stamped copy | [`lib/iip3.py`](lib/iip3.py), wrapped by the local [`lib/iip3_crosscheck.py`](lib/iip3_crosscheck.py) |
| M6 SSB/DSB noise factors and closed-form known answers | stamped copy | [`lib/noisefactor.py`](lib/noisefactor.py) |
| M7 Welch 1-σ statistical error and its gate | written here | [`lib/convergence.py`](lib/convergence.py) |
| resampling the simulator's own time points onto the protocol grid (the IM3 benches' record; `RAW_RECIPE` / `resampled_fft_deck` in `lib/coherent.py` are its two simulator passes, `runner.fft_pass` the second) | written here | [`lib/resample.py`](lib/resample.py) |

Stamped copies (`coherence.py`, `psd.py`, `nfcommon.py`, `iip3.py`,
`noisefactor.py`) are **verbatim**: never edit them in place. An improvement
belongs upstream (`2AMLogic/sg13g2-sat-rx`), or in a local wrapper;
`reuse.lock.json` (schema 2) records each copy's commit, symbols and hashes,
and a local edit shows up as a hash mismatch. M1, M4 and M7 are written here
*because* their load-bearing content is this repo's convention and protocol
numbers. `noisefactor.py` defaults to upstream's `T0_K` (300.15 K); row R6
is 290 K, so every B-NF call site passes `t0=290.0` explicitly.

## Dependencies

`lib/psd.py` needs numpy (record 0002, M3 consequence) — the repo's only
third-party Python dependency, declared in
[`requirements.txt`](requirements.txt). CI installs it into a venv; the
bench cold start does the same via `sim/bench/mkenv.sh` (worktree-local
`.tools/`, never a host-wide install). Everything else — `coherent.py`,
`convergence.py`, `resample.py`, `lib/coherence.py`, `lib/nfcommon.py`, `lib/iip3.py`,
`lib/noisefactor.py`, `iip3_crosscheck.py`, `runner.py`, `preflight.py`,
`sibling.py`, and every bench under `sim/` including `s11-design` — is
standard library only.

## Sibling benches

The bench directories are not packages, so a bench that needs a neighbour
takes it through [`sibling.py`](sibling.py): `load(directory)` imports
`sim/<directory>/bench.py` by path, once per process, and `v5()` is the V5
bench on it (B-P1, B-ISO and B-IP3 bind `v5 = sibling.v5`; B-ISO also takes
B-S11's leg runner and clock through `load("s11-design")`, B-IP3 the KA4
bench through `load("ka4-polynomial-iip3")`). `s11-design` keeps its own
loader. The module imports neither the preflight nor the design generator
at module level, so loading a sibling pulls no design file into the
known-answer stage.

## Design-stage preflight

[`preflight.py`](preflight.py) is the one master of the gate every design
entry point runs before a simulator starts: V5, `s11-design --design` and
the DC smoke call it directly, and B-P1, B-ISO and B-IP3 go through
`sibling.design_preflight`. In order, stopping at the first failure:
`design/mixer.spice` is `design/generate.py`'s output, `PDK_ROOT` is set,
`verify_pdk.py --profile mixer` accepts the SPICE library closures, and
every `mixer_osdi` file pinned in `sim/toolchain.json` is present with its
sha256. `verify()` returns the resolved paths; `link()` symlinks the three
paths a deck names (`models/`, `osdi/`, `mixer.spice`) into a run directory;
`prepare()` is the two in sequence. The module imports the design generator,
so a bench whose known-answer stage is kept free of the design files
(`s11-design`) imports it on the design path only.

## Settling-discard retry and wall-clock cap

The benches that may lengthen the settling discard and repeat a run (V5,
B-S11 and B-ISO) take both knobs from `runner.py`, once. `add_capped_args`
registers `--discard-windows K` and `--cap-minutes M` (the bench's
`CAP_MINUTES` as the default cap) and `check_capped_args` refuses a negative
`K` and any `M` giving a non-positive or non-finite timeout, including for
`--dump-deck`. The `discard_override(K)` context manager then sets `DISCARD_S` to `K`
whole analysis windows for the run and restores it on exit. It is the only
writer of `DISCARD_S` outside its definition: every deck, gate and record
composed inside it reads the same discard, so `--dump-deck --discard-windows K`
prints the retry deck on all three benches. B-IP3 has no discard option and
keeps its own `--cap-minutes`.

## Benches (V4: known-answer checks 3 and 4)

| Bench | Spec check | What it proves |
|---|---|---|
| [`../ka3-ideal-multiplier-noise/`](../ka3-ideal-multiplier-noise/) | 3 | ideal multiplier fed from the 290 K 50 Ω source: SSB NF 3.01 dB (image noise folds in) and DSB NF 0 dB within the stated statistical error; an added output noise generator of known PSD returns the closed-form NF |
| [`../ka4-polynomial-iip3/`](../ka4-polynomial-iip3/) | 4 | ideal multiplier behind a cubic: IIP3 within 0.5 dB with the 3:1 IM3 slope |

## Benches (V3: known-answer checks 1, 2, 5)

| Bench | Spec check | What it proves |
|---|---|---|
| [`../ka1-ideal-multiplier/`](../ka1-ideal-multiplier/) | 1 | ideal behavioural multiplier: IF amplitude = k·A/2 × RF amplitude, B-CG within 0.05 dB |
| [`../ka2-switch-mixer/`](../ka2-switch-mixer/) | 2 | double-balanced ideal-switch mixer: IF voltage = 2/π × RF voltage within 0.1 dB |
| [`../ka5-window-coherence/`](../ka5-window-coherence/) | 5 | one coherent tone reads the same power on rectangular FFT, Hann FFT and independent DFT within 0.05 dB |

## Bench (V5: the first design cell)

| Bench | Validation step | What it measures |
|---|---|---|
| [`../v5-design-cg/`](../v5-design-cg/) | V5 | B-CG of `design/mixer.spice` at the typ corner on the same mechanics (M1, M2, M4), with the per-HBT model-validity report. A reading, not a known answer: nothing in it is graded against a row |

## Bench (B-S11: the first reading of R2)

| Bench | Validation step | What it measures |
|---|---|---|
| [`../s11-design/`](../s11-design/) | B-S11 | Known answers on passive loads (50 Ω below −40 dB, 100 Ω −9.54 dB, an RC load in magnitude and phase, a switched resistor with an LO present) and two negative controls, then `--design`: S11 of `design/mixer.spice` at the typ corner with the LO at the R3 level and with it off, on M1's phase path and M4 as a complex bound. A reading: no row is claimed |
| [`../p1db-design/`](../p1db-design/) | B-P1 | Compressive cubic ahead of an ideal multiplier (1 dB point within 0.1 dB of its closed form) and a linear control, then `--design`: single-tone input P1dB of `design/mixer.spice` at the typ corner. The [record](../p1db-design/records/2026-12-26T011157560943Z-p1db.json) shows passing controls and a budget-limited design run with no R8 reading |

Each bench README documents its cold-start command; results land
append-only in `sim/<bench>/records/`. The benches are behavioural
(no HBT models, no PDK), single corner per run, per the V3 row of the
validation plan.

Schema-2 records contain the measured peak voltages for both steps
(`s1` at 12.5 ps and `s2` at 6.25 ps) and both windows (`w1` and
the following `w2`). The top-level deltas are the largest errors over
the applicable tones, methods, steps and windows. KA1's image and LO
feedthrough bins have zero ideal amplitude. Their residual voltages are
listed under `numerical_floor_diagnostics` because a relative dB error
against zero is undefined. Use the schema-2 records for V3 signoff.
The earlier schema-1 records predate the four-window checks.
