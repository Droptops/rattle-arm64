#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Exercise upstream AnTT's checked-in expectations with the native release
# executables. This is a regression suite, not a proof of checker soundness.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../../antt"
export PYTHONUTF8=1
exec timeout 240s nice -n 12 python3 -B -u - <<'PY'
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import os
import platform
import re
import subprocess
import tempfile

if (platform.system(), platform.machine(), os.sysconf("SC_PAGE_SIZE")) != ("Linux", "aarch64", 4096):
    raise SystemExit("Requires native AArch64 Linux with 4 KiB pages")
cpus = sorted(os.sched_getaffinity(0))[-3:]
os.sched_setaffinity(0, cpus)
print(platform.platform(), "CPU affinity", cpus)
tools = Path.cwd().parents[1] / "target/release"
antt = Path(os.getenv("ANTT", tools / "antt")).resolve()
core = Path(os.getenv("ANTT_CORE", tools / "antt-core")).resolve()
for tool in (antt, core):
    data = tool.read_bytes()
    if data[:6] != b"\x7fELF\x02\x01" or data[18:20] != b"\xb7\x00":
        raise SystemExit(f"Expected AArch64 ELF64 at {tool}")
    print(tool, hashlib.sha256(data).hexdigest())
del data

native = ["--allow-native-ext", "nat,char,string"]
# See docs/core-checker.md. The standalone reader reserves Prim, whereas
# these two tests exercise names permitted by the ordinary core text reader.
reserved = {Path("fixtures/accept/core") / name for name in (
    "OwnConstructorNamedPrimTwin.core.antt", "UsersNameUnderPrimTwin.core.antt")}


def run(tool, *args, want=0):
    out = subprocess.run([tool, *args, "--process-memory", "3GiB"],
                         text=True, capture_output=True, timeout=60)
    if out.returncode != want:
        raise RuntimeError(f"{out.args} expected {want}, got {out.returncode}\n"
                           + (out.stdout + out.stderr)[-1300:])
    return out


def golden(path, source, flags):
    sidecar = path.with_suffix(".nf")
    line = source.splitlines()[1]
    if line.startswith("-- nf: "):
        result = run(antt, "nf", "--no-cache", "--whole", *flags, path, line[7:])
        if result.stdout.rstrip() != sidecar.read_text().rstrip():
            raise ValueError(f"{path} disagrees with {sidecar}")
        return 1
    if sidecar.exists():
        raise ValueError(f"{path} missing -- nf header")
    return 0


def rejection(header):
    goal = re.fullmatch(r"-- expect: reject \[(\w+)\](?: (\S+))?", header)
    if goal is None:
        raise ValueError(header)
    return goal.groups()


def core_fixture(path):
    source = path.read_text()
    header = source.splitlines()[0]
    # Some core fixtures test axioms explicitly. Permit only the names in
    # this one fixture, in this one process. Never used on program proofs.
    axioms = re.findall(r"^axiom\s+([^\s:{(]+)", source, re.M)
    flags = ["--allow-axioms", ",".join(axioms)] if axioms else []
    if path.parts[1] == "accept":
        if header != "-- expect: accept":
            raise ValueError(path)
        if path in reserved:
            run(antt, "check", "--no-cache", "-j", "1", path)
            for kernel in ("new", "proved"):
                out = run(core, "--kernel", kernel, "-j", "1", path, want=1)
                if "no input may declare a name under Prim" not in out.stderr + out.stdout:
                    raise ValueError(f"{path} failed for an unexpected reason")
            return Counter(reserved=1)
        out = run(core, "--kernel", "both", "-j", "1", *flags, path)
        if not {"kernel: new", "kernel: proved", "passed"} <= set(out.stdout.splitlines()):
            raise ValueError(f"{path} incomplete recheck")
        return Counter(accepted=1, axiomatic=int(bool(axioms)), nf=golden(path, source, flags))
    # --kernel both stops at the first refusal. Run separately to require
    # both to refuse the same item. The proved kernel groups some diagnostics
    # differently. The new kernel must match the upstream error kind exactly.
    kind, name = rejection(header)
    stats = Counter(rejected=1)
    for kernel in ("new", "proved"):
        out = run(core, "--kernel", kernel, "-j", "1", *flags, path, want=1)
        text = out.stdout + out.stderr
        if name and not any('": ' + n + ':' in text for n in (name, f'"{name}"')):
            raise ValueError(f"{path} expected {name}: {text}")
        diag = re.search(r"\d+:\d+: (\w+):", text)
        if not diag or ("no proof" in text and "allow-axioms" in text):
            raise ValueError(f"{path} missing diagnostic: {text}")
        if diag[1] != kind:
            if kernel == "new":
                raise ValueError(f"{path} expected {kind}: {text}")
            stats["different_reason"] += 1
            stats[kind + " -> " + diag[1]] += 1
    return stats


def native_reject(path):
    kind, name = rejection(path.read_text().splitlines()[0])
    out = run(antt, "check", "-j", "1", "--no-cache", *native, path,
              want=3 if kind == "ResourceLimit" else 1)
    diagnostic = "unsolved ?" if kind == "Unsolved" else kind + ":"
    if not any(diagnostic in line and chr(96) + name + chr(96) in line
               for line in (out.stdout + out.stderr).splitlines()):
        raise ValueError(f"{path} expected {kind} at {name}: {out.stdout + out.stderr}")
    return kind


def library(path, cache):
    os.environ["ANTT_CACHE_DIR"] = str(cache)
    run(antt, "check", "-j", "3", *native, path)
    result = run(core, "--kernel", "both", "-j", "3", *native, cache)
    lines = result.stdout.splitlines()
    if not {"kernel: new", "kernel: proved", "passed"} <= set(lines):
        raise ValueError(result.stdout + result.stderr)
    print("PASS both kernels", path, *[s for s in lines if s.startswith(("checked:", "native extensions"))])


with tempfile.TemporaryDirectory(prefix="rattle-kernel-") as scratch:
    work = Path(scratch).resolve()
    os.environ["ANTT_CACHE_DIR"] = str(work / "isolated")
    cases = sorted(p for folder in ("accept", "reject")
                   for p in (Path("fixtures") / folder).rglob("*.core.antt"))
    good, bad = (sorted(p for p in Path("fixtures/native", area).glob("*.antt")
                        if p.name != "Lib.antt") for area in ("accept", "reject"))
    if (len(cases), len(good), len(bad)) != (2293, 49, 44):
        raise ValueError("Unexpected fixture counts for the pinned AnTT revision")
    with ThreadPoolExecutor(max_workers=len(cpus)) as pool:
        counts = Counter()
        for result in pool.map(core_fixture, cases):
            counts.update(result)
        print("PASS core fixture verdicts", dict(counts))
        failures = Counter(pool.map(native_reject, bad))
    normal = sum(golden(p, p.read_text(), native) for p in good)
    if counts["nf"] != 93 or normal != 3:
        raise ValueError("Missing normal-form expectations")
    print("PASS native negative fixtures", dict(failures))
    print("PASS normal forms", counts["nf"], "core and", normal, "native")
    if any(p.read_text().splitlines()[0] != "-- expect: accept" for p in good):
        raise ValueError("Unexpected native fixture header")
    library("fixtures/native/accept", work / "positive")
    library("lib/native/src", work / "nat")
    library("lib/native-text/src", work / "text")
    print("PASS native AnTT regression checks")
PY
