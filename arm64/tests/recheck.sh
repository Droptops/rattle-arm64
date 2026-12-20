#!/usr/bin/env bash
# Recheck the bridge and its imports on Arm with both independent kernel implementations.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
: "${ANTT:?set ANTT}" "${ANTT_CORE:?set ANTT_CORE}"
export ANTT_CACHE_DIR
ANTT_CACHE_DIR=$(mktemp -d)
trap 'rm -rf -- "$ANTT_CACHE_DIR"' EXIT
"$ANTT" check frontend/src
"$ANTT_CORE" --kernel both --allow-native-ext nat,char,string -j 6 \
   --show RattleArm.int_compatible --show RattleArm.resolve_compatible \
   --show RattleArm.bool_compatible "$ANTT_CACHE_DIR"
