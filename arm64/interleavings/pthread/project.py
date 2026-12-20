# SPDX-License-Identifier: Apache-2.0
"""Mount the pinned libc project with a write journal and additional bytes."""
import json
import hashlib
from pathlib import Path
import runpy
import shutil
import sys

HERE = Path(__file__).resolve().parent
LIB = runpy.run_path(str(HERE.parents[1]/"general/libc/extract.py"))


def edit(file, before, after):
    text = file.read_text()
    if text.count(before) != 1:
        raise RuntimeError(f"Expected unique source fragment {before!r} in {file}")
    file.write_text(text.replace(before, after))


EXTRA = [
    (0x28660, 0x2868c), (0x81d20, 0x81d3c), (0x853d0, 0x853e4),
    (0x859bc, 0x859c8), (0x86278, 0x862f0), (0x863ac, 0x863b4),
    (0x8713c, 0x87170), (0x871d0, 0x87204), (0xeb7c0, 0xeb824),
    (0xeb8a8, 0xeb8f4), (0xeb950, 0xeb98c),
]


def more(data, out):
    emit = LIB["generate"]
    old = emit.__globals__["RANGES"]
    try:
        emit.__globals__["RANGES"] = EXTRA
        emit(data, out)
    finally:
        emit.__globals__["RANGES"] = old


def generate_project(dest):
    dest = Path(dest).resolve()
    lib = dest / "glibc"
    LIB["generate_project"](lib)
    # Add a journal. Each set on a modeled memory slot contributes its
    # address, including both halves of pair stores. No instruction reads it.
    edit(lib/"src/Machine.antt", "  pub atomic : List Atomic",
         "  pub journal : List ℕ\n  pub atomic : List Atomic")
    edit(lib/"src/Machine.antt", "ram = set c.ram a v",
         "ram = set c.ram a v; journal = a ∷ c.journal")
    edit(lib/"src/Join.antt", "  atomic = [];", "  atomic = []; journal = [];")
    for name in ("child", "granted", "prepared"):
        edit(lib/"src/Create.antt", "abbrev " + name + " :", "abbrev pub " + name + " :")
    for name in ("auto", "spec", "patch", "fixed", "first", "on"):
        file = lib/"src/Loop.antt"
        prefix = 'abbrev ' if name not in ('spec','fixed') else ''
        edit(file, "\n"+prefix+name+" :", "\n"+prefix+"pub "+name+" :")
    manifest = json.loads((lib/"antt-project.json").read_text())
    manifest["mounts"]["GlibcJoin"] = str(lib)
    manifest["name"] = "PthreadRace"
    (dest/"antt-project.json").write_text(json.dumps(manifest) + "\n")
    shutil.copytree(HERE/"src", dest/"src")
    data = LIB["LIB"].read_bytes()
    LIB["require"](hashlib.sha256(data).hexdigest() == LIB["SHA"], "extra image changed")
    more(data, dest / "src/ExtraImage.antt")


if __name__ == "__main__":
    generate_project(sys.argv[1])
