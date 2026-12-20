#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Negative controls on a successful validate.py output for samples/pair.rt.

The original source, MIR, ELF, and validation project remain read-only.
AnTT checks each change against the same obligations as the positive run.
"""

import argparse
import copy
import json
import os
from pathlib import Path
import re
import runpy
import struct
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
V = runpy.run_path(str(HERE / "validate.py"))
LINUX = V["LINUX"]
require = V["check"]


def fixture(folder):
    source = (folder / "input.rt").read_bytes()
    require(source == (HERE / "samples/pair.rt").read_bytes(), "expected validator output for pair.rt")
    elf = folder / "app"
    table = LINUX["linux_abi"].calls()
    abi = LINUX["catalog"](table)
    names = set(re.findall(r"\b(?:sys|rt)_\w+\b", source.decode("ascii")))
    bindings = {k: abi[k] for k in names}
    api = LINUX["declarations"](bindings)
    program = LINUX["decode"]((folder / "mir").read_text())
    backend = LINUX["Backend"](program, bindings, table)

    def extract(path):
        return V["extract"](path, program, backend, table)

    original = extract(elf)
    facts = json.loads((folder / "facts.json").read_text())
    require(json.loads(json.dumps(original)) == facts, "fresh ELF extraction differs from facts.json")
    require([k for k, _ in original["jobs"]] == [3, 9], "unexpected pair.rt dispatch keys")
    require(source.count(b"19") == 1, "literal edit ambiguous")
    return elf, source, api, original, extract


def variants(work, elf, source, api, original, extract):
    """Produce the altered validator modules. Mutated ELFs are never executed."""
    hint = V["hint"]
    yield "source literal 19 -> 18", "text", hint(api, source.replace(b"19", b"18"), original)

    data = copy.deepcopy(original)
    (i, first), (j, second) = data["imports"][:2]
    data["imports"][:2] = [(i, second), (j, first)]
    yield "interchanged import names", "text", hint(api, source, data)

    data = copy.deepcopy(original)
    data["trap"] += 1
    yield "invalid trap address", "target", hint(api, source, data)

    raw = elf.read_bytes()
    base, end, offset = V["text_segments"](raw)
    dispatch = original["dispatch"]
    first_id = original["jobs"][0][1]
    _, pc, words = next(f for f in original["functions"] if f[0] == first_id)

    def edit(*changes):
        mutated = bytearray(raw)
        for address, old, new in changes:
            require(base <= 4 * address <= end - 4, "word outside executable segment")
            pos = offset + 4 * address - base
            require(struct.unpack_from("<I", raw, pos)[0] == old != new, "wrong original opcode")
            struct.pack_into("<I", mutated, pos, new)
        path = work / "changed.elf"
        path.write_bytes(mutated)
        data = extract(path)
        require(data["image"] != original["image"], "no ELF change")
        return data

    def opcode(predicate):
        index, word = next((index, word) for index, word in enumerate(words) if predicate(word))
        return pc + index, word

    addr, mov = opcode(lambda w: w == 0xd2800269)  # MOVZ X9, #19
    addr_bl, call = opcode(lambda w: w >> 26 == 0x25)
    route = original["dispatcher"]
    for name, change in [
        ("worker MOVZ immediate", (addr, mov, mov ^ 32)),
        ("worker BL displacement", (addr_bl, call, call + 1)),
        ("main entry displacement", (original["entry"], original["main"], original["main"] + 1)),
        ("worker conditional branch", (dispatch + 3, route[3], route[3] + 32)),
        ("dispatcher BRK -> NOP", (original["trap"], 0xd4200000, 0xd503201f)),
    ]:
        field = "prologue" if dispatch <= change[0] <= original["trap"] else "text"
        if name == "main entry displacement":
            field = "arrival"
        yield name, field, hint(api, source, edit(change))

    # Change the linked comparison words AND the claimed job manifest
    # consistently. These must fail the resolved names coverage condition,
    # even though both sides of the word comparison agree.
    for description, keys in [("swapped worker keys", [9, 3]), ("duplicate worker key", [3, 3])]:
        changed = []
        for index, (old_key, _) in enumerate(original["jobs"]):
            slot = 2 + 2 * index
            word = route[slot]
            require(word == 0xf100013f + old_key * 1024, "expected dispatcher CMP")
            if old_key != keys[index]:
                changed.append((dispatch + slot, word, 0xf100013f + keys[index] * 1024))
        data = edit(*changed)
        data["jobs"] = [(key, job[1]) for key, job in zip(keys, data["jobs"])]
        yield description, "resolved", hint(api, source, data)


def run(folder, work):
    elf, source, api, original, extract = fixture(folder)
    print("pair.rt", V["sha"](source), "ELF", original["image"], flush=True)
    V["configure"](work)
    original_hint = V["hint"](api, source, original)
    path = work / "src/Lib.antt"
    env = dict(os.environ, ANTT_CACHE_DIR=str(work / "checked"))
    limits = V["LIMITS"].copy()
    limits[limits.index("-j") + 1] = "3"

    def check(module):
        path.write_text(module)
        return subprocess.run([V["TOOLS"] / "antt", "check", *limits, work / "src"],
                              text=True, capture_output=True, timeout=600, env=env)

    baseline = check(original_hint)
    require(baseline.returncode == 0, "unmodified fixture failed\n" + (baseline.stdout + baseline.stderr)[:1500])
    print("PASS original ELF, source and manifest", flush=True)
    count = 0
    for name, field, hint in variants(work, elf, source, api, original, extract):
        require(hint != original_hint, "inert control " + name)
        result = check(hint)
        msg = result.stdout + result.stderr
        match = re.search(r"Lib\.antt:(\d+):(\d+): TypeMismatch: .*?in `validated`", msg)
        require(result.returncode == 1 and match, f"expected TypeMismatch in validated for {name}\n{msg[:1400]}")
        row, column = map(int, match.groups())
        snippet = hint.splitlines()[row - 1]
        require(snippet.startswith("validated = record"), "rejected outside validation record")
        require(snippet[:column-1].endswith(field + " = ") and snippet[column-1:].startswith("refl"),
                f"unexpected obligation for {name}, expected {field} at {row}:{column}")
        print(f"PASS {name}: TypeMismatch in validated.{field} at {row}:{column}", flush=True)
        count += 1
    require(count == 10, "missing negative controls")
    print(f"PASS all {count} mutations failed validation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="output from validate.py samples/pair.rt")
    with tempfile.TemporaryDirectory(prefix="rattle-validation-") as temp:
        run(parser.parse_args().folder.resolve(), Path(temp))
