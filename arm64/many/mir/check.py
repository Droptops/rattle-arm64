#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fresh native replay of a parent with arbitrarily many competing children in ARM64 Rattle MIR."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[3] / "target/release"
ANTT = Path(os.getenv("ANTT", TOOLS / "antt")).resolve()
CORE = Path(os.getenv("ANTT_CORE", TOOLS / "antt-core")).resolve()
LIMITS = ["--step-limit", "10000000000", "--memory-limit", "12GiB",
          "--process-memory", "20GiB", "-j", "4"]
PROOFS = [
    "RattleManyMir.Guarantee.adequate_at",
    "RattleManyMir.Verified.typed_at",
    "RattleManyMir.Verified.same_at",
    "RattleManyMir.Verified.correct_at",
    "RattleManyMir.Verified.verified_at",
    "RattleManyMir.Verified.safe_at",
    "RattleManyMir.Verified.never_faults",
    "RattleManyMir.Verified.never_panics",
    "RattleManyMir.Verified.never_zero",
    "RattleManyMir.Spawns.add",
    "RattleManyMir.Spawns.build",
    "RattleManyMir.Spawns.complete",
    "RattleManyMir.map_refusal",
    "RattleManyMir.spawn_refusal",
    "RattleManyMir.success",
    "RattleManyMir.mapped",
    "RattleManyMir.denied",
    "RattleManyMir.refused",
    "RattleManyMir.denied_late",
    "RattleManyMir.retry",
    "RattleManyMir.competing",
    "RattleManyMir.early",
]


def check_tool(path):
    with path.open("rb") as tool:
        header = tool.read(20)
    if header[:6] != b"\x7fELF\x02\x01" or header[18:20] != b"\xb7\x00":
        raise RuntimeError(f"Expected little-endian AArch64 ELF64 at {path}")


def replay(work):
    cache = work / "cache"
    env = dict(os.environ, ANTT_CACHE_DIR=str(cache))
    subprocess.run([ANTT, "check", *LIMITS, HERE / "src"], env=env, check=True, timeout=360)
    show = [arg for name in PROOFS for arg in ("--show", name)]
    log = work / "kernels.log"
    with log.open("wb") as out:
        result = subprocess.run([CORE, "--kernel", "both", "--allow-native-ext", "nat,char,string",
                                 "--allow-axioms", "Prim.Axiom.ac,Prim.Axiom.lem", *LIMITS, *show, cache],
                                env=env, stdout=out, timeout=360)
    if result.returncode:
        with log.open("rb") as out:
            out.seek(max(0, log.stat().st_size - 2500))
            print(out.read().decode("utf-8", "replace"))
        result.check_returncode()
    kernels, names = [], []
    previous = ""
    with log.open(encoding="utf-8") as lines:
        for line in lines:
            line = line.rstrip()
            if line.startswith(("kernel:", "checked:", "passed")):
                print(line)
            if line.startswith("kernel:"):
                kernels.append(line)
            if line.startswith("-- it rests on "):
                if not line.endswith("; axioms: none"):
                    raise RuntimeError(f"Unexpected axiom dependency\n{previous}\n{line}")
                print(previous, line, sep="\n")
                names.append(previous.split('"')[1])
            previous = line
    if kernels != ["kernel: new", "kernel: proved"] or previous != "passed" or names != PROOFS:
        raise RuntimeError(f"Incomplete replay {kernels} {names} {previous}")
    print(f"PASS {len(names)} ARM64 thread results checked by both kernels, no theorem axioms")


def controls(work):
    # Edit only temporary copies. The checks must reject the altered
    # promise, guard, store, return, refusal and impossible spawn index.
    for name, file, before, after, declaration in [
        ("lie", "Lib.antt", "returned (a_byte 42)", "returned (a_byte 43)", "mapped"),
        ("wrong-guard", "Program.antt", "arm [ 42 ]", "arm [ 0 ]", "mapped"),
        ("wrong-return", "Program.antt", "constant (int u8) 42", "constant (int u8) 0", "main_meets"),
        ("wrong-store", "Program.antt", "constant (int u32) 42", "constant (int u32) 0", "child_meets"),
        ("wrong-denial", "Program.antt", "constant (int u8) 2", "constant (int u8) 3", "main_meets"),
        ("past-last", "Lib.antt", "denied_steps 2 1", "denied_steps 2 2", "denied_late"),
    ]:
        project = work / name
        shutil.copytree(HERE / "src", project / "src")
        target = project / "src" / file
        old = target.read_text()
        if before not in old:
            raise RuntimeError(f"Missing control target {before}")
        target.write_text(old.replace(before, after, 1))
        manifest = json.loads((HERE / "antt-project.json").read_text())
        manifest["mounts"] = {k: str((HERE / v).resolve(strict=True))
                              for k, v in manifest["mounts"].items()}
        (project / "antt-project.json").write_text(json.dumps(manifest) + "\n")
        result = subprocess.run([ANTT, "check", *LIMITS, project / "src"],
                                env=dict(os.environ, ANTT_CACHE_DIR=str(work / "cache")),
                                capture_output=True, text=True, timeout=360)
        why = result.stdout + result.stderr
        if result.returncode == 0 or f"in `{declaration}`" not in why:
            raise RuntimeError(f"Unexpected control {name}\n{why[:1800]}")
        print(f"PASS rejected {name} in {declaration}")


def main():
    if (platform.system(), platform.machine()) != ("Linux", "aarch64"):
        raise RuntimeError("Requires a native AArch64 Linux host")
    os.nice(10)
    for path in (ANTT, CORE):
        check_tool(path)
    for path in sorted((HERE / "src").glob("*.antt")):
        print(hashlib.sha256(path.read_bytes()).hexdigest(), path.relative_to(HERE))
    with tempfile.TemporaryDirectory(prefix="rattle-many-mir-") as work:
        replay(Path(work))
        controls(Path(work))


if __name__ == "__main__":
    main()
