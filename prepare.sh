#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Materialize a disposable source tree. The sibling .work/target layout is
# required by the original ARM64 drivers and their AnTT project mounts.
set -euo pipefail
umask 077
cd "$(dirname "$(realpath "$0")")"
base=3237c1496bb7566637d2bacf51c67d8c984d4e56
patch="$PWD/patches/reference-target.patch"
src="$PWD/.work/src"
die() { echo "prepare: $*" >&2; exit 1; }
for tool in git rsync sha256sum; do
    command -v "$tool" >/dev/null || die "missing $tool"
done
[[ ! -L .work && ! -L "$src" ]] || die "refusing a symlinked work directory"
mkdir -p .work
if [[ ! -e "$src" ]]; then
    tmp=$(mktemp -d "$PWD/.work/fetch.XXXXXXXX")
    trap 'rm -rf -- "$tmp"' EXIT
    git init -q "$tmp"
    git -C "$tmp" config core.autocrlf false
    git -C "$tmp" fetch --depth=1 --no-tags https://github.com/anthropics/rattle.git "$base"
    git -C "$tmp" checkout -q --detach "$base"
    git -C "$tmp" apply --index "$patch"
    sha256sum < "$patch" > "$tmp/.git/port-patch.sha256"
    mv -T "$tmp" "$src"
    trap - EXIT
fi
reset_hint='Move .work/src aside and rerun ./prepare.sh.'
[[ -f "$src/.git/port-patch.sha256" && $(git -C "$src" rev-parse HEAD) == "$base" ]] ||
    die "unexpected upstream tree. $reset_hint"
[[ $(sha256sum < "$patch") == $(cat "$src/.git/port-patch.sha256") ]] ||
    die "upstream patch changed. $reset_hint"
git -C "$src" diff --quiet -- || die "edited upstream files. $reset_hint"
git -C "$src" apply --reverse --check --cached "$patch" ||
    die "target hooks are missing. $reset_hint"
[[ ! -L "$src/arm64" ]] || die "refusing a symlinked overlay"
# Only the generated copy is synchronized. Keep edits in the root arm64/.
rsync -a --checksum --delete --exclude=__pycache__/ arm64/ "$src/arm64/"
echo "Prepared $src (Rattle $base)"
