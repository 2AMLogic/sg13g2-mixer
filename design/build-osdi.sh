#!/usr/bin/env bash
# Rebuild the mixer's two pinned Linux x86_64 model binaries in .tools/.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
: "${PDK_ROOT:?set PDK_ROOT to the directory containing ihp-sg13g2}"
va="$(cd "$PDK_ROOT/ihp-sg13g2/libs.tech/verilog-a" && pwd)"
pin="$root/sim/toolchain.json"
[[ "$(uname -sm)" == "Linux x86_64" ]] || { echo "Mixer OSDI pin requires Linux x86_64" >&2; exit 1; }
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$work"

fetch() {
    local dest="$1" url_key="$2" hash_key="$3"
    curl -fsSL --retry 2 "$(jq -er ".mixer_osdi.$url_key" "$pin")" -o "$dest"
    printf '%s  %s\n' "$(jq -er ".mixer_osdi.$hash_key" "$pin")" "$dest" | sha256sum -c
}
fetch compiler.tar.gz compiler_archive compiler_sha256
fetch llvm.deb llvm_deb llvm_sha256
mkdir compiler
tar -xzf compiler.tar.gz --strip-components=1 -C compiler
dpkg-deb -x llvm.deb llvm
export LD_LIBRARY_PATH="$work/llvm/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
for model in psp103 r3_cmc; do
    compiler/bin/openvaf-r -D__NGSPICE__ --target_cpu generic \
        -o "$model.osdi" "$va/$model/$model.va"
    printf '%s  %s\n' "$(jq -er --arg f "$model.osdi" '.mixer_osdi.files[$f]' "$pin")" \
        "$model.osdi" | sha256sum -c
done
mkdir -p "$root/.tools/mixer-osdi"
install -m 644 psp103.osdi r3_cmc.osdi "$root/.tools/mixer-osdi/"
