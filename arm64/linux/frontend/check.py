#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Recheck the Linux frontend and inspect reference-lowered MIR without executing it."""

import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
TOOLS = ROOT.parents[3] / "target/release"
ANTT = Path(os.environ.get("ANTT", TOOLS / "antt")).resolve()
CORE = Path(os.environ.get("ANTT_CORE", TOOLS / "antt-core")).resolve()
LIMITS = ["--step-limit", "10000000000", "--memory-limit", "12GiB"]


def require(condition, why):
    if not condition:
        raise RuntimeError(why)


def text(raw):
    return "[ " + ", ".join(map(str, raw)) + " ]" if raw else "[]"


def test(folder, all_bindings):
    cache = folder / "cache"
    env = dict(os.environ, ANTT_CACHE_DIR=str(cache))
    subprocess.run([ANTT, "check", *LIMITS, "-j", "4", ROOT / "src"], env=env,
                   check=True, timeout=360)
    subprocess.run([CORE, "--kernel", "both", "--allow-native-ext", "nat,char,string",
                    *LIMITS, "-j", "4", "--show", "RattleArmLinux.lower",
                    "--show", "RattleArmLinux.emit", cache], env=env, check=True, timeout=360)

    project = {
        "name": "LinuxFrontendTest",
        "mounts": {
            "RattleArmLinux": str(ROOT),
            "RattleReference": str(ROOT.parents[2] / "rattle/reference"),
        },
        "native-extensions": ["nat", "char", "string"],
    }
    (folder / "antt-project.json").write_text(json.dumps(project))
    path = folder / "src/Lib.antt"
    path.parent.mkdir()
    sys.dont_write_bytecode = True
    driver = runpy.run_path(str(ROOT.parent / "rattle-linux"))
    basic = {
        "rt_alloc": (["u64", "u64"], "u64"),
        "rt_free": (["u64"], "unit"),
        "rt_tls_get": (["u64"], "u64"),
        "rt_tls_set": (["u64", "u64"], "unit"),
        "sys_getpid": ([], "u64"),
    }

    def emit(source, bindings=None, reject=None):
        api = basic if bindings is None else bindings
        declarations = driver["declarations"](api)
        path.write_text(
            "from RattleArmLinux use emit\n"
            "from RattleReference.Prelude use Outcome, String, [], ◌∷◌\n"
            "abbrev pub result : Outcome String\n"
            f"result = emit {text(declarations)} {text(source.encode())}\n")
        output = subprocess.run([ANTT, "nf", "--whole", *LIMITS, path, "result"],
                                env=env, capture_output=True, check=True, timeout=360, text=True)
        reply = output.stdout.strip().removeprefix("RattleReference.Prelude.Actions.")
        if reject is not None:
            require(reply.startswith("refused ") and reject in reply,
                    (reject, reply[:300]))
            print("PASS refused", reject)
            return None
        require(reply.startswith('accepted "'), reply[:300])
        program = driver["decode"](json.loads(reply.removeprefix("accepted ")))
        tag, entry, rows = program
        require(tag == "program", program)
        require(len(set(row[1] for row in rows)) == len(rows), "non-unique id")
        require(len(set(row[2] for row in rows)) == len(rows), "non-unique name")
        functions = {r[2]: r for r in rows if r[0] == "fn"}
        require(functions["main"][1] == entry, "entry id")
        signatures = {r[2]: (r[3], r[4]) for r in rows if r[0] == "extern"}
        require(signatures == api, "external signatures differ from declarations")
        require(len(functions) + len(signatures) == len(rows), "unexpected definition")
        return {r[2]: r for r in rows}

    def parts(tree):
        if isinstance(tree, list):
            if tree and isinstance(tree[0], str):
                yield tree
            for item in tree:
                yield from parts(item)

    scalar = emit("fn main() -> u8 { 42 }", {})
    require(list(scalar) == ["main"], "unexpected scalar dependency")
    print("PASS empty declaration set")
    source = """
fn worker(a: u64) -> u64 { a + 1 }
fn worker_23(a: u64) -> u64 { a + 2 }
fn main() -> u8 {
    let p = rt_alloc(64, 8);
    rt_tls_set(0, p);
    let q = rt_tls_get(0);
    rt_free(q);
    let id = sys_getpid();
    let mask = 18446744073709551615u64;
    ((id & mask & 255) as usize) as u8
}
"""
    rows = emit(source)
    for name in ["worker", "worker_23"]:
        require(rows[name][3:5] == [["u64"], "u64"], name)
    steps = list(parts(rows["main"][-1]))
    require([it[2] for it in steps if it[0] == "call"] ==
            [rows[n][1] for n in ["rt_alloc", "rt_tls_set", "rt_tls_get", "rt_free", "sys_getpid"]],
            "wrong callee id or order")
    require(["const", "u64", 2**64 - 1] in steps, "lost uint64_t bits")
    require([it[1:3] for it in steps if it[0] == "cast"] ==
            [["u64", "word"], ["word", "u8"]], "wrong cast")
    print("PASS worker names, exact direct calls, TLS, u64 literals and usize casts")
    emit("fn main() -> u8 { rt_alloc(1u8, 8); 0 }", reject="mismatched types")
    emit("fn main() -> u8 { rt_alloc(8); 0 }", reject="wrong number of arguments")
    emit("fn rt_free(x: u64) {} fn main() -> u8 { 0 }", reject="shadows a runtime symbol")
    emit('unsafe extern "Rattle" { pub safe fn h(); } fn main() -> u8 { 0 }',
         reject="reserved for the runtime")
    emit("fn main() -> u8 { fn h() -> u8 { 1 } h() }", reject="unnamed or nested")
    emit("fn main() -> u8 { 0 }", {"bad": (["u8"], "unit")},
         reject="runtime declarations must be")
    if all_bindings:
        table = driver["linux_abi"].calls()
        full = driver["catalog"](table)
        result = emit(source, full)
        require(all(n in result for n in full), "missing catalog names")
        print(f"PASS {len(full)} external declarations including {len(table)} syscall signatures")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--all-bindings", action="store_true",
                        help="also test all bindings using the installed ARM64 kernel headers")
    with tempfile.TemporaryDirectory(prefix="rattle-linux-frontend-") as work:
        test(Path(work), parser.parse_args().all_bindings)
