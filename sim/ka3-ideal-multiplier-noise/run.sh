#!/usr/bin/env bash
# Cold start for the ka3-ideal-multiplier-noise bench (V4 check 3). Runs two
# noise-free gain legs (wanted and image port, 12.5 ps and 6.25 ps each), then
# one transient-noise record per step (12.5 ps, 6.25 ps) of --averages
# non-overlapping protocol windows, gates the result (M1/M2/M4 on the gains,
# M3 Parseval, M7 statistical error, M6 noise factors at 290 K) and writes
# records/<UTC-timestamp>-v4-<case>.json (append-only). Needs numpy for the
# stamped M3/M6 mechanics; the venv is created worktree-locally by
# sim/bench/mkenv.sh, never a host-wide install.
#   NGSPICE   ngspice 46 binary (default: ngspice on PATH; the pinned
#             major is checked before anything runs -- sim/toolchain.json)
# Runtime: the two noise records simulate --averages x 6.5536 us per step.
# At the default 256 averages and the default noise step (the 12.5 ps
# protocol step) a case takes about 1.8 h on one core; --noise-step 100
# (a whole multiple of the time step, stated in the record and corrected in
# the oracle by sinc^2) cuts that to about 40 min.
# Pass `--case image-dropped` or `--case dsb-as-ssb` for the accounting
# negative controls (exits 1, failed record); with --from-record PASSING_RECORD
# they re-evaluate that record's measurements and run no simulator.
# `--averages 64` is the under-averaged control (exits 1).
# Scratch (decks, raw records, logs) lands in .tools/ka3-work/ (gitignored).
# See README.md for the from-scratch clone recipe.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
"$root/sim/bench/mkenv.sh"
"$root/.tools/bench-venv/bin/python" "$here/bench.py" "$@"
