#!/usr/bin/env bash
# Cold start for the s11-design bench (B-S11, row R2). Runs the known-answer
# fixtures (50 ohm, 100 ohm, RC, switched resistor) and their two negative
# controls, two sequential ngspice -b legs each (12.5 ps and 6.25 ps), each
# under the wall-clock cap the README states, gates the result (M2 pre-flight,
# M1 two-half agreement on both waves in magnitude and phase, M4 convergence
# on the complex S11 and the incident wave, the closed forms) and writes
# records/<UTC-timestamp>-s11.json (append-only). Standard library only.
#   NGSPICE    ngspice 46 binary (default: ngspice on PATH; the pinned
#              major is checked before anything runs -- sim/toolchain.json)
#   PDK_ROOT  directory containing ihp-sg13g2/ (required by --design only)
# --design adds the typ-corner reading of design/mixer.spice: S11 with the LO
# at the R3 level at band low, middle and high, and with the LO off, with the
# V5 model-validity report. A reading: no row is claimed met.
# Scratch (decks, samples, logs) lands in .tools/s11-work/ (gitignored).
# Exit: 0 pass, 1 a gate failed (failed record written), 2 stopped by the
#       wall-clock cap (stopped record written, no S11). See README.md.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
python3 "$here/bench.py" "$@"
