#!/usr/bin/env bash
# Cold start of V5 on a dedicated Linux x86_64 Spot host: builds the pinned
# ngspice, installs the pinned PDK and OSDI models and forwards the arguments
# to V5 (--jobs 4 runs the four legs at once).
set -euo pipefail
cd "$(cd "$(dirname "$0")/../.." && pwd)"
mkdir -p .tools/dl .tools/src

read -r VERSION URL SHA < <(python3 -c "
import json
pin = json.load(open('sim/toolchain.json'))['ngspice']
print(pin['version'], pin['source_url'], pin['source_sha256'])")
archive=".tools/dl/ngspice-$VERSION.tar.gz"
curl -fL --retry 3 -o "$archive" "$URL"
printf '%s  %s\n' "$SHA" "$archive" | sha256sum -c
tar -xzf "$archive" -C .tools/src
(cd ".tools/src/ngspice-$VERSION" &&
  ./configure --prefix="$PWD/../../ngspice-$VERSION" --with-x=no --with-ngshared=no --with-readline=no >/dev/null &&
  make -j"$(nproc)" >/dev/null && make install >/dev/null)

export NGSPICE="$PWD/.tools/ngspice-$VERSION/bin/ngspice"

mkdir -p .tools/pdk
commit="$(python3 -c "import json; print(json.load(open('sim/pdk-artifact.json'))['upstream']['commit'])")"
curl -fL --retry 3 -o .tools/dl/pdk.tar.gz "https://github.com/IHP-GmbH/IHP-Open-PDK/archive/$commit.tar.gz"
tar -xzf .tools/dl/pdk.tar.gz -C .tools/pdk --strip-components=1 --wildcards \
  '*/ihp-sg13g2/libs.tech/ngspice/models/*' \
  '*/ihp-sg13g2/libs.tech/verilog-a/psp103/*' \
  '*/ihp-sg13g2/libs.tech/verilog-a/r3_cmc/*'
echo 0.3.0 > .tools/pdk/ihp-sg13g2/.fetched-version

export PDK_ROOT="$PWD/.tools/pdk"
design/build-osdi.sh
exec python3 sim/v5-design-cg/fleet.py "$@"
