#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# These instruction words are interpreted exclusively in AnTT.
set -euo pipefail
cd "$(dirname "$0")/../.."
umask 077
exec nice -n 12 python3 -B - <<'PY'
import os
from pathlib import Path
import subprocess
import tempfile
import runpy

driver = runpy.run_path("arm64/rattle-cert")
exit_seq = [0xd2800ba8, 0xd4000001]
literal = [0x52800540] + exit_seq
frame = [0xd10043ff, 0x39003fff, 0x39403fe0, 0x910043ff] + exit_seq
# A 16-byte allocation, store WZR at +12 and load the same word.
word = [0xd10043ff, 0xb9000fff, 0xb9400fe0, 0x910043ff] + exit_seq
cases = {
    "return42": (literal, True),
    "top_byte": (frame, True),
    "top_word": (word, True),
    "bad_fetch": ([], False),
    "jump_off_text": ([0x14000008] + literal, False),
    "bad_syscall": ([0x52800540, 0x52800bc8, 0xd4000001], False),
    "fallthrough": (literal[:-1], False),
    "unallocated_stack": ([0x390003ff] + literal, False),
    "misaligned_sp": ([0xd10023ff] + literal, False),
    "past_frame": ([frame[0], 0x390043ff] + frame[2:], False),
    "uninitialized": ([word[0]] + word[2:], False),
    "no_return_address": ([0xd65f03c0] + literal, False),
    "privileged": ([0xd69f03e0] + literal, False),
    "wrong_word_width": ([literal[0] + 2**32] + exit_seq, False),
}
with tempfile.TemporaryDirectory() as root:
    path = driver["project"](Path(root) / "src-test", "RightsCases")
    proofs = ["from RattleArmProof.Rights use audit",
              "from RattleArmProof.Machine use active, initial",
              "from std.List use [], ◌∷◌", "from std.Path use refl, ◌≡◌",
              "from std.Bool use true, false"]
    for case, (code, ok) in cases.items():
        expected = str(ok).lower()
        literal_words = driver["lit"](code) if code else "[]"
        proofs.append(f"pub {case} : audit 20 {literal_words} (active initial) ≡ {expected}\n{case} = refl")
    path.write_text("\n".join(proofs) + "\n")
    cache = Path(root) / "cache"
    os.environ["ANTT_CACHE_DIR"] = str(cache)
    subprocess.run([driver["ANTT"], "check", *driver["LIMITS"], path.parent], check=True)
    show = [x for case in cases for x in ("--show", "RightsCases." + case)]
    r = subprocess.run([driver["CORE"], "--kernel", "both", "--allow-native-ext", "nat,char,string",
                        *driver["LIMITS"], *show, cache], check=True, capture_output=True, text=True)
    if r.stdout.count("; axioms: none") != len(cases) or not r.stdout.strip().endswith("passed"):
        raise SystemExit("Missing theorem or kernel result")
    for line in r.stdout.splitlines():
        if line.startswith(("kernel:", "checked:")):
            print(line)
    print("PASS", len(cases), "permission and execution checks", ", ".join(cases))
PY
