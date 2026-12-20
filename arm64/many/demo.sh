#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
umask 077
cd "$(dirname "$(readlink -f "$0")")"
if [[ $# -gt 1 || ! ${1:-8} =~ ^([1-9]|[1-9][0-9]|1[01][0-9]|12[0-8])$ ]]; then
    echo "Usage: rattle-many-demo [1..128]" >&2
    exit 2
fi
n=${1:-8}
echo "Rattle on $(hostname) ($(uname -m)) | $n competing writers"
echo 'Parent exits 42 after launching every worker and observing the first nonzero count.'
echo 'Raw Linux clone, LDADDAL, LDAR, private futex wait and wake. No joins in this ELF.'
log=$(mktemp)
trap 'rm -f -- "$log"' EXIT
if ! python3 -Bu check.py "$n" >"$log" 2>&1; then
    tail -14 "$log" | cut -c1-260 >&2
    exit 1
fi
grep -E '^(kernel:|checked:|native extensions|PASS all|PASS linked|PASS exact|PASS sealed|Scope:)' "$log"
echo 'PASS both kernels, no axiom dependencies on the reported theorems'
echo 'Model covers one shared counter. The pthread join proof uses a separate API model.'
