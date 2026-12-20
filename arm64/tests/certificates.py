#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build and replay all ARM64 certificates. Optionally retain or reuse evidence."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import argparse
import hashlib
import json
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "rattle-cert"
CASES = {
    "literal": 42, "branch": 42, "call": 42, "answer": 42, "select": 37, "local": 33,
    "larger": 42, "larger_alt": 83, "euclid": 21, "euclid_alt": 17,
    "triangular": 55, "triangular_alt": 28,
}


def check(args, folder, name):
    source = ROOT / f"claims/{name}.rt"
    dest = folder / name
    expected = CASES[name]
    if not args.replay:
        subprocess.run([TOOL, "build", source, "-o", dest], check=True, stdout=subprocess.PIPE, timeout=900)
    result = subprocess.run([TOOL, "run", dest, "--source", source], stdout=subprocess.PIPE,
                            text=True, check=True, timeout=900)
    report = json.loads((dest / "report.json").read_text())
    mode = "direct" if name in ("literal", "branch", "call") else "separation"
    digest = hashlib.sha256((dest / "program").read_bytes()).hexdigest()
    if not (report["upstream_IsVerified"] and report["upstream_MayEnd"]
            and not report["upstream_IsCompiledFrom"] and report["mode"] == mode
            and report["arm64_IsCompiledFrom"] and report["upstream_IsSafe"] and report["upstream_Explanation"]
            and "Proof.is_compiled_from" in report["theorems"] and "Proof.every_fair_run" in report["theorems"]
            and report["exit_status"] == expected and report["sha256"]["program"] == digest
            and "Proof.whole" in report["theorems"] and not report["axioms"]
            and f"PASS native execution returned {expected}\n" in result.stdout):
        raise RuntimeError(f"incorrect verdict for {name}")
    print(f"PASS {name} | {mode} | IsVerified + ARM64 IsCompiledFrom | both kernels | zero theorem axioms | "
          f"native exit {expected} | ELF sha256 {digest}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--replay", type=Path, help="directory of previously built certificates")
    inputs.add_argument("--save", type=Path, help="new directory for certificates")
    parser.add_argument("-j", type=int, choices=[1, 2], default=1)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        folder = args.replay or args.save or Path(tmp)
        if args.save:
            args.save.mkdir()
        with ThreadPoolExecutor(max_workers=args.j) as pool:
            list(pool.map(lambda name: check(args, folder, name), CASES))
    print(f"PASS {len(CASES)} certified ARM64 programs")


if __name__ == "__main__":
    main()
