#!/usr/bin/env bash
# Cold start for the ip3-design bench (B-IP3, row R7). Runs the KA4 polynomial
# known answer first and refuses a design reading if it fails, then the two-tone
# reading of design/mixer.spice at the typ corner: three drive levels, two
# sequential ngspice -b legs each (12.5 ps, 6.25 ps), each under the wall-clock
# cap the README states. Every deck carries the bench's solver setting
# (.options reltol=1e-4; sim/ip3-design/README.md, "Solver settings"), the
# KA4 deck included; --options NAME=VALUE[,NAME=VALUE] runs a reading under
# another setting instead, which the record states and its command repeats.
# Writes records/<UTC-timestamp>-ip3.json (append-only).
# A reading: no row is claimed met. Standard library only.
#   --options NAME=VALUE[,...]  a reading or a probe under this solver
#       setting in place of the bench's (the known answer runs with it too)
#   --solver-sweep SETTING...   diagnostic instead of a reading: both steps at
#       one drive level under each solver setting, deltas recorded, no IIP3
#       (records/<UTC-timestamp>-solver.json).
#   NGSPICE    ngspice 46 binary (default: ngspice on PATH; checked)
#   PDK_ROOT   directory containing ihp-sg13g2/ (required)
# Scratch (decks, samples, logs) lands in .tools/ip3-work/ (gitignored).
# Exit: 0 an IIP3 was recorded, 1 no IIP3 (gate, compression, unavailable:
#       failed record written; or a precondition refused), 2 stopped by the
#       wall-clock cap (stopped record written). See README.md.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
python3 "$here/bench.py" "$@"
