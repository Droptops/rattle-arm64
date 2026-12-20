#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build and execute the 1020 closed, one-word ARM64 thread variants.

Only MOVZ W1,#k at instruction 32 may differ from the four hash-pinned
programs. Linux failure exits 1 and 2 coincide with valid results, so
these eight images get an additional run with traced resource decisions.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import runpy
import struct
import tempfile

HERE = Path(__file__).resolve().parent
NATIVE = runpy.run_path(str(HERE / "check.py"))
check = NATIVE["check"]
MOV = 176 + 4 * 32
SOURCE = "    mov w1, #42\n"


def assemble(work, name, source, baseline, k):
    check(1 <= k <= 255 and source.count(SOURCE) == 1, "expected one release literal")
    asm = source.replace(SOURCE, f"    mov w1, #{k}\n")
    image = NATIVE["ASSEMBLE"](work, asm)
    # Check the native assembly against a separately computed MOVZ encoding.
    # The pinned baseline accounts for every ELF header and instruction byte.
    expected = bytearray(baseline)
    struct.pack_into("<I", expected, MOV, 0x52800001 | (k << 5))
    check(image == expected, f"unexpected code for {name} {k}")
    return image


def confirm_resources(fd, k):
    record = NATIVE["trace"](fd, "")
    traces = record["traces"]
    parents = [lines for lines in traces.values() if lines and lines[0].startswith("execve(")]
    check(record["status"] == k and len(traces) == 2 and len(parents) == 1, record)
    calls = parents[0][1:]
    check(len(calls) >= 3 and calls[0].startswith(NATIVE["MAP"] + " = 0x")
          and calls[1].startswith(NATIVE["CLONE"] + " = "), record)
    page = int(calls[0].split(" = ")[1], 16)
    tid = int(calls[1].split(" = ")[1])
    check(0 < page < (1 << 48) and page % 4096 == 0 and tid > 0 and tid in traces
          and traces[tid] is not parents[0], record)
    check(re.fullmatch(rf"exit_group\({k}\)\s+= \?", calls[-1]), record)
    return record


def run(name, image, k):
    seals = fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL
    fd = os.memfd_create(name, os.MFD_ALLOW_SEALING | os.MFD_CLOEXEC)
    try:
        check(os.write(fd, image) == len(image), "short write")
        os.fchmod(fd, 0o500)
        fcntl.fcntl(fd, fcntl.F_ADD_SEALS, seals)
        check(fcntl.fcntl(fd, fcntl.F_GET_SEALS) & seals == seals, "missing seals")
        data = os.pread(fd, len(image) + 1, 0)
        check(data == image, "sealed image changed")
        status = NATIVE["launch"](fd)
        check(status == k, f"{name} k={k} exited {status}")
        trace = confirm_resources(fd, k) if k in (1, 2) else None
        return {"name": name, "k": k, "sha256": hashlib.sha256(data).hexdigest(),
                "returncode": status, "size": len(data), "trace": trace}
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", type=Path, required=True, help="new JSON receipt file")
    args = parser.parse_args()
    check(not args.save.exists() and args.save.parent.is_dir(), "choose a new file in an existing directory")
    os.umask(0o077)
    os.nice(10)
    os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:3])
    NATIVE["host"]()
    rows = []
    with tempfile.TemporaryDirectory(prefix="rattle-family-") as tmp:
        work = Path(tmp)
        for name in NATIVE["IMAGES"]:
            source = (HERE / f"{name}.s").read_text()
            baseline = NATIVE["build"](work, name, None)
            check(struct.unpack_from("<I", baseline, MOV)[0] == 0x52800541, "MOVZ W1,#42")
            for k in range(1, 256):
                image = assemble(work, name, source, baseline, k)
                rows.append(run(name, image, k))
            print(f"PASS {name} 255 direct exits, extra successful mmap and clone traces at k=1,2",
                  flush=True)
    check(len({row["sha256"] for row in rows}) == len(rows) == 1020, "expected 1020 distinct images")
    receipt = {"host": platform.node(), "arch": platform.machine(), "kernel": platform.release(),
               "count": len(rows), "images": rows}
    with args.save.open("x") as out:
        json.dump(receipt, out, indent=2)
        out.write("\n")
    print("PASS 1020 distinct sealed images", args.save.resolve())


if __name__ == "__main__":
    main()
