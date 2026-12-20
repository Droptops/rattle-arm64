#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the one-word projection with an empty cache and check proof sensitivity."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[3] / "target/release"
FLAGS = ["-j", "3", "--step-limit", "50000000"]
ROOTS = [
    "Relations.project", "Cat.no_intervening", "Cat.predecessor", "Cat.origin",
    "Cat.monotone", "Cat.contents", "Cat.no_wrap", "Controls.witness",
    "Controls.stale_jump", "Controls.excludes_self", "Controls.excludes_future",
    "Controls.excludes_lost", "Controls.excludes_regression", "Controls.excludes_wrap",
    "advance_to", "derive", "from_fragment",
]
CHANGES = [
    ("Relations", "reverse co", "(v < w) × (w ≤ g.writers)", "(w < v) × (w ≤ g.writers)"),
    ("Relations", "reverse po", "(i < j) × (j < g.loads)", "(j < i) × (j < g.loads)"),
    ("Relations", "shorten fr", "rf g v r × co g v w", "rf g v r × co g (suc v) w"),
    ("Relations", "weaken atomic", "same g r k × co g k w × (writer g k ≡ writer g w)",
     "same g r w × co g k w × (writer g k ≡ writer g k)"),
    ("Relations", "merge worker IDs", "suc (suc (g.owner (suc i)))", "2"),
    ("Relations", "reverse hazard", "→ OB g (event a) (C.write w)",
     "→ OB g (C.write w) (event a)"),
    ("Relations", "reverse aob", "rmw g r w → OB g (event r) (C.write w)",
     "rmw g r w → OB g (C.write w) (event r)"),
    ("Relations", "allow self", "→ rf g w r → ⊥", "→ rf g (suc w) r → ⊥"),
    ("Cat", "two per update", "(old g i + 1) % width", "(old g i + 2) % width"),
    ("Cat", "allow wrap", "pub small : n < width", "pub small : n ≤ width"),
    ("Lib", "skip publication", "      → M.step n O.success (waiting n p) (M.issue M.publish)",
     "      → M.step n O.success (waiting n p) (M.issue M.wake)"),
    ("Lib", "wrong write source", "2 (C.old g p.word)", "2 (C.old g (suc p.word))"),
    ("Lib", "stale parent reset", "(C.seen g i)\n        ≡ A.acquire",
     "0\n        ≡ A.acquire"),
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
    cmd = [TOOLS / "antt", "check", *FLAGS, src]
    subprocess.run(cmd, env=env, timeout=120, check=True)
    roots = ["ManyCoherence." + name for name in ROOTS]
    show = [arg for root in roots for arg in ("--show", root)]
    replay = subprocess.run([TOOLS / "antt-core", "--kernel", "both", *FLAGS,
                             "--allow-native-ext", "nat,char,string", *show, cache],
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
        print("PASS rejected", label, failure.group()[:150])
    print("PASS", len(CHANGES), "negative controls")


if __name__ == "__main__":
    os.umask(0o077)
    os.nice(10)
    with tempfile.TemporaryDirectory(prefix="manycoherence-") as folder:
        check(Path(folder))
