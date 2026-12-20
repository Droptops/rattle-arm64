#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
umask 077
cd "$(dirname "$(readlink -f "$0")")"
if [[ $# -gt 1 || ! ${1:-42} =~ ^([1-9]|[1-9][0-9]|1[0-9]{2}|2[0-4][0-9]|25[0-5])$ ]]; then
    echo "Usage: rattle-thread-demo [1..255]" >&2
    exit 2
fi
k=${1:-42}
echo "Rattle MIR on $(hostname) ($(uname -m)) | parent waits for $k"
echo 'Child publishes a shared u32 with STLR, LDADDAL, SWPAL or CASAL and wakes one waiter.'
echo 'The two threads are stackless. Each ELF uses private futexes and raw clone.'
log=$(mktemp)
trap 'rm -f -- "$log"' EXIT
if ! python3 -Bu check.py --run "$k" >"$log" 2>&1; then
    tail -32 "$log" >&2
    exit 1
fi
grep -E '^(kernel:|checked:|native extensions|PASS all|PASS IsCompiledFrom|PASS native )' "$log"
echo 'PASS upstream IsVerified and ARM64 IsCompiledFrom | both kernels | no theorem axioms'
echo 'Scope is one shared flag and one child. Progress assumes scheduling and eventual visibility.'
