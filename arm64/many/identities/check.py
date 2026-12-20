#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the worker identity refinement in an isolated cache and falsify altered statements."""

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
LIMITS = ["--step-limit", "10000000000", "--memory-limit", "12GiB", "-j", "3"]
THEOREMS = [
    "grow", "update", "counted", "worker", "enabled", "pick", "forward", "spawn",
    "same", "swap", "unique", "realize", "backward", "size", "valid_index", "reader", "publish",
    "history", "served", "count", "cloned",
]
# Changes are applied individually to a temporary copy.
CASES = [
    ("M.add (wake ∷ xs)", "M.add (retire ∷ xs)", "update"),
    ("M.retire (dead ∷ xs)", "M.retire (add ∷ xs)", "update"),
    ("bump M.wake = M.signal", "bump M.wake = M.leave", "update"),
    ("resume M.wake = M.unblock", "resume M.wake = λ pc. pc", "run"),
    ("room M.add p = ltb p.word p.made", "room M.add p = ltb p.made p.word", "free"),
    ("project (xs ++ [ add ]) seen ≡ M.grow", "project (xs ++ [ wake ]) seen ≡ M.grow", "grow"),
    ("Step (suc i) (h ∷ xs)", "Step i (h ∷ xs)", "fixed"),
    ("→ i < length xs", "→ suc i < length xs", "valid_index"),
    ("at 0 ≡ []", "at 0 ≡ [ add ]", "history"),
    ("at = λ t. (labels t).0", "at = λ t. []", "history"),
    ("Step i (h.at t) a (h.at (suc t))", "Step i (h.at t) a (h.at t)", "served"),
    ("h.at t ++ [ add ]", "h.at t ++ [ wake ]", "cloned"),
    ("project xs (suc s) ≡ M.propagate", "project xs s ≡ M.propagate", "publish"),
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
    subprocess.run(check, env=env, timeout=180, check=True)

    names = ["ManyIdentities." + name for name in THEOREMS]
    show = [arg for name in names for arg in ("--show", name)]
    replay = subprocess.run(
        [CORE, "--kernel", "both", "--allow-native-ext", "nat,char,string", *LIMITS, *show, cache],
        env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
    if replay.returncode:
        print(replay.stdout[-1500:])
        replay.check_returncode()
    lines = replay.stdout.splitlines()
    kernels = [line for line in lines if line.startswith("kernel:")]
    if kernels != ["kernel: new", "kernel: proved"] or lines[-1] != "passed":
        raise RuntimeError("Incomplete kernel replay")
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

    path = src / "Lib.antt"
    body = path.read_text()
    for old, new, goal in CASES:
        if body.count(old) != 1:
            raise ValueError(f"Control needs updating for {old}")
        path.write_text(body.replace(old, new))
        result = subprocess.run(check, env=env, timeout=180, capture_output=True, text=True)
        errors = result.stdout + result.stderr
        match = re.search(r"(TacticRefused|TypeMismatch|NoProofFound): .*?in `" + goal + r"`", errors)
        if result.returncode != 1 or not match:
            raise RuntimeError(f"Expected rejection in {goal}\n{errors[:2500]}")
        print("PASS rejected", old, "→", new, "|", match.group())
    print(f"PASS {len(names)} axiom-free kernel reports and {len(CASES)} rejected changes")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="many-identities-") as work:
        test(Path(work))
