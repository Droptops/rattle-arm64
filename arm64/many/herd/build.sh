#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Ubuntu 24.04 arm64. User-local extraction only. No maintainer scripts.
set -euo pipefail
umask 077
suite=$(cd "$(dirname "$0")" && pwd -P)
[[ $# = 1 && $(uname -m) = aarch64 && $(dpkg --print-architecture) = arm64 ]] || {
    echo "usage on Ubuntu arm64: ./build.sh NEW_BUILD_DIRECTORY" >&2; exit 2; }
mkdir "$1"
cd "$1"
mkdir src sysroot downloads tmp
revision=6a13e0317dd86e475fbda7ace20e49509e2060c3
arm=d23efd27bbd1cd0220e7502036875ba262fee3e9
source_hash=871aba56371f157d7b067cbdd104fda0c65ea2f70dea823e5f383d42db27b4da
fetch() {
    curl --proto '=https' --proto-redir '=https' -fsSL --retry 3 --max-time 300 "$1" -o "$2"
}
fetch "https://codeload.github.com/herd/herdtools7/tar.gz/$revision" downloads/source.tar.gz
printf '%s  downloads/source.tar.gz\n' "$source_hash" | sha256sum --check
tar --strip-components=1 -xzf downloads/source.tar.gz -C src
(cd src/herd/libdir && sha256sum --check "$suite/models.sha256")
mkdir arm-tag
for file in src/herd/libdir/aarch64/ArmARM-N.a/*.cat; do
    name=$(basename "$file")
    fetch "https://raw.githubusercontent.com/herd/herdtools7/$arm/herd/libdir/$name" "arm-tag/$name"
    cmp "arm-tag/$name" "src/herd/libdir/$name"
    cmp "$file" "src/herd/libdir/$name"
done
# Verify every dependency archive before extracting to a private prefix.
while read -r digest path; do
    dest="downloads/$(basename "$path")"
    fetch "https://ports.ubuntu.com/ubuntu-ports/$path" "$dest"
    printf '%s  %s\n' "$digest" "$dest" | sha256sum --check
    dpkg-deb -x "$dest" sysroot
done < "$suite/ubuntu-arm64.sha256"
export LOCAL="$PWD/sysroot/usr"
export PATH="$LOCAL/bin:$PATH" TMPDIR="$PWD/tmp" OCAMLLIB="$LOCAL/lib/ocaml" OCAMLPATH="$LOCAL/lib/ocaml"
export CAML_LD_LIBRARY_PATH="$OCAMLLIB/stublibs" LIBRARY_PATH="$LOCAL/lib/aarch64-linux-gnu"
export OCAMLFIND_CONF="$PWD/findlib.conf"
printf 'destdir="%s"\npath="%s"\n' "$OCAMLLIB" "$OCAMLLIB" > "$OCAMLFIND_CONF"
ocamlopt -version
dune --version
menhir --version
cd src
sh ./version-gen.sh "$PWD/local"
cat Version.ml
dune build --root . -j 4 --profile release herd/herd.exe >build.log 2>&1 || { tail -40 build.log; exit 1; }
_build/default/herd/herd.exe -version
