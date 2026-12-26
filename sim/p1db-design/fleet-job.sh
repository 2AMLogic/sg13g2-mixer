#!/usr/bin/env bash
# Cold start on a dedicated Linux x86_64 Spot host. Pass --known-answer-only
# first to build just ngspice. The default design job also installs the pinned
# PDK and OSDI models. Both modes forward bench arguments to run.sh.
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
  ./configure --prefix="$PWD/../../ngspice-$VERSION" --with-x=no --with-ngshared=no >/dev/null &&
  make -j"$(nproc)" >/dev/null && make install >/dev/null)

export NGSPICE="$PWD/.tools/ngspice-$VERSION/bin/ngspice"
if [[ ${1:-} == --known-answer-only ]]; then
  shift
  exec sim/p1db-design/run.sh "$@"
fi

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
exec sim/p1db-design/run.sh --design "$@"
