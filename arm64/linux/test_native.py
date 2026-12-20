#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compile real Rattle sources and run the experimental AArch64 Linux ELFs.

All compiler output, traces, generated sources and the frontend cache live in
a temporary directory. Intended only for the fixed, trusted fixtures below.
"""
import argparse
import os
from pathlib import Path
import platform
import re
import resource
import signal
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parent
DRIVER = ROOT / "rattle-linux"
EXAMPLES = {
    "spark": (42, b"42\n"),
    "pipe": (42, b""),
    "futex": (42, b""),
    "pages": (7, b""),
}
SCALARS = {"answer": 42, "euclid": 21, "triangular": 55, "larger": 42}
# Linux resets PR_SET_DUMPABLE on exec. Protect the intended fault cases
# inside the loaded ELF, including on hosts that pipe core files to apport.
GUARD = r"""
#include <sys/prctl.h>
#include <unistd.h>
__attribute__((constructor)) static void guard(void) {
    if (prctl(PR_SET_DUMPABLE, 0L, 0L, 0L, 0L) != 0 ||
        prctl(PR_GET_DUMPABLE, 0L, 0L, 0L, 0L) != 0 ||
        write(2, "nodump\n", 7) != 7) _exit(126);
}
"""


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


def build(work, name, source, reject=None, experimental=True):
    src = work / (name + ".rt")
    elf = work / name
    src.write_bytes(source.read_bytes() if isinstance(source, Path) else source.encode())
    flags = ["--experimental"] if experimental else []
    result = subprocess.run([DRIVER, *flags, src, "-o", elf], cwd=work,
                            capture_output=True, text=True, timeout=390)
    if reject:
        require(result.returncode == 1 and re.search(reject, result.stderr)
                and not os.path.lexists(elf), (name, result.returncode, result.stderr[-1200:]))
        print(f"PASS reject {name}  {result.stderr.splitlines()[-1][:160]}")
        return
    require(result.returncode == 0, (name, result.stderr[-1300:]))
    require("Experimental" in result.stderr and "no contract" in result.stderr,
            f"{name} missing experimental disclaimer")
    with elf.open("rb") as f:
        header = f.read(20)
    require(header[:6] == b"\x7fELF\x02\x01" and header[16:20] == b"\x03\x00\xb7\x00",
            f"{name} expected AArch64 little-endian PIE")
    segments = subprocess.check_output(["readelf", "-Wl", elf], text=True, timeout=10)
    require("INTERP" in segments and "GNU_STACK" in segments and "RWE" not in segments
            and "GNU_RELRO" in segments, f"{name} bad program headers\n{segments}")
    return elf


def run(elf, expected, stdout=b"", *, guard=None, prefix=()):
    env = os.environ.copy()
    if guard:
        env["LD_PRELOAD"] = str(guard)
    result = subprocess.run([*prefix, elf], env=env, cwd=elf.parent, timeout=10,
                            stdin=subprocess.DEVNULL, capture_output=True)
    actual = result.returncode, result.stdout, result.stderr
    wanted = expected, stdout, b"nodump\n" if guard else b""
    require(actual == wanted, (elf.name, actual, wanted))


def trace(elf, expected):
    # Per-TID output keeps blocked and resumed syscalls together.
    prefix = elf.parent / (elf.name + ".trace")
    events = "mmap,munmap,gettid,clone,clone3,futex,pipe2,read,write,close,exit_group"
    run(elf, *expected, prefix=["strace", "-ff", "-qq", "-o", prefix, "-e", "trace=" + events])
    traces = {}
    for f in prefix.parent.glob(prefix.name + ".*"):
        tid = int(f.suffix[1:])
        traces[tid] = [re.sub(r"\s+= ", " = ", line) for line in f.read_text().splitlines()]
    mains = [tid for tid, lines in traces.items() if f"exit_group({expected[0]}) = ?" in lines]
    require(len(mains) == 1, (elf.name, "missing or ambiguous exit", traces))
    main = mains[0]

    def find(tid, pattern):
        for line in traces[tid]:
            m = re.fullmatch(pattern, line)
            if m:
                print(f"  {tid} {line}")
                return m
        raise RuntimeError((elf.name, tid, pattern, traces[tid]))

    # Match requests of the region allocator, excluding ordinary loader maps.
    mapped = []
    for line in traces[main]:
        m = re.fullmatch(r"mmap\((0x[0-9a-f]+), 4096, PROT_READ\|PROT_WRITE, "
                         r"MAP_PRIVATE\|MAP_ANONYMOUS\|MAP_FIXED_NOREPLACE, -1, 0\) = \1", line)
        if m:
            print(f"  {main} {line}")
            mapped.append(m[1])
    expected_maps = 2 if elf.name in {"spark", "pages"} else 1
    require(len(set(mapped)) == len(mapped) == expected_maps, (elf.name, "mmap", traces))
    for addr in mapped:
        find(main, rf"munmap\({addr}, 4096\) = 0")

    workers = sorted(set(traces) - {main})
    count = {"spark": 2, "pipe": 1, "futex": 1, "pages": 0}[elf.name]
    require(len(workers) == count, (elf.name, "thread count", workers))
    for tid in workers:
        find(main, rf"clone3?\(.*CLONE_THREAD.*\) = {tid}")
    if elf.name == "spark":
        for tid in [main, *workers]:
            find(tid, rf"gettid\(\) = {tid}")
        find(main, r'write\(1, "42\\n", 3\) = 3')
    elif elf.name == "pipe":
        rd, wr = find(main, r"pipe2\(\[(\d+), (\d+)\], 0\) = 0").groups()
        find(workers[0], rf'write\({wr}, "\*", 1\) = 1')
        find(main, rf'read\({rd}, "\*", 1\) = 1')
        find(workers[0], rf"close\({wr}\) = 0")
        find(main, rf"close\({rd}\) = 0")
    elif elf.name == "futex":
        # A wait is optional if the child published its flag first.
        find(workers[0], rf"futex\({mapped[0]}, FUTEX_WAKE_PRIVATE, 1\) = [01]")
        for line in traces[main]:
            if line.startswith(f"futex({mapped[0]}, FUTEX_WAIT_PRIVATE,"):
                print(f"  {main} {line}")
    print(f"PASS strace {elf.name}")


def scalar(work, name, body, status=42, guard=None):
    elf = build(work, name, "fn main() -> u8 { " + body + " }")
    run(elf, status, guard=guard)
    print(f"PASS {name}  {'SIGTRAP (dump disabled)' if guard else 'exit ' + str(status)}")


def positives(work, repeat):
    for name, expected in EXAMPLES.items():
        elf = build(work, name, ROOT / "examples" / (name + ".rt"))
        times = repeat if name != "pages" else 1
        for _ in range(times):
            run(elf, *expected)
        print(f"PASS {name} x{times}  exit {expected[0]} stdout {expected[1]!r}")
        trace(elf, expected)
    for name, status in SCALARS.items():
        elf = build(work, name, ROOT.parent / "examples" / (name + ".rt"))
        run(elf, status)
        print(f"PASS {name}  exit {status}")
    scalar(work, "bits", "((3u8 << 5u8) | 3u8) ^ 1u8", 98)
    scalar(work, "widen", "((50000u32 * 80000u32) / 20000000u32) as u8", 200)
    scalar(work, "limit", "255u8", 255)
    scalar(work, "short_circuit", "if false && (1u8 / 0u8 == 1) { 0 } else { 42 }")
    scalar(work, "bad_fd", "if sys_close(4294967295) == 18446744073709551607 { 42 } else { 0 }")
    scalar(work, "legacy_pipe", """
        let p = rt_alloc(8, 8);
        if p == 0 { return 1; }
        if sys_pipe(p) != 0 { rt_free(p); return 2; }
        let a = sys_close(rt_load(p, 4));
        let b = sys_close(rt_load(p + 4, 4));
        rt_free(p);
        if a == 0 && b == 0 { 42 } else { 3 }
    """)
    scalar(work, "realloc_refused", """
        let p = rt_alloc(8, 8);
        if p == 0 { return 1; }
        rt_store(p, 8, 42);
        if rt_realloc(p, 18446744073709551615, 8) != 0 { return 2; }
        let v = rt_load(p, 8);
        rt_free(p);
        v as u8
    """)
    scalar(work, "atomic_wrap", """
        let p = rt_alloc(1, 1);
        if p == 0 { return 1; }
        rt_atomic_store(p, 1, 255);
        let old = rt_atomic_fetch_add(p, 1, 1);
        let zero = rt_atomic_cas(p, 1, 0, 42);
        let current = rt_atomic_exchange(p, 1, 9);
        rt_free(p);
        if old == 255 && zero == 0 { current as u8 } else { 2 }
    """)


def faults(work):
    guard = work / "guard.so"
    subprocess.run(["gcc", "-Werror", "-Wall", "-fPIC", "-shared", "-o", guard, "-x", "c", "-"],
                   cwd=work, input=GUARD, text=True, check=True, timeout=30)
    run(work / "answer", 42, guard=guard)
    ptr = "let p = rt_alloc(8, 8); if p == 0 { return 1; } "
    for name, expr in {
        "overflow": "255u8 + 1u8",
        "underflow": "0u8 - 1u8",
        "overflow_u64": "(18446744073709551615u64 + 1u64) as u8",
        "mul_high": "(9223372036854775808u64 * 2u64) as u8",
        "div_zero": "3u8 / 0u8",
        "shift_width": "1u8 << 8u8",
        "bad_cast": "256u16 as u8",
        "uninit": "let x: u8; x",
        "out_of_bounds": ptr + "rt_load(p + 8, 1) as u8",
        "unaligned_atomic": ptr + "rt_atomic_load(p + 1, 4) as u8",
        "stale_pointer": ptr + "rt_free(p); rt_load(p, 1) as u8",
        "bad_free": ptr + "rt_free(p + 1); 0",
        "overlap": ptr + "rt_copy_nonoverlapping(p, p + 1, 4); 0",
        "bad_join": "rt_join(0) as u8",
        "tls_bounds": "rt_tls_get(64) as u8",
        "command_guard": "sys_close_range_cloexec(4096, 4096, 0) as u8",
    }.items():
        scalar(work, name, expr, -signal.SIGTRAP, guard)


def refusals(work):
    simple = "fn main() -> u8 { 42 }"
    build(work, "no_opt_in", simple, "requires --experimental", experimental=False)
    # Cover each clause opener in Rattle.syntax.specs.Lookahead.at_clause,
    # including a target-specific machine-code clause and non-ASCII contracts.
    for clause in ("requires", "ensures", "ghost", "always", "canceled",
                   "panics_only_if", "spec", "total_if"):
        build(work, "reject_" + clause, f"fn main() -> u8 {clause} {{ false }} {{ 42 }}", "contracts")
    build(work, "target_clause", 'fn main() -> u8 for "x86-64-v3" { specs.copy } { 42 }', "contracts")
    for path in sorted((ROOT.parent / "claims").glob("*.rt")):
        build(work, "claim_" + path.stem, path, "ASCII|contracts")
    for name, (source, why) in {
        "unsafe": ("unsafe " + simple, "contracts"),
        "extern": ('extern "Rattle" { fn f(); } ' + simple, "contracts"),
        "attribute": ("#[unconfined] " + simple, "contracts"),
        "macro": ("fn main() -> u8 { nope!() }", "contracts"),
        "unknown": ("fn main() -> u8 { rt_bogus() as u8 }", "unknown or reserved ABI"),
        "reserved": ("fn main() -> u8 { rt_dispatch(1, 2) as u8 }", "unknown or reserved ABI"),
        "shadow": ("fn rt_load(a:u64,b:u64) -> u64 { a } " + simple, "shadows a runtime symbol"),
        "wrong_arity": ("fn main() -> u8 { rt_alloc(4) as u8 }", "reference frontend"),
        "wrong_type": ("fn main() -> u8 { true }", "reference frontend"),
        "bad_entry": ("fn main() -> u32 { 1 }", "reference frontend"),
        "worker_type": ("fn worker() -> u8 { 7 } " + simple, "invalid or duplicate worker"),
        "worker_missing": ("fn main() -> u8 { rt_spawn(0, 1) as u8 }", "spawn needs"),
    }.items():
        build(work, "reject_" + name, source, why)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=40, help="runs per threaded example")
    args = parser.parse_args()
    require(args.repeat > 0, "repeat must be positive")
    require((platform.system(), platform.machine()) == ("Linux", "aarch64"), "native ARM64 required")
    print("Linux", platform.release(), platform.machine(), "page size", os.sysconf("SC_PAGE_SIZE"))
    os.nice(10)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with tempfile.TemporaryDirectory(prefix="rattle-linux-native-") as tmp:
        work = Path(tmp)
        os.environ.update(LC_ALL="C.UTF-8", ANTT_CACHE_DIR=str(work / "cache"), TMPDIR=tmp,
                          PYTHONDONTWRITEBYTECODE="1")
        positives(work, args.repeat)
        faults(work)
        refusals(work)
    print("PASS native Linux integration, strace, guarded traps and source refusals")


if __name__ == "__main__":
    main()
