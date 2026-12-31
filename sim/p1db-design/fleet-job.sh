#!/usr/bin/env bash
# Cold start on a dedicated Linux x86_64 Spot host. Pass --known-answer-only
# first to build just ngspice. The default design job also installs the pinned
# PDK and OSDI models. Both modes forward bench arguments to run.sh.
set -euo pipefail
cd "$(cd "$(dirname "$0")/../.." && pwd)"
source sim/bench/fleet-bootstrap.sh

# shellcheck disable=SC2119 # B-P1 passes all shard arguments to run.sh.
fleet_build_ngspice
if [[ ${1:-} == --known-answer-only ]]; then
  shift
  exec sim/p1db-design/run.sh "$@"
fi

fleet_build_models
exec sim/p1db-design/run.sh --design "$@"
