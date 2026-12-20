#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# From a patched native checkout after running arm64/build.sh.
set -euo pipefail
umask 077
cd "$(dirname "$(readlink -f "$0")")"
ulimit -c 0
date -Is
hostname
uname -smr
sha256sum ../../../target/release/{antt,antt-core}
(cd herd && sha256sum --check --quiet SHA256SUMS)
for script in check.py controls.py native/check.py blocks/check.py mir/check.py fair/check.py \
    identities/check.py coherence/check.py pthread/proof.py joinlink/check.py drain/check.py pthread/check.py
do
    printf '\nRunning %s\n' "$script"
    args=()
    if [[ $script == check.py ]]; then args=(--matrix); fi
    python3 -Bu "$script" "${args[@]}"
done
if [[ -n "${RATTLE_CLANG_RESOURCE:-}" ]]; then
    ./clang-tsan.sh "$RATTLE_CLANG_RESOURCE"
fi
echo 'PASS v6 proof, mutations, raw ELF and pthread replay'
date -Is
