#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare native application text with the independent upstream-MIR word emitter."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import runpy
import struct
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
LINUX = runpy.run_path(str(HERE.parent / "linux/rattle-linux"))
TOOLS = LINUX["TOOLS"]
LIMITS = ["--step-limit", "20000000000", "--memory-limit", "9GiB",
          "--process-memory", "12GiB", "-j", "4"]


def check(ok, why):
    if not ok:
        raise RuntimeError(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def integer_list(xs):
    return "[ " + ", ".join(map(str, xs)) + " ]" if xs else "[]"


def pairs(xs):
    return integer_list([f"({a}, {b})" for a, b in xs])


def symbols(path):
    rows = subprocess.check_output(["nm", "-nS", "--defined-only", path], text=True)
    result = {}
    for line in rows.splitlines():
        fields = line.split()
        if len(fields) == 4 and fields[2] in ("T", "t"):
            start, size, _, name = fields
            check(name not in result, "duplicate text symbol " + name)
            result[name] = (int(start, 16), int(size, 16))
    return result


def text_segments(elf):
    check(elf[:7] == b"\x7fELF\x02\x01\x01" and struct.unpack_from("<HH", elf, 16) == (3, 183),
          "expected AArch64 Linux PIE")
    pos, = struct.unpack_from("<Q", elf, 32)
    size, count = struct.unpack_from("<HH", elf, 54)
    check(size == 56 and pos + size * count <= len(elf), "invalid program headers")
    rx, stack = [], False
    for i in range(count):
        ty, flags, off, addr, _, filesz, memsz, _ = struct.unpack_from("<II6Q", elf, pos + i * size)
        if ty == 1:
            check(filesz <= memsz and off + filesz <= len(elf), "bad file extent")
            if flags & 1:
                check(flags == 5, "invalid executable permissions")
                rx.append((addr, addr + filesz, off))
        if ty == 0x6474e551:
            check(flags == 6, "executable or unreadable stack")
            stack = True
    check(stack and len(rx) == 1, "require one read-only executable mapping and a non-executable stack")
    return rx[0]


def extract(path, program, backend, table):
    syms, elf = symbols(path), path.read_bytes()
    base, end, off = text_segments(elf)
    used, calls, local = [], {}, {}
    imports, names, bodies, constants = [], [], [], []

    def piece(name):
        start, size = syms[name]
        check(start % 4 == size % 4 == 0 and size > 0 and base <= start < start+size <= end, name)
        check(all(start+size <= a or b <= start for a, b in used), "overlapping code")
        used.append((start, start+size))
        return start//4, list(struct.unpack_from(f"<{size//4}I", elf, off+start-base))

    entry, main = piece("main")
    dispatch, dispatcher = piece("rt_dispatch")
    check(len(main) == 1 and len(dispatcher) == 4 + 2*len(backend.workers), "bad entry layout")
    for kind, fid, name, *_ in program[2]:
        sym = name if kind == "extern" else f"app_{fid}"
        start, words = piece(sym)
        calls[fid] = start
        if kind == "extern":
            imports.append((fid, integer_list(name.encode())))
            if name in table and table[name].constants:
                constants.append((fid, pairs(table[name].constants)))
        else:
            names.append((fid, integer_list(name.encode())))
            bodies.append((fid, start, words))
            local[name] = (fid, len(words))
    return dict(entry=entry, first=backend.main, main=main[0], dispatch=dispatch, dispatcher=dispatcher,
                jobs=sorted(backend.workers.items()), addresses=sorted(calls.items()),
                checks=constants, imports=imports, names=names, functions=bodies,
                overview=local, image=sha(elf), trap=dispatch+len(dispatcher)-2)


def hint(api, raw, info):
    def encode(rows, default):
        term = default
        for fid, value in reversed(rows):
            term = f"cond (eqb i {fid}) {value} ({term})"
        return term

    lookup = encode(info["addresses"], "4294967296")
    guards = encode(info["checks"], "[]")
    functions = integer_list([f"({i}, {pos}, {integer_list(words)})" for i, pos, words in info["functions"]])
    unfold = ",\n    ".join((HERE.parent/"proof/syntax.txt").read_text().split())
    return f"""from Prim.Native.Nat use ℕ
from std.List use List, [], ◌∷◌
from native.Bool use eqb
from std.Bool use cond, true
from std.Path use refl
use ArmTranslation.Binding as B
use ArmTranslation.Dispatch as D
from std.Path use ◌≡◌

unfolding Syntax = ({unfold})

abbrev pub source : List ℕ
source = {integer_list(raw)}

abbrev pub api : List ℕ
api = {integer_list(api)}

abbrev symbol : ℕ → ℕ
symbol i = {lookup}

abbrev checks : ℕ → List (ℕ × ℕ)
checks i = {guards}

abbrev pub layout : B.Manifest
layout = record {{
  entry = {info['entry']}; dispatch = {info['dispatch']};
  jobs = {pairs(info['jobs'])};
  addresses = record {{ trap = {info['trap']}; symbol = symbol; checks = checks }};
}}

abbrev pub observed : B.TextSection
observed = record {{
  imports = {pairs(info['imports'])};
  names = {pairs(info['names'])};
  first = {info['first']};
  signatures = true;
  main = {info['main']};
  workers = {integer_list(info['dispatcher'])};
  functions = {functions};
}}

pub validated : B.Checked api source layout observed
unfolding Syntax Rattle.syntax.specs.Grammar.Items.any_import Rattle.syntax.specs.Grammar.Expressions.keyword_expr
validated = record {{ text = refl; abi = refl; arrival = refl; target = refl; entry = refl; dispatch = refl; words = refl; resolved = refl; prologue = refl }}
pub routes : (key payload : ℕ) →
    D.run layout.dispatch observed.workers key payload ≡ D.route layout.addresses layout.jobs key payload
routes = B.routing validated
"""


def configure(tmp):
    cfg = json.loads((HERE / "compiler/antt-project.json").read_text())
    cfg["name"] = "Translation"
    cfg["mounts"] = {k: str((HERE/"compiler"/v).resolve()) for k, v in cfg["mounts"].items()}
    cfg["mounts"]["Rattle.syntax.specs"] = str(HERE.parents[1]/"rattle/reference/mounts/syntax")
    cfg["mounts"]["ArmTranslation"] = str(HERE/"compiler")
    (tmp/"antt-project.json").write_text(json.dumps(cfg))
    (tmp/"src").mkdir()


def elaborate(tmp, module):
    path = tmp/"src/Lib.antt"
    path.write_text(module)
    env = dict(os.environ, ANTT_CACHE_DIR=str(tmp/"checked"))
    result = subprocess.run([TOOLS/"antt", "check", *LIMITS, tmp/"src"], text=True,
                            capture_output=True, env=env, timeout=600)
    if result.returncode:
        print((result.stdout+result.stderr)[:2800])
        result.check_returncode()
    print((result.stdout+result.stderr).strip().splitlines()[-1], flush=True)
    return env


def replay(work, env, roots, fields):
    show = [opt for root in roots for opt in ("--show", root)]
    listing = work/"listing"
    with listing.open("wb") as output:
        subprocess.run([TOOLS/"antt-core", "--kernel", "both", "--allow-native-ext",
                        "nat,char,string", *LIMITS, *show, work/"checked"], env=env,
                       stdout=output, check=True, timeout=900)
    kernels, seen, declarations, prev = [], set(), [], ""
    with listing.open() as lines:
        for line in lines:
            line = line.strip()
            if line.startswith(("kernel:", "checked:", "native extensions enabled:")):
                print(line)
            if line.startswith("kernel:"):
                kernels.append(line)
            name = line.split('"', 2)[1] if line.startswith('"') else ""
            if name in fields and line.startswith(f'"{name}" = '):
                seen.add(name)
                check(list(map(int, re.findall(r'\\nat (\d+)', line))) == fields[name],
                      "kernel input differs for " + name)
            if line.startswith("-- it rests on "):
                name = prev.split('"')[1]
                check(name in roots and (not roots[name] or prev == roots[name]), "unexpected theorem " + prev)
                check(line.endswith("; axioms: none"), "disallowed axioms " + name)
                print(name, line)
                declarations.append(name)
            if line:
                prev = line
    check(kernels == ["kernel: new","kernel: proved"] and prev == "passed", "incomplete kernel replay")
    check(seen == fields.keys(), f"missing definitions {fields.keys()-seen}")
    check(sorted(declarations) == sorted(roots), "missing replayed theorem")
    print("PASS", len(roots), "exports,", len(fields), "input comparisons", flush=True)


def bound(work, env, api, raw, data, extra=None):
    def flatten(rows):
        return [item for row in rows for item in row]

    observed = []
    for name, value in data["imports"] + data["names"]:
        observed.extend([name, *json.loads(value)])
    observed.extend([data["first"], data["main"], *data["dispatcher"]])
    for fid, pc, words in data["functions"]:
        observed.extend([fid, pc, *words])
    guards = []
    for fid, values in data["checks"]:
        guards.extend([fid, *map(int, re.findall(r"\d+", values))])
    fields = {"Translation.api": list(api), "Translation.source": list(raw),
              "Translation.layout": [data["entry"], data["dispatch"], *flatten(data["jobs"]), data["trap"]],
              "Translation.observed": observed,
              "Translation.symbol": [*flatten(data["addresses"]), 4294967296],
              "Translation.checks": guards}
    roots = dict.fromkeys([*fields, "Translation.routes", "ArmTranslation.Dispatch.stack",
                           "ArmTranslation.Dispatch.correct"])
    roots["Translation.validated"] = ('"Translation.validated" : "ArmTranslation.Binding.Checked" '
        '"Translation.api" "Translation.source" "Translation.layout" "Translation.observed"')
    if extra:
        fields.update(extra)
        roots.update(dict.fromkeys(extra))
        for name in ("spawning", "registry", "joining", "forward", "returned", "release", "roundtrip", "errors", "traverse", "remove"):
            roots["Translation."+name] = None
        if "Translation.addr_live" in extra:
            for name in ("arguments", "effects", "full_worker", "returned_index", "final_read"):
                roots["Translation."+name] = None
    replay(work, env, roots, fields)
    check(sha((work/"app").read_bytes()) == data["image"], "executable changed")
    count = len(data["dispatcher"]) + 1 + sum(len(words) for _,_,words in data["functions"])
    print("PASS application words", count, "functions", len(data["functions"]),
          "workers", len(data["jobs"]), "sha256", data["image"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--pthread", action="store_true", help="also replay a one-job linked wrapper path")
    args = parser.parse_args()
    work = args.out.resolve()
    work.mkdir(mode=0o700)
    check(platform.machine() == "aarch64", "native AArch64 required")
    source = args.source.resolve()
    raw = source.read_bytes()
    elf = work/"app"
    print(platform.node(), source.name, sha(raw), flush=True)
    source = work/"input.rt"
    source.write_bytes(raw)
    for checker in (TOOLS/"antt", TOOLS/"antt-core"):
        LINUX["native"](checker)
    env = dict(os.environ, ANTT_CACHE_DIR=str(work/"front"))
    script = HERE.parent / "linux/rattle-linux"
    for dest, kind in [(elf,"elf"),(work/"mir","mir")]:
        subprocess.run([script, "--experimental", "--emit", kind, source, "-o", dest],
                       check=True, timeout=600, env=env)
    table = LINUX["linux_abi"].calls()
    api = LINUX["catalog"](table)
    names = set(re.findall(r"\b(?:sys|rt)_\w+\b", raw.decode("ascii")))
    bindings = {k: api[k] for k in names}
    program = LINUX["decode"]((work/"mir").read_text())
    backend = LINUX["Backend"](program, bindings, table)
    data = extract(elf, program, backend, table)
    print(data["overview"], "ELF SHA256", data["image"], flush=True)
    (work/"facts.json").write_text(json.dumps(data, indent=2))
    abi = LINUX["declarations"](bindings)
    spec = hint(abi, raw, data)
    configure(work)
    extra = None
    if args.pthread:
        spec, extra = runpy.run_path(str(HERE/"wrappers.py"))["attach"](work, spec, data)
    env = elaborate(work, spec)
    bound(work, env, abi, raw, data, extra)


if __name__ == "__main__":
    main()
