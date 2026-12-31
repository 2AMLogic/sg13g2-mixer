#!/usr/bin/env bash
# Cold start of V5 on a dedicated Linux x86_64 Spot host: builds the pinned
# ngspice, installs the pinned PDK and OSDI models and forwards the arguments
# to V5 (--jobs 4 runs the four legs at once).
set -euo pipefail
cd "$(cd "$(dirname "$0")/../.." && pwd)"
source sim/bench/fleet-bootstrap.sh

fleet_build_ngspice --with-readline=no
fleet_build_models
exec python3 sim/v5-design-cg/fleet.py "$@"
