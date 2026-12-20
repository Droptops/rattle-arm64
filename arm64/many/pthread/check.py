#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Native Linux/AArch64 pthread stress and cleanup checks."""
import ctypes
import errno
import hashlib
import os
from pathlib import Path
import platform
import re
import resource
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
COUNTS = (1, 2, 3, 8, 32, 64, 128)
MODES = ("free", "contend", "stagger", "sleep", "mismatch")
ENV = dict(os.environ, LC_ALL="C", ASAN_OPTIONS="detect_leaks=1:halt_on_error=1",
           UBSAN_OPTIONS="halt_on_error=1:print_stacktrace=1", TSAN_OPTIONS="halt_on_error=1")


def check(ok, why):
    if not ok:
        raise RuntimeError(why)


def run(cmd, timeout=30):
    return subprocess.run(cmd, capture_output=True, text=True, env=ENV, timeout=timeout)


def build(work, name, *extra):
    exe = work / name
    flags = ["-march=armv8.1-a+lse", "-pthread", "-std=c11", "-Wall", "-Wextra", "-Werror",
             "-fno-omit-frame-pointer", "-g", *extra]
    subprocess.run(["gcc", *flags, HERE / "writers.c", "-o", exe], env=ENV, check=True, timeout=20)
    return exe


def validate(p, count, mode, failure):
    status = 42 if failure == "none" else 1 if failure == "map" else 2
    why = (p.args, p.returncode, p.stdout, p.stderr)
    check(p.returncode == status and not p.stderr and len(p.stdout.splitlines()) == 1, why)
    row = {k: int(v, 0) for k, v in (item.split("=") for item in p.stdout.split())}
    check(row["status"] == status and row["request"] == count, why)
    if status == 1:
        check(row["map_errno"] == errno.ENOMEM and not any(row[k] for k in ("made", "joined", "unmap")), why)
        return row
    made = count if status == 42 else int(failure)
    check(row["create_errno"] == (0 if status == 42 else errno.EAGAIN), why)
    check(row["address"] > 0 and row["address"] % 4096 == 0 and row["unmap"] == 1, why)
    check(all(row[k] == made for k in ("made", "joined", "old_distinct", "final")), why)
    check(row["waits"] == row["blocked"] + row["eagain"] + row["eintr"], why)
    if status == 42:
        check(1 <= row["seen"] <= count, why)
        if mode == "stagger":
            check(row["waits"] == 0 and row["seen"] == count, why)
        if mode == "mismatch":
            check(row["eagain"] >= 1, why)
    else:
        check(row["seen"] == row["waits"] == 0, why)
    return row


