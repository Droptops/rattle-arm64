#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the scalar evaluator against real reference-lowered Rattle source."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT.parents[1] / "target/release"
ANTT = Path(os.environ.get("ANTT", TOOLS / "antt")).resolve()
CORE = Path(os.environ.get("ANTT_CORE", TOOLS / "antt-core")).resolve()
LIMITS = ["--step-limit", "10000000000", "--memory-limit", "12GiB"]

# Keep frontend refusal distinct from an accepted program whose evaluation fails.
PRELUDE = """from RattleArm use lower
from RattleArmProof.Mir use run, invoke
from RattleReference.Encoding.BuiltIn use Definition
from RattleReference.Prelude use Text, accepted, refused, ℕ, List, [], ◌∷◌
from std.Option use Option, none, some
from std.Path use refl, ◌≡◌

abbrev check : Text → (ℕ → List Definition → Option ℕ) → Option (Option ℕ)
check source f = elim (lower source) [
  | accepted (entry, defs) ↦ some (f entry defs)
  | refused _ ↦ none
]

"""


def suite():
    names = (ROOT / "proof/syntax.txt").read_text().split()
    parts = [PRELUDE, "unfolding Syntax = (" + ", ".join(names) + ")\n"]
    cases = []

    def source(name, raw):
        data = ", ".join(map(str, raw))
        parts.append(f"abbrev {name} : Text\n{name} = [ {data} ]\n")

    def expect(name, src, result, fn="run 2048"):
        cases.append(name)
        parts.append(f"pub {name} : check {src} ({fn}) ≡ {result}\n"
                     f"unfolding Syntax\n{name} = refl\n")

    for example, status in [("answer", 42), ("euclid", 21), ("larger", 42), ("triangular", 55)]:
        source(example, (ROOT / "examples" / (example + ".rt")).read_bytes())
        expect(example + "_ok", example, f"some (some {status})")

    # In these examples the first non-builtin definition (2) is the helper.
    for name, src, args, value in [
        ("gcd_zero", "euclid", "123, 0", 123),
        ("larger_first", "larger", "250, 123", 250),
        ("triangle_edge", "triangular", "22", 253),
        ("triangle_overflow", "triangular", "23", None),
        ("bad_args", "euclid", "256, 123", None),
        ("bad_arity", "euclid", "1", None),
    ]:
        expected = "some none" if value is None else f"some (some {value})"
        expect(name, src, expected, f"λ _ defs. invoke 2048 2 defs [ {args} ]")
    expect("no_fuel", "euclid", "some none", "run 1")
    expect("bad_index", "euclid", "some none", "λ _ defs. run 2048 254 defs")

    for name, expr, value in [
        ("shift", "((3u8 << 5u8) | 3u8) ^ 1u8", 98),
        ("widen", "((50000u32 * 80000u32) / 20000000u32) as u8", 200),
        ("boolean", "if !(1u8 == 2u8) { 99 } else { 77 }", 99),
        ("bit", "((0xFFu8 & 0x37u8) >> 2u8) + 1u8", 14),
        ("truncate_shift", "0x81u8 << 1u8", 2),
        ("narrow", "((1234u16 * 3u16) / 100u16) as u8", 37),
        ("complement", "!170u8", 85),
        ("conditional_init", "let x: u8; if true { x = 5; } x", 5),
    ]:
        source(name, ("fn main() -> u8 { " + expr + " }").encode())
        expect(name + "_ok", name, f"some (some {value})")

    for name, expr in [
        ("underflow", "0u8 - 1u8"),
        ("badshift", "1u8 << 8u8"),
        ("product", "(2147483648u32 * 2u32) as u8"),
        ("badcast", "256u16 as u8"),
        ("conditional_skip", "let x: u8; if false { x = 5; } x"),
        ("uninitialized", "let x: u8; x"),
        ("divzero", "3u8 / 0u8"),
        ("unsupported", "42u64 as u8"),
        ("wrong_type", "true"),
    ]:
        source(name, ("fn main() -> u8 { " + expr + " }").encode())
        expect(name + "_rejected", name, "none" if name == "wrong_type" else "some none")

    return "\n".join(parts), cases


def main(folder):
    project = {
        "name": "RattleArmProof",
        "mounts": {
            "RattleArm": str(ROOT / "frontend"),
            "RattleReference": str(ROOT.parent / "rattle/reference"),
            "Rattle.syntax.specs": str(ROOT.parent / "rattle/reference/mounts/syntax"),
            "RattleLanguage": str(ROOT.parent / "rattle/logic/semantics/language"),
            "std": str(ROOT.parent / "antt/lib"),
            "native": str(ROOT.parent / "antt/lib/native"),
        },
        "native-extensions": ["nat", "char", "string"],
    }
    (folder / "antt-project.json").write_text(json.dumps(project))
    src = folder / "src"
    src.mkdir()
    shutil.copyfile(ROOT / "proof/src/Mir.antt", src / "Mir.antt")
    (src / "Lib.antt").write_text("pub mod Mir\npub mod Cases\n")
    proofs, cases = suite()
    path = src / "Cases.antt"
    path.write_text(proofs)
    cache = folder / "cache"
    env = dict(os.environ, ANTT_CACHE_DIR=str(cache))
    check = [ANTT, "check", *LIMITS, "-j", "4", src]
    subprocess.run(check, env=env, check=True, timeout=360)
    # Checking a file caches only its imports. Check the directory above and
    # require both kernels to find every theorem in the fresh project cache.
    show = [arg for name in cases for arg in ("--show", "RattleArmProof.Cases." + name)]
    result = subprocess.run([CORE, "--kernel", "both", "--allow-native-ext", "nat,char,string",
                             *LIMITS, "-j", "4", *show, cache], env=env, timeout=360,
                            stdout=subprocess.PIPE, text=True, check=True)
    for line in result.stdout.splitlines():
        if line.startswith(("kernel:", "checked:", "native extensions")):
            print(line)
    print(f"PASS both kernels checked {len(cases)} scalar MIR cases: {', '.join(cases)}")

    # Fail for the intended mismatch, not an unrelated error or a resource limit.
    path.write_text(proofs.replace("some (some 123)", "some (some 124)", 1))
    bad = subprocess.run(check, env=env, capture_output=True, text=True, timeout=360)
    diagnostic = bad.stdout + bad.stderr
    if bad.returncode != 1 or "TypeMismatch" not in diagnostic or "gcd_zero" not in diagnostic:
        raise RuntimeError("incorrect gcd claim was not rejected as expected: " + diagnostic[:800])
    print("PASS AnTT rejected gcd(123, 0) = 124")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="rattle-mir-") as tmp:
        main(Path(tmp))
