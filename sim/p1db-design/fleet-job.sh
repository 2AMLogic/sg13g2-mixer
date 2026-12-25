#!/usr/bin/env bash
# The whole cold start on an empty Linux x86_64 host: ngspice 46, the pinned
# PDK and the OSDI models into .tools/, then `run.sh --design`. Written for the
# repo-script batch job (README.md, "On the batch fleet"); needs curl, a C
# compiler, make, jq and dpkg-deb. Arguments are passed to run.sh.
set -euo pipefail
cd "$(cd "$(dirname "$0")/../.." && pwd)"
mkdir -p .tools/pdk .tools/dl .tools/src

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

commit="$(python3 -c "import json; print(json.load(open('sim/pdk-artifact.json'))['upstream']['commit'])")"
curl -fL --retry 3 -o .tools/dl/pdk.tar.gz "https://github.com/IHP-GmbH/IHP-Open-PDK/archive/$commit.tar.gz"
tar -xzf .tools/dl/pdk.tar.gz -C .tools/pdk --strip-components=1 --wildcards \
  '*/ihp-sg13g2/libs.tech/ngspice/models/*' \
  '*/ihp-sg13g2/libs.tech/verilog-a/psp103/*' \
  '*/ihp-sg13g2/libs.tech/verilog-a/r3_cmc/*'
echo 0.3.0 > .tools/pdk/ihp-sg13g2/.fetched-version

export PDK_ROOT="$PWD/.tools/pdk" NGSPICE="$PWD/.tools/ngspice-$VERSION/bin/ngspice"
design/build-osdi.sh
sim/p1db-design/run.sh --design "$@"
