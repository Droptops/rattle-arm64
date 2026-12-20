#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
umask 077
ulimit -c 0
if (( $# > 1 )); then echo "usage: $0 [fresh-results-directory]" >&2; exit 2; fi
args=()
if (( $# )); then args=(--save "$(realpath -m -- "$1")"); fi
cd "$(dirname "$(readlink -f "$0")")"
date -Is
hostname
uname -smr
sha256sum ../../../target/release/{antt,antt-core} /usr/lib/aarch64-linux-gnu/libc.so.6
sha256sum --check --quiet examples.sha256
for test in refinement memory libc alu; do
    printf '\nRunning %s\n' "$test"
    python3 -Bu "$test/check.py"
done
python3 -Bu demo.py all "${args[@]}"
echo 'PASS v7 refinement, memory, glibc, arithmetic, nine linked examples and controls'
date -Is
