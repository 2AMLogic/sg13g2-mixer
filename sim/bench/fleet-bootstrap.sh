# shellcheck shell=bash
# Sourced by fleet launchers from the repository root under set -euo pipefail.
fleet_build_ngspice() {
  local version url sha archive
  mkdir -p .tools/dl .tools/src
  read -r version url sha < <(python3 -c "
import json
pin = json.load(open('sim/toolchain.json'))['ngspice']
print(pin['version'], pin['source_url'], pin['source_sha256'])")
  archive=".tools/dl/ngspice-$version.tar.gz"
  curl -fL --retry 3 -o "$archive" "$url"
  printf '%s  %s\n' "$sha" "$archive" | sha256sum -c
  tar -xzf "$archive" -C .tools/src
  (
    cd ".tools/src/ngspice-$version" || exit
    ./configure --prefix="$PWD/../../ngspice-$version" --with-x=no --with-ngshared=no "$@" >/dev/null
    make -j"$(nproc)" >/dev/null
    make install >/dev/null
  )
  export NGSPICE="$PWD/.tools/ngspice-$version/bin/ngspice"
}

fleet_build_models() {
  local commit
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
}
