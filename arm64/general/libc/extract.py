# SPDX-License-Identifier: Apache-2.0
"""Select executable bytes from the installed AArch64 libc image."""
import hashlib
from pathlib import Path
import struct
import subprocess

LIB = Path("/usr/lib/aarch64-linux-gnu/libc.so.6")
SHA = "6eed7e5389a9d692988c624d153b1b963a3d4a8759985b0d6db215c7514f7c4e"
BUILD = "bdc1d7ba27eca48615c2a0dd25de151c9cdd1ef0"
DEBUG = Path("/usr/lib/debug/.build-id") / BUILD[:2] / (BUILD[2:] + ".debug")
DEBUG_SHA = "3750f90e1fb7d3c18faa641830cddf16bb3daf24218cc40a438e284b02eb7e38"
PUBLIC = {
    "pthread_create@@GLIBC_2.34": (0x85940, 0xd14),
    "pthread_join@@GLIBC_2.34": (0x86ff0, 0x1c),
    "__libc_single_threaded@@GLIBC_2.32": (0x1b7528, 1),
    "_thread_db_pthread_tid@@GLIBC_PRIVATE": (0x158880, 12),
    "_thread_db_pthread_start_routine@@GLIBC_PRIVATE": (0x158870, 12),
}
PRIVATE = {
    "__pthread_clockjoin_ex": 0x87040, "__futex_abstimed_wait_cancelable64": 0x81c30,
    "__pthread_enable_asynccancel": 0x81800, "__pthread_disable_asynccancel": 0x81890,
    "__pthread_cleanup_push": 0x819a0, "__pthread_cleanup_pop": 0x819d0,
    "__nptl_free_tcb": 0x82430, "__nptl_deallocate_stack": 0x82190,
    "__aarch64_cas8_acq": 0x140680, "__aarch64_cas4_acq": 0x140640,
    "__aarch64_swp4_rel": 0x140950, "__aarch64_ldset4_relax": 0x1407d0,
    "__aarch64_have_lse_atomics": 0x1bdf8f,
    "create_thread": 0x85240, "start_thread": 0x85440,
    "__clone_internal": 0xeb8f4, "__clone3_internal": 0xeb864,
    "__ctype_init": 0x36370, "_setjmp": 0x3c840, "__snprintf": 0x55660,
    "__clone3": 0xeba40, "__call_tls_dtors": 0x3ee50, "__libc_thread_freeres": 0x99610,
    "__nptl_deallocate_tsd": 0x82300, "__aarch64_ldadd4_relax": 0x140770,
    "__aarch64_swp4_acq": 0x140830, "__set_vma_name": 0xec720,
    "__getpagesize": 0xe5180, "__nptl_nthreads": 0x1b00a4,
}
RANGES = [
    (0x36370, 0x363cc), (0x3c840, 0x3c908), (0x3ee50, 0x3eec8), (0x82300, 0x82320), (0x82414, 0x82424),
    (0xe5180, 0xe5194), (0xe6fc0, 0xe6fd8), (0xec720, 0xec7e8),
    (0x140770, 0x140788), (0x140830, 0x140848),
    (0x81800, 0x81860), (0x81890, 0x818ec), (0x819a0, 0x81a04),
    (0x81c30, 0x81d10), (0x82190, 0x8226c), (0x82430, 0x82470),
    (0x85240, 0x853a4), (0x85440, 0x85720), (0x85814, 0x85828),
    (0x857a8, 0x857ec), (0x859c8, 0x85a08), (0x85dd0, 0x85e30),
    (0x86ff0, 0x8700c), (0x87040, 0x8713c), (0x87170, 0x871d0),
    (0xeb864, 0xeb8a8), (0xeb8f4, 0xeb950), (0xeba40, 0xeba94),
    (0x140640, 0x140658), (0x140680, 0x140698), (0x1407d0, 0x1407e8), (0x140950, 0x140968),
]


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


