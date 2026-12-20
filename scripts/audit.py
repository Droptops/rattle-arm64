#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the recorded v8 evidence offline. No compiler or proof checker runs."""

import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
CAPTURE = ROOT / "arm64/interleavings/arm/evidence/capture.tar.gz"
END = "PASS v8 graph-backed counter, projected graphs, interleavings and pthread probes"
SUITES = {
    "flow": ([45062], 12, "PASS 28 axiom-free kernel reports and 12 rejected changes"),
    "arm": ([7501], 11, "PASS 11 negative controls"),
    "mir": ([10573, 43863], 22, "PASS 26 axiom-free kernel reports and 22 rejected changes"),
    "pthread": ([5914], 7, "PASS 37 glibc AArch64 path results checked by both kernels, no theorem axioms"),
}


def require(ok, message):
    if not ok:
        sys.exit(f"FAIL {message}")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_record(machine, capture):
    log = (EVIDENCE / f"{machine}.txt").read_text(encoding="utf-8")
    require(log.startswith(f"v8 replay extract  {machine}\n"), f"{machine} label")
    require(re.search(r"^Linux \S+ aarch64$", log, re.M), f"{machine} architecture")
    head, marker, tail = log.partition(END)
    require(marker, f"{machine} suite completion")
    tools = {name: sha for sha, name in re.findall(
        r"^([0-9a-f]{64})  (antt|antt-core|libc\.so\.6)$", head, re.M)}
    require(set(tools) == {"antt", "antt-core", "libc.so.6"}, f"{machine} tool digests")
    require(f"Pinned libc.so.6 {tools['libc.so.6']} build " in head, f"{machine} glibc pin")

    header, *parts = head.split("\nRunning ")
    require(len(parts) == len(SUITES), f"{machine} suite count")
    for (name, (sizes, count, summary)), section in zip(SUITES.items(), parts):
        scope = f"{machine} {name}"
        require(section.startswith(name + "\n"), f"{scope} sequence")
        kernels = re.findall(r"^kernel: (\w+)$", section, re.M)
        checked = re.findall(r"^checked: (\d+) items$", section, re.M)
        require(kernels == ["new", "proved"] * len(sizes), f"{scope} kernels")
        require(list(map(int, checked)) == sizes, f"{scope} item counts")
        rejections = re.findall(r"^PASS rejected .+$", section, re.M)
        require(len(rejections) == len(set(rejections)) == count, f"{scope} negative controls")
        require(summary in section.splitlines(), f"{scope} result")

    for result in (
        '"ArmFlow.Certificate.compiled"',
        f"Capture SHA256 {capture}",
        "Graph inventory 90 programs 1014 executions",
        "Tables 530 classification proposed",
        "PASS 1067 axiom-free roots in both kernels 1014 accepted projections {'serial': 979, 'weak': 35}",
        "PASS rejected lost-wake in mismatch",
        "PASS native fast, delayed EAGAIN, blocked, free race, retries, error and fallback probes",
    ):
        require(result in head, f"{machine} missing {result}")

    if machine == "DGX-Spark":
        require("PASS patch reapplied to clean git archive" in header, "Spark base replay")
        require("PASS v8 clean replay and worker compiler regression" in tail, "Spark regression")
        binary = re.search(r"^PASS exact 8 writers 364 bytes SHA256 ([0-9a-f]{64})$", tail, re.M)
        require(binary and f"PASS sealed ELF 8 writers x 1 exit 42 {binary[1]}" in tail, "Spark ELF")
    print(f"PASS {machine} recorded kernel results and 52 negative controls")
    return tools


def main():
    files = [EVIDENCE / f"{machine}.txt" for machine in ("DGX-Spark", "ASUS-GX10")]
    replay = EVIDENCE / "Spark-replay.txt"
    expected = [f"{digest(path)}  {path.name}" for path in [*files, replay]]
    require((EVIDENCE / "SHA256SUMS").read_text(encoding="ascii").splitlines() == expected,
            "replay extract checksums")
    capture = digest(CAPTURE)
    spark, gx10 = (check_record(path.stem, capture) for path in files)
    require(spark == gx10, "tool or glibc hash mismatch")
    text = replay.read_text(encoding="utf-8")
    for name, sha in spark.items():
        require(f"{sha}  {name}" in text.splitlines(), f"Spark replay {name}")
    require("PASS native execution returned 21" in text and END in text, "Spark replay")
    require("Rejected controls counted in the original log: 52" in text, "Spark replay controls")
    print("PASS recorded Spark Euclid and interleaving replay")
    print("PASS capture, matching recorded tool and glibc hashes, Spark eight-writer regression")
    print("Offline evidence only. No native checks or proofs were run.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, UnicodeError) as error:
        sys.exit(f"FAIL {error}")
