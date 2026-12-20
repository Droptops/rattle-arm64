#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the four closed thread fixtures on native Linux/AArch64.

This tests actual scheduling and kernel responses. The AnTT image proofs are
separate. No alternate executables are accepted. All tracing and fault injection
is local to fresh children running these pinned images.
"""
import argparse
import ctypes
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
ASSEMBLE = runpy.run_path(str(HERE.parents[1] / "rattle-cert"))["assemble"]
IMAGES = {
    "flag": "cc71d053105eac91a43ea3a13e8624f57da774278f37566b0f6cdfa6064e7431",
    "store": "5ce6588b4de2f55008b3e9a69f07b5ee06a3618f856bfa34a05a308b195738b2",
    "swap": "c0103c5b7ded06dfdeede8aaf6300b8225787bd499310ff23967e8a1a2479fee",
    "cas": "48d5b982464fec77292b909a95a0f9fbc6ec38af724c9e453b6c82f338eadfa2",
}
MAP = "mmap(NULL, 4096, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANONYMOUS, -1, 0)"
CLONE = ("clone(child_stack=NULL, flags=CLONE_VM|CLONE_FS|CLONE_FILES|CLONE_SIGHAND|"
         "CLONE_THREAD|CLONE_SYSVSEM)")
HEADERS = """\
#include <asm/hwcap.h>
#include <asm/unistd.h>
#include <linux/futex.h>
#include <linux/mman.h>
#include <linux/sched.h>
#include <sys/auxv.h>
_Static_assert(__NR_clone == 220 && __NR_mmap == 222 && __NR_futex == 98 &&
               __NR_exit == 93 && __NR_exit_group == 94, "syscalls");
_Static_assert((PROT_READ|PROT_WRITE) == 3 && (MAP_ANONYMOUS|MAP_PRIVATE) == 34, "mmap");
_Static_assert((CLONE_VM|CLONE_FS|CLONE_FILES|CLONE_SIGHAND|CLONE_THREAD|CLONE_SYSVSEM)
               == 0x50f00, "clone");
