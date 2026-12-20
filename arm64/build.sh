#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
export PATH="$HOME/.cargo/bin:$PATH"
test "$(uname -sm)" = 'Linux aarch64' && test "$(getconf PAGESIZE)" = 4096 ||
    { echo "Linux/AArch64 with 4 KiB pages required" >&2; exit 2; }
for tool in python3 cc as ld nm readelf objdump objcopy rustup cargo; do
    command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 2; }
done
base=$(cd .. && pwd)
export CARGO_TARGET_DIR="$base/target" ANTT_CACHE_DIR="$base/check-cache"
export ANTT="$CARGO_TARGET_DIR/release/antt" ANTT_CORE="$CARGO_TARGET_DIR/release/antt-core"
# Generate the checked-in Linux/MIR table and native AnTT model mounts.
nice -n 10 rattle/bootstrap/mounts/generate.sh
# Respect upstream's pinned nightly and overflow-checked release profile.
(cd antt && nice -n 10 cargo build --locked --release -j "${JOBS:-8}" -p antt -p antt-core)
for tool in "$ANTT" "$ANTT_CORE"; do
    LC_ALL=C readelf -h "$tool" | grep -E 'Machine:.*AArch64'
done
"$ANTT" check arm64/frontend/src
echo "Native drivers ready in $PWD/arm64 (rattle-cert and rattle-arm64)"
