#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
umask 077
cd "$(dirname "$(realpath "$0")")"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
printf 'Rattle on %s (%s)\n' "$(hostname)" "$(uname -m)"
echo 'Experimental scalar subset. No contract verification.'
for pair in answer=42 larger=42 triangular=55 euclid=21; do
  name=${pair%=*}
  expected=${pair#*=}
  if ! ./rattle-arm64 --experimental "examples/$name.rt" -o "$tmp/$name" 2>"$tmp/build.log"; then
    cat "$tmp/build.log" >&2
    exit 1
  fi
  result=0
  timeout 5 "$tmp/$name" || result=$?
  printf '%-16s %-8s result %s   expected %s\n' "$name.rt" "$(LC_ALL=C readelf -h "$tmp/$name" | awk '/Machine:/{print $2}')" "$result" "$expected"
  [[ "$result" = "$expected" ]]
done