def exercise(exe, counts, repeats):
    totals = dict(runs=0, workers=0, failures=0, blocked=0, eagain=0, woken=0)

    def trial(n, mode, failure="none"):
        row = validate(run([exe, str(n), mode, str(failure)]), n, mode, failure)
        totals["runs"] += 1
        totals["workers"] += row["joined"]
        totals["failures"] += int(failure != "none")
        for key in ("blocked", "eagain", "woken"):
            totals[key] += row.get(key, 0)

    for n in counts:
        for mode in MODES:
            for _ in range(repeats if mode == "contend" else 1):
                trial(n, mode)
        trial(n, "free", "map")
        for pos in (range(n) if n <= 8 else (0, n // 2, n - 1)):
            trial(n, "contend", pos)
        # Each earlier worker has already published before the next create.
        trial(n, "stagger", n - 1)
    check(totals["blocked"] and totals["eagain"] and totals["woken"], totals)
    print("PASS", exe.name, "counts", counts, "schedules", MODES, totals)


def trace(work, exe, name, mode, failure, inject=None):
    path = work / name
    cmd = ["strace", "--kill-on-exit", "-ff", "-qq", "-o", path,
           "-e", "trace=clone3,clone,mmap,munmap,futex"]
    if inject:
        cmd += ["-e", "inject=" + inject]
    p = run([*cmd, exe, "3", mode, "none"])
    row = validate(p, 3, mode, failure)
    files = {int(f.suffix[1:]): f.read_text().splitlines() for f in work.glob(name + ".*")}
    mapping = "mmap(NULL, 4096, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANONYMOUS, -1, 0)"
    main, = [lines for lines in files.values() if any(line.startswith(mapping) for line in lines)]
    if inject:
        check(sum("(INJECTED)" in x for x in main) == 1, main)
    if failure == "map":
        check(any(x.startswith(mapping) and "ENOMEM" in x and "(INJECTED)" in x for x in main), main)
        check(len(files) == 1, files)
        print("PASS strace", name, inject, p.stdout.strip())
        return
    addr = hex(row["address"])
    base = next(i for i, x in enumerate(main) if x.startswith(mapping) and x.endswith("= " + addr))
    unmap = next(i for i, x in enumerate(main) if x.startswith(f"munmap({addr}, 4096)") and x.endswith("= 0"))
    calls = [x for x in main[base+1:unmap] if re.match(r"clone3?\(", x)]
    grants = [x for x in calls if re.search(r"= [1-9][0-9]*$", x)]
    check(len(grants) == row["made"] == len(files) - 1, calls)
    for grant in grants:
        worker = files[int(grant.split()[-1])]
        check("CLONE_THREAD" in grant and "CLONE_VM" in grant, grant)
        wakes = [line for line in worker if line.startswith(f"futex({addr}, FUTEX_WAKE_PRIVATE, 1)")]
        check(len(wakes) == 1 and re.search(r"= [01]$", wakes[0]), worker)
    waits = [line for line in main if line.startswith(f"futex({addr}, FUTEX_WAIT_PRIVATE, 0, NULL)")]
    check(len(waits) == row["waits"], waits)
    if mode == "mismatch" and failure == "none":
        check(any("EAGAIN" in line for line in waits), waits)
    if failure != "none":
        check(any("EAGAIN" in line and "(INJECTED)" in line for line in calls), calls)
    print("PASS strace", name, inject, p.stdout.strip())
    for line in (main[base], *waits, main[unmap]):
        print("   ", line)
    return sum(line.startswith("mmap(") for line in main[:base+1]), grants[0].split("(")[0]


def main():
    check((platform.system(), platform.machine(), os.sysconf("SC_PAGE_SIZE")) ==
          ("Linux", "aarch64", 4096), "requires native Linux/AArch64 and 4096-byte pages")
    getauxval = ctypes.CDLL(None).getauxval
    getauxval.argtypes = [ctypes.c_ulong]
    getauxval.restype = ctypes.c_ulong
    check(getauxval(16) & (1 << 8), "missing FEAT_LSE")
    os.umask(0o077)
    os.nice(10)
    os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:4])
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    print(platform.node(), platform.machine(), platform.release(), "CPUs", sorted(os.sched_getaffinity(0)))
    print("writers.c SHA256", hashlib.sha256((HERE / "writers.c").read_bytes()).hexdigest())
    with tempfile.TemporaryDirectory(prefix="many-pthread-") as tmp:
        work = Path(tmp)
        exe = build(work, "native", "-O2")
        asm = run(["objdump", "-d", exe])
        for instruction in ("ldaddal", "ldar"):
            op = next(line for line in asm.stdout.splitlines() if f"\t{instruction}\tw" in line)
            print("PASS instruction", op.strip())
        exercise(exe, COUNTS, 6)
        ordinal, kind = trace(work, exe, "sleeper", "sleep", "none")
        trace(work, exe, "race", "mismatch", "none")
        trace(work, exe, "mapping", "free", "map", f"mmap:error=ENOMEM:when={ordinal}")
        trace(work, exe, "late", "stagger", 2, f"{kind}:error=EAGAIN:when=3")
        for n, fail in (("0", "none"), ("257", "none"), ("3", "3")):
            bad = run([exe, n, "free", fail])
            check(bad.returncode == 80 and bad.stderr.startswith("FAILED"), bad)
        print("PASS malformed count and invalid refusal controls")
        san = build(work, "asan-ubsan", "-O1", "-fsanitize=address,undefined")
        exercise(san, COUNTS, 1)
        tsan = build(work, "tsan", "-O1", "-fsanitize=thread")
        probe = run([tsan, "3", "contend", "none"])
        if probe.returncode == 66 and probe.stderr.startswith("FATAL: ThreadSanitizer: unexpected memory mapping"):
            print("UNAVAILABLE", probe.stderr.strip(), "before test startup")
        else:
            validate(probe, 3, "contend", "none")
            exercise(tsan, (1, 3, 8, 32), 1)
    print("PASS pthread runtime checks")


if __name__ == "__main__":
    main()
