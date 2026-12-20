#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fresh native replay of ARM Linux model theorems, including host specialization."""
import hashlib
import json
import os
from pathlib import Path
import platform
import runpy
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
    "RattleArmLinuxProof.Memory.verified",
    "RattleArmLinuxProof.Memory.moved",
    "RattleArmLinuxProof.Memory.refused",
    "RattleArmLinuxProof.Link.has_exit",
    "RattleArmLinuxProof.Calls.verified",
    "RattleArmLinuxProof.Calls.exits",
    "RattleArmLinuxProof.Calls.valid_echo",
    "RattleArmLinuxProof.Calls.exchanges",
    "RattleArmLinuxProof.Calls.echoed",
    "RattleArmLinuxProof.Threads.typed",
    "RattleArmLinuxProof.Threads.waits_first",
    "RattleArmLinuxProof.Threads.signals_first",
    "RattleArmLinuxProof.Threads.typed_silent",
    "RattleArmLinuxProof.Threads.lost_wake",
    "RattleArmLinuxProof.Threads.typed_races",
    "RattleArmLinuxProof.Threads.data_race",
    "RattleArmLinuxProof.Counter.counts_to_two",
    "RattleArmLinuxProof.Counter.it_runs",
    "RattleArmLinuxProof.Joining.joins_one",
    "RattleArmLinuxProof.Joining.joins_two",
    "RattleArmLinuxProof.Joining.one_runs",
    "RattleArmLinuxProof.Joining.two_run",
    "RattleArmLinuxProof.Heap.verified",
    "RattleArmLinuxProof.Heap.safe",
    "RattleArmLinuxProof.Heap.moved",
    "RattleArmLinuxProof.Heap.refused",
    "RattleArmLinuxCopy.available",
    "RattleArmLinuxCopy.copies",
    "RattleArmLinuxCopy.copied",
]


def check_tool(path):
    with path.open("rb") as tool:
        header = tool.read(20)
    if header[:6] != b"\x7fELF\x02\x01" or header[18:20] != b"\xb7\x00":
        raise RuntimeError(f"Expected little-endian AArch64 ELF64 at {path}")


def close_host(work):
    host = runpy.run_path(str(HERE.parent / "host/check.py"))["generate"](work / "host")
    project = work / "copy"
    (project / "src").mkdir(parents=True)
    manifest = json.loads((HERE / "antt-project.json").read_text())
    mounts = {k: str((HERE / v).resolve(strict=True)) for k, v in manifest["mounts"].items()}
    mounts.update(RattleArmLinuxProof=str(HERE), RattleArmLinuxHost=str(host))
    manifest.update(name="RattleArmLinuxCopy", mounts=mounts)
    (project / "antt-project.json").write_text(json.dumps(manifest, indent=2) + "\n")
    shutil.copyfile(HERE / "Close.antt", project / "src/Lib.antt")
    return project


def replay(work):
    cache = work / "cache"
    env = dict(os.environ, ANTT_CACHE_DIR=str(cache))
    for project in (HERE, close_host(work)):
        subprocess.run([ANTT, "check", *LIMITS, project / "src"], env=env, check=True, timeout=360)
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
    print(f"PASS {len(names)} ARM Linux model results checked by both kernels, no theorem axioms")


def main():
    if (platform.system(), platform.machine()) != ("Linux", "aarch64"):
        raise RuntimeError("Requires a native AArch64 Linux host")
    os.nice(10)
    for path in (ANTT, CORE):
        check_tool(path)
    for path in [HERE / "Close.antt", *sorted((HERE / "src").glob("*.antt"))]:
        print(hashlib.sha256(path.read_bytes()).hexdigest(), path.relative_to(HERE))
    with tempfile.TemporaryDirectory(prefix="rattle-linux-proof-") as work:
        replay(Path(work))


if __name__ == "__main__":
    main()
