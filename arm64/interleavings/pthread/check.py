#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay glibc AArch64 pthread instruction paths and timing proofs."""
import hashlib
import struct
import re
import resource
import sys
sys.dont_write_bytecode = True
import project as build
require = build.LIB['require']
LIB = build.LIB['LIB']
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
PROOFS = ["PthreadRace." + name for name in (
    "Environment.disjoint", "Worker.start", "Worker.retired", "Worker.private_writes",
    "Parent.starts", "Parent.already", "Parent.initial", "Parent.positive", "Parent.returned",
    "Parent.cleared", "Schedule.mismatch", "Schedule.queued", "Schedule.prefix",
    "Schedule.every", "Schedule.total", "Schedule.races", "Schedule.no_lost_wake",
    "Clone.prefer_clone3", "Clone.enosys", "Clone.cached", "Clone.launched", "Clone.child",
    "Clone.again", "Clone.oom", "Clone.fallback_failure", "Errors.no_such_thread",
    "Errors.null", "Errors.detached", "Errors.deadlock", "Errors.cycle", "Errors.timeout",
    "Errors.overflow", "Errors.fatal", "instance_at", "worker_first", "delivered", "checked",
)]


def check_tool(path):
    with path.open("rb") as tool:
        header = tool.read(20)
    if header[:6] != b"\x7fELF\x02\x01" or header[18:20] != b"\xb7\x00":
        raise RuntimeError(f"Expected little-endian AArch64 ELF64 at {path}")


