#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
umask 077
ulimit -c 0
cd "$(dirname "$(readlink -f "$0")")"
date -Is
hostname
uname -smr
sha256sum ../../../target/release/{antt,antt-core} /usr/lib/aarch64-linux-gnu/libc.so.6
for test in flow arm mir pthread; do
    printf '\nRunning %s\n' "$test"
    python3 -Bu "$test/check.py"
done
echo 'PASS v8 graph-backed counter, projected graphs, interleavings and pthread probes'
date -Is
