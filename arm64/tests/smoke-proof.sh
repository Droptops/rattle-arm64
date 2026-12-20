#!/usr/bin/env bash
# Smoke-test AnTT on a proof of function composition, with no libraries or axioms.
set -euo pipefail
umask 077
: "${ANTT:?Set ANTT to the antt executable}"
: "${ANTT_CORE:?Set ANTT_CORE to the antt-core executable}"
work=$(mktemp -d "${TMPDIR:-/tmp}/antt-smoke.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
export ANTT_CACHE_DIR="$work/cache"
mkdir "$ANTT_CACHE_DIR" "$work/src"
printf '%s\n' '{"name":"smoke"}' > "$work/antt-project.json"

# The valid proof produces C. The negative control stops at B, with the same claim.
claim='(A B C : Type 0) → (A → B) → (B → C) → A → C'
write_proof() {
    printf 'pub compose : %s\ncompose A B C f g x = %s\n' "$claim" "$1" > "$work/src/Lib.antt"
    printf 'compose : %s\ncompose = λ A B C f g x. %s\n' "$claim" "$1" > "$work/test.core.antt"
}

expect_mismatch() {
    local label=$1 status=0
    shift
    "$@" > "$work/diagnostic" 2>&1 || status=$?
    if [[ $status != 1 ]] || ! grep -Fq 'TypeMismatch' "$work/diagnostic"; then
        printf 'FAIL %s expected TypeMismatch and exit 1, got exit %s\n' "$label" "$status" >&2
        cat "$work/diagnostic" >&2
        exit 1
    fi
    printf 'PASS %s rejected the incorrect proof (TypeMismatch, exit 1)\n' "$label"
}

write_proof 'g (f x)'
"$ANTT" check "$work/src"
"$ANTT_CORE" --kernel both --show smoke.compose "$ANTT_CACHE_DIR"
# Also validate the direct core input used below, bypassing the elaborator.
"$ANTT_CORE" --kernel both "$work/test.core.antt"
echo 'PASS both kernels accepted function composition'

write_proof 'f x'
expect_mismatch 'antt check' "$ANTT" check --no-cache "$work/src"
# Run separately because --kernel both can stop at the first rejection.
for kernel in new proved; do
    expect_mismatch "antt-core $kernel" "$ANTT_CORE" --kernel "$kernel" "$work/test.core.antt"
done
