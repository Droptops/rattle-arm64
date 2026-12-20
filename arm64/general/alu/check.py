#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the u64 ALU proof and reject altered copies of the actual compiler emitter."""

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
LIMITS = ["--step-limit", "10000000000", "--memory-limit", "9GiB", "-j", "3"]
NAMES = [
    "Branch.emitted", "Branch.decoded", "Execute.taken", "Execute.tested",
    "Arithmetic.add", "Arithmetic.sub", "Product.mul", "Product.div", "Product.rem",
    "Shift.left", "Shift.right", "Logical.and_op", "Logical.or_op", "Logical.xor_op",
    "Logical.eq", "Logical.ne", "Logical.lt", "Logical.le", "Logical.gt", "Logical.ge", "Branch.legal", "correct", "supported", "checked",
]
# Each edit changes a unique word or guard in the actual Lower.binary emitter.
EDITS = [
    ("0xab0a0129", "0xab0b0129", "add"),
    ("0x54000003", "0x54000002", "sub"),
    ("0xb500000b", "0xb400000b", "mul"),
    ("0xaa0b03e9", "0xaa0a03e9", "div"),
    ("0x9b0aa569", "0x9b0aa969", "rem"),
    ("0x9aca2129", "0x9aca2529", "left"),
    ("0x9aca2529", "0x9aca2129", "right"),
    ("0x8a0a0129", "0xaa0a0129", "and_op"),
    ("0xaa0a0129", "0xca0a0129", "or_op"),
    ("0xca0a0129", "0x8a0a0129", "xor_op"),
    ("0x9a9f17e9", "0x9a9f07e9", "eq"),
    ("0x9a9f07e9", "0x9a9f17e9", "ne"),
    ("0x9a9f27e9", "0x9a9f87e9", "lt"),
    ("0x9a9f87e9", "0x9a9f27e9", "le"),
    ("0x9a9f97e9", "0x9a9f37e9", "gt"),
    ("0x9a9f37e9", "0x9a9f97e9", "ge"),
]


def copy_project(src, dest):
    cfg = json.loads((src / "antt-project.json").read_text())
    cfg["mounts"] = {k: str((src / v).resolve()) for k, v in cfg["mounts"].items()}
    dest.mkdir()
    shutil.copytree(src / "src", dest / "src")
    return cfg


def check(work):
    compiler, proof = work / "compiler", work / "alu"
    emitter = copy_project(HERE.parent / "compiler", compiler)
    alu = copy_project(HERE, proof)
    alu["mounts"]["ArmTranslation"] = str(compiler)
    (compiler / "antt-project.json").write_text(json.dumps(emitter))
    (proof / "antt-project.json").write_text(json.dumps(alu))
    cache = work / "checked"
    env = dict(os.environ, ANTT_CACHE_DIR=str(cache))
    cmd = [ANTT, "check", *LIMITS, proof / "src"]
    subprocess.run(cmd, env=env, check=True, timeout=180)
    roots = ["ArmALU." + name for name in NAMES]
    show = [opt for name in roots for opt in ("--show", name)]
    replay = subprocess.run(
        [CORE, "--kernel", "both", "--allow-native-ext", "nat,char,string", *LIMITS, *show, cache],
        env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
    if replay.returncode:
        print(replay.stdout[-2500:])
        replay.check_returncode()
    lines = replay.stdout.splitlines()
    kernels = [line for line in lines if line.startswith("kernel:")]
    checked = []
    for i, line in enumerate(lines):
        if line.startswith(("kernel:", "checked:", "passed")):
            print(line)
        if line.startswith("-- it rests on "):
            if not line.endswith("axioms: none"):
                raise RuntimeError(line)
            print(lines[i - 1], line, sep="\n")
            checked.append(lines[i - 1].split('"')[1])
    if checked != roots or kernels != ["kernel: new", "kernel: proved"] or lines[-1] != "passed":
        raise RuntimeError(f"Incomplete replay {checked} {kernels}")
    path = compiler / "src/Lower.antt"
    original = path.read_text()
    for old, new, goal in EDITS:
        if original.count(old) != 1 or new == old:
            raise ValueError("Update the control for " + old)
        path.write_text(original.replace(old, new))
        result = subprocess.run(cmd, env=env, text=True, capture_output=True, timeout=180)
        errors = result.stdout + result.stderr
        match = re.search(r"TypeMismatch: .*?in `" + goal + r"`", errors)
        if result.returncode != 1 or not match:
            raise RuntimeError(f"Expected rejection in {goal}\n{errors[:1700]}")
        print(f"PASS Lower.binary {old} -> {new} rejected by TypeMismatch in {goal}")
    print(f"PASS {len(roots)} axiom-free kernel reports and {len(EDITS)} rejected emitter changes")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="rattle-alu-") as tmp:
        check(Path(tmp))
