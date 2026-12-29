#!/usr/bin/env bash
# Cold start for the v5-design-cg bench (validation step V5): the first
# design cell. Runs four ngspice -b legs (-40 dBm and -46 dBm at
# 12.5 ps and 6.25 ps), serially by default or with --jobs N. Each runs
# under the wall-clock cap the README states. The bench
# gates the result (M2 pre-flight, M1 two-half agreement, M4 convergence on
# the IF tone, LO at the pins and IF output, and DC power, the 6 dB step, and
# the gain floor) and writes records/<UTC-timestamp>-v5.json (append-only).
# --en V runs a control at another enable level (0: the negative control).
# Standard library only.
#   PDK_ROOT  directory containing ihp-sg13g2/   (required)
#   NGSPICE   ngspice 46 binary (default: ngspice on PATH; the pinned
#             major is checked before anything runs -- sim/toolchain.json)
#   .tools/mixer-osdi/ must hold the pinned OSDI binaries (design/README.md).
# Scratch (decks, samples, logs) lands in .tools/v5-work/ (gitignored).
# Exit: 0 pass, 1 a gate failed (failed record written), 2 stopped by the
# wall-clock cap (stopped record written, no CG). See README.md.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
: "${PDK_ROOT:?set PDK_ROOT to the directory containing ihp-sg13g2/}"
python3 "$here/bench.py" "$@"
