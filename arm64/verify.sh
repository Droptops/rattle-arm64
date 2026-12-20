#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
export PATH="$HOME/.cargo/bin:$PATH"
base=$(cd .. && pwd)
export CARGO_TARGET_DIR="$base/target" ANTT_CACHE_DIR="$base/check-cache"
export ANTT="$CARGO_TARGET_DIR/release/antt" ANTT_CORE="$CARGO_TARGET_DIR/release/antt-core"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
date -Is
hostname; uname -smr; getconf PAGESIZE
git rev-parse HEAD
(cd antt && rustc -Vv)
file "$ANTT" "$ANTT_CORE"
(cd antt && RT_STRESS_SECS=4 nice -n 10 cargo test --release --locked -j 4 \
    -p antt-appendvec --test rt_stress -p antt --test nesting_floor_tool)
arm64/tests/smoke-proof.sh
# Recheck every dependency from a fresh cache and independently perturb alignment.
arm64/tests/recheck.sh > "$work/bridge.log" 2>&1 || { tail -60 "$work/bridge.log" >&2; exit 1; }
grep -E '^(frontend/src/Lib|kernel:|checked:|passed$|native extensions|"/tmp/|-- it rests|"RattleArm\.(resolve_compatible|bool_compatible|int_compatible)" :)' "$work/bridge.log"
python3 -B arm64/tests/layout.py
"$ANTT" check --no-cache rattle/reference/src > "$work/reference.log" 2>&1 || { tail -30 "$work/reference.log" >&2; exit 1; }
tail -2 "$work/reference.log"
python3 -Bu arm64/tests/native.py
date -Is
echo 'All experimental checks passed.'
