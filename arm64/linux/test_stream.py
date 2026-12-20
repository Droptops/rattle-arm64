#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Threaded streaming copy through a dynamically allocated ARM64 buffer."""
import hashlib
from pathlib import Path
import subprocess
import sys

exe = Path(sys.argv[1]).resolve(strict=True)
for size in (0, 1, 7, 4096, 65535, 65536, 65537, 1048576 + 9):
    data = (bytes(range(256)) * (1 + size // 256))[:size]
    r = subprocess.run([exe], input=data, capture_output=True, timeout=20)
    if r.returncode or r.stdout != data or r.stderr:
        raise RuntimeError((size, r.returncode, len(r.stdout)))
    print("PASS binary copy", size, hashlib.sha256(data).hexdigest())

# Real error after a read. A full device never accepts a write.
with open("/dev/full", "wb", buffering=0) as full:
    r = subprocess.run([exe], input=b"fail this write", stdout=full, timeout=10)
    if r.returncode != 1:
        raise RuntimeError(("write error", r.returncode))
print("PASS write failure returned 1")

with open("/dev/null", "wb") as bad:
    r = subprocess.run([exe], stdin=bad, capture_output=True, timeout=10)
    if r.returncode != 1 or r.stdout:
        raise RuntimeError(("read error", r.returncode))
print("PASS read failure returned 1")
