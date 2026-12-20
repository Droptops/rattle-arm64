#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that job and PLT mutations fail at proof obligations on the pair example."""
import argparse
from pathlib import Path
import re
import runpy
import struct
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
W = runpy.run_path(str(HERE/"wrappers.py"))
V = W["V"]
check = V["check"]


def controls(folder, tmp):
    elf, source, api, info, _ = runpy.run_path(str(HERE/"mutations.py"))["fixture"](folder)
    raw = elf.read_bytes()
    image = tmp/"app"
    image.write_bytes(raw)
    (tmp/"input.rt").write_bytes(source)
    V["configure"](tmp)
    spec, _ = W["attach"](tmp, V["hint"](api, source, info), info)
    env = V["elaborate"](tmp, spec)
    data = W["extract"](image, info)
    base, end, off = V["text_segments"](raw)
    tests = [
        ("spawn", 14, 0xa9005276, 0xa9005676, "spawning"),
        ("spawn", 26, 0x91008260, 0x91006260, "spawning"),
        ("spawn", 27, 0xd2800001, 0xd2800021, "spawning"),
        ("callback", 4, 0xa9400400, 0xa9408400, "forward"),
        ("callback", 7, 0xf9000e61, 0xf9000a61, "returned"),
        ("callback", 8, 0xd2800000, 0xd2800020, "returned"),
        ("join", 13, 0x9100a274, 0x91008274, "traverse"),
        ("join", 24, 0xf9000280, 0xf9000680, "remove"),
        ("join", 30, 0xd2800001, 0xd2800021, "joining"),
        ("join", 33, 0xf9400e74, 0xf9400a74, "release"),
    ]
    # A real PLT load, still valid ARM64, relocated to an adjacent GOT entry.
    index = data["pltText"].index(0xf947de11)
    tests.append(("plt", index, 0xf947de11, 0xf947da11, "joining"))
    file = tmp/"src/Lib.antt"
    for block, idx, original, new, goal in tests:
        changed = bytearray(raw)
        pc = data[block+"PC"] - W["BASE"] + idx*4
        pos = off + pc - base
        check(base <= pc < end and struct.unpack_from("<I", raw, pos)[0] == original, "wrong control PC")
        struct.pack_into("<I", changed, pos, new)
        image.write_bytes(changed)
        update = W["extract"](image, dict(info, image=V["sha"](changed)))
        name = block+"Text"
        before, after = (name+" = "+V["integer_list"](rows[name]) for rows in (data, update))
        check(before != after and spec.count(before) == 1, "inert mutation")
        file.write_text(spec.replace(before,after))
        fail = subprocess.run([V["TOOLS"]/"antt", "check", *V["LIMITS"], tmp/"src"],
                              capture_output=True, text=True, env=env, timeout=360)
        msg = fail.stdout+fail.stderr
        check(fail.returncode == 1 and re.search("TypeMismatch: .*?in "+chr(96)+goal+chr(96), msg),
              f"wrong failure for {block}+{idx*4} {goal}\n"+msg[:1300])
        print(f"PASS rejected wrapper {block}+{idx*4} {original:x} -> {new:x} in {goal}", flush=True)
    print("PASS", len(tests), "linked wrapper mutations")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    with tempfile.TemporaryDirectory(prefix="rattle-wrappers-") as temp:
        controls(parser.parse_args().folder.resolve(), Path(temp))
