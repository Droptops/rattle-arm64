#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
usage() {
    echo 'Usage: ./run.sh build | demo | cert [example] | verify | interleavings | audit'
}
case "${1:-}" in
    -h|--help|'') usage; exit 0 ;;
    audit) exec python3 -B scripts/audit.py ;;
    build) command=(arm64/build.sh) ;;
    demo) command=(arm64/demo.sh) ;;
    cert) command=(arm64/cert-demo.sh "${2:-euclid}") ;;
    verify) command=(arm64/verify.sh) ;;
    interleavings) command=(arm64/interleavings/verify.sh) ;;
    *) usage >&2; exit 2 ;;
esac
if [[ "$(uname -sm)" != 'Linux aarch64' || "$(getconf PAGESIZE)" != 4096 ]]; then
    echo 'Native commands require AArch64 Linux with 4 KiB pages.' >&2
    exit 2
fi
if [[ $1 != build && ( ! -x .work/target/release/antt || ! -x .work/target/release/antt-core ) ]]; then
    echo 'Build the native tools with ./run.sh build first.' >&2
    exit 2
fi
./prepare.sh
cd .work/src
exec "${command[@]}"
