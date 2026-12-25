#!/usr/bin/env bash
# Cold start for the ka4-polynomial-iip3 bench (V4 check 4). Runs three
# sequential two-step ngspice -b legs (12.5 ps, 6.25 ps per drive level),
# gates M1/M2/M4 on the four reported bins, and fits B-IP3 via the stamped
# M5 mechanic plus local fixed/free cross-check, writing
# records/<UTC-timestamp>-v4.json (append-only). Standard library only --
# no numpy needed for this bench.
#   NGSPICE   ngspice 46 binary (default: ngspice on PATH; the pinned
#             major is checked before anything runs -- sim/toolchain.json)
# Pass `--case corrupt-im3h` or `--case missing-im3` for negative controls
# (exits 1 with IIP3 unavailable and a reason). Pass `--options NAME=VALUE`
# (repeatable) for solver settings a design bench runs its decks with; the
# known answer then validates that setting and the record states it.
# Scratch (decks, samples, logs) lands in .tools/ka4-work/ (gitignored).
# See README.md for the from-scratch clone recipe.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
python3 "$here/bench.py" "$@"
