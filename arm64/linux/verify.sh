#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Full local replay of the ARM64 Linux extension. No root, network or GPU.
set -euo pipefail
umask 077
cd "$(dirname "$(readlink -f "$0")")"
export PYTHONDONTWRITEBYTECODE=1
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export ANTT_CACHE_DIR="$work/antt"
test "$(uname -sm)" = 'Linux aarch64' && test "$(getconf PAGESIZE)" = 4096
date -Is
echo "Linux $(uname -r) $(uname -m)"
gcc --version | head -1
flags=(-pthread -O2 -std=gnu11 -Wall -Wextra -Werror)
gcc "${flags[@]}" runtime.c runtime_test.c -o "$work/runtime"
"$work/runtime"
gcc "${flags[@]}" -fsanitize=address,undefined -fno-omit-frame-pointer runtime.c runtime_test.c -o "$work/sanitize"
ASAN_OPTIONS=detect_leaks=1:abort_on_error=1 UBSAN_OPTIONS=halt_on_error=1 "$work/sanitize"
python3 -Bu adapters.py
python3 -Bu frontend/check.py --all-bindings
python3 -Bu host/check.py
python3 -Bu proof/check.py
python3 -Bu heap/check.py --negative
python3 -Bu test_native.py
for name in copy pipe spark; do
    ./rattle-linux --experimental "examples/$name.rt" -o "$work/$name"
done
./rattle-linux --experimental examples/spark.rt -o "$work/second"
cmp "$work/spark" "$work/second"
echo "PASS identical consecutive spark builds"
sha256sum "$work/spark" "$work/copy" "$work/pipe"
python3 -Bu test_stream.py "$work/copy"
python3 -Bu audit.py "$work/pipe" "$work/spark" "$work/copy"
echo "PASS ARM64 Linux replay"
date -Is
