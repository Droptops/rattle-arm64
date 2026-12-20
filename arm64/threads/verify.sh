#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# From the patched checkout after arm64/build.sh. No root or network.
set -euo pipefail
umask 077
cd "$(dirname "$(readlink -f "$0")")"
export PYTHONDONTWRITEBYTECODE=1
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
date -Is
python3 -Bu family/generate.py --check
python3 -Bu check.py --all --run --save "$work/checked"
python3 -Bu native/family.py --save "$work/runs.json"
python3 -Bu compare.py "$work/checked" "$work/runs.json"
python3 -Bu native/check.py
python3 -Bu native/atomic.py
python3 -Bu controls.py
python3 -Bu native/negative.py
python3 -Bu mir/check.py
python3 -Bu fair/check.py
echo 'PASS threaded ARM64 replay'
date -Is