def replay(work):
    cache = work / "cache"
    project = work / "project"
    build.generate_project(project)
    image = (project / "glibc/src/Image.antt").read_bytes()
    print("SHA256", hashlib.sha256(image).hexdigest(), "generated Image.antt")
    print("SHA256", hashlib.sha256((project / "src/ExtraImage.antt").read_bytes()).hexdigest(),
          "generated ExtraImage.antt")
    print("selected executable words", sum((b-a)//4 for a,b in build.LIB["RANGES"] + build.EXTRA))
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
    for name, pc, original, broken, declaration in [
        ("legacy-call", 0xeb7f0, 0xd2801b88, 0xd2801ba8, "enosys"),
        ("oom-return", 0x862e8, 0x52800176, 0x52800196, "oom"),
        ("deadlock-return", 0x87150, 0x52800474, 0x52800454, "deadlock"),
        ("detached-return", 0x871e4, 0x528002d4, 0x528002b4, "detached"),
        ("footprint", "Environment", " || eqb x (pd + 1052)", "", "private_writes"),
        ("tid", "Parent", "E.start (switch_tid c 12345)", "E.start (switch_tid c 0)", "asks"),
        ("lost-wake", "Schedule", "clock.compare i)) L.mismatch", "clock.compare i)) L.wake", "mismatch"),
    ]:
        project = work / name
        shutil.copytree(work / "project", project)
        if isinstance(pc, int):
            changed = bytearray(LIB.read_bytes())
            require(struct.unpack_from("<I", changed, pc)[0] == original, name)
            struct.pack_into("<I", changed, pc, broken)
            build.more(changed, project / "src/ExtraImage.antt")
        else:
            build.edit(project / f"src/{pc}.antt", original, broken)
        result = subprocess.run([ANTT, "check", *LIMITS, project / "src"],
                                env=dict(os.environ, ANTT_CACHE_DIR=str(work / "cache")),
                                capture_output=True, text=True, timeout=360)
        why = result.stdout + result.stderr
        if result.returncode == 0 or f"in `{declaration}`" not in why:
            raise RuntimeError(f"Unexpected control {name}\n{why[-2200:]}")
        print(f"PASS rejected {name} in {declaration}")


def probe(work):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    binary = work / "probe"
    subprocess.run(["gcc", "-O2", "-Wall", "-Wextra", "-Werror", "-pthread", "-o", binary,
                    HERE / "probe.c", "-ldl"], check=True, timeout=30)
    for mode, expect, injections in (
        ("self", 35, []), ("fast", 0, []), ("blocked", 0, []), ("race", 0, []),
        ("mismatch", 0, ["futex:delay_enter=140ms"]),
        ("spurious", 0, ["futex:retval=0"]), ("interrupt", 0, ["futex:error=EINTR"]),
        ("timeout", 110, ["futex:error=ETIMEDOUT"]), ("overflow", 75, ["futex:error=EOVERFLOW"]),
        ("refused", 11, ["clone3:error=EAGAIN"]), ("refused", 11, ["clone3:error=ENOMEM"]),
        ("refused", 11, ["clone3:error=ENOSYS", "clone:error=EAGAIN"]),
        ("fallback", 0, ["clone3:error=ENOSYS"]),
    ):
        trace = work / "syscalls"
        extra = [arg for option in injections for arg in ("-e", "inject=" + option + ":when=1")]
        run = subprocess.run(["strace", "-f", "-qq", "-e", "trace=clone3,clone,futex,exit,exit_group",
                              *extra, "-o", trace, binary, mode, str(expect)], text=True,
                             capture_output=True, timeout=15)
        events = trace.read_text()
        print("Scenario", mode, injections)
        print(run.stdout, events, run.stderr, sep="", end="")
        run.check_returncode()
        dsos = re.findall(r"dso=(\S+)", run.stdout)
        require(len(dsos) == 2 and all(Path(d).samefile(LIB) for d in dsos), "wrong DSO")
        for inj in injections:
            if ":error=" in inj:
                require(f"= -1 {inj.split('=')[1]} " in events, "error injection absent")
        if injections and mode != "mismatch":
            require(events.count("(INJECTED)") == len(injections), "expected injections")
        if mode == "self":
            require("self=35" in run.stdout and "futex(" not in events, "failed self detection")
            continue
        if mode == "refused":
            require("create=11" in run.stdout and "futex(" not in events, "create refusal")
            continue
        joins = re.findall(r"joined discard=([01]) initial=(\d+) tid=(\d+) word=(0x[\da-f]+)"
                           r" value=0x1122334455667788", run.stdout)
        require(len(joins) == {"race": 32, "fast": 2, "fallback": 2}.get(mode, 1), "missing joins")
        for idx, (discard, initial, tid, word) in enumerate(joins):
            require((int(discard), int(initial)) == (idx % 2, expect), "wrong returned state")
            require("CLONE_PARENT_SETTID|CLONE_CHILD_CLEARTID" in events and
                    re.search(rf"(?m)^{tid}\s+exit\(0\)", events), "worker exit")
            if mode == "fallback":
                require(events.count("clone3(") == 1 and events.count("clone(") == 2
                        and f"child_tidptr={word}" in events and f"parent_tid=[{tid}]" in events,
                        "legacy clone cached fallback")
            else:
                require(f"child_tid={word}, parent_tid={word}" in events, "clone3 TID address")
            waits = events.count(f"futex({word}, FUTEX_WAIT_BITSET|FUTEX_CLOCK_REALTIME, {tid}, "
                                 "NULL, FUTEX_BITSET_MATCH_ANY")
            if mode == "fast":
                require("futex(" not in events, "waited after observed zero")
            elif mode != "race":
                require(waits >= (2 if mode in ("timeout", "overflow", "interrupt", "spurious") else 1),
                        "missing wait or retry")
        if mode == "mismatch":
            require("= -1 EAGAIN " in events and "(DELAYED)" in events and "(INJECTED)" not in events,
                    "delay did not expose actual mismatch")
    print("PASS native fast, delayed EAGAIN, blocked, free race, retries, error and fallback probes")


def main():
    if (platform.system(), platform.machine()) != ("Linux", "aarch64"):
        raise RuntimeError("Requires a native AArch64 Linux host")
    os.nice(10)
    for path in (ANTT, CORE):
        check_tool(path)
    for path in sorted((HERE / "src").glob("*.antt")) + [HERE / "project.py", HERE / "probe.c", HERE / "check.py"]:
        print(hashlib.sha256(path.read_bytes()).hexdigest(), path.relative_to(HERE))
    with tempfile.TemporaryDirectory(prefix="glibc-races-") as work:
        replay(Path(work))
        controls(Path(work))
        probe(Path(work))


if __name__ == "__main__":
    main()