def pinned():
    data = LIB.read_bytes()
    require(hashlib.sha256(data).hexdigest() == SHA, "wrong glibc SHA256")
    require(data[:6] == b"\x7fELF\x02\x01" and
            struct.unpack_from("<HH", data, 16) == (3, 183), "not AArch64 ELF64 DSO")
    ph = struct.unpack_from("<Q", data, 32)[0]
    size, count = struct.unpack_from("<HH", data, 54)
    rx = []
    for i in range(count):
        typ, flags, off, va, _, n, _, _ = struct.unpack_from("<II6Q", data, ph + i * size)
        if typ == 1 and flags == 5:
            rx.append((off, va, n))
    require(rx == [(0, 0, 0x199ed1)], "changed RX PT_LOAD")
    require("Build ID: " + BUILD in subprocess.check_output(["readelf", "-n", LIB], text=True),
            "wrong build id")
    symbols = subprocess.check_output(["readelf", "--dyn-syms", "-W", LIB], text=True)
    names = {p[7]: (int(p[1], 16), int(p[2])) for line in symbols.splitlines()
             if len(p := line.split()) > 7 and p[0][:-1].isdigit()}
    for name, loc in PUBLIC.items():
        require(names.get(name) == loc, f"dynamic symbol mismatch {name}")
    require(struct.unpack_from("<III", data, 0x158880) == (32, 1, 208), "tid offset")
    require(struct.unpack_from("<III", data, 0x158870) == (64, 1, 1080), "function offset")
    require(struct.unpack_from("<III", data, 0x158700) == (128, 1, 0x1150), "list offset")
    print("Pinned", LIB, SHA, "build", BUILD)
    if DEBUG.is_file():
        require(hashlib.sha256(DEBUG.read_bytes()).hexdigest() == DEBUG_SHA, "debug hash")
        syms = subprocess.check_output(["nm", "-n", DEBUG], text=True).splitlines()
        for name, addr in PRIVATE.items():
            require(any(l.startswith(f"{addr:016x} ") and l.endswith(" " + name) for l in syms),
                    f"private symbol mismatch {name}")
        print("Verified debug symbol addresses", DEBUG_SHA)
    else:
        print("No local debug file. Using private offsets pinned by complete DSO hash.")
    for name, addr in PRIVATE.items():
        print(f"{addr:#x}", name)
    return data


def generate(data, out):
    lines = ["-- Generated from the local ELF image, not a disassembly.",
             "from Prim.Native.Nat use ℕ, ◌+◌, ◌*◌, ◌-◌, ◌/◌, ◌%◌",
             "from native.Bool use eqb, leb, ltb",
             "from native.List use get_or",
             "from std.Bool use cond, ◌&&◌", "from std.List use List, [], ◌∷◌", "",
             "abbrev word : ℕ → ℕ → ℕ → ℕ → ℕ",
             "word a b c d = a + 256 * (b + 256 * (c + 256 * d))", ""]
    cases = []
    for start, end in RANGES:
        require(0 <= start < end <= 0x199ed1 and start % 4 == end % 4 == 0, "outside RX")
        name = f"block_{start:x}"
        lines += [f"abbrev {name} : List ℕ", name + " = ["]
        words = ["    word " + " ".join(f"0x{x:02x}" for x in data[i:i+4]) for i in range(start, end, 4)]
        lines += [",\n".join(words) + " ]", ""]
        cases.append(f"    cond (leb 0x{start:x} pc && ltb pc 0x{end:x}) (get_or {name} ((pc - 0x{start:x}) / 4) 0)")
    lines += ["abbrev pub fetch : ℕ → ℕ", "fetch pc = cond (eqb (pc % 4) 0)",
              "    (" + "\n    (".join(cases).lstrip() + " 0" + ")" * len(cases) + " 0", ""]
    out.write_text("\n".join(lines))


if __name__ == "__main__":
    import sys
    generate(pinned(), Path(sys.argv[1]))


def generate_project(dest):
    """Build an importable GlibcJoin mount from the local pinned ELF."""
    import json
    import shutil
    here = Path(__file__).resolve().parent
    dest = Path(dest).resolve()
    shutil.copytree(here / "src", dest / "src")
    manifest = json.loads((here / "antt-project.json").read_text())
    manifest["mounts"] = {k: str((here / v).resolve(strict=True))
                          for k, v in manifest["mounts"].items()}
    (dest / "antt-project.json").write_text(json.dumps(manifest) + "\n")
    generate(pinned(), dest / "src/Image.antt")
