#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the symbolic syscall-stub proof using actual linked AArch64 words."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
m = runpy.run_path(str(ROOT / "rattle-linux"))
abi = m["linux_abi"]
check = m["check"]
TOOLS = m["TOOLS"]
LIMITS = ["--step-limit", "3000000000", "--memory-limit", "12GiB", "-j", "3"]


def symbols(elf):
    m["native"](elf)
    listing = subprocess.check_output(["objdump", "-d", elf], text=True)
    out, name = {}, None
    for line in listing.splitlines():
        label = re.match(r"^[0-9a-f]+ <([^>]+)>:$", line)
        if label:
            name = label[1] if label[1].startswith("sys_") else None
            if name:
                check(name not in out, "duplicate syscall stub")
                out[name] = []
        elif name:
            word = re.match(r"^\s*[0-9a-f]+:\s+([0-9a-f]{8})\s", line)
            if word:
                out[name].append(int(word[1], 16))
    return out


def witness(table, linked):
    header = abi.HEADER.read_bytes()
    print("Linux UAPI input", abi.HEADER, hashlib.sha256(header).hexdigest())
    uapi = dict(re.findall(r"^#define __NR_(\w+) (\d+)$", header.decode(), re.M))
    rows, traces, numbers = [], [], {}
    for key, call in table.items():
        enum = "Sysno." + ("open_" if call.kernel == "open" else call.kernel)
        rows.append(f'("{call.name}", {enum}, {call.arity}, {call.narrow})')
        if call.direct:
            numbers[enum] = uapi[call.kernel]
            words = ", ".join(f"0x{n:08x}" for n in linked[key])
            traces.append(f'("{call.name}", decode [ {words} ])')
    check(len(rows) == 301 and len(traces) == 270, "unexpected coverage")
    lines = ['-- Generated from the running UAPI and an unexecuted stub fixture.',
             'from Prim.Native.Nat use ℕ', 'from Prim.Native.String use String',
             'from RattleArmStubs use Signature, Trap, decode, linux, promises',
             'from RattleCallTable.Abi.Sysno use Sysno',
             'from std.List use List, map, [], ◌∷◌', 'from std.Option use Option, none, some',
             'from std.Path use refl, ◌≡◌', 'abbrev pub nr : Sysno → Option ℕ']
    lines.extend(f"nr {key} = some {nr}" for key, nr in sorted(numbers.items()))
    lines += ["nr _ = none", "abbrev pub catalog : List Signature",
              "catalog = [\n  " + ",\n  ".join(rows) + "\n]",
              "pub all_signatures : catalog ≡ linux", "all_signatures = refl",
              "abbrev pub observed : List (String × Option Trap)",
              "observed = [\n  " + ",\n  ".join(traces) + "\n]",
              "abbrev pub expected : List (String × Option Trap)",
              "expected = map (λ (p : String × Trap). (p.0, some p.1)) (promises nr linux)",
              "pub direct_stubs : observed ≡ expected", "direct_stubs = refl"]
    return "\n".join(lines) + "\n"


def prove(folder, src):
    project = {"name":"Arm64Audit", "mounts":{"RattleArmStubs":str(ROOT / "abi"),
               "RattleCallTable":str(abi.RATTLE / "logic/linux/table"),
               "native":str(abi.RATTLE.parent / "antt/lib/native"),
               "std":str(abi.RATTLE.parent / "antt/lib")}, "native-extensions":["nat","char","string"]}
    (folder / "antt-project.json").write_text(json.dumps(project))
    (folder / "src").mkdir()
    (folder / "src/Lib.antt").write_text(src)
    cache = folder / "cache"
    os.environ["ANTT_CACHE_DIR"] = str(cache)
    subprocess.run([TOOLS / "antt", "check", *LIMITS, folder / "src"], check=True, timeout=240)
    names = ["Arm64Audit.all_signatures", "Arm64Audit.direct_stubs",
             "RattleArmStubs.write_example", "RattleArmStubs.rejects_wrong_svc"]
    show = [item for n in names for item in ("--show", n)]
    listing = folder / "kernel"
    with listing.open("wb") as out:
        subprocess.run([TOOLS / "antt-core", "--kernel", "both", "--allow-native-ext", "nat,char,string",
                        *LIMITS, *show, cache], stdout=out, check=True, timeout=240)
    kernels, seen, last = [], [], ""
    with listing.open() as lines:
        for line in lines:
            line = line.strip()
            if line.startswith(("kernel:", "checked:", "native extensions enabled:")):
                print(line)
            if line.startswith("kernel:"):
                kernels.append(line)
            if line.startswith("-- it rests on "):
                n = names[len(seen)]
                check(last.startswith('"' + n + '" : ') and line.endswith("; axioms: none"),
                      f"bad theorem testimony: {last[:160]} {line}")
                print(last[:220], line)
                seen.append(n)
            last = line
    check(seen == names and kernels == ["kernel: new", "kernel: proved"] and last == "passed",
          "incomplete kernel reports")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--save", type=Path, help="save the generated witness source as a new file")
    ap.add_argument("images", nargs="*", type=Path)
    args = ap.parse_args()
    table = abi.calls()
    with tempfile.TemporaryDirectory(prefix="stub-audit-") as tmp:
        folder = Path(tmp)
        asm = [".text", ".global main,rt_dispatch", "main:", "rt_dispatch:", "mov x0,xzr", "ret"]
        for c in table.values():
            asm.extend(c.stub())
        elf = folder / "stubs"
        m["compile_native"](table, "\n".join(asm) + '\n.section .note.GNU-stack,"",%progbits\n', elf)
        linked = symbols(elf)
        check(linked.keys() == table.keys(), "missing stub labels")
        src = witness(table, linked)
        print("Witness SHA256", hashlib.sha256(src.encode()).hexdigest(), flush=True)
        if args.save:
            with args.save.open("x") as out:
                out.write(src)
        prove(folder, src)
        print("PASS 301 upstream signatures, 270 direct SVC register transfers. 31 C adapters excluded.")
        for image in args.images:
            found = symbols(image)
            direct = [k for k in found if table[k].direct]
            check(direct and all(found[k] == linked[k] for k in direct), f"stub mismatch: {image}")
            print("PASS same direct stub words", image.name, *direct)


if __name__ == "__main__":
    main()
