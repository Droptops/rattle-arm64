# SPDX-License-Identifier: Apache-2.0
"""Bind the pinned Rattle Linux table to the running native arm64 UAPI."""
import os
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RATTLE = ROOT.parents[1] / "rattle"
KERNEL = Path("/usr/src/linux-headers-" + os.uname().release)
HEADER = KERNEL / "arch/arm64/include/generated/uapi/asm/unistd_64.h"

# Removed from the arm64 syscall namespace. Implemented using native ABI
# data structures and replacement Linux calls in compat.c.
LEGACY = set("""
open dup2 stat lstat access readlink getdents rename unlink mkdir rmdir link
symlink mknod chmod chown lchown utime utimes futimesat pipe eventfd epoll_create
inotify_init epoll_wait time getpgrp poll select
""".split())

# Logical argument counts for the non-scalar rows in RattleLinux.Proofs.
# The two xattrat calls have seven logical arguments and six kernel operands.
INDIRECT = dict(readv=3, writev=3, preadv=4, pwritev=4, preadv2=6,
                pwritev2=6, recvmsg=3, sendmsg=3, getxattrat=7, setxattrat=7,
                exit_group=1)
PACKED = {"getxattrat", "setxattrat"}
# Row params can be less specific than Calls.commands and may_pass_no_address.
COMMANDS = dict(close_range_cloexec=(2, 4), epoll_ctl_add=(1, 1),
                epoll_ctl_mod=(1, 3), rt_sigprocmask_block=(0, 0),
                accept4_no_address=(2, 0))


@dataclass(frozen=True)
class Call:
    name: str
    kernel: str
    arity: int
    narrow: int
    number: int | None
    constants: tuple

    @property
    def direct(self):
        return self.name not in LEGACY | PACKED

    def stub(self):
        label = "sys_" + self.name
        code = [".p2align 2", f".type {label}, %function", label + ":"]
        for i in range(self.arity):
            if self.narrow >> i & 1:
                code.append(f"mov w{i}, w{i}")
        if self.direct:
            code.extend(f"mov x{i}, xzr" for i in range(self.arity, 6))
            code.extend([f"movz x8, #{self.number}", "svc #0", "ret"])
        else:
            code.append("b compat_" + self.name)
        return code + [f".size {label}, .-{label}"]


def calls():
    # Cross-check two generated upstream tables, discard every x86 number.
    logic = RATTLE / "logic/linux/calls/src"
    raw = (logic / "Calls.antt").read_text().split("abbrev pub allowed")[0]
    names = re.findall(r'\("(\w+)", Sysno\.(\w+),', raw)
    rows = re.findall(r'row "(\w+)" Sysno\.(\w+) (\d+) Model\.\w+\s*\[(.*?)\]',
                      (logic / "Rows.antt").read_text(), re.S)
    masks = re.findall(r'\("(\w+)", (\d+), (\d+)\)',
                       (RATTLE / "compiler/backend/runtime/src/calls.rt").read_text())
    if len(names) != 301 or [x[0] for x in names] != [x[0] for x in masks]:
        raise ValueError("Unexpected upstream ABI. Review calls.rt and Calls.antt.")
    if [x[:2] for x in rows] != names[:290] or [x[0] for x in names[290:]] != list(INDIRECT):
        raise ValueError("Unexpected upstream rows or indirect arguments.")
    linux = {k: int(v) for k, v in re.findall(r"^#define __NR_(\w+) (\d+)$",
                                               HEADER.read_text(), re.M)}
    if (linux.get("read"), linux.get("write"), linux.get("exit")) != (63, 64, 93):
        raise ValueError(f"Not the expected ARM64 UAPI: {HEADER}")
    out = {}
    for i, ((name, sysno), (_, x86, narrow)) in enumerate(zip(names, masks)):
        kernel = sysno.removesuffix("_")
        constants = []
        if name in INDIRECT:
            count = INDIRECT[name]
            if name == "getxattrat":
                constants = [(6, 0)]
        else:
            if rows[i][2] != x86:
                raise ValueError(f"Inconsistent upstream syscall for {name}")
            args = [p.strip() for p in rows[i][3].split(",") if p.strip()]
            count = len(args)
            for j, arg in enumerate(args):
                if arg == "Model.null":
                    constants.append((j, 0))
                elif arg.startswith("Model.const "):
                    constants.append((j, int(arg.split()[1], 0)))
        if name in COMMANDS:
            constants.append(COMMANDS[name])
        nr = None if name in LEGACY else linux[kernel]
        if not (0 <= count <= (7 if name in PACKED else 6) and 0 <= int(narrow) < (1 << count)):
            raise ValueError(f"Unexpected arity/mask for {name}")
        if nr is not None and not 0 <= nr < 65536:
            raise ValueError(f"Invalid UAPI number for {name}")
        out["sys_" + name] = Call(name, kernel, count, int(narrow), nr, tuple(constants))
    if len(out) != 301:
        raise ValueError("duplicate ABI names")
    return out
