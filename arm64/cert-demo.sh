#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
case "${1:-euclid}" in
  literal|branch|call|answer|larger|larger_alt|triangular|triangular_alt|euclid|euclid_alt|local|select) example=${1:-euclid};;
  *) echo "Choose an example in arm64/claims" >&2; exit 2;;
esac
source_file="$here/claims/$example.rt"
cat "$source_file"
echo "Building and proving $example on $(hostname) ($(uname -m))"
nice -n 10 "$here/rattle-cert" build "$source_file" -o "$tmp/$example"
echo "Rechecking with fresh caches before native execution"
nice -n 10 "$here/rattle-cert" run --source "$source_file" "$tmp/$example"
