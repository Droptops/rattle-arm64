#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the general memory projection with an empty cache and check proof sensitivity."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def tool(name):
    override = os.getenv(name.upper().replace("-", "_"))
    if override:
        return override
    for root in (HERE.parents[2], HERE.parents[3]):
        path = root / "target/release" / name
        if path.is_file():
            return str(path)
    return shutil.which(name) or name


ANTT, CORE = tool("antt"), tool("antt-core")
FLAGS = ["-j", "3", "--step-limit", "50000000"]
ROOTS = [
    "Relations.covers", "Relations.barriers", "Order.increase", "Order.total",
    "Laws.no_gap", "Laws.immediate", "Laws.visible", "Laws.handoff", "Laws.message",
    "Laws.follows", "Laws.relay", "Laws.delivered", "linearize", "strong", "fenced",
    "Witness.allowed", "cyclic", "Example.allowed", "Example.uncovered", "non_serial",
]
CHANGES = [
    ("Relations", "reverse po", "Int p i j × (i < j)", "Int p i j × (j < i)"),
    ("Relations", "reverse co", "(p.rank i < p.rank j)", "(p.rank j < p.rank i)"),
    ("Relations", "break fr", "Co p (p.src i) j", "Co p i j"),
    ("Relations", "weaken atomic", "Int p i k × Co p k i × Int p k i",
     "Int p i i × Co p k i × Int p i i"),
    ("Relations", "drop self check", "→ i ≤ p.src i → ⊥", "→ i < p.src i → ⊥"),
    ("Relations", "reverse aob", "→ ob (R i) (W i) ≡ true", "→ ob (W i) (R i) ≡ true"),
    ("Relations", "reverse rfe", "→ ob (W (p.src i)) (R i) ≡ true", "→ ob (R i) (W (p.src i)) ≡ true"),
    ("Relations", "reverse fre", "→ ob (R i) (W j) ≡ true", "→ ob (W j) (R i) ≡ true"),
    ("Relations", "reverse bob", "Guard p x y → ob x y ≡ true", "Guard p x y → ob y x ≡ true"),
    ("Relations", "RCpc in place of RCsc", "p.release i ≡ true → p.acquire j ≡ true",
     "p.release i ≡ true → p.rcpc j ≡ true"),
    ("Order", "reverse height", "g.ob (rep p i) (rep p j))", "g.ob (rep p j) (rep p i))"),
    ("Order", "lose tie break", "(h i ≡ h j) × (i < j)", "(h i ≡ h j) × (i < i)"),
    ("Order", "split RMW", "rep p i = cond (p.writes i) (W i) (R i)", "rep p i = R i"),
    ("Lib", "wrong value", "p.observed i ≡ p.stored (p.src i)", "p.observed i ≡ p.stored i"),
    ("Lib", "future source", "→ Before h (p.src i) i", "→ Before h i (p.src i)"),
    ("Lib", "reverse latest", "(k ≡ p.src i) ⊎ Before h k (p.src i)",
     "(k ≡ p.src i) ⊎ Before h (p.src i) k"),
]


def require(valid, message):
    if not valid:
        raise RuntimeError(message)


def check(work):
    doc = json.loads((HERE / "antt-project.json").read_text())
    doc["mounts"] = {k: str((HERE / d).resolve()) for k, d in doc["mounts"].items()}
    (work / "antt-project.json").write_text(json.dumps(doc))
    src = work / "src"
    src.mkdir()
    for module in sorted((HERE / "src").glob("*.antt")):
        data = module.read_bytes()
        print(hashlib.sha256(data).hexdigest(), module.name)
        (src / module.name).write_bytes(data)
    cache = work / "cache"
    env = dict(os.environ, ANTT_CACHE_DIR=str(cache))
    cmd = [ANTT, "check", *FLAGS, src]
    subprocess.run(cmd, env=env, timeout=120, check=True)
    roots = ["GeneralMemory." + name for name in ROOTS]
    show = [arg for root in roots for arg in ("--show", root)]
    replay = subprocess.run([CORE, "--kernel", "both", *FLAGS,
                             "--allow-native-ext", "nat", *show, cache],
                            env=env, timeout=120, check=True, text=True, capture_output=True)
    lines = replay.stdout.splitlines()
    require([x for x in lines if x.startswith("kernel:")] == ["kernel: new", "kernel: proved"]
            and lines[-1] == "passed", "both kernels must finish")
    for line in lines:
        if line.startswith(("kernel:", "checked:", "native extensions enabled:")):
            print(line)
    for root in roots:
        pos = [i for i, line in enumerate(lines) if line.startswith(f'"{root}" :')]
        require(pos, "missing " + root)
        # A dependency of another root may also have a definition printed.
        index = pos[-1]
        require(lines[index + 1].startswith("-- it rests on ")
                and lines[index + 1].endswith("axioms: none"), "root audit failed " + root)
        print(lines[index], lines[index + 1], sep="\n")
    print("PASS both kernels and", len(roots), "roots without axioms")
    for module, label, original, replacement in CHANGES:
        path = src / (module + ".antt")
        text = path.read_text()
        require(text.count(original) == 1, "ambiguous control " + label)
        path.write_text(text.replace(original, replacement))
        result = subprocess.run(cmd, env=env, timeout=120, text=True, capture_output=True)
        path.write_text(text)
        log = result.stdout + result.stderr
        failure = re.search(r"(?:TypeMismatch|BoundaryMismatch|TacticRefused): [^\n]*", log)
        require(result.returncode == 1 and failure, f"{label} expected proof rejection {log[:1500]}")
        print("PASS rejected", label, failure.group()[:150].rstrip())
    print("PASS", len(CHANGES), "negative controls")


if __name__ == "__main__":
    os.umask(0o077)
    os.nice(10)
    with tempfile.TemporaryDirectory(prefix="general-memory-") as folder:
        check(Path(folder))
