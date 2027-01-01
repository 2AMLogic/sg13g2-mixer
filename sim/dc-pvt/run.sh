#!/usr/bin/env bash
# DC operating point of the mixer core over the PVT corner box (45 points),
# for the record-0007 netlist with its external 0.63 V (fixed) and for the
# on-chip bias with its logic enable (bias). Renders pre-composed decks and
# submits them as one `klt sim` deck-list request to the batch fleet, then
# parses the collected report into an append-only record.
#   render   DUT  write the decks, the pinned models and OSDI beside them, the request
#   run      STAGE  check the staged circuit and pins, submit the request and wait (batch backend, capacity wait 600 s)
#   parse    DUT STAGE  write records/<UTC>-dc-pvt-<dut>.json and print the summary
#   archive  DUT STAGE RECORD DEST  copy the record's evidence (decks, reports, collected outputs) into DEST
#   table    RECORD  the 45-point Markdown table of an evidence record
# Standard library only. klt sim's `decks[]` contract: 2AMLogic/klayout-tools docs/cli/sim.md.
#   PDK_ROOT  directory containing ihp-sg13g2/ at the pinned commit (required)
#   .tools/mixer-osdi/ must hold the pinned OSDI binaries (design/README.md)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
: "${PDK_ROOT:?set PDK_ROOT to the directory containing ihp-sg13g2/}"
case "${1:-}" in
  render) python3 -I "$here/bench.py" render --dut "$2" --stage "$3" "${@:4}" ;;
  run)    python3 -I "$here/bench.py" verify --stage "$2" && (cd "$2" && klt sim request.json -o out --backend batch --wait-for-capacity 600 --format json > report.json) ;;
  parse)  python3 -I "$here/bench.py" parse --dut "$2" --stage "$3" --report "$3/report.json" "${@:4}" ;;
  archive) python3 -I "$here/bench.py" archive --dut "$2" --stage "$3" --record "$4" --dest "$5" ;;
  table)  python3 -I "$here/bench.py" table "$2" ;;
  *) sed -n '2,16p' "$0"; exit 2 ;;
esac
