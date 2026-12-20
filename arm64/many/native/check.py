#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Pin the full image, seal it, run it and inject failures into our own tracees."""
import fcntl
import hashlib
import os
from pathlib import Path
import re
import runpy
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
N = runpy.run_path(str(HERE.parents[1] / "threads/native/check.py"))
check = N["check"]
PIN = "dd0e299fcc17757ec51fb458b91de86f5f7133281d52d1a9e31059700151a43a"
CAP = 128


def validate(elf, n):
    check(0 < n < 2**32 and len(elf) == 364, "invalid count or extent")
    check(hashlib.sha256(elf[:-4]).hexdigest() == PIN, "unexpected ELF header or instructions")
    check(elf[-4:] == n.to_bytes(4, "little"), "wrong writer count")


def assemble(tmp, n):
    check(0 < n < 2**32, "expected positive uint32")
    asm = (HERE / "count.s").read_text()
    elf = N["ASSEMBLE"](tmp, asm.replace("WRITERS", str(n)))
    validate(elf, n)
    return elf


def inspect(fd, n, error, when, rc):
    with tempfile.TemporaryDirectory(prefix="many-trace-") as tmp:
        out = Path(tmp) / "sys"
        args = ["strace", "--kill-on-exit", "-ff", "-qq", "-o", str(out)]
        if error:
            args += ["-e", f"inject={error}:when={when}"]
        status = N["launch"](fd, args)
        traces = [p.read_text().splitlines() for p in out.parent.glob("sys.*")]
    check(status == rc, (error, when, status))
    parent, = [lines[1:] for lines in traces if lines and lines[0].startswith("execve(")]
    check(parent[0].startswith(N["MAP"] + " = "), parent)
    check(re.fullmatch(rf"exit_group\({rc}\)\s+= \?", parent[-1]), parent)
    clones = [line for line in parent if line.startswith(N["CLONE"] + " = ")]
    check(len(clones) == {42: n, 1: 0, 2: when}[rc], parent)
    if error:
        failed = parent[0] if rc == 1 else clones[-1]
        check(failed.endswith("(INJECTED)") and "= -1 " + error.split("=")[1] + " " in failed, parent)
    for call in clones[:when-1] if rc == 2 else clones:
        check(int(call.split(" = ")[1]) > 0, call)
    for call in parent[1+len(clones):-1]:
        check(rc == 42 and "FUTEX_WAIT_PRIVATE, 0, NULL)" in call, call)


def execute(elf, n, repeats=1, inject=False):
    validate(elf, n)
    check(n <= CAP and 1 <= repeats <= 100, "native execution outside safety cap")
    fd = os.memfd_create("many-arm64", os.MFD_ALLOW_SEALING | os.MFD_CLOEXEC)
    try:
        check(os.write(fd, elf) == len(elf), "short write")
        os.fchmod(fd, 0o500)
        seals = fcntl.F_SEAL_WRITE | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SEAL
        fcntl.fcntl(fd, fcntl.F_ADD_SEALS, seals)
        check(os.pread(fd, len(elf)+1, 0) == elf, "sealed image differs")
        for _ in range(repeats):
            check(N["launch"](fd) == 42, "execution did not return 42")
        if inject:
            inspect(fd, n, None, 0, 42)
            inspect(fd, n, "mmap:error=ENOMEM", 1, 1)
            failures = sorted({1, (n+1)//2, n})
            for when in failures:
                inspect(fd, n, "clone:error=EAGAIN", when, 2)
            print("PASS exit 42, ENOMEM exit 1, EAGAIN exit 2 on clone", failures)
        print("PASS sealed ELF", n, "writers x", repeats, "exit 42", hashlib.sha256(elf).hexdigest())
    finally:
        os.close(fd)


def main():
    N["host"]()
    with tempfile.TemporaryDirectory(prefix="many-images-") as tmp:
        for n in (1, 2, 3, 4, 7, 8, 15, 16, 31, 32, 63, 64, 127, 128):
            elf = assemble(Path(tmp), n)
            execute(elf, n, 20, True)
        for n, b in ((0, elf), (2**32, elf), (1, elf), (128, elf[1:]),
                     (128, elf[:328] + bytes([elf[328] ^ 1]) + elf[329:])):
            try:
                validate(b, n)
            except RuntimeError:
                continue
            raise AssertionError("invalid image accepted")
        print("PASS count, instruction, extent and overflow controls")


if __name__ == "__main__":
    main()
