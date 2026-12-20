#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the many-worker observation proof and reject changes in an isolated cache."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[3] / "target/release"
ANTT = Path(os.getenv("ANTT", TOOLS / "antt")).resolve()
CORE = Path(os.getenv("ANTT_CORE", TOOLS / "antt-core")).resolve()
LIMITS = ["--step-limit", "10000000000", "--memory-limit", "12GiB", "-j", "3"]
SAMPLES = (1, 2, 5, 17)
THEOREMS = [
    "Bridge.explain", "Bridge.may_show", "Budget.bound", "Budget.room", "Observation.silent",
    "witness", "explain", "may_show", "completed", "declined", "no_page", "Success.complete",
    "Join.witness", *(f"Workers{n}.witness" for n in SAMPLES),
]
# Each change must be rejected by the indicated mathematical obligation.
CASES = [
    ("Observation", "mapped_bytes = 4096", "mapped_bytes = 4097", "room"),
    ("Observation", "new_threads = i", "new_threads = suc i", "room"),
    ("Observation", "cond (has_size 4096) 1 0", "0", "ending"),
    ("Observation", "cond (ltb before i) 1 0", "0", "ending"),
    ("Observation", "value success = 42", "value success = 41", "completed"),
    ("Observation", "admissible n (denied i) = i < n", "admissible n (denied i) = i < suc n", "witness"),
    ("Observation", "attempts n result + 2", "attempts n result + 1", "done"),
    ("Bridge", "it.since + w.time + t", "it.since + w.time", "unbounded"),
    ("Success", "[ (0, 0), (1, 0), (1, 0) ]", "[ (0, 0) ]", "complete"),
    ("Lib", "1 ≤ n → Bridge.Witness", "0 ≤ n → Bridge.Witness", "completed"),
]


def test(folder):
    cache = folder / "cache"
    env = dict(os.environ, ANTT_CACHE_DIR=str(cache))
    project = json.loads((HERE / "antt-project.json").read_text())
    project["mounts"] = {k: str((HERE / v).resolve()) for k, v in project["mounts"].items()}
    (folder / "antt-project.json").write_text(json.dumps(project))
    src = folder / "src"
    shutil.copytree(HERE / "src", src)
    # Compare the unbounded theorem with independent finite traces constructed
    # by the upstream script evaluator. Keep all generated modules temporary.
    original = (src / "Lib.antt").read_text()
    with (src / "Lib.antt").open("w") as lib:
        for workers in SAMPLES:
            module = f"Workers{workers}"
            with (src / f"{module}.antt").open("w") as output:
                subprocess.run([sys.executable, HERE / "generate.py", str(workers)],
                               stdout=output, check=True, timeout=10)
            print(f"pub mod {module}", file=lib)
        lib.write(original)
    check = [ANTT, "check", *LIMITS, src]
    subprocess.run(check, env=env, timeout=360, check=True)

    names = ["RattleManyFair." + name for name in THEOREMS]
    show = [arg for name in names for arg in ("--show", name)]
    # Other upstream modules declare ac and lem. Require each selected theorem
    # to report zero transitive axioms even when checking those dependencies.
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
    with tempfile.TemporaryDirectory(prefix="many-fair-") as work:
        test(Path(work))
