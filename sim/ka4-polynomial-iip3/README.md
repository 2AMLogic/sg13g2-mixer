# ka4-polynomial-iip3

Known-answer bench, spec check 4 (validation step V4): validates the **B-IP3
measurement method** against a behavioural cubic nonlinearity preceding the
ideal multiplier (`v_nl = a1 * v_rf + a3 * v_rf^3`, `v_if = k * v_nl * v_lo`)
driven by the protocol's coherent two-tone RF stimulus.

**Scope:** this bench validates B-IP3's measurement method only (coherent
two-tone extraction, M1/M2/M4 gates, stamped M5 slope fit and local fixed/free
cross-check). It uses behavioural elements only (no semiconductor models, no
PDK), single corner, and makes no transistor-level claim and no tier award.
V4 noise (`B-NF`) is separate.

## Circuit, conventions and independent closed-form reference

- **RF source:** 50 Ω single-ended Thevenin source (`vrf1` + `vrf2` in series
  behind `rsrf = 50 Ω`) at coherent bins `16000` (`f1 = 2.44140625 GHz`) and
  `16050` (`f2 = f1 + 50 Δ = 2.44903564453125 GHz`). For per-tone available
  power $P_{\text{avail}}$, each tone's open-circuit peak amplitude is
  $V_{\text{oc}} = \sqrt{8 R_S P_{\text{avail}}}$.
- **RF input termination:** matched `rin = 50 Ω` to ground at node `rf`, so the
  per-tone peak voltage at the polynomial input is
  $V_{\text{rf}} = V_{\text{oc}} / 2 = \sqrt{2 R_S P_{\text{avail}}}$.
- **LO source:** ideal sinusoid, $A_{\text{LO}} = 0.2236\text{ V}$ peak
  (row-R3 per-side equivalent) at low-side bin `15936`
  (`f_LO = 2.431640625 GHz`).
- **DUT:** cubic polynomial $y = a_1 x + a_3 x^3$ with $a_1 = 1.0\text{ V/V}$,
  $a_3 = -10.0\text{ V}^{-2}$ on $x = V(\text{rf})$, followed by the ideal
  multiplier $v(\text{if}) = k \cdot V(\text{nl}) \cdot V(\text{lo})$ with
  $k = 1.0$. Placing the cubic ahead of the multiplier keeps the two-tone
  input free of sum-frequency cross-terms.
- **IF load:** R9 load ($1\text{ k}\Omega \parallel 2\text{ pF}$, single-ended)
  across the ideal voltage B-source `bif`. Bin amplitudes are single-sided peak
  volts (`2/N * |DFT|`), and delivered real power into `R_load = 1 kΩ` is
  $P_{\text{del}} = V_{\text{peak}}^2 / (2 R_L)$ in W (reported in dBm).
- **Reported bins and sideband pairing (B-IP3):**
  - Low sideband: IM3 at bin `14` (`2.13623046875 MHz`) paired with IF1 at bin
    `64` (`9.765625 MHz`).
  - High sideband: IM3 at bin `164` (`25.0244140625 MHz`) paired with IF2 at
    bin `114` (`17.39501953125 MHz`).
  - Empty bins `39` and `139` measure each run's numerical extraction floor for
    M5.
- **Protocol:** 12.5 ps step and 6.25 ps halved leg, $N = 2^{19}$ rectangular
  window ($6.5536\text{ }\mu\text{s}$), $3.2768\text{ }\mu\text{s}$ settling
  discard ($\ge 2\text{ }\mu\text{s}$, on-grid), M1 deck-vs-Python agreement
  $< 0.05\text{ dB}$ and M4 following-window / step-halving convergence
  $< 0.1\text{ dB}$ on all four reported bins, SSB (no image tones).
- **Independent closed-form IIP3 derivation (validation check 4):**
  - Polynomial input IIP3 peak amplitude per tone:
    $A_{\text{IIP3,in}} = \sqrt{4 |a_1| / (3 |a_3|)} = \sqrt{2/15} = 0.365148\text{ V peak}$.
  - Referred back to the 50 Ω RF source open-circuit amplitude:
    $V_{\text{oc,IIP3}} = A_{\text{IIP3,in}} \cdot (R_S + R_{\text{in}}) / R_{\text{in}} = 0.730297\text{ V peak}$.
  - Per-tone available IIP3 at the 50 Ω RF source:
    $P_{\text{IIP3,avail}} = V_{\text{oc,IIP3}}^2 / (8 R_S) = 1/750\text{ W} = 10\log_{10}(4/3) = \mathbf{+1.2494\text{ dBm}}$.
