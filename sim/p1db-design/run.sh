#!/usr/bin/env bash
# Cold start for the p1db-design bench (B-P1, row R8). Runs the compressive
# cubic known answer and its linear control; --design then sweeps
# design/mixer.spice at the typ corner. One ngspice -b per leg (--jobs N runs N
# at once; default 1), each under a 20 min wall-clock cap. Writes
# records/<UTC-timestamp>-p1db.json (append-only). Standard library only.
#   NGSPICE   ngspice 46 binary (the pinned major is checked first)
#   PDK_ROOT  directory containing ihp-sg13g2/ (--design only)
# Exit: 0 pass, 1 a gate or required leg failed, 2 a required leg timed out. See README.md.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
python3 "$here/bench.py" "$@"
