#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the A64 model against raw .text and exercise its refusal paths."""
from pathlib import Path
import json
import os
import resource
import signal
import struct
import subprocess
import tempfile

ARM = Path(__file__).resolve().parents[1]
ROOT = ARM.parent
TOOLS = ROOT.parent / "target/release"
ANTT = os.environ.get("ANTT", str(TOOLS / "antt"))
CORE = os.environ.get("ANTT_CORE", str(TOOLS / "antt-core"))

# Expectations are fixed before either the hardware or the model runs.
# None means the generated program should trap and the model must not return.
EXAMPLES = {"answer": 42, "larger": 42, "euclid": 21, "triangular": 55}
EXPRESSIONS = [
    ("((3u8 << 5u8) | 3u8) ^ 1u8", 98),
    ("((50000u32 * 80000u32) / 20000000u32) as u8", 200),
    ("255", 255),
    ("0", 0),
    ("if !(1u8 == 2u8) { 99 } else { 77 }", 99),
    ("((0xFFu8 & 0x37u8) >> 2u8) + 1u8", 14),
    ("0x81u8 << 1u8", 2),
    ("((1234u16 * 3u16) / 100u16) as u8", 37),
    ("91u8 - 33u8", 58),
    ("!170u8", 85),
    ("255u8 + 1u8", None),
    ("0u8 - 1u8", None),
    ("3u8 / 0u8", None),
    ("1u8 << 8u8", None),
    ("(2147483648u32 * 2u32) as u8", None),
    ("let x: u8; x", None),
    ("let x: u8; if true { x = 5; } x", 5),
    ("let x: u8; if false { x = 5; } x", None),
    ("256u16 as u8", None),
    ("if 19u8 <= 18u8 { 1 } else { 0 }", 0),
    ("if 200u8 > 20u8 { 1 } else { 0 }", 1),
    ("if 2u8 >= 2u8 { 1 } else { 0 }", 1),
    ("if 123u8 == 123u8 { 1 } else { 0 }", 1),
    ("if 123u8 != 123u8 { 1 } else { 0 }", 0),
    ("if 17u8 < 4u8 { 1 } else { 0 }", 0),
]

# Handwritten streams are checked only in the model, never run on hardware.
EXIT = [0xd2800ba8, 0xd4000001]  # mov x8, #93; svc #0
OK = [0x52800000] + EXIT  # mov w0, #0 followed by Linux exit


def stack_probe(last):
    # 16 × 4080 bytes plus the last allocation, then undo every allocation.
    sizes = [4080] * 16 + [last]
    return ([0xd10003ff | n << 10 for n in sizes]
            + [0x910003ff | n << 10 for n in reversed(sizes)] + OK)


PROBES = {
    "UnknownStatus": (EXIT, 20, None),
    "UnknownCall": ([0x52800000, 0xd4000001], 20, None),
    "Breakpoint": ([0xd4200000] + OK, 20, None),
    "NegativePC": ([0x17ffffff] + OK, 20, None),
    "PastEnd": ([0x14000020] + OK, 20, None),
    "Exhausted": (OK, 2, None),
    "ExactBudget": (OK, 3, 0),
    "BackEdge": ([0x14000000] + OK, 100, None),
    "OversizedWord": ([0x152800000] + EXIT, 20, None),
    "AbsentFrame": ([0x52800000, 0xb90003e0] + EXIT, 20, None),
    "Uninitialized": ([0xd10043ff, 0x52800000, 0xb94003e0, 0x910043ff] + EXIT, 20, None),
    "PastFrame": ([0xd10043ff, 0x52800000, 0xb90013e0, 0x910043ff] + EXIT, 20, None),
    "BadPop": ([0xd10043ff, 0x52800000, 0x910083ff] + EXIT, 20, None),
    "UnknownFlags": ([0x1a9f17e9] + OK, 20, None),
    "UnknownReturn": ([0xd65f03c0] + OK, 20, None),
    "Return42": ([0x52800540] + EXIT, 20, 42),
    # Store 42 as a word. Overwrite the low byte with 43, clear W0 and reload.
    "ByteAlias": ([0xd10043ff, 0x52800540, 0xb90003e0, 0x52800560, 0x390003e0,
                   0x52800000, 0xb94003e0, 0x910043ff] + EXIT, 20, 43),
    "PartialWrite": ([0xd10043ff, 0x52800540, 0x390003e0, 0xb94003e0, 0x910043ff] + EXIT, 20, None),
    "StackAtLimit": (stack_probe(256), 50, 0),
    "StackPastLimit": (stack_probe(272), 50, None),
    "MisalignedSP": ([0xd10023ff, 0x910023ff] + OK, 20, None),
    # With AND immediate, destination 31 means WSP. Reject writes to it.
    "WritesWSP": ([0x120003ff] + OK, 20, None),
    # CBZ W0 branches from word 4 back to word 2. Both B instructions skip ahead.
    "BackwardCBZ": ([0x52800000, 0x14000003, 0x52800540, 0x14000003,
                     0x34ffffc0, 0xd4200000] + EXIT, 20, 42),
    # X9 = 65536 * 65536. CBZ W9 and CBNZ X9 both skip a breakpoint.
    # MOV W9, W9 then clears the high half, so CBNZ X9 must fall through.
    "RegisterWidth": ([0x52800009, 0x72a00029, 0x2a0903ea, 0x9b0a7d29,
                       0x34000049, 0xd4200000, 0xb5000049, 0xd4200000,
                       0x2a0903e9, 0xb5000009] + OK, 20, 0),
}


