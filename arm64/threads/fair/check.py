#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the thread observation proof and reject corrupted copies in an isolated cache."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[3] / "target/release"
ANTT = Path(os.getenv("ANTT", TOOLS / "antt")).resolve()
CORE = Path(os.getenv("ANTT_CORE", TOOLS / "antt-core")).resolve()
LIMITS = ["--step-limit", "10000000000", "--memory-limit", "12GiB", "-j", "4"]
THEOREMS = [
    "Bridge.explain", "Cuts.shape_for", "Cuts.shape", "witness", "before_map", "after_map",
    "after_clone", "after_exit", "explain", "may_show",
]
# Each change must be rejected by the indicated mathematical obligation.
CASES = [
    ("Observation", "mapped_bytes = 4096", "mapped_bytes = 4097", "at_map"),
    ("Observation", "new_threads = 1", "new_threads = 2", "at_clone"),
    ("Observation", "cond (has_size 4096) 1 0", "0", "ending"),
    ("Observation", "denied ↦ 1", "denied ↦ 0", "ending"),
    ("Observation", "value_for k success = k", "value_for _ success = 41", "path"),
    ("Lib", "map_time = 2", "map_time = 1", "size"),
    ("Lib", "clone_time = 4", "clone_time = 3", "at_thread"),
    ("Bridge", "it.since + w.clone_time + t", "it.since + w.clone_time", "unbounded"),
    ("Cuts", "(suc zero) = mapping", "(suc zero) = cloned", "may_show_for"),
]


def test(folder):
    cache = folder / "cache"
    env = dict(os.environ, ANTT_CACHE_DIR=str(cache))
    project = json.loads((HERE / "antt-project.json").read_text())
    project["mounts"] = {k: str((HERE / v).resolve()) for k, v in project["mounts"].items()}
    (folder / "antt-project.json").write_text(json.dumps(project))
    src = folder / "src"
    shutil.copytree(HERE / "src", src)
    check = [ANTT, "check", *LIMITS, src]
    subprocess.run(check, env=env, timeout=360, check=True)

    names = ["RattleThreadFair." + name for name in THEOREMS]
    show = [arg for name in names for arg in ("--show", name)]
    replay = subprocess.run(
        [CORE, "--kernel", "both", "--allow-native-ext", "nat,char,string",
         "--allow-axioms", "Prim.Axiom.ac,Prim.Axiom.lem", *LIMITS, *show, cache],
        env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=360)
    if replay.returncode:
        print(replay.stdout[-5000:])
        replay.check_returncode()
    lines = replay.stdout.splitlines()
    checked = []
    for i, line in enumerate(lines):
        if line.startswith(("checked:", "kernel:", "passed")):
            print(line)
        if line.startswith("-- it rests on "):
            if not line.endswith("axioms: none"):
                raise RuntimeError(line)
            print(lines[i - 1], line, sep="\n")
            checked.append(lines[i - 1].split('"')[1])
    if sorted(checked) != sorted(names):
        raise RuntimeError(f"Missing kernel reports in {checked}")

    for module, old, new, goal in CASES:
        path = src / (module + ".antt")
        body = path.read_text()
        if body.count(old) != 1:
            raise ValueError(f"Control needs updating for {module} {old}")
        path.write_text(body.replace(old, new))
        result = subprocess.run(check, env=env, timeout=360, capture_output=True, text=True)
        path.write_text(body)
        errors = result.stdout + result.stderr
        match = re.search(r"(TacticRefused|TypeMismatch|NoProofFound): in `" + goal + r"`", errors)
        if result.returncode != 1 or not match:
            raise RuntimeError(f"Expected rejection in {goal}\n{errors[:2500]}")
        print("PASS rejected", old, "→", new, "|", match.group())
    print(f"PASS {len(names)} axiom-free kernel reports and {len(CASES)} rejected changes")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="thread-fair-") as work:
        test(Path(work))
