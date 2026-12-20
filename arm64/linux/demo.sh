#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
umask 077
here=$(dirname "$(readlink -f "$0")")
name=${1:-spark}
case "$name" in
    heap) exec python3 -Bu "$here/heap/check.py" --negative;;
    spark|pipe|futex) answer=42;;
    pages) answer=7;;
    copy) answer=0;;
    *) echo "Choose spark, pipe, futex, pages, copy, or heap." >&2; exit 2;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
src="$here/examples/$name.rt"
echo "Building $name on $(hostname) ($(uname -m))"
cat "$src"
if ! nice -n 10 "$here/rattle-linux" --experimental "$src" -o "$tmp/$name" 2>"$tmp/build"; then
    cat "$tmp/build" >&2
    exit 1
fi
head -n 1 "$tmp/build"
if [[ $name = copy ]]; then
    printf '%s\n' "Native Rattle on DGX Spark" >"$tmp/in"
else
    : >"$tmp/in"
fi
status=0
timeout 10 "$tmp/$name" <"$tmp/in" >"$tmp/out" || status=$?
cat "$tmp/out"
[[ "$status" = "$answer" ]] || { echo "Unexpected exit $status" >&2; exit 1; }
case "$name" in
    copy) cmp "$tmp/in" "$tmp/out";;
    spark) printf '42\n' | cmp - "$tmp/out";;
    *) test ! -s "$tmp/out";;
esac
echo "PASS native $name execution | exit $answer | $(sha256sum "$tmp/$name" | cut -d' ' -f1)"