def checked(args, env):
    proc = subprocess.run(args, env=env, capture_output=True, text=True, timeout=300)
    if proc.returncode:
        raise RuntimeError(f"{args} failed\n{proc.stdout}\n{proc.stderr}")
    return proc.stdout + proc.stderr


def native(work, env, source, expected):
    exe = work / source.stem
    checked([ARM / "rattle-arm64", "--experimental", source, "-o", exe], env)
    with exe.open("rb") as file:
        header = file.read(20)
    if header[:6] != b"\x7fELF\x02\x01" or header[18:20] != b"\xb7\x00":
        raise RuntimeError(f"{exe} is not an AArch64 executable")
    raw = exe.with_suffix(".text")
    checked(["objcopy", "-O", "binary", "--only-section=.text", exe, raw], env)
    words = [item[0] for item in struct.iter_unpack("<I", raw.read_bytes())]
    exit_status = subprocess.run([exe], timeout=5).returncode
    wanted = expected if expected is not None else -signal.SIGTRAP
    if exit_status != wanted:
        raise RuntimeError(f"{source.name} returned {exit_status}, expected {wanted}")
    return words, 5000, expected


def module(words, fuel, expected):
    use = "run" if expected is None else "run, sound, Exits"
    choice = "none" if expected is None else "some"
    answer = "none" if expected is None else f"some {expected}"
    result = f"""from Prim.Native.Nat use ℕ
from std.List use List, [], ◌∷◌
from std.Option use {choice}
from std.Path use refl, ◌≡◌
from RattleArmProof.Machine use {use}

abbrev pub code : List ℕ
code = [ {", ".join(map(str, words))} ]

pub outcome : run {fuel} code ≡ {answer}
outcome = refl
"""
    if expected is not None:
        result += f"""
pub trace : Exits code {expected}
trace = sound {fuel} code {expected} outcome
"""
    return result


def main(work):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    env = dict(os.environ, ANTT_CACHE_DIR=str(work / "frontend-cache"))
    tests = dict(PROBES)
    for name, expected in EXAMPLES.items():
        tests[name.title()] = native(work, env, ARM / "examples" / (name + ".rt"), expected)
    for index, (body, expected) in enumerate(EXPRESSIONS):
        src = work / f"Expression{index}.rt"
        src.write_text("fn main() -> u8 { " + body + " }\n")
        tests[src.stem] = native(work, env, src, expected)

    project = {"name": "RattleArmProof", "native-extensions": ["nat", "char", "string"],
               "mounts": {"std": str(ROOT / "antt/lib"), "native": str(ROOT / "antt/lib/native")}}
    (work / "antt-project.json").write_text(json.dumps(project))
    folder = work / "src"
    folder.mkdir()
    (folder / "Machine.antt").symlink_to(ARM / "proof/src/Machine.antt")
    (folder / "Lib.antt").write_text("pub mod Machine\n" + "".join(f"pub mod {name}\n" for name in tests))
    for name, args in tests.items():
        (folder / (name + ".antt")).write_text(module(*args))

    env["ANTT_CACHE_DIR"] = str(work / "checks")
    checked([ANTT, "check", "-j", "4", folder], env)
    log = checked([CORE, "--kernel", "both", "--allow-native-ext", "nat,char,string",
                   "-j", "4", env["ANTT_CACHE_DIR"]], env)
    print(log.strip())
    print(f"PASS {len(tests)-len(PROBES)} native/model checks and {len(PROBES)} model-only controls")
    # Replace MOV W0,#42 with MOV W0,#43. The old proposition must stop checking.
    wrong = folder / "Return42.antt"
    wrong.write_text(module([0x52800560] + EXIT, 20, 42))
    reject = subprocess.run([ANTT, "check", "--no-cache", wrong], env=env,
                            text=True, capture_output=True, timeout=120)
    if reject.returncode != 1 or "TypeMismatch" not in reject.stdout + reject.stderr:
        raise RuntimeError(reject.stdout + reject.stderr)
    print("PASS a mutated instruction invalidated its old proof")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="rattle-machine-") as tmp:
        main(Path(tmp))