_Static_assert(FUTEX_WAIT_PRIVATE == 128 && FUTEX_WAKE_PRIVATE == 129, "futex");
_Static_assert(AT_HWCAP == 16 && HWCAP_ATOMICS == (1 << 8), "LSE");
"""


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def host():
    check((platform.system(), platform.machine(), os.sysconf("SC_PAGE_SIZE")) ==
          ("Linux", "aarch64", 4096), "requires native Linux/aarch64 with 4096-byte pages")
    subprocess.run(["gcc", "-x", "c", "-std=c11", "-fsyntax-only", "-Wall", "-Wextra",
                    "-Werror", "-"], input=HEADERS, text=True, check=True, timeout=20)
    hwcap = ctypes.CDLL(None).getauxval
    hwcap.argtypes = [ctypes.c_ulong]
    hwcap.restype = ctypes.c_ulong
    check(hwcap(16) & (1 << 8), "LDADDAL, SWPAL and CASAL need FEAT_LSE")
    print(platform.node(), platform.machine(), platform.release(), "page=4096 FEAT_LSE")
    print("PASS Linux headers mmap=222 prot=3 flags=34 clone=220 flags=0x50f00",
          "futex=98 wait=128 wake=129 exit=93 exit_group=94")


def build(work, name, save):
    asm = (HERE / (name + ".s")).read_text()
    elf = ASSEMBLE(work, asm)
    digest = hashlib.sha256(elf).hexdigest()
    check(digest == IMAGES[name], f"unexpected {name} digest {digest}")
    check(len(elf) == 340 and elf[176:] == (work / "app.bin").read_bytes(), "ELF extent")
    print(name, len(elf), "bytes SHA256", digest)
    if save:
        (save / name).write_bytes(elf)
        (save / name).chmod(0o500)
        with (save / (name + ".dis")).open("w") as out:
            subprocess.run(["objdump", "-D", "-b", "binary", "-m", "aarch64",
                            "--adjust-vma=0x4000b0", "app.bin"],
                           cwd=work, stdout=out, check=True, timeout=10)
    return elf


def launch(fd, prefix=()):
    # strace --kill-on-exit also terminates tracees if a timeout kills strace.
    result = subprocess.run([*prefix, f"/proc/self/fd/{fd}"], pass_fds=[fd], text=True,
                            env={"LC_ALL": "C"}, capture_output=True, timeout=5)
    check(not result.stdout and not result.stderr, (result.stdout, result.stderr))
    return result.returncode


def trace(fd, inject):
    # Separate files avoid interleaving unfinished calls. Observe all syscalls
    # after the launch, so any extra mappings or file I/O will fail the test.
    with tempfile.TemporaryDirectory(prefix="rattle-thread-trace-") as tmp:
        path = Path(tmp) / "calls"
        cmd = ["strace", "--kill-on-exit", "-ff", "-qq", "-o", str(path)]
        if inject:
            cmd += ["-e", "inject=" + inject + ":when=1"]
        status = launch(fd, cmd)
        traces = {int(p.suffix[1:]): p.read_text().splitlines()
                  for p in path.parent.glob("calls.*")}
    return {"status": status, "inject": inject, "traces": traces}


def classify(record):
    status, inject, traces = record["status"], record["inject"], record["traces"]
    parents = [lines for lines in traces.values() if lines and lines[0].startswith("execve(")]
    check(len(parents) == 1 and parents[0][0].endswith("= 0"), record)
    lines = parents[0][1:]
    check(len(lines) >= 2 and lines[0].startswith(MAP + " = "), record)
    check(re.fullmatch(rf"exit_group\({status}\)\s+= \?", lines[-1]), record)
    if inject == "mmap:error=ENOMEM":
        check(status == 1 and len(lines) == 2 and len(traces) == 1 and
              "= -1 ENOMEM " in lines[0] and lines[0].endswith("(INJECTED)"), record)
        return "mmap-refused"
    page = lines[0].split(" = ")[1]
    check(re.fullmatch("0x[0-9a-f]+", page) and 0 < int(page, 16) < 1 << 48 and
          int(page, 16) % 4096 == 0 and int(page, 16) != 0x400000, record)
    check(len(lines) >= 3 and lines[1].startswith(CLONE + " = "), record)
    if inject == "clone:error=EAGAIN":
        check(status == 2 and len(lines) == 3 and len(traces) == 1 and
              "= -1 EAGAIN " in lines[1] and lines[1].endswith("(INJECTED)"), record)
        return "clone-refused"
    tid = int(lines[1].split(" = ")[1].split()[0])
    check(status == 42 and tid > 0 and len(traces) == 2 and tid in traces, record)
    check(len(lines) in (3, 4), record)
    outcome = "no-wait"
    if len(lines) == 4:
        wait = f"futex({page}, FUTEX_WAIT_PRIVATE, 0, NULL) = "
        check(lines[2].startswith(wait), record)
        reply = lines[2][len(wait):].removesuffix(" (DELAYED)")
        if reply == "0":
            outcome = "blocked"
        else:
            check(reply.startswith("-1 EAGAIN "), record)
            outcome = "retry"
    # exit_group may terminate the child before it calls wake or exit. Check
    # these prefixes too, but only count full wake replies as race witnesses.
    child = traces[tid]
    wake = f"futex({page}, FUTEX_WAKE_PRIVATE, 1"
    check(len(child) <= 2 and (not child or child[0].startswith(wake)), record)
    if len(child) == 2:
        if child[1] == "exit_group(42 <detached ...>":
            return "child-preempted"
        check(child[1].startswith("exit(0"), record)
    if not child or "<detached" in child[0] or "= ?" in child[0]:
        return "child-preempted"
    expected = 1 if outcome == "blocked" else 0
    check(child[0].removesuffix(" (DELAYED)") == f"{wake}) = {expected}", record)
    return outcome


def exercise(name, elf, args):
    fd = os.memfd_create(name, os.MFD_ALLOW_SEALING | os.MFD_CLOEXEC)
    try:
        check(os.write(fd, elf) == len(elf), "short image")
        os.fchmod(fd, 0o500)
        fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW |
                    fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL)
        check(os.pread(fd, len(elf) + 1, 0) == elf, "different sealed image")
        for i in range(args.repeat):
            check(launch(fd) == 42, f"{name} untraced run {i} failed")
        print(f"PASS {name} {args.repeat} untraced runs exited 42")
        cases = {}
        counts = {}

        def collect(inject):
            record = trace(fd, inject)
            result = classify(record)
            counts[result] = counts.get(result, 0) + 1
            if result not in cases:
                cases[result] = record
                print(f"{name} {result} inject={inject or 'none'} status={record['status']}")
                for tid, lines in sorted(record["traces"].items()):
                    for line in lines:
                        print(f"  [{tid}] {line}")

        # Delaying exit_group gives strace time to record the child exit.
        # It leaves the futex race entirely up to the kernel. Delaying clone
        # return gives the child a head start if no no-wait witness appeared.
        finish = "exit_group:delay_enter=3ms"
        for outcome, delay in (("blocked", finish), ("retry", finish),
                               ("no-wait", "clone:delay_exit=10ms")):
            for _ in range(args.attempts):
                if outcome in cases:
                    break
                collect(delay)
            check(outcome in cases, f"missing {outcome} witness, observed {counts}")
        collect("mmap:error=ENOMEM")
        collect("clone:error=EAGAIN")
        check("mmap-refused" in cases and "clone-refused" in cases, counts)
        if args.save:
            (args.save / (name + ".json")).write_text(json.dumps(
                {"sha256": IMAGES[name], "untraced": args.repeat, "counts": counts,
                 "witnesses": cases}, indent=2) + "\n")
        print("PASS", name, "traced outcomes", counts)
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", type=Path, help="new directory for images, disassembly and traces")
    parser.add_argument("--repeat", type=int, default=128, help="untraced runs of each image")
    parser.add_argument("--attempts", type=int, default=128, help="trace limit per target ordering")
    args = parser.parse_args()
    check(1 <= args.repeat <= 10000 and 1 <= args.attempts <= 1000, "invalid test bounds")
    os.umask(0o077)
    os.nice(10)
    host()
    if args.save:
        args.save.mkdir()
    with tempfile.TemporaryDirectory(prefix="rattle-threads-") as tmp:
        images = {name: build(Path(tmp), name, args.save) for name in IMAGES}
    pc = 176 + 4 * 33
    expected = {"flag": 0xb8e100c0, "store": 0x889ffcc1, "swap": 0xb8e180c0, "cas": 0x88e0fcc1}
    check(tuple(images) == tuple(expected), "unexpected atomic fixture order")
    for name, word in expected.items():
        check(images[name] == images["flag"][:pc] + word.to_bytes(4, "little") +
              images["flag"][pc + 4:], f"unexpected instruction difference in {name}")
    print("PASS sole difference at instruction 33: LDADDAL, STLR, SWPAL or CASAL")
    for name, elf in images.items():
        exercise(name, elf, args)


if __name__ == "__main__":
    main()
