#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check universal block lemmas, then perturb each fetched instruction in isolation.

Only assemble the input, never launch a writer or execute a mutated image.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import struct
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ARM = HERE.parents[1]
BUILD = ARM.parents[1] / "target/release"
ASSEMBLE = runpy.run_path(str(ARM / "rattle-cert"))["assemble"]
COUNTS = (1, 2, 255, 256, 65535, 65536, 0x80000000, 0xffffffff)
FLAGS = ["-j", "3", "--step-limit", "50000000"]


def require(test, why):
    if not test:
        raise RuntimeError(why)


def compare(work):
    text = (HERE.parent / "native/count.s").read_text()
    require(text.count("WRITERS") == 1, "writer literal template")
    previous = None
    declarations = []
    for n in COUNTS:
        image = ASSEMBLE(work, text.replace("WRITERS", str(n)))
        words = struct.unpack("<47I", image[176:])
        require(words[-1] == n and (previous is None or previous == words[:-1]), "word mismatch")
        previous = words[:-1]
        exact = "[ " + ", ".join(hex(w) for w in words) + " ]"
        declarations.append(f"pub same{n} : code {n} ≡ {exact}\nsame{n} = refl\n")
        print(n, "assembled ELF SHA256", hashlib.sha256(image).hexdigest())
    return "\n".join(declarations)


def test(work):
    project = json.loads((HERE / "antt-project.json").read_text())
    project["mounts"] = {k: str((HERE / d).resolve()) for k, d in project["mounts"].items()}
    (work / "antt-project.json").write_text(json.dumps(project))
    src = work / "src"
    src.mkdir()
    text = (HERE / "src/Lib.antt").read_text()
    module = src / "Lib.antt"
    module.write_text(text + "\n" + compare(work))
    cache = work / "cache"
    env = dict(os.environ, ANTT_CACHE_DIR=str(cache))
    check = [BUILD / "antt", "check", *FLAGS, src]
    subprocess.run(check, env=env, timeout=120, check=True)
    report = subprocess.run([BUILD / "antt-core", "--kernel", "both", "--allow-native-ext", "nat",
                             *FLAGS, "--show", "ManyBlocks.checked", cache], env=env,
                            timeout=120, check=True, text=True, capture_output=True)
    lines = report.stdout.splitlines()
    selected = [l for l in lines if l.startswith(("kernel:", "passed", "checked:",
                                                   '"ManyBlocks.checked" :', "-- it rests on "))]
    require([l for l in selected if l.startswith("kernel:")] == ["kernel: new", "kernel: proved"]
            and selected[-1] == "passed" and selected[-2].endswith("axioms: none")
            and selected[-3].startswith('"ManyBlocks.checked" :'), selected)
    print(*selected, sep="\n")
    print(f"PASS {len(COUNTS)} independent assemblies agree with code n")

    start = text.index("code n = [")
    end = text.index(" ]", start)
    positions = list(re.finditer(r"0x[0-9a-f]{8}", text[start:end]))
    require(len(positions) == 46 and text[end - 1] == "n", "code list layout changed")
    controls = [(f"pc={i}", start + m.start(), start + m.end(),
                 f"0x{int(m.group(), 16) ^ 32:08x}") for i, m in enumerate(positions)]
    controls.append(("literal", end - 1, end, "suc n"))
    for label, a, b, mutation in controls:
        # Exclude the concrete comparisons so only the universal checks can reject.
        module.write_text(text[:a] + mutation + text[b:])
        result = subprocess.run(check, text=True, env=env, capture_output=True, timeout=120)
        log = result.stdout + result.stderr
        match = re.search(r"(?:TypeMismatch|BoundaryMismatch): in [^:]+:", log)
        require(result.returncode == 1 and match, f"{label} expected proof rejection, got {log[:800]}")
        print("PASS rejected", label, text[a:b], "->", mutation, match.group())
    print("PASS 46 instruction mutations and changed literal rejected by universal block proofs")


if __name__ == "__main__":
    os.umask(0o077)
    os.nice(10)
    with tempfile.TemporaryDirectory(prefix="manyblocks-") as folder:
        test(Path(folder))
