#!/usr/bin/env python3
"""Black-box checks on real .rt files and native AArch64 execution."""
import os
import resource
import signal
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "rattle-arm64"


def require(ok, context):
    if not ok:
        raise RuntimeError(context)


def compile_case(work, name, source=None, reject=None):
    src = ROOT / "examples" / (name + ".rt")
    if source is not None:
        src = work / (name + ".rt")
        src.write_text(source)
    elf = work / name
    run = subprocess.run([DRIVER, "--experimental", src, "-o", elf],
                         text=True, capture_output=True, timeout=340)
    if reject:
        require(run.returncode and not elf.exists() and reject in run.stderr, (name, run.stderr))
        print(f"PASS reject {name}: {run.stderr.strip().splitlines()[-1]}")
        return
    require(run.returncode == 0, (name, run.stderr))
    header = subprocess.check_output(["readelf", "-h", elf], text=True)
    require("AArch64" in header and "ELF64" in header, header)
    sections = subprocess.check_output(["readelf", "-Wl", elf], text=True)
    require("INTERP" not in sections and "RWE" not in sections, sections)
    return elf


def execute(elf, expected):
    run = subprocess.run([elf], timeout=3)
    require(run.returncode == expected, (elf, run.returncode, expected))
    print(f"PASS {elf.name}: AArch64 ELF, exit {expected}")


def exhaustive(elf, work, reference):
    # Export just the internal function for an independent C harness.
    syms = subprocess.check_output(["nm", elf], text=True)
    entry = subprocess.check_output(["objdump", "-d", "--disassemble=_start", elf], text=True)
    funcs = [line.split()[-1] for line in syms.splitlines()
             if line.split()[-1].startswith("rt_") and ("<" + line.split()[-1] + ">") not in entry.split("svc")[0]]
    require(len(funcs) == 1, (funcs, entry[:190]))
    name = funcs[0]
    asm = work / (elf.name + ".s")
    src = ROOT / "examples" / (elf.name + ".rt")
    subprocess.run([DRIVER, "--experimental", src, "-o", asm, "--emit", "asm"], check=True)
    obj = work / "out.o"
    subprocess.run(["as", "-o", obj, asm], check=True)
    second = work / "second"
    subprocess.run(["ld", "-static", "-z", "noexecstack", "-o", second, obj], check=True)
    require(second.read_bytes() == elf.read_bytes(), "second code generation differs")
    subprocess.run(["objcopy", "--globalize-symbol", name, "--redefine-sym",
                    "_start=arm_entry", obj], check=True)
    code = f"""
#include <stdint.h>
extern uint8_t {name}(uint8_t, uint8_t);
static unsigned oracle(unsigned a, unsigned b) {{ {reference} }}
int main(void) {{
    for (unsigned a=0; a<256; ++a)
        for (unsigned b=0; b<256; ++b)
            if ({name}(a,b) != oracle(a,b)) return 1;
    return 0;
}}
"""
    exe = work / "probe"
    subprocess.run(["cc", "-O2", "-o", exe, obj, "-x", "c", "-"], text=True, input=code, check=True)
    subprocess.run([exe], timeout=8, check=True)
    print(f"PASS {elf.name}: all 65,536 input pairs agree with C")


def main(work):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.environ["LC_ALL"] = "C.UTF-8"
    for name, wanted in [("answer", 42), ("larger", 42), ("triangular", 55), ("euclid", 21)]:
        elf = compile_case(work, name)
        execute(elf, wanted)
        if name == "larger":
            exhaustive(elf, work, "return a > b ? a : b;")
        if name == "euclid":
            exhaustive(elf, work, "while (b) { unsigned r=a%b; a=b; b=r; } return a;")
    for name, expr, result in [
        ("shift", "((3u8 << 5u8) | 3u8) ^ 1u8", 98),
        ("widen", "((50000u32 * 80000u32) / 20000000u32) as u8", 200),
        ("max", "255", 255),
        ("zero", "0", 0),
        ("bool", "if !(1u8 == 2u8) { 99 } else { 77 }", 99),
        ("bit", "((0xFFu8 & 0x37u8) >> 2u8) + 1u8", 14),
        ("truncate_shift", "0x81u8 << 1u8", 2),
        ("u16", "((1234u16 * 3u16) / 100u16) as u8", 37),
        ("sub", "91u8 - 33u8", 58),
        ("complement", "!170u8", 85),
        ("overflow", "255u8 + 1u8", -signal.SIGTRAP),
        ("underflow", "0u8 - 1u8", -signal.SIGTRAP),
        ("divzero", "3u8 / 0u8", -signal.SIGTRAP),
        ("badshift", "1u8 << 8u8", -signal.SIGTRAP),
        ("product", "(2147483648u32 * 2u32) as u8", -signal.SIGTRAP),
        ("uninit", "let x: u8; x", -signal.SIGTRAP),
        ("conditional_init", "let x: u8; if true { x = 5; } x", 5),
        ("conditional_skip", "let x: u8; if false { x = 5; } x", -signal.SIGTRAP),
        ("badcast", "256u16 as u8", -signal.SIGTRAP)
    ]:
        execute(compile_case(work, name, "fn main() -> u8 { " + expr + " }"), result)
    compile_case(work, "type", "fn main() -> u8 { true }", "reference frontend")
    compile_case(work, "entry", "fn main() -> u32 { 1 }", "reference frontend")
    compile_case(work, "badsyntax", "fn main() -> u8 {", "reference frontend")
    compile_case(work, "contract", "fn main() -> u8 ensures { result } { 0 }", "contracts")
    compile_case(work, "spec", "fn main() -> u8 spec { false } { 42 }", "contracts")
    compile_case(work, "boolean_add", "fn main() -> u8 { (true + false) as u8 }", "reference frontend")
    compile_case(work, "unsupported", "fn main() -> u8 { 42u64 as u8 }", "unsupported MIR")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        main(Path(d))
