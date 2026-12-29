# v5-design-cg

Validation step V5: the first design cell. One **B-CG** conversion-gain
measurement of the committed Gilbert mixer (`design/mixer.spice`, topology per
[record 0006](../../spec/decision-records/0006-gilbert-mixer.md), sizing per
[record 0007](../../spec/decision-records/0007-pmos-bleed-sizing.md)) at the
typical corner, with the per-HBT model-validity report the spec's rule demands
([target-spec.md](../../spec/target-spec.md): "HBT model-card validity
window" and B-CG). **Simulated**, one corner, one mid-band RF point: a reading
of row R5, not a verdict. No row is claimed met.

## Cell and fixture

- **DUT**: `sg13g2_mixer` from `design/mixer.spice` (2 × `npn13G2` Nx=8 RF pair,
  4 × `npn13G2` Nx=1 switching quad, one `sg13_lv_nmos` tail sink, two
  `sg13_lv_pmos` bleed sources, the on-chip bias of [record 0010](../../spec/decision-records/0010-on-chip-bias.md)
  — four analog MOS devices of the reference plus the enable and start-up
  switches — `rppd`, `cap_cmim`). Corner `hbt_typ / mos_tt /
  res_typ / cap_typ`, 27 °C, 1.80 V, `EN` at 1.80 V (logic high): the nominal
  enabled point of the DC smoke. The record's `dut` text is generated from
  `design/generate.py`, so it always names the devices simulated. The records
  of record 0007's netlist below were taken with `VBIAS_EN` at 0.63 V on the
  external gate bias that record describes; the netlist itself is kept as
  `sim/dc-pvt/fixed-vbias-0v63.spice`.
- **RF**: the R2 50 Ω single-ended source at −40 dBm available and at the 6 dB
  lower step (−46 dBm), f_RF = 2.44140625 GHz (bin 16 000), the LNA protocol's
  mid-band point. **No balun**: the single-ended pin drives the on-chip active
  phase splitter record 0006 selects (R2 as proposed).
- **LO**: the R3 differential source, 2 × 50 Ω, 0 dBm available total, low-side
  sine at 2.431640625 GHz (bin 15 936), 447.2 mV peak per side open circuit,
  common mode 1.74 V. The swing the pins actually see is measured and recorded
  (`lo_pin_diff_peak_v`); it depends on the loaded port, not on the dBm alone.
- **IF**: the R9 load, 1 kΩ ∥ 2 pF across `IF_P` and `IF_N`; the IF tone is read
  at bin 64 (9.765625 MHz) as the differential voltage through an ideal
  unity-gain VCVS sense node that draws no current. CG is the **power** gain:
  IF-tone power in that load over RF available power (row R5). SSB: no image
  tone is placed, and the level at the image bin (15 872) is recorded.
- **Legs**: each drive at the protocol step (12.5 ps) and its halving (6.25 ps)
  — four `ngspice -b` legs, each with the analysis window and the
  following window after the 3.2768 µs settling discard. Each window spans
  6.5536 µs and contains 524,288 points at 12.5 ps or 1,048,576 at 6.25 ps.
  V5 uses ngspice `.options reltol=1e-5 trtol=1` at both steps to reduce
  integration error on the LO-feedthrough tone. Both settings are recorded
  in `protocol.solver_options`.

## What is gated, and what is only reported

For each RF drive, the bench grades the IF output at bin 64, the differential
LO pin swing at bin 15 936 and LO feedthrough at the IF output at bin 15 936.
All three readings are peak voltages. M1 requires the deck FFT and Python DFT to
differ by < 0.05 dB in both windows at both steps. M4 requires the
following-window and step-halving deltas to stay < 0.1 dB for each method.
The record saves both voltages for each comparison in `measured.tone_peak_v`
and the worst deltas for each tone in `deltas.by_tone`.

The M2 pre-flight checks tone placement. Both M4 limits also apply to
block-supply DC power. At nominal enable the fixture ties EN to VDD through
a 0 V source, so the supply reading includes the logic divider current. R13
excludes base current supplied by the LO source.
B-CG requires |CG(−40) − CG(−46)| < 0.2 dB. A difference of 0.2 dB or
more is reported as compression. A nominal-drive CG below `CG_FLOOR_DB`
(−30 dB in `bench.py`) fails the bench as a collapsed cell instead of being
reported as a reading: the floor sits 9 dB under the first design cell
(−21.1 dB, every gate passing) and 190 dB above the disabled cell
(−219.8 dB, below). When a gate fails during evaluation, the bench writes a
failed record and exits 1.

`--en V` runs the cell at another enable level; the default is `EN_V` of
`design/generate.py` (1.80 V, the logic high). The record states the value in
`control` and `protocol.ports.enable`, and a non-nominal level is labelled a
control run, not design evidence.

The image and RF-feedthrough bins are numerical-floor diagnostics at this
cell. The record gives their levels relative to IF in `measured.other_bins_dbc`
and names them in `measured.numerical_floor_bins`. The model-validity flags describe
the operating point independently of measurement convergence.

**Model validity.** Per HBT over the analysis window: min and max `vce`, min and
max `vbe`, and peak `ic/Nx`, read twice — on the simulator's own time points
(`raw`) and on the uniform protocol grid (`uni`) — with, for every MOS device
of the DUT (`MOSS` in `design/generate.py`: the tail sink, both bleed
sources and the four analog devices of the on-chip bias), its headroom
voltage, PSP's saturation voltage and their minimum margin (record 0006:
"recheck tail compliance under LO drive"); a bias device leaving saturation
is listed apart from the tail and the bleeds. A device is **outside** when `vce` leaves
0.4–2.0 V, `vbe` leaves 0.65–0.96 V or `ic/Nx` reaches 3 mA; the cell is outside
if any device is, on either grid. Peak `vce` above 1.6 V is a separate
reliability finding. A switching quad drives its devices through cut-off every
LO cycle, so the spec expects this cell to be reported outside the window.

