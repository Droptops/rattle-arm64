#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Mutations of complete image, proof, and launch witnesses. No image is run."""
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
    elf = CHECK["NATIVE"]["build"](work, "flag", None)
    mods, _, _ = CHECK["generate"](work, "flag", 42, elf)
    (src / "Lib.antt").write_text("\n".join(mods) + "\n")
    copy = work / "isa"
    shutil.copytree(HERE / "isa", copy)
    config = work / "antt-project.json"
    doc = json.loads(config.read_text())
    mounts = doc["mounts"]
    mounts["A64Threads"] = str(copy)
    config.write_text(json.dumps(doc))
    config = copy / "antt-project.json"
    doc = json.loads(config.read_text())
    doc["mounts"] = {name: mounts[name] for name in doc["mounts"]}
    config.write_text(json.dumps(doc))
    env = dict(os.environ, ANTT_CACHE_DIR=str(work / "cache"))

    def test(directory, ok, goal=None):
        result = subprocess.run([CHECK["TOOLS"] / "antt", "check", "--step-limit", "5000000000",
                                 "-j", "4", directory], env=env, capture_output=True, text=True, timeout=360)
        detail = result.stdout + result.stderr
        if ok:
            require(result.returncode == 0, detail[-2400:])
        else:
            require(result.returncode == 1 and re.search(
                r"(TypeMismatch|TacticRefused|NoProofFound): in `" + goal + r"`", detail), detail[-2400:])

    def reject(label, path, old, new, goal):
        original = path.read_text()
        require(original.count(old) == 1, "stale mutation " + label)
        path.write_text(original.replace(old, new))
        try:
            test(path.parent, False, goal)
        finally:
            path.write_text(original)
        print("PASS rejected", label, "in", goal)

    test(src, True)
    module = src / "Flag42.antt"
    for label, offset, mask in [("writable code", 68, 2), ("wrong entry", 24, 4),
                                ("changed payload", 176 + 4*32, 32),
                                ("changed atomic", 176 + 4*33, 1)]:
        bad = bytearray(elf)
        bad[offset] ^= mask
        reject(label, module, ", ".join(map(str, elf)), ", ".join(map(str, bad)), "loaded")
    reject("different MIR", module, "F.witness 42", "F.witness 43", "compiled")
    reject("wrong refusal proof", module, "Flag42Denied.closure", "Flag42Refused.closure", "invariant")
    reject("wrong emitter", module, "E.certify E.fetch_add", "E.certify E.store", "certified")
    test(src, True)

    ready = copy / "src/Ready.antt"
    test(ready.parent, True)
    for label, original, changed, goal in [
        ("no publication", "give G.propagation = M.publish", "give G.propagation = M.idle", "within_three"),
        ("starved child", "give (G.thread side) = M.issue side",
         "give (G.thread side) = M.issue M.reader", "within_three"),
        ("unavailable futex", "private_futex = true", "private_futex = false", "ready"),
        ("no successful spawn", "O.success = record { mapping = allocate; clone = P.started 123",
         "O.success = record { mapping = allocate; clone = P.refused 11", "answer"),
        ("no mapping refusal", "mapping = no_page;", "mapping = allocate;", "answer"),
    ]:
        reject(label, ready, original, changed, goal)
    test(ready.parent, True)
    print("PASS 12 rejected image, source binding, policy and scheduler mutations")


if __name__ == "__main__":
    os.nice(10)
    with tempfile.TemporaryDirectory(prefix="rattle-image-controls-") as tmp:
        controls(Path(tmp))
