#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check exact A64 atomic words against independent, one-step value semantics.

The probes run in-process on a fresh anonymous shared page. No thread is
created. These checks concern register and memory results, not propagation
ordering or scheduler progress.
"""
import ctypes as ct
import mmap
import os
from pathlib import Path
import platform
import random
import re
import struct
import subprocess
import tempfile

# Exact words at PC 33 in the four executables and PC 21 in their parent.
OPS = {
    "ldaddal": (0xb8e100c0, "w1, w0, [x6]"),
    "stlr": (0x889ffcc1, "w1, [x6]"),
    "swpal": (0xb8e180c0, "w1, w0, [x6]"),
    "casal": (0x88e0fcc1, "w0, w1, [x6]"),
    "ldar": (0x88dffcc0, "w0, [x6]"),
}
MASK = (1 << 32) - 1
# (label, initial shared u32, incoming X0, incoming X1)
CASES = [
    ("fixture", 0, 0, 42),
    ("dirty-hit", 7, 7, 42),
    ("dirty-miss", 7, 0, 42),
    ("zero-miss", 0, 1, 42),
    ("wrap", 0xffffffff, 0xffffffff, 1),
    ("wrap-dirty", 0xfffffff0, 0x01234567, 42),
    ("bit31", 0x80000000, 0x80000000, 0x80000001),
    ("high-hit", 7, 0xdeadbeef00000007, 0xfeed12340000002a),
    ("high-miss", 0x80000000, 0xffffffff00000000, 0xffffffff00000001),
    ("clear", 0xffffffff, 0xffffffffffffffff, 0),
]


def check(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def compile_probes(folder):
    # AAPCS64: inputs X0, X1, page pointer X2 and snapshot pointer X3.
    # Snapshot X1 and X6 after the tested instruction. Return X0 unchanged.
    assembly = ".arch armv8.1-a+lse\n.text\n"
    for name, (_, operands) in OPS.items():
        assembly += f"""
.globl probe_{name}
.type probe_{name}, %function
probe_{name}:
    mov x6, x2
    {name} {operands}
    stp x1, x6, [x3]
    ret
.size probe_{name}, .-probe_{name}
"""
    path = folder / "probe.so"
    env = dict(os.environ, TMPDIR=str(folder), LC_ALL="C")
    subprocess.run(["gcc", "-shared", "-fPIC", "-nostdlib", "-Wl,-z,noexecstack",
                    "-x", "assembler", "-o", path, "-"], cwd=folder, env=env,
                   text=True, input=assembly, check=True, timeout=20)
    listing = subprocess.check_output(["objdump", "-d", path], cwd=folder, env=env,
                                      text=True, timeout=10)
    funcs = {}
    lib = ct.CDLL(str(path))
    for name, (word, operands) in OPS.items():
        block = listing.split(f"<probe_{name}>:\n", 1)[1].split("\n\n", 1)[0]
        lines = re.findall(r"^\s*[0-9a-f]+:\s+([0-9a-f]{8})\s+(.+)$", block, re.M)
        # Only register move, one exact atomic operation, snapshot, return.
        expected = [0xaa0203e6, word, 0xa9001861, 0xd65f03c0]
        check([int(bits, 16) for bits, _ in lines] == expected, block)
        decoded = " ".join(lines[1][1].split())
        check(decoded == f"{name} {operands}", decoded)
        fn = getattr(lib, "probe_" + name)
        fn.argtypes = [ct.c_uint64, ct.c_uint64, ct.c_void_p, ct.POINTER(ct.c_uint64)]
        fn.restype = ct.c_uint64
        check(ct.string_at(fn, 16) == struct.pack("<4I", *expected), "different loaded words")
        funcs[name] = fn
        print(f"PASS objdump and loaded code 0x{word:08x} {decoded}")
    return funcs


def vectors():
    yield from CASES
    rng = random.Random(0xA64)
    for i in range(512):
        old, x0, x1 = rng.getrandbits(32), rng.getrandbits(64), rng.getrandbits(64)
        # Ensure both CAS paths are exercised, including dirty upper 32 bits.
        expect = old if i % 2 == 0 else old ^ (1 << (i % 32))
        yield None, old, (x0 & ~MASK) | expect, x1


def expected(name, old, x0, x1):
    value = x1 & MASK
    if name == "stlr":
        return x0, value
    if name == "swpal":
        return old, value
    if name == "ldaddal":
        return old, (old + value) & MASK
    if name == "casal":
        return old, value if (x0 & MASK) == old else old
    check(name == "ldar", name)
    return old, old


def exercise(funcs, page):
    base = ct.addressof(ct.c_ubyte.from_buffer(page))
    check(base % 4096 == 0, "unaligned page")
    # Check every untouched byte including both neighbors of the word.
    sentinel = bytes(range(256)) * 16
    count = hits = wraps = 0
    for i, (label, old, x0, x1) in enumerate(vectors()):
        offset = (i * 29 % 1024) * 4
        pointer = base + offset
        check(pointer % 4 == 0, "unaligned u32")
        initial = bytearray(sentinel)
        struct.pack_into("<I", initial, offset, old)
        hits += (x0 & MASK) == old
        wraps += old + (x1 & MASK) > MASK
        if label:
            print(f"{label} old={old:08x} x0={x0:016x} x1={x1:016x}")
        for name, fn in funcs.items():
            page[:] = initial
            snapshot = (ct.c_uint64 * 2)()
            got = fn(x0, x1, pointer, snapshot)
            result, memory = expected(name, old, x0, x1)
            wanted = bytearray(initial)
            struct.pack_into("<I", wanted, offset, memory)
            observed = struct.unpack_from("<I", page, offset)[0]
            check(got == result and list(snapshot) == [x1, pointer] and page[:] == wanted,
                  (name, i, old, x0, x1, "X0", got, result, "memory", observed, memory))
            if label:
                print(f"  {name:7} X0={got:016x} memory={observed:08x}")
            count += 1
    n = count // len(funcs)
    print(f"PASS {n} vectors per instruction, {4*n} atomic writes/RMW probes, {n} LDAR probes")
    print(f"PASS CASAL {hits} matching and {n-hits} mismatching comparisons, LDADDAL {wraps} wraps")
    print(f"PASS {count} X0, X1, X6 and whole-page comparisons")


def main():
    os.umask(0o077)
    os.nice(10)
    check(platform.system() == "Linux" and platform.machine() == "aarch64"
          and mmap.PAGESIZE == 4096, "requires Linux/aarch64 with 4 KiB pages")
    auxval = ct.CDLL(None).getauxval
    auxval.argtypes = [ct.c_ulong]
    auxval.restype = ct.c_ulong
    check(auxval(16) & (1 << 8), "requires HWCAP_ATOMICS")
    print(platform.node(), platform.machine(), platform.release(), "FEAT_LSE")
    with tempfile.TemporaryDirectory(prefix="rattle-atomic-") as tmp:
        probes = compile_probes(Path(tmp))
        with mmap.mmap(-1, 4096, flags=mmap.MAP_SHARED | mmap.MAP_ANONYMOUS,
                       prot=mmap.PROT_READ | mmap.PROT_WRITE) as page:
            exercise(probes, page)


if __name__ == "__main__":
    main()