## Wall-clock cap (stated before the first launch)

**20 minutes per `ngspice -b` leg** (`CAP_MINUTES` in `bench.py`; `--cap-minutes`
overrides it). With `--jobs N` the cap of each leg is N times that value,
because concurrent legs share the host and run slower in wall time. The
record states the value used. A serial cell is bounded by 80 min of simulator
time plus readback and evaluation. A leg that
reaches the cap is killed. Pending legs are skipped. The bench waits for
legs already running and lists every capped leg in `stopped.capped_legs`.
Each launched simulator has its own wall time. The record's
`wall_clock_s.post_processing` counts time with no simulator running,
including deck preparation, readback and evaluation. It exits 2 and omits CG (validation plan, V5 stop condition).
Scratch probes on the executor's host (2026-12-20, not evidence)
measured about 130 µs per 12.5 ps step for this deck, so the expected legs are
about 3 min at 12.5 ps and 6 min at 6.25 ps.

## Cold start (from a clean checkout)

Follow the [mixer cold start](../../design/README.md#cold-start-and-nominal-dc-smoke):
populate `.tools/pdk` with the pinned models and Verilog-A sources, build the
pinned ngspice 46 (`sim/smoke-hbt/README.md` step 2) and run `design/build-osdi.sh`.
The bench then re-verifies the SPICE library closures, the OSDI hashes and the
simulator major before the first leg starts. Everything is worktree-local
(`.tools/`, gitignored); nothing is installed host-wide.

```bash
export PDK_ROOT="$PWD/.tools/pdk" NGSPICE="$PWD/.tools/ngspice-46/bin/ngspice"
sim/v5-design-cg/run.sh
```

On a dedicated host, `--jobs 4` runs the four legs at once (one thread each;
the record states `concurrent_legs`). The batch fleet cold start builds the
pinned ngspice 46, PDK and OSDI models itself
(`repo-script-submit.py` from `2AMLogic/2am`, `infra/aws/`; one shard per
enable level):

```bash
repo-script-submit.py --source-dir . --script sim/v5-design-cg/fleet-job.sh \
  --image-profile sim --timeout 3600 --requirements "" \
  --shard "--jobs 4 --cap-minutes 10" --shard "--jobs 4 --cap-minutes 10 --en 0" \
  --output sim/v5-design-cg/records --wait-for-capacity 600
```

`--timeout` covers the whole shard, cold build included. The per-leg cap is
`--cap-minutes` times `--jobs`, so these arguments cap a leg at 2,400 s and
leave 1,200 s for the build, grading and output collection. The default
(20 minutes, 4,800 s per leg) would let the fleet end the shard before the
bench writes its stopped record.

The enabled shard requires a passing V5 measurement. The EN=0 shard
succeeds when its new record reports only the gain-floor failure. The
control record keeps `pass: false` and the standalone bench exits 1 for
that result. A stopped run exits 2 in both entry points.

Standard library only, no numpy. Scratch (decks, samples, logs) lands in
`.tools/v5-work/`; a fresh `run-*` directory per invocation. When the
following-window gate fails, lengthen the discard and repeat with
`--discard-windows K` (K whole analysis windows instead of 3.2768 µs; the
record states the discard). To inspect the 12.5 ps −40 dBm deck without running
anything: `python3 sim/v5-design-cg/bench.py --dump-deck`. Add
`--discard-windows K` to inspect the retry deck.

The unit tests under `tests/` need neither a PDK nor a simulator:
`python3 -m unittest discover -s sim/v5-design-cg/tests -v`.

## Recorded runs

### On-chip bias cell: record 0010

The current netlist has the tail-gate capacitor `Xc_ng`
(`sha256:bb5ffe68…`). Its [enabled run](records/2026-12-29T221603940428Z-v5.json)
passed on a Spot fleet host with pinned ngspice 46 and `--jobs 4`:
**+6.920 dB** at −40 dBm (+6.930 dB at 6.25 ps), +6.943 dB at −46 dBm, a 6 dB
step delta of 0.023 dB and 9.870 mW. The gain is 0.116 dB above record 0007's
+6.804 dB. The legs took 612 to 661 s each. The model validity window is
reported as left (64 findings). This record is the B-IP3 and B-P1 reference.
Its [EN=0 control](records/2026-12-29T221406255082Z-v5-negative-control-en-0v.json)
reads **−98.669 dB** and 1.847 mW; the only failure is the −30 dB gain floor.

The remaining records in this section belong to the netlist without `Xc_ng`
(`sha256:c694dd12…`).

The [protected-cell sizing probe](records/2026-12-28T2109Z-bias-gain-probe.json)
measured +6.919 dB with EN at 1.8 V and −98.663 dB with EN at 0 V in the
first 409.6 ns window. The second window measured +6.919 dB and −98.669 dB.
Both use −40 dBm RF drive and a 12.5 ps step at nominal conditions.

The [enabled run](records/2026-12-29T011510408564Z-v5.json) passed on a
Spot fleet host with pinned ngspice 46 and `--jobs 4`. It reads **+6.919 dB**
at −40 dBm (+6.929 dB at 6.25 ps) and +6.942 dB at −46 dBm, a 6 dB step delta
of 0.023 dB, and 9.870 mW. The legs took 801 to 854 s each. The record reports
the model card's validity window as left (64 findings), as the earlier bias
netlist's passing record does. It was the B-IP3 and B-P1
reference for that netlist.

The full four-leg [EN=0 control](records/2026-12-28T222732040030Z-v5-negative-control-en-0v.json)
measured **−98.669 dB** and 1.847 mW. Its only failure was the −30 dB gain
floor.

An [earlier enabled attempt](records/2026-12-28T223035346558Z-v5.json) reached
the unscaled 1,200 s per-leg cap on all four legs with four legs running at
once, and reports no gain. That attempt and the EN=0 control used a local host
with a 6 GiB per-process address-space limit, and the local ngspice startup
file set `no_mem_check`.

#### Earlier bias implementation

The [passing rerun](records/2026-12-28T051406869291Z-v5.json) used
`reltol=1e-5 trtol=1` for all four legs. It reads **+6.865 dB** at −40 dBm
(+6.875 dB at 6.25 ps), 0.061 dB above the record-0007 cell. The largest
LO-feedthrough step-halving change is **0.0184 dB** against the 0.1 dB
M4 limit. The 6 dB drive-step delta is 0.0236 dB and block power is
9.550 mW. This reference belongs to the earlier bias netlist.

The four legs ran concurrently on pinned ngspice 46. A local ngspice
startup file set `no_mem_check` on the measurement host, where the
allocation estimate used free memory and excluded reclaimable page cache.

The [original run](records/2026-12-28T042714602774Z-v5.json) used the
default solver settings on the on-chip bias netlist with `EN` at 1.80 V
([record 0010](../../spec/decision-records/0010-on-chip-bias.md)). It
**fails**: the M4 step-halving gate on the LO-frequency component at the IF
output reads 0.1077 dB against the 0.1 dB limit (the one gate
record 0007's cell passed with 0.0917 dB, its narrowest margin). Every other
gate passed. The host was shared (load average 34 on 16 cores).

| Quantity | Reading |
|---|---|
| **CG at −40 dBm** (s1/w1, 12.5 ps) | **+6.875 dB** (record 0007's cell: +6.804 dB; +0.071 dB) |
| CG at −40 dBm, halved step (s2/w1, 6.25 ps) | +6.878 dB |
| CG at −46 dBm (s1/w1) | +6.899 dB |
| 6 dB step, worst over legs and windows | 0.0235 dB (< 0.2 dB: linear, not compression) |
| Following window / step halving, IF tone | 0.0000001 dB / 0.0027 dB (< 0.1 dB) |
| Following window / step halving, LO at pins | 0.0000000 dB / 0.0240 dB |
| **Following window / step halving, LO at IF output** | 0.0000018 dB / **0.1077 dB: fails (≥ 0.1 dB)** |
| M1, deck FFT vs Python DFT (IF / LO at pins / LO at IF output) | 0.0000019 / 0.0000006 / 0.0000008 dB (< 0.05 dB) |
| DC power from the block supply, same run | 9.5499 mW (5.30550 mA) |
| LO swing at the pins | 0.4447 V peak differential |
| Simulator time per leg (m40-s1, m40-s2, m46-s1, m46-s2) | 545.32, 834.11, 499.29, 788.90 s |
| Four-leg cell elapsed time | 2667.62 s simulator + 13.13 s processing = **2680.75 s** |

Model validity over the analysis window: the tail stays saturated (minimum
margin 99.1 mV), so do both bleed sources
(205 mV) and the four bias devices
(338–666 mV; they have their own list,
`model_validity.bias_device_leaves_saturation`, empty). The switching quad
leaves the window by construction, as before; no peak `vce` reaches 1.6 V.

#### Earlier bias implementation with EN at 0 V

With the passing V5 solver settings (`reltol=1e-5 trtol=1`), the disabled
cell reads **−100.627 dB** at −40 dBm and 0.9019 mW. The −30 dB gain
floor is the only failed gate. All four decks use the same fixture,
timesteps and integration options as the passing enabled run, with
`Venable EN 0 0` as the sole change.
[Paired disabled control](records/2026-12-28T060647933422Z-v5-negative-control-en-0v.json)

The [earlier default-options control](records/2026-12-28T034233297Z-v5-negative-control-en-0v.json)
ran four legs with `--en 0`: `control.is_control: true`, claims no
row, **not design evidence**. The bench failed as it must: **CG
-100.622 dB**, below the −30 dB gain floor
("conversion gain collapsed"), plus 8 M4 failures on the
LO-frequency component at the IF output, itself at the numerical floor. DC
power 0.9019 mW (the two base dividers: the
disabled point of the DC record).

### Re-sized cell: record 0007 (the netlist with the external 0.63 V)

The [record of 2026-12-24](records/2026-12-24T114707828947Z-v5.json), the
PMOS-bleed sizing of [record 0007](../../spec/decision-records/0007-pmos-bleed-sizing.md)
chosen in [`design/SIZING.md`](../../design/SIZING.md), passed M1 and M4 on
all three tones at both drives, the 6 dB step, the DC power checks and the
gain floor. The run used the `ulimit -v` and `.spiceinit` procedure described
under the first sizing below, one ngspice thread per leg, and a host whose
`MemFree` was under 5 GiB.

| Quantity | Reading |
|---|---|
| **CG at −40 dBm** (s1/w1, 12.5 ps) | **+6.804 dB** |
| CG at −40 dBm, halved step (s2/w1, 6.25 ps) | +6.807 dB |
| CG at −46 dBm (s1/w1) | +6.828 dB |
| 6 dB step, worst over legs and windows | 0.0234 dB (< 0.2 dB: linear, not compression) |
| Following window / step halving, IF tone | 0.00000005 dB / 0.0024 dB (< 0.1 dB) |
| Following window / step halving, LO at pins | < 0.00000001 dB / 0.0240 dB |
| Following window / step halving, LO at IF output | 0.0000059 dB / 0.0917 dB (< 0.1 dB, the narrowest margin of the cell) |
| M1, deck FFT vs Python DFT (IF / LO at pins / LO at IF output) | 0.0000024 / 0.0000010 / 0.0000009 dB (< 0.05 dB) |
| DC power from the block supply, same run | 9.4020 mW (1.80 V × 5.22334 mA) |
| LO swing at the pins | 0.4447 V peak differential (12.5 ps), 0.4460 V (6.25 ps) |
| Image bin (15 872) / RF feedthrough (16 000), first window | −162.5 dBc / −162.6 dBc: no tone is placed there (numerical floor) |
| LO-frequency component at the IF output | 0.423 mV peak at −40 dBm (−37.3 dBc) and 0.438 mV at −46 dBm (−31.0 dBc) |
| Simulator time per leg (m40-s1, m40-s2, m46-s1, m46-s2) | 143.47, 259.63, 144.22, 271.17 s |
| Four-leg cell elapsed time | 818.49 s simulator + 9.04 s processing = **827.53 s** |

Model validity over the analysis window, worst over the four legs on the
simulator's own time points (the uniform grid agrees within 21 mV on the
voltages and 1.3 % on the peak currents):

| Devices | `vce` (V) | `vbe` (V) | peak `ic/Nx` (mA) | Window |
|---|---:|---:|---:|---|
| RF pair `gm_p`, `gm_n` (Nx = 8) | 0.538–0.733 | 0.823–0.827 | 0.312 | inside |
| Switching quad `sw_lp`, `sw_ln`, `sw_rp`, `sw_rn` (Nx = 1) | 0.359–0.791 | 0.380–0.856 | 0.583 | **outside**: `vbe` leaves 0.65–0.96 V and `vce` leaves 0.4–2.0 V |

**The cell is reported outside model validity.** The quad is cut off for part
of every LO cycle, as the spec expects of a switching quad, and its `vce`
also dips to 0.36 V at the LO peaks: the bleed sources' output capacitance
drives a displacement current through the quad at twice the LO frequency, so
the switch current peaks at 0.58 mA although its average is 0.29 mA and the
IF pins move. The cell counts toward no row, and none is claimed: one corner
is not a PVT box, and R5 above is a reading. No peak `vce` reaches the 1.6 V
reliability limit. The tail sink stays in saturation under LO drive: Vds
0.4013–0.4058 V against Vdss 0.3038 V, a minimum margin of 97.6 mV. Both
bleed sources stay saturated: 0.663–0.855 V from source to drain against
Vdss 0.459–0.472 V, a minimum margin of 203 mV.

**Reading.** Conversion gain rose 27.9 dB against the first cell (−21.145 dB
to +6.804 dB) for 6.27 mW more DC power, 9.40 mW against the R13 target of
< 10 mW. It is 3.2 dB under the R5 target of > 10 dB and inside the fallback
of > 5 dB, both unclaimed at one corner. [`design/SIZING.md`](../../design/SIZING.md)
says what limits it: the 0.25 V pull-up allowance under the 1.74 V LO common
mode, the 50 Ω shunt termination and the single-ended drive, and the bleed
modulation.

### Negative control: VBIAS_EN at 0 V

The [record of 2026-12-24](records/2026-12-24T114727402Z-v5-negative-control-vbias-0v.json)
ran the same four legs of the re-sized netlist with `--vbias-en 0`. It is
marked `control.is_control: true`, states the bias, claims no row and **is
not design evidence**. The bench did not pass: exit 1 with 21 failures.

| Quantity | Enabled cell (record 0007) | `VBIAS_EN` at 0 V |
|---|---|---|
| CG at −40 dBm (s1/w1, 12.5 ps) | +6.804 dB | **−219.802 dB**: the IF bin holds 0.14 pV peak, the numerical floor |
| DC power | 9.4020 mW | 0.9003 mW (1.80 V × 0.50017 mA: the two bias strings only) |
| Gain floor (−30 dB) | passes | **fails**: "conversion gain collapsed" |
| Other failures | none | 20 M4 failures on the LO-frequency component at the IF output, itself at the numerical floor (6.4 × 10⁻¹⁶ V) |

With the sink off, the bleed sources pull the RF collectors to VDD and carry
no current, and the RF pair and the quad are cut off. The record reports
that state without gating on it (`vbe` outside the window on every HBT, both
bleed sources in triode); the gain floor is what turns the dead cell into a
failed bench rather than a −220 dB reading.

### First sizing (record 0006): the control

The [repeat run](records/2026-12-20T230042418439Z-v5.json) on 2026-12-20
passed M1 and M4 on all three tones at both drives, using one ngspice thread
per leg. It reproduced the conversion gains, diagnostic bins, DC power,
LO pin swing and device extrema in the
[original record](records/2026-12-20T221611715828Z-v5.json). The original
record predates the LO convergence checks and its processing timer stopped
before the DFTs. The timings below are from the repeat run.

For this run the host had more than 50 GiB available, but ngspice 46's Linux
memory check uses `MemFree` and stopped an earlier attempt before the first
leg finished. The repeat used a 12 GiB per-process address-space limit
(`ulimit -v 12582912`) and a worktree-local `SPICE_USERINIT_DIR/.spiceinit`
containing `set no_mem_check`. All four deck hashes match the original run.

| Quantity | Reading |
|---|---|
| **CG at −40 dBm** (s1/w1, 12.5 ps) | **−21.145 dB** |
| CG at −40 dBm, halved step (s2/w1, 6.25 ps) | −21.146 dB |
| CG at −46 dBm (s1/w1) | −21.141 dB |
| 6 dB step, worst over legs and windows | 0.0038 dB (< 0.2 dB: linear, not compression) |
| Following window / step halving, IF tone | 0.0000004 dB / 0.0005 dB (< 0.1 dB) |
| Following window / step halving, LO at pins | < 0.00000001 dB / 0.023982 dB |
| Following window / step halving, LO at IF output | 0.00000244 dB / 0.011513 dB |
| M1, deck FFT vs Python DFT (IF / LO at pins / LO at IF output) | 0.00000241 / 0.00000055 / 0.00000242 dB (< 0.05 dB) |
| DC power from the block supply, same run | 3.1366 mW (1.80 V × 1.74255 mA) |
| LO swing at the pins | 0.4447 V peak differential (12.5 ps), 0.4460 V (6.25 ps) |
| Image bin (15 872) / RF feedthrough (16 000) | −178.7 dBc / −178.7 dBc: no tone is placed there (numerical floor) |
| LO-frequency component at the IF output | −36.9 dBc at −40 dBm and −30.9 dBc at −46 dBm: a fixed 17.7 µV peak |
| Simulator time per leg (m40-s1, m40-s2, m46-s1, m46-s2) | 112.30, 172.43, 99.22, 176.92 s |
| Four-leg cell elapsed time | 560.87 s simulator + 9.91 s processing = **570.78 s** |

Model validity over the analysis window, worst over the four legs on the
simulator's own time points (the uniform grid agrees within 7 mV on the
voltages and 4 % on the peak currents):

| Devices | `vce` (V) | `vbe` (V) | peak `ic/Nx` (mA) | Window |
|---|---|---|---|---|
| RF pair `gm_p`, `gm_n` (Nx = 2) | 0.805–1.012 | 0.7766–0.7802 | 0.073 | inside |
| Switching quad `sw_lp`, `sw_ln`, `sw_rp`, `sw_rn` (Nx = 1) | 0.607–0.816 | 0.352–0.810 | 0.181 | **outside**: `vbe` leaves 0.65–0.96 V |

**The cell is reported outside model validity.** Each switch is cut off for
part of every LO cycle (`vbe` falls to 0.352 V), which the spec says a
switching quad does "by construction"; so the cell cannot count toward a row,
and none is claimed: one corner is not a PVT box, and R5 above is a reading.
No peak `vce` reaches the 1.6 V reliability limit. The tail sink stays in
saturation under LO drive: Vds 0.1529–0.1565 V against Vdss 0.1378 V, a
minimum margin of 15.1 mV (the DC smoke's 17 mV).

**Reading.** Row R5 is > 10 dB (target) at −40 dBm available. This first cell
reads −21.1 dB at the typical corner: about 31 dB below the target and 26 dB
below the fallback. That is a finding for the next design iteration, not for
the bench. Every gate passed, the R3 drive arrives at the pins, the tail stays
saturated and the RF pair stays inside its model window. That reading opened
[#234](https://github.com/2AMLogic/sg13g2-mixer/issues/234); the cell above
is its outcome, and this cell remains its control: the same bench reads
−21.145 dB here and on a one-leg scratch replay of the same netlist.

**Cost for V6.** A cell covers one PVT point, one RF frequency and one LO
level. It includes both RF powers for the linearity check and both timesteps
at each power. The original four simulator legs sum to 999.05 s per cell.
The repeat took 570.78 s per cell through evaluation, with
`OMP_THREAD_LIMIT=1` for each simulator process. Multiplying each measured
cost by the cell count gives the following budgets, before retries.

| B-CG coverage (27 PVT points) | Cells | Original run, simulator only (core-hours) | Repeat run, including processing (core-hours) |
|---|---:|---:|---:|
| One RF frequency, nominal LO | 27 | 7.49 | 4.28 |
| One RF frequency, five LO levels | 135 | 37.46 | 21.40 |
| All 11 RF frequencies, nominal LO | 297 | 82.4 | 47.1 |
| All 11 RF frequencies, five LO levels | 1,485 | 412.1 | 235.4 |

The operator sets the V6 budget from the expected host cost and coverage.
