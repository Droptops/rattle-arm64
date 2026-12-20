#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the glibc AArch64 path behavioral refinement proofs."""
import hashlib
import struct
import re
import resource
import extract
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
PROOFS = ["GlibcJoin." + name for name in (
    "Loop.entered", "Loop.initial_log", "Loop.retrying", "Loop.repeated",
    "Loop.fast", "Loop.discarded", "Loop.returns", "Loop.joined", "Loop.joined_null",
    "Create.request", "Create.success", "Create.parent_back", "Create.starts",
    "Create.child_run", "Create.job_exit", "Create.layout", "Create.registration",
     "Shared.waiting", "Shared.published", "Shared.joins", "Shared.job_completed", "Shared.job",
    "null_join", "job", "checked",
)]


def check_tool(path):
    with path.open("rb") as tool:
        header = tool.read(20)
    if header[:6] != b"\x7fELF\x02\x01" or header[18:20] != b"\xb7\x00":
        raise RuntimeError(f"Expected little-endian AArch64 ELF64 at {path}")


def replay(work):
    cache = work / "cache"
    project = work / "project"
    extract.generate_project(project)
    image = (project / "src/Image.antt").read_bytes()
    print("SHA256", hashlib.sha256(image).hexdigest(), "generated Image.antt")
    print("selected executable words", sum((b-a)//4 for a,b in extract.RANGES))
    env = dict(os.environ, ANTT_CACHE_DIR=str(cache))
    subprocess.run([ANTT, "check", *LIMITS, project / "src"], env=env, check=True, timeout=360)
    show = [arg for name in PROOFS for arg in ("--show", name)]
    log = work / "kernels.log"
    with log.open("wb") as out:
        result = subprocess.run([CORE, "--kernel", "both", "--allow-native-ext", "nat",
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
    print(f"PASS {len(names)} glibc AArch64 path results checked by both kernels, no theorem axioms")


def controls(work):
    # These intentionally bypass pinning on isolated bytearray copies.
    # The proof itself must notice instruction changes even after the
    # provenance checks. Never write to or execute a modified binary.
    for name, pc, original, broken, declaration in [
        ("lose-acquire", 0x871b8, 0x88dffea1, 0xb94002a1, "initial_log"),
        ("wrong-futex", 0x81cf8, 0xd2800c48, 0xd2800c68, "entered"),
        ("no-unlock", 0x140960, 0xb8608020, 0xd503201f, "fast"),
        ("lose-child-cleartid", 0x852f8, 0xf2a007a4, 0xf2a003a4, "request"),
        ("lose-result", 0x855d8, 0xf9021420, 0xd503201f, "stored"),
        ("lose-rseq", 0x857d4, 0xd28024a8, 0xd2800c68, "child_run"),
        ("exit-group", 0x85714, 0xd2800ba8, 0xd2800bc8, "exit"),
    ]:
        project = work / name
        shutil.copytree(work / "project", project)
        changed = bytearray(extract.LIB.read_bytes())
        extract.require(struct.unpack_from("<I", changed, pc)[0] == original, name)
        struct.pack_into("<I", changed, pc, broken)
        extract.generate(changed, project / "src/Image.antt")
        result = subprocess.run([ANTT, "check", *LIMITS, project / "src"],
                                env=dict(os.environ, ANTT_CACHE_DIR=str(work / "cache")),
                                capture_output=True, text=True, timeout=360)
        why = result.stdout + result.stderr
        if result.returncode == 0 or f"in `{declaration}`" not in why:
            raise RuntimeError(f"Unexpected control {name}\n{why[:1800]}")
        print(f"PASS rejected {name} in {declaration}")


def probe(work):
    binary = work / "probe"
    trace = work / "syscalls"
    subprocess.run(["gcc", "-O2", "-Wall", "-Wextra", "-Werror", "-pthread", "-o", binary,
                    HERE / "probe.c", "-ldl"], check=True, timeout=30)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    run = subprocess.run(["strace", "-f", "-qq", "-e", "trace=clone3,rseq,set_robust_list,futex,madvise,exit,exit_group",
                          "-o", trace, binary], check=True, text=True, capture_output=True,
                         timeout=15)
    events = trace.read_text()
    print(run.stdout, events, sep="", end="")
    dsos = re.findall(r"dso=(\S+)", run.stdout)
    extract.require(len(dsos) == 2 and all(Path(d).samefile(extract.LIB) for d in dsos),
                    "probe resolved another DSO")
    joins = re.findall(r"joined discard=([01]) rc=0 tid=(\d+) word=(0x[\da-f]+)", run.stdout)
    extract.require([j[0] for j in joins] == ["0", "1"], "missing result or NULL slot")
    flags = ("CLONE_VM|CLONE_FS|CLONE_FILES|CLONE_SIGHAND|CLONE_THREAD|CLONE_SYSVSEM|"
             "CLONE_SETTLS|CLONE_PARENT_SETTID|CLONE_CHILD_CLEARTID")
    for _, tid, word in joins:
        pd = int(word, 16) - 208
        stack = pd - 0x80f1a0
        args = (f"flags={flags}, child_tid={word}, parent_tid={word}, exit_signal=0, "
                f"stack={stack:#x}, stack_size=0x80ea60, tls={pd+0x740:#x}")
        extract.require(args in events and f"parent_tid=[{tid}]" in events, "clone arguments")
        extract.require(f"rseq({pd+0x720:#x}, 0x20, 0, 0xd428bc00" in events, "rseq setup")
        extract.require(f"set_robust_list({pd+224:#x}, 24" in events, "robust list setup")
        extract.require(f"futex({word}, FUTEX_WAIT_BITSET|FUTEX_CLOCK_REALTIME, {tid}, "
                        "NULL, FUTEX_BITSET_MATCH_ANY" in events, "wrong join wait")
        extract.require(re.search(rf"(?m)^{tid}\s+madvise\({stack:#x}, 8314880, MADV_DONTNEED\)", events)
                        and re.search(rf"(?m)^{tid}\s+exit\(0\)", events), "worker retirement")
    print("PASS native process, both pthread_join result modes, clone3, rseq, robust list, futex and retirement")


def main():
    if (platform.system(), platform.machine()) != ("Linux", "aarch64"):
        raise RuntimeError("Requires a native AArch64 Linux host")
    os.nice(10)
    for path in (ANTT, CORE):
        check_tool(path)
    for path in sorted((HERE / "src").glob("*.antt")) + [HERE / "extract.py", HERE / "probe.c", HERE / "check.py"]:
        print(hashlib.sha256(path.read_bytes()).hexdigest(), path.relative_to(HERE))
    with tempfile.TemporaryDirectory(prefix="glibc-join-") as work:
        replay(Path(work))
        controls(Path(work))
        probe(Path(work))


if __name__ == "__main__":
    main()
