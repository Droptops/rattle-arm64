#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fail closed on unsupported sources, false claims and corrupt bundles."""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "rattle-cert"


def reject(label, args, needle):
    result = subprocess.run([TOOL, *args], capture_output=True, text=True, timeout=600)
    log = result.stdout + result.stderr
    if result.returncode != 1 or needle not in log or "PASS" in log:
        raise RuntimeError(label + " unexpectedly accepted or wrong failure " + log[:700])
    print("PASS reject", label, "|", needle, flush=True)


def main(folder):
    source, dest = folder / "input.rt", folder / "bad"
    build = ["build", source, "-o", dest]
    text = (ROOT / "claims/literal.rt").read_text()
    for label, contents, reason in [
        ("wrong contract", text.replace("≡ 42", "≡ 43"), "TypeMismatch"),
        ("contract in comment", "fn main() -> u8 { 42 } // ensures { result ≡ 42 }\n", "main must carry"),
        ("contract on helper", text.replace("main", "other") + "fn main() -> u8 { 42 }\n", "main must carry"),
        ("extra contract", text.replace("ensures", "requires { true } ensures"), "unsupported annotation"),
        ("no contract", "fn main() -> u8 { 42 }\n", "expected exactly one"),
        ("non-byte result", text.replace("≡ 42", "≡ 256"), "outside u8"),
        ("no downgrade", "fn main() -> u8 ensures { result ≡ 2 } { let mut a = 1u8; while a < 2 { a = a + 1; } a }\n", "no universal MIR proof for loop"),
    ]:
        source.write_text(contents)
        reject(label, build, reason)
        if dest.exists():
            raise RuntimeError("refusal left a bundle")
    good = folder / "good"
    subprocess.run([TOOL, "build", ROOT / "claims/literal.rt", "-o", good], check=True, timeout=600)
    reject("requested source", ["check", good, "--source", source], "bundle and requested source differ")
    reject("overwrite", ["build", source, "-o", good], "output already exists")
    for label, file, edit, reason in [
        ("ELF entry", "program", lambda b: b[:24] + bytes([b[24] ^ 4]) + b[25:], "TypeMismatch"),
        ("MOV 42 to 43", "program", lambda b: b.replace(
            struct.pack("<I", 0x52800549), struct.pack("<I", 0x52800569), 1), "TypeMismatch"),
        ("source body", "source.rt", lambda b: b.replace(b"{ 42 }", b"{ 43 }"), "TypeMismatch"),
        ("proof", "Proof.antt", lambda b: b.replace(b"refl", b"hole", 1), "noncanonical Proof.antt"),
        ("report", "report.json", lambda b: b.replace(b"42", b"43", 1), "noncanonical report.json"),
    ]:
        copy = shutil.copytree(good, folder / label)
        path = copy / file
        raw = path.read_bytes()
        modified = edit(raw)
        if raw == modified:
            raise RuntimeError("mutation had no effect " + label)
        path.write_bytes(modified)
        reject(label, ["run", copy], reason)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="cert-negative-") as scratch:
        main(Path(scratch))