- **Sweep and M5 fit:** three per-tone drive levels (`-34, -30, -26 dBm`),
  fitted by the verbatim M5 stamp (`sim/bench/lib/iip3.py`, tracked in
  `reuse.lock.json`) wrapped by the local fixed/free cross-check
  (`sim/bench/lib/iip3_crosscheck.py`). Graded tolerances: IIP3 within
  `0.5 dB` of reference, fundamental slope `1 ± 0.1 dB/dB`, IM3 slope
  `3 ± 0.3 dB/dB`, fixed-vs-free agreement `<= 1.0 dB`.
  For each extraction method, both sidebands' fixed and free intercepts must
  change by less than 0.1 dB across successive windows and on step halving.
  If any required fit fails, the headline names the first failing step, window
  and method. The JSON summary lists every failed path under `failed_paths`,
  and `measured.fits` retains the individual results.

## Cold start (from a clean checkout)

No PDK needed (behavioural deck). Build the pinned ngspice 46
(`sim/toolchain.json`) worktree-locally as documented in
`sim/smoke-hbt/README.md` step 2, then run:

```bash
# Positive polynomial reference (exits 0 on pass)
NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice" sim/ka4-polynomial-iip3/run.sh

# Negative control: coherent interferer corrupts high IM3 bin 164 (exits 1, IIP3 unavailable)
NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice" sim/ka4-polynomial-iip3/run.sh --case corrupt-im3h
```

An additional `--case missing-im3` sets $a_3 = 0$. This linear polynomial has
no finite third-order intercept. The CLI states that result, and the JSON
record gives `null` for both expected intercept voltages and available power,
with the explanation in `expected.reason`. IM3 falls to the extraction floor,
so the measured fit reports `IIP3 unavailable` and exits `1`.
Standard library only (no numpy). The pinned ngspice major (`46`) is checked
before any simulation runs. Scratch lands in `.tools/ka4-work/` (gitignored),
and append-only JSON evidence records land in `records/`.

**Solver settings.** The deck carries no `.options` card unless `--options
NAME=VALUE` is given (repeatable; several settings may share one token,
comma-separated). The card replaces ngspice's defaults for the whole run and
the record states it under `protocol.solver_options`. A design bench that
runs with its own solver settings passes the same ones here, so the known
answer validates the setting before any design deck runs with it
([ip3-design](../ip3-design/README.md#solver-settings) does).

To inspect a 12.5 ps deck without running ngspice:
`python3 sim/ka4-polynomial-iip3/bench.py --dump-deck` (optionally with
`--case corrupt-im3h` or `--pin-dbm -30`).

## Recorded runs (simulated, pinned ngspice-46, behavioural single corner)

| Case | Invocation | Exit / `pass` | Fit interval (dBm) | Low slopes fund / IM3 (dB/dB) | High slopes fund / IM3 (dB/dB) | Fitted IIP3 free / fixed (dBm) | Worst IIP3 error (dB) | Wall clock (s) | Evidence record |
|---|---|---|---|---|---|---|---|---|---|
| `nominal` | `NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice" sim/ka4-polynomial-iip3/run.sh` | `0` / `true` | `[-34, -26]` (both) | `0.9948` / `2.9989` | `0.9948` / `2.9989` | `+1.1704` / `+1.2341` | `0.0936` (`< 0.5`) | `131.81` (`12.5 ps`: `43.73`, `6.25 ps`: `80.99`, post: `3.45`) | [`2026-12-13T054532201919Z-v4.json`](records/2026-12-13T054532201919Z-v4.json) |
| `corrupt-im3h` | `NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice" sim/ka4-polynomial-iip3/run.sh --case corrupt-im3h` | `1` / `false` | low: `[-34, -26]`; high: none | `0.9948` / `2.9989` | unavailable | `IIP3 unavailable` (`no valid 1:3 region for the high IM3 sideband(s)`) | n/a | `133.96` (`12.5 ps`: `45.04`, `6.25 ps`: `81.81`, post: `3.35`) | [`2026-12-13T054534368862Z-v4-corrupt-im3h.json`](records/2026-12-13T054534368862Z-v4-corrupt-im3h.json) |
| `missing-im3` | `NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice" sim/ka4-polynomial-iip3/run.sh --case missing-im3` | `1` / `false` | none | unavailable | unavailable | `IIP3 unavailable` (both sidebands) | n/a (linear reference) | `126.34` (`12.5 ps`: `41.87`, `6.25 ps`: `77.20`, post: `3.42`) | [`2026-12-13T054526750568Z-v4-missing-im3.json`](records/2026-12-13T054526750568Z-v4-missing-im3.json) |

In the `nominal` run, all four reported bins cleared M1 (`3.52e-6 dB < 0.05 dB`)
and M4 (`following_window = 0.0076 dB`, `step_halving = 0.0092 dB`, both
`< 0.1 dB`), with `max_free_fixed_delta = 0.0808 dB <= 1.0 dB` and IIP3 M4
convergence (`following_window = 0.0105 dB`, `step_halving = 0.0134 dB`).
In the `corrupt-im3h` negative control, all four reported bins still passed M1
(`3.93e-6 dB`) and M4 (`following_window = 0.0076 dB`, `step_halving = 0.0091 dB`)
and the low sideband retained its valid fit, while the corrupted high IM3
sideband failed the 3 ± 0.3 slope gate and caused the bench to report
`IIP3 unavailable` with reason and exit `1`.
