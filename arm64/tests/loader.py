#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check Loader.antt against canonical bundles and mutated byte lists.

The script reads program bytes only. It never executes the test programs.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import struct
import subprocess
import tempfile

ARM = Path(__file__).resolve().parents[1]
ROOT = ARM.parent
TOOLS = ROOT.parent / "target/release"
ANTT = Path(os.getenv("ANTT", TOOLS / "antt")).resolve()
CORE = Path(os.getenv("ANTT_CORE", TOOLS / "antt-core")).resolve()
HEADER = 176
LIMIT = 16384
LIMITS = ["-j", "4", "--step-limit", "2000000000", "--process-memory", "8GiB"]
PRELUDE = """from Prim.Native.Nat use ℕ
from std.List use List, [], ◌∷◌
from std.Path use refl, ◌≡◌
use RattleArmProof.Loader as Loader
"""


def literal(items):
    return "[ " + ", ".join(map(str, items)) + " ]" if items else "[]"


def loaded(image):
    words = [w for w, in struct.iter_unpack("<I", image[HEADER:])]
    return PRELUDE + f"""
abbrev pub image : List ℕ
image = {literal(image)}
abbrev pub words : List ℕ
words = {literal(words)}
pub loaded : Loader.Loaded image words
loaded = Loader.accept image words refl refl
"""


def reject(image):
    return PRELUDE + f"""from std.Option use none
pub refuses : Loader.load {literal(image)} ≡ none
refuses = refl
"""


def payload(image, code):
    result = bytearray(image[:HEADER]) + code
    for field in (96, 104):  # p_filesz and p_memsz
        struct.pack_into("<Q", result, field, len(result))
    return result


# label, page size, bottom and top of stack mapping, initial SP, expected validity
LAUNCHES = [
    ("Below", 4096, 65536, 200704, 131072, True),
    ("Above", 4096, 8388608, 8486912, 8454144, True),
    ("Overlap", 4096, 4194304, 4325376, 4259840, False),
    ("TooLittle", 4096, 65536, 131072, 131056, False),
    ("BadSP", 4096, 65536, 200704, 131073, False),
    ("BadPage", 65536, 65536, 262144, 131072, False),
    ("BadLo", 4096, 65535, 200704, 131072, False),
    ("BadHi", 4096, 65536, 200705, 131072, False),
    ("BeyondStack", 4096, 65536, 200704, 200720, False),
    ("BeyondVA", 4096, 65536, (1 << 48) + 4096, 131072, False),
]


def launch(image, page, low, high, sp, valid):
    verdict = "true" if valid else "false"
    result = "some (Loader.instructions image)" if valid else "none"
    return PRELUDE + f"""from std.Bool use {verdict}
from std.Option use {"some" if valid else "none"}
abbrev l : Loader.Launch
l = record {{ page_size = {page}; stack_lo = {low}; stack_hi = {high}; sp = {sp} }}
abbrev image : List ℕ
image = {literal(image)}
pub valid : Loader.valid image l ≡ {verdict}
valid = refl
pub starts : Loader.start image l ≡ {result}
starts = refl
"""


def check(work, bundles):
    programs = sorted(bundles.glob("*/program"))
    if not programs:
        raise SystemExit(f"No */program files under {bundles}")
    tests = {}
    images = []
    for index, program in enumerate(programs):
        if not program.is_file() or not HEADER < program.stat().st_size <= LIMIT:
            raise ValueError(f"Expected a canonical program at {program}")
        data = program.read_bytes()
        images.append(data)
        tests[f"Bundle{index}"] = loaded(data)
        print(f"Bundle{index} {len(data)} bytes {program}", flush=True)

    image = min(images, key=len)
    # Keep the headers consistent with altered payloads in these boundary tests.
    tests["MaxSize"] = loaded(payload(image, bytes(LIMIT - HEADER)))
    malformed = {
        "Empty": [], "NoCode": payload(image, b""), "PartialWord": payload(image, b"abc"),
        "Truncated": image[:-1], "Trailing": image + bytes(4),
        "OverByte": [*image[:-1], 256],
    }
    for label, data in malformed.items():
        tests[label] = reject(data)
    for offset in range(HEADER):
        changed = bytearray(image)
        changed[offset] ^= 2 if offset == 68 else 1  # executable text becomes writable
        tests[f"Header{offset}"] = reject(changed)
    for label, *args in LAUNCHES:
        tests[label] = launch(image, *args)

    project = {"name": "RattleArmProof", "native-extensions": ["nat", "char", "string"],
               "mounts": {"std": str(ROOT / "antt/lib"), "native": str(ROOT / "antt/lib/native")}}
    (work / "antt-project.json").write_text(json.dumps(project))
    src = work / "src"
    src.mkdir()
    (src / "Loader.antt").symlink_to(ARM / "proof/src/Loader.antt")
    (src / "Lib.antt").write_text("pub mod Loader\n" + "".join(f"pub mod {key}\n" for key in tests))
    for key, body in tests.items():
        (src / (key + ".antt")).write_text(body, encoding="utf8")

    cache = work / "cache"
    env = dict(os.environ, ANTT_CACHE_DIR=str(cache))
    result = subprocess.run([ANTT, "check", *LIMITS, src], env=env, timeout=150,
                            text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr[:2000] + result.stdout[-1000:])
    result = subprocess.run([CORE, "--kernel", "both", "--allow-native-ext", "nat,char,string",
                             *LIMITS, "--show", "RattleArmProof.Bundle0.loaded", cache],
                            env=env, text=True, capture_output=True, timeout=150)
    lines = (result.stdout + result.stderr).splitlines()
    if (result.returncode or not {"kernel: new", "kernel: proved", "passed"} <= set(lines)
            or not any(s.startswith("-- it rests on") and s.endswith("axioms: none") for s in lines)):
        raise RuntimeError("\n".join(lines[-20:]))
    print("\n".join(s for s in lines if s.startswith(
        ("kernel:", "checked:", "native extensions", "-- it rests on", "passed"))))
    print(f"PASS {len(tests)} loader cases including {len(images)} bundles, one maximum-size payload, "
          f"{HEADER} header mutations, {len(malformed)} malformed payloads and {len(LAUNCHES)} launches")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    defaults = [ROOT.parent / "v3-evidence/final", ROOT.parent / "certificates", ROOT.parent / "v2-evidence/final"]
    parser.add_argument("--bundles", type=Path,
                        default=next((p for p in defaults if any(p.glob("*/program"))), defaults[0]),
                        help="directory containing one subdirectory per bundle")
    args = parser.parse_args()
    if (platform.system(), platform.machine(), os.sysconf("SC_PAGE_SIZE")) != ("Linux", "aarch64", 4096):
        raise SystemExit("Requires native AArch64 Linux with 4 KiB pages")
    for binary in (ANTT, CORE):
        with binary.open("rb") as stream:
            prefix = stream.read(20)
        if prefix[:6] != b"\x7fELF\x02\x01" or prefix[18:20] != b"\xb7\x00":
            raise SystemExit(f"Expected AArch64 ELF64 at {binary}")
    os.nice(10)
    with tempfile.TemporaryDirectory(prefix="rattle-loader-") as folder:
        check(Path(folder), args.bundles.resolve())
