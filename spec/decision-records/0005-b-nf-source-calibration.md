# 0005 — B-NF source calibration in ngspice 46

- Status: proposed
- Date: 2026-12-20
- Issue: [#216](https://github.com/2AMLogic/sg13g2-mixer/issues/216)

## Proposed decision

Stop B-NF at behavioural known-answer check 3 on the pinned ngspice 46 build. Both the
lossless case and the added-output-noise case require a 50 Ω source of known noise power
at 290 K. Its generated power changes over the measurement interval. V4 specifies a stop
when the known answer cannot be established. R6 remains unmeasured. [Validation plan and
B-NF protocol](../target-spec.md#validation-plan-finite-nothing-here-is-authorized-to-run)

## What the simulator measured

The two original 256-window measurements used 100 ps noise knots. The first-order hold
alone attenuates the RF sidebands by approximately 1.7 dB. Case A measured 1.5793 dB SSB
and −1.4310 dB DSB at the 12.5 ps integration step. Its SSB result was 0.293 dB above even
the continuous first-order-hold prediction. Accounting for sampling the hold at 12.5 ps
raises that prediction by only 0.026 dB, leaving 0.266 dB unexplained by the hold. Case B
measured 3.8191 dB SSB and 0.8088 dB DSB against 4.7712 and 1.7609 dB respectively. Their
simulation times were 2386 and 2417 seconds. [Case A
evaluation](../../sim/ka3-ideal-multiplier-noise/records/2026-12-20T011131245827Z-v4-case-a-lossless-replay-ts100ps.json)
· [Case B
evaluation](../../sim/ka3-ideal-multiplier-noise/records/2026-12-20T011131377349Z-v4-case-b-added-noise-replay-ts100ps.json)

Three fresh, uninterrupted Case A captures probed the RF and IF nodes together. The
200 MHz RF band is centred on the LO and includes both input sidebands. Each band error
uses the sampled hold prediction at its recorded knot and integration steps. Each
measurement passed its per-window Parseval checks.

| Knot / solver step (ps) | Windows | RF knot power, last / first half (dB) | 200 MHz RF band error (dB) | B-NF band error (dB) | Measured IF / reconstructed IF (dB) | Runtime (s) | Source diagnostic |
|---|---:|---:|---:|---:|---:|---:|---|
| 12.5 / 12.5 | 32 | -0.4518 | -0.2880 | -0.3182 | -0.00008 | 229.0 | [Fail](../../sim/ka3-ideal-multiplier-noise/records/2026-12-20T022944255119Z-v4-source-calibration-s1-ts12.5ps.json) |
| 100 / 12.5 | 64 | -0.0781 | -0.0526 | -0.2920 | +0.03399 | 122.3 | [Pass](../../sim/ka3-ideal-multiplier-noise/records/2026-12-20T023146812533Z-v4-source-calibration-s1-ts100ps.json) |
| 12.5 / 6.25 | 32 | -0.1560 | -0.0184 | +0.1239 | +0.00187 | 214.9 | [Fail](../../sim/ka3-ideal-multiplier-noise/records/2026-12-20T023521949241Z-v4-source-calibration-s2-ts12.5ps.json) |

At the default 12.5 ps knot spacing and integration step, the measured RF neighbourhood
was 0.135 dB low in the first half and 0.446 dB low in the second. At IF, the 1–100 MHz
band moved from 0.128 to 0.430 dB below prediction. The divergence is visible across a
broad band and in the source samples before any spectral estimation. The 100 ps capture
passed the diagnostic against its attenuated hold prediction. It still delivers
underpowered RF sidebands for the 290 K known answer.

The default-step source failure stopped the NF campaign before either nominal case
produced a qualifying 256-window result. The shorter circuit captures measure source
calibration and transfer. The original 256-window NF failures are preserved above.

## Where the power changes

The RF input measurement reads the open-circuit voltage before multiplication. The
separate IF measurement reads the simulator output. Applying the known sinusoidal LO to
the saved RF samples provides a third spectrum on the same Hann windows. Agreement at IF
tests the transfer and the analysis band without assuming that the source is white. The
time-domain check directly sums squared RF samples at the source knot times. Its result is
independent of FFT and ENBW normalisation.

The pinned source tree provides a second test upstream of time integration. Its default
build defines `WaGauss` in `src/include/ngspice/ngspice.h`. The white-noise branch of
`trnoise_state_gen` in `src/frontend/trannoise/1-f-code.c` obtains successive values from
`GaussWa` and scales each by `NA`. In the active `NewWa` implementation in
`src/frontend/trannoise/wallace.c` (lines 332–347), the backward transform uses `jj` as
the XOR offset for four input reads, then overwrites it with `j << 2` for the output
writes. The next iteration reads with the overwritten offset.

For iterations 1 through 1023 the quartet base is
`(j ^ ((j - 1) << 2)) & 1023`. Those indices cover every base except 1020. The first
read restores the omitted quartet only when its initial offset selects base 1020.
With initial offset zero, for example, iterations 0 and 684 read the same quartet in
different orders. Each individual four-value
transform preserves its squared norm, but duplicating one quartet and omitting another
changes the power of the 4096-value pool. The explicit renormalisation runs only every
65,536 pool updates. A longer run can therefore carry a different noise level into
successive Welch windows. [Pinned source archive and digest](../../sim/toolchain.json)

A standalone measurement consumed the production variates through 256 contiguous window
lengths at 12.5 ps with the usual discard. In eight consecutive blocks of 16,777,216
knots, mean-square divided by the specified variance was 0.9702, 0.8952, 0.8542, 0.8746,
0.8400, 0.9220, 1.0053 and 1.1145. The nominal relative standard deviation of an
independent Gaussian block mean-square at this size is 0.00035. This test uses the
original generation code and measures its output before interpolation, mixing or
windowing. [Probe and build
instructions](../../sim/ka3-ideal-multiplier-noise/README.md#source-calibration-diagnostic)

## Consequences

A statistical error computed from independent windows assumes a stationary source.
Increasing the window count or taking a realization that falls near the expected NF cannot
establish that calibration. The old runs retained only IF spectra and band powers, so
their exact RF histories cannot be recovered. The first-order hold explains most of the
100 ps deficit, and the source-power drift provides a measured mechanism for the residual.

Retain the 12.5 ps default and the existing evidence. To reopen B-NF, establish stable
injected PSD at the wanted and image frequencies over the intended acquisition length on
an identified simulator build. Then rerun both 290 K known answers, the settling and
step-halving checks, and the negative controls under the existing protocol.
