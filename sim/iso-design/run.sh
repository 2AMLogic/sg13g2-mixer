#!/usr/bin/env bash
# Cold start for the iso-design bench (B-ISO, rows R10-R12). Runs the
# known-answer network (linear, no PDK) in its two runs (RF silent, RF on),
# two sequential ngspice -b legs each (12.5 ps and 6.25 ps), each under the
# wall-clock cap the README states, gates the result (M2 pre-flight, M1, M4,
# the three closed forms and the LO-referral negative control) and writes
# records/<UTC-timestamp>-iso.json (append-only). Standard library only.
#   NGSPICE    ngspice 46 binary (default: ngspice on PATH; the pinned
#              major is checked before anything runs -- sim/toolchain.json)
#   PDK_ROOT   directory containing ihp-sg13g2/ (required by --design only)
# --design adds the typ-corner reading of design/mixer.spice, only after the
# known answers and the control pass. A reading: no row is claimed met.
# Scratch (decks, samples, logs) lands in .tools/iso-work/ (gitignored).
# Exit: 0 pass, 1 a gate failed (failed record written), 2 stopped by the
#       wall-clock cap (stopped record written). See README.md.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
python3 "$here/bench.py" "$@"
