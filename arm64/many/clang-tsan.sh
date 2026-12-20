#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Optional race detector. Supply the unpacked runtime directory on Ubuntu arm64.
set -euo pipefail
runtime=$(realpath "$1")
cd "$(dirname "$(readlink -f "$0")")"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
ulimit -c 0
hostname
clang --version | head -3
sha256sum pthread/writers.c "$runtime/lib/linux/libclang_rt.tsan-aarch64.a"
clang -O1 -g -fno-omit-frame-pointer -march=armv8.1-a+lse -pthread -std=c11 -fsanitize=thread \
  -resource-dir="$runtime" -isystem "$(clang -print-resource-dir)/include" pthread/writers.c -o "$work/clang-tsan"
python3 -Bu - "$work/clang-tsan" <<'PY'
from pathlib import Path
import os, runpy, sys
os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:4])
suite = runpy.run_path("pthread/check.py")
suite["exercise"](Path(sys.argv[1]), suite["COUNTS"], 1)
PY
