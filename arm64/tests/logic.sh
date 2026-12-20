#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
top=$(cd .. && pwd)
export ANTT_CACHE_DIR=$(mktemp -d "$top/logic-cache.XXXXXXXX")
trap 'rm -rf -- "$ANTT_CACHE_DIR"' EXIT
for component in guarantees contracts statements typing checker; do
    date -Is
    echo "Rattle logic/$component"
    nice -n 12 "$top/target/release/antt" check --step-limit 400000000000 --memory-limit 20GiB --process-memory 36GiB -j 6 "rattle/logic/$component/src"
done
date -Is
# Upstream bootstrap/recheck/recheck.sh:40 allows these two declarations
# in the full library. The driver checks each named theorem for zero axiom dependencies.
nice -n 12 "$top/target/release/antt-core" --allow-axioms Prim.Axiom.lem,Prim.Axiom.ac --kernel both --allow-native-ext nat,char,string --step-limit 400000000000 --memory-limit 20GiB --process-memory 36GiB -j 5 "$ANTT_CACHE_DIR"
date -Is
