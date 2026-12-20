#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Assemble, certify and run one closed mapping example. Does not accept user-supplied proof scripts."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import runpy
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
CERT = runpy.run_path(str(HERE.parents[1] / "rattle-cert"))
TOOLS = CERT["TOOLS"]
LIMITS = ["--step-limit", "4000000000", "--memory-limit", "12GiB", "-j", "4"]
PROOFS = ["RattleArmLinuxProof.Heap.verified", "RattleArmLinuxProof.Heap.safe",
          "HeapArm.Platform.positive", "HeapArm.Platform.negative",
          "HeapArm.Certificate.compiled", "HeapArm.Certificate.success",
          "HeapArm.Certificate.refusal", "HeapImage.exact", "HeapImage.compiled"]


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


def source(elf):
    return """-- Generated ELF bytes. The input MIR is RattleArmLinuxProof.Heap.defs.
from Prim.Native.Nat use ℕ
from std.List use List, [], ◌∷◌
from std.Path use refl, subst, ◌≡◌
use HeapArm.Certificate as C
abbrev pub file : List ℕ
file = [ """ + ", ".join(map(str, elf)) + """ ]
pub exact : C.image ≡ file
exact = refl
pub compiled : C.IsCompiledFrom file
compiled = subst C.IsCompiledFrom exact C.compiled
"""


def certify(tmp, elf, negative):
    project = {"name": "HeapImage", "mounts": {"HeapArm": str(HERE),
        "std": str(HERE.parents[2] / "antt/lib")}, "native-extensions": ["nat", "char", "string"]}
    (tmp / "antt-project.json").write_text(json.dumps(project))
    src = tmp / "src"
    src.mkdir()
    path = src / "Lib.antt"
    path.write_text(source(elf))
    cache = tmp / "cache"
    env = dict(os.environ, ANTT_CACHE_DIR=str(cache))
    command = [TOOLS / "antt", "check", *LIMITS, src]
    subprocess.run(command, check=True, env=env, timeout=300)
    show = [opt for name in PROOFS for opt in ("--show", name)]
    listing = tmp / "listing"
    with listing.open("wb") as out:
        subprocess.run([TOOLS / "antt-core", "--kernel", "both", "--allow-native-ext",
                        "nat,char,string", "--allow-axioms", "Prim.Axiom.ac,Prim.Axiom.lem", *LIMITS, *show, cache], env=env,
                       stdout=out, check=True, timeout=300)
    kernels, shown, prev = [], [], ""
    with listing.open() as f:
        for line in f:
            line = line.strip()
            if line.startswith(("kernel:", "checked:", "native extensions enabled:", "passed")):
                print(line)
            if line.startswith("kernel:"):
                kernels.append(line)
            if line.startswith("-- it rests on "):
                name = prev.split('"')[1]
                if name == "HeapImage.compiled":
                    require(prev == '"HeapImage.compiled" : "HeapArm.Certificate.IsCompiledFrom" "HeapImage.file"',
                            "wrong image theorem " + prev)
                require(line.endswith("; axioms: none"), f"axiom dependencies for {name}")
                print(prev, line, sep="\n")
                shown.append(name)
            prev = line
    require(kernels == ["kernel: new", "kernel: proved"] and prev == "passed" and shown == PROOFS,
            f"incomplete replay {kernels} {shown}")
    if negative:
        for i, what in [(68, "ELF permissions"), (176+4*6, "mmap number"),
                        (176+4*8, "branch target"), (176+4*9, "stored byte")]:
            wrong = bytearray(elf)
            wrong[i] ^= 2 if i == 68 else 32
            path.write_text(source(wrong))
            r = subprocess.run(command, env=env, text=True, capture_output=True, timeout=120)
            require(r.returncode and "TypeMismatch" in r.stderr + r.stdout
                    and "exact" in r.stderr + r.stdout, f"missing rejection for {what}")
            print("PASS rejected modified", what)
        path.write_text(source(elf))


def execute(elf):
    # Execute the same immutable bytes accepted by both kernels.
    fd = os.memfd_create("rattle-heap", os.MFD_ALLOW_SEALING | os.MFD_CLOEXEC)
    try:
        require(os.write(fd, elf) == len(elf), "short ELF write")
        os.fchmod(fd, 0o500)
        fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW |
                    fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL)
        require(os.pread(fd, len(elf) + 1, 0) == elf, "different executable")
        for denied in (False, True):
            cmd = ["strace", "-qq", "-e", "trace=mmap,exit"]
            if denied:
                cmd += ["-e", "inject=mmap:error=ENOMEM:when=1"]
            r = subprocess.run(cmd + [f"/proc/self/fd/{fd}"], pass_fds=[fd], text=True,
                               capture_output=True, timeout=10)
            print(r.stderr.strip())
            status = 1 if denied else 7
            require(r.returncode == status and r.stderr.count("mmap(") == 1
                    and "mmap(NULL, 4096, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANONYMOUS, -1, 0)" in r.stderr
                    and ("INJECTED" in r.stderr) == denied
                    and ("ENOMEM" in r.stderr if denied else re.search(r"= 0x[0-9a-f]+", r.stderr))
                    and f"exit({status})" in r.stderr, f"unexpected native status {r.returncode}")
            print("PASS native", "injected refusal" if denied else "allocation", "exit", status)
    finally:
        os.close(fd)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--save", type=Path, help="new directory for the image and witness")
    ap.add_argument("--negative", action="store_true")
    args = ap.parse_args()
    require((platform.system(), platform.machine(), os.sysconf("SC_PAGE_SIZE")) ==
            ("Linux", "aarch64", 4096), "requires native ARM64 Linux, 4 KiB pages")
    os.umask(0o077)
    os.nice(10)
    for name in ("antt", "antt-core"):
        CERT["DRIVER"]["native_elf"](TOOLS / name)
    with tempfile.TemporaryDirectory(prefix="rattle-heap-proof-") as tmp:
        work = Path(tmp)
        elf = CERT["assemble"](work, (HERE / "map.s").read_text())
        print("Heap.defs on", platform.node(), len(elf), "ELF bytes, SHA256", hashlib.sha256(elf).hexdigest())
        certify(work, elf, args.negative)
        execute(elf)
        if args.save:
            args.save.mkdir()
            (args.save / "Proof.antt").write_text(source(elf))
            (args.save / "program").write_bytes(elf)
        print("PASS ARM64 IsCompiledFrom for Heap.defs with mmap success and refusal")


if __name__ == "__main__":
    main()
