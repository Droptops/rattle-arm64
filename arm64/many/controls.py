#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Falsify image, dispatch, schedule, value and binding claims. No code runs."""
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
CHECK = runpy.run_path(str(HERE / "check.py"))
require = CHECK["require"]


def controls(work):
    CHECK["project"](work)
    src = work / "src"
    elf = CHECK["NATIVE"]["assemble"](work, 8)
    module = src / "Lib.antt"
    module.write_text(CHECK["generate"](8, elf))
    env = dict(os.environ, ANTT_CACHE_DIR=str(work / "cache"))

    def duplicate(name):
        original = HERE / name
        folder = work / name
        shutil.copytree(original, folder)
        config = folder / "antt-project.json"
        doc = json.loads(config.read_text())
        doc["mounts"] = {k: str((original / v).resolve()) for k, v in doc["mounts"].items()}
        config.write_text(json.dumps(doc))
        return folder / "src"

    def test(directory, goal=None):
        result = subprocess.run([CHECK["TOOLS"] / "antt", "check", *CHECK["LIMITS"], directory],
                                env=env, capture_output=True, text=True, timeout=300)
        detail = result.stdout + result.stderr
        if goal is None:
            require(not result.returncode, detail[-3000:])
        else:
            pattern = r"(TypeMismatch|TacticRefused|NoProofFound): in `" + goal + r"`"
            require(result.returncode == 1 and re.search(pattern, detail),
                    "wrong failure for " + goal + "\n" + "\n".join(
                        x[:200] for x in detail.splitlines() if " in `" in x)[:1200])

    def reject(label, path, old, new, goal):
        original = path.read_text()
        require(original.count(old) == 1, "stale mutation " + label)
        try:
            path.write_text(original.replace(old, new))
            test(path.parent, goal)
        finally:
            path.write_text(original)
        print("PASS rejected", label, "in", goal)

    test(src)
    for label, offset, mask in [
        ("writable code", 68, 2), ("wrong entry", 24, 4), ("extra worker", 360, 1),
        ("weakened atomic", 176 + 38*4 + 2, 192), ("changed wake", 176 + 40*4, 32),
        ("early exit", 176 + 23*4, 32), ("wrong load", 176 + 24*4, 1),
    ]:
        bad = bytearray(elf)
        bad[offset] ^= mask
        reject(label, module, ", ".join(map(str, elf)), ", ".join(map(str, bad)), "exact")
    reject("other crate", module, "B.linked 8", "B.linked 7", "compiled")
    test(src)
    isa = duplicate("isa")
    test(isa)
    dispatch = isa / "Dispatch.antt"
    for label, old, new, goal in [
        ("misreported refusal", "36 2 0 0 0 0 0 p k 94", "36 1 0 0 0 0 0 p k 94", "creating"),
        ("missed wake", "wake) (at (M.unblock pc) j", "wake) (at pc j", "active"),
        ("torn add", "q.word (M.inc q).word", "q.word q.word", "active"),
        ("wrong acquire", "A.acquire p v", "A.acquire p 0", "reading"),
        ("compare parks after update", "q.word) (poll load) (poll parked)",
         "q.word) (poll parked) (poll parked)", "reader"),
        ("lost interrupt", "interrupt (at (M.unblock pc) j", "interrupt (at pc j", "active"),
    ]:
        reject(label, dispatch, old, new, goal)
    reject("starve visibility", isa / "Ready.antt", "next M.retire = M.publish",
           "next M.retire = M.parent", "visit")
    reject("shift refusal", isa / "Ready.antt", "capacity = i", "capacity = suc i", "realized")
    test(isa)
    system = duplicate("system")
    test(system)
    for label, file, old, new, goal in [
        ("lost write", "Graph", "C.old g p.word + 1", "C.old g p.word + 0", "update"),
        ("ignore read-from", "Graph", "branch (C.seen g c.loads)", "branch 0", "check"),
        ("miscount loads", "Graph", "pool) (suc c.loads)", "pool) c.loads", "coverage"),
        ("wrong read rank", "Race", "value (suc _) = 2", "value (suc _) = 1", "coverage"),
        ("require wake before exit", "Race", "pool.wakes ≡ 0", "pool.wakes ≡ 1", "outcome"),
        ("join wrong status", "Lib", "R.exited joined.terminal.status", "R.exited 42", "agree"),
    ]:
        reject(label, system / (file + ".antt"), old, new, goal)
    test(system)
    print("PASS 22 independent corruptions rejected")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="many-controls-") as tmp:
        controls(Path(tmp))
