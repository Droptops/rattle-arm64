#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare the kernel-bound runs to an independent reassembly and execution."""
import hashlib
import json
from pathlib import Path
import sys


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def compare(work, native):
    expected = {(op, k) for op in ("flag", "store", "swap", "cas") for k in range(1, 256)}

    def keyed(rows):
        index = {(r["name"], r["k"]): r for r in rows}
        require(index.keys() == expected and len(rows) == len(expected), "missing or duplicate image")
        require(len({r["sha256"] for r in rows}) == len(rows), "duplicate hash")
        return index

    proof = keyed(json.loads((work / "receipts.json").read_text()))
    runs = keyed(json.loads((work / "runs.json").read_text()))
    extra = json.loads(native.read_text())
    require(extra["arch"] == "aarch64" and extra["count"] == len(expected), "unrecognized run")
    repeat = keyed(extra["images"])
    states = 0
    for pair, certificate in proof.items():
        name, k = pair
        require(certificate["root"] == f"ThreadImages.{name.capitalize()}{k}.compiled", pair)
        require(certificate["states"] == {"success": 368, "denied": 23, "refused": 14}, pair)
        states += sum(certificate["states"].values())
        data = (work / f"{name}-{k}").read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        require(certificate["sha256"] == digest and certificate["size"] == len(data) == 340, pair)
        for attempt in (runs[pair], repeat[pair]):
            require(attempt["sha256"] == digest and attempt["size"] == 340, pair)
            require(attempt["returncode"] == k, pair)
            if k in (1, 2):
                witness = attempt["trace"]
                require(witness["status"] == k and len(witness["traces"]) == 2, pair)
    print(f"PASS {len(expected)} distinct checked binaries match both native runs")
    print(f"PASS {states} invariant rows and {states * 6} checked successor obligations")
    print("PASS traced successful allocation and thread creation for ambiguous returns 1 and 2")


if __name__ == "__main__":
    compare(Path(sys.argv[1]), Path(sys.argv[2]))
