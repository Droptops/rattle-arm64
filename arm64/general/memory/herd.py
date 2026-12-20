#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Generate cross-address litmus tests and compare the pinned Arm N.a model with sc.cat."""
import argparse
import collections
import hashlib
import json
from pathlib import Path
import platform
import re
import subprocess
import tempfile

HERD = "6a13e0317dd86e475fbda7ace20e49509e2060c3"
ARM = "d23efd27bbd1cd0220e7502036875ba262fee3e9"
PINS = "cbb44b2e961087aa9d4fd2bec28f745bff71c6948f01e95703de5db0cfb2bccd"
ARCHIVE = "871aba56371f157d7b067cbdd104fda0c65ea2f70dea823e5f383d42db27b4da"


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def table(name, pointers, threads, predicate, arm=False, sc=False):
    header = "; ".join(f"{t}:X{6+i}={ptr}" for t, regs in enumerate(pointers)
                       for i, ptr in enumerate(regs))
    rows = [[f"P{t}"] + ins for t, ins in enumerate(threads)]
    code = "\n".join(" | ".join((r[i] if i < len(r) else "").ljust(23) for r in rows) + ";"
                     for i in range(max(map(len, rows))))
    litmus = f"AArch64 {name}\n{{\n {header};\n}}\n{code}\n\nexists ({predicate})\n"
    # Upstream sc.cat differs on split RMW events in this release.
    stock = sc or name == "REPEAT_LOST" or (name.startswith("RMW_RELAY_") and name.endswith("_0"))
    return name, litmus, ["Sometimes" if possible else "Never" for possible in (arm, stock, sc)]


def examples():
    # Store-buffering cycle over n locations. X6 is mine, X7 is the next thread's.
    variants = [
        ("RELACQ", ["STLR W1,[X6]"], "LDAR", False),
        ("RELRCPC", ["STLR W1,[X6]"], "LDAPR", True),
        ("RELEASE", ["STLR W1,[X6]"], "LDR", True),
        ("ACQUIRE", ["STR W1,[X6]"], "LDAR", True),
        ("PLAIN", ["STR W1,[X6]"], "LDR", True),
        ("DMB", ["STR W1,[X6]", "DMB SY"], "LDR", False),
        ("ST", ["STR W1,[X6]", "DMB ST"], "LDR", True),
        ("ADD", ["LDADDAL W1,W0,[X6]"], "LDAR", False),
        ("SWAP", ["SWPAL W1,W0,[X6]"], "LDAR", False),
        ("CAS", ["MOV W0,#0", "CASAL W0,W1,[X6]"], "LDAR", False),
    ]
    for n in (2, 3, 4):
        for label, writes, load, possible in variants:
            ptrs = [[f"word{i}", f"word{(i+1)%n}"] for i in range(n)]
            thread = ["MOV W1,#1", *writes, f"{load} W2,[X7]"]
            predicate = " /\\ ".join(f"{i}:X2=0" for i in range(n))
            yield table(f"RING{n}_{label}", ptrs, [thread] * n, predicate, possible)

    for a in ("SY", "ST", "LD", ""):
        for b in ("SY", "LD", "ST", ""):
            writer = ["MOV W1,#1", "STR W1,[X6]"] + (["DMB " + a] if a else []) + ["STR W1,[X7]"]
            reader = ["LDR W1,[X7]"] + (["DMB " + b] if b else []) + ["LDR W2,[X6]"]
            possible = a not in ("SY", "ST") or b not in ("SY", "LD")
            yield table(f"FENCES_{a or 'NONE'}_{b or 'NONE'}", [["payload", "flag"]] * 2,
                        [writer, reader], r"1:X1=1 /\ 1:X2=0", possible)

    for n in (3, 4):
        for label, start, load, store, end, possible in [
            ("RC", "STLR", "LDAR", "STLR", "LDAR", False),
            ("Q", "STLR", "LDAPR", "STLR", "LDAPR", False),
            ("START", "STR", "LDAR", "STLR", "LDAR", True),
            ("MID", "STLR", "LDR", "STR", "LDAR", True),
            ("END", "STLR", "LDAR", "STLR", "LDR", True),
        ]:
            ptrs = [["payload", "flag0"]] + [[f"flag{i-1}", f"flag{i}"] for i in range(1, n-1)]
            ptrs += [[f"flag{n-2}", "payload"]]
            writer = ["MOV W1,#1", "STR W1,[X6]", f"{start} W1,[X7]"]
            middle = [f"{load} W2,[X6]", "MOV W1,#1", f"{store} W1,[X7]"]
            reader = [f"{end} W2,[X6]", "LDR W3,[X7]"]
            predicate = " /\\ ".join([f"{i}:X2=1" for i in range(1, n)] + [f"{n-1}:X3=0"])
            yield table(f"RELAY{n}_{label}", ptrs, [writer] + [middle] * (n-2) + [reader],
                        predicate, possible)

    for ins in ("LDADD", "LDADDAL", "SWP", "SWPAL", "CAS", "CASAL"):
        cas = ins.startswith("CAS")
        rmw = ins + (" W0,W1,[X7]" if cas else " W1,W0,[X7]")
        writer = ["MOV W1,#1", "STR W1,[X6]", "STLR W1,[X7]"]
        middle = ["MOV W0,#1", "MOV W1,#" + ("1" if ins.startswith("LDADD") else "2"), rmw]
        reader = ["LDAR W2,[X7]", "LDR W3,[X6]"]
        for value in (0, 1):
            yield table(f"RMW_RELAY_{ins}_{value}", [["payload", "flag"]] * 3,
                        [writer, middle, reader], rf"1:X0=1 /\ 2:X2=2 /\ 2:X3={value}",
                        bool(value), bool(value))

    threads = [["MOV W1,#1", "STLR W1,[X6]", "LDADDAL W1,W0,[X6]", "LDAR W2,[X6]"],
               ["MOV W1,#4", "SWPAL W1,W0,[X6]", "LDAR W2,[X6]"]]
    for label, predicate, possible in [
        ("LOST", r"0:X0=1 /\ 1:X0=1", False),
        ("OWN", r"0:X0=0", False),
        ("FIVE", r"0:X0=4 /\ 1:X0=1 /\ 0:X2=5", True),
        ("TWO", r"0:X0=1 /\ 1:X0=2 /\ 1:X2=4", True),
    ]:
        yield table("REPEAT_" + label, [["x"]] * 2, threads, predicate, possible, possible)


def run(args, cwd):
    res = subprocess.run(args, cwd=cwd, timeout=90, capture_output=True, text=True,
                         env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": str(cwd)})
    require(res.returncode == 0 and not res.stderr, (res.returncode, res.stderr, res.stdout[-500:]))
    return res.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pins", type=Path, default=Path(__file__).resolve().parents[2]
                        / "many/herd/models.sha256")
    args = parser.parse_args()
    work = args.build.resolve()
    out = args.output.resolve()
    exe = work / "src/_build/default/herd/herd.exe"
    lib = work / "src/herd/libdir"
    require(sha(args.pins) == PINS, "model pin list changed")
    require(sha(work / "downloads/source.tar.gz") == ARCHIVE, "herd source mismatch")
    models = {}
    for line in args.pins.read_text().splitlines():
        digest, name = line.split()
        require(sha(lib / name) == digest, "CAT changed " + name)
        models[name] = digest
    arm = sorted((lib / "aarch64/ArmARM-N.a").glob("*.cat"))
    require(len(arm) == 15, "Arm reference list")
    for file in arm:
        require(sha(file) == sha(work / "arm-tag" / file.name) == models[file.name], file.name)
    out.mkdir()
    tests = out / "tests"
    tests.mkdir()
    cases = list(examples())
    require(len(cases) == len({case[0] for case in cases}) == 72, "test inventory")
    for label, text, _ in cases:
        (tests / (label + ".litmus")).write_text(text)
    rows = []
    with tempfile.TemporaryDirectory(prefix="herd-") as temp:
        version = run([exe, "-version"], temp).strip()
        require(version.startswith("7.59,"), version)
        print(version, platform.node(), platform.machine())
        print("15 ArmARM-N.a CAT files matched", ARM)
        extra = out / "event-order.cat"
        extra.write_text('"event order check"\ninclude "cos.cat"\n'
                         'empty rmw & (fr;co) as atom\n'
                         'acyclic (po | rmw | fr | rf | co) as eventorder\n')
        models[extra.name] = sha(extra)
        for idx, model in enumerate(("aarch64.cat", "sc.cat", extra.name)):
            counts = collections.Counter()
            with (out / (model + ".log")).open("w") as stream:
                for label, _, expected in cases:
                    path = tests / (label + ".litmus")
                    raw = run([exe, "-set-libdir", lib, "-model", extra if idx == 2 else lib / model,
                               "-candidates", "true", path], temp)
                    stream.write(f"=== {label} ===\n{raw.rstrip()}\n")
                    obs = re.findall(r"^Observation (\S+) (Never|Always|Sometimes) (\d+) (\d+)$", raw, re.M)
                    states = re.findall(r"^States (\d+)$", raw, re.M)
                    candidates = re.findall(r"^Candidates (\S+) (\d+)$", raw, re.M)
                    hashes = re.findall(r"^Hash=([0-9a-f]{32})$", raw, re.M)
                    require(len(obs) == len(states) == len(candidates) == len(hashes) == 1, raw)
                    name, seen, yes, no = obs[0]
                    yes, no = int(yes), int(no)
                    require(label == name == candidates[0][0] and int(states[0]) and yes + no > 0, raw)
                    require(seen == expected[idx] and seen ==
                            ("Never" if not yes else "Sometimes" if no else "Always"),
                            (model, label, expected[idx], raw))
                    counts[seen] += 1
                    rows.append(dict(label=label, model=model, sha256=sha(path), herd_hash=hashes[0],
                                     outcome=seen, positive=yes, negative=no, states=int(states[0]),
                                     candidates=int(candidates[0][1])))
            print("PASS", model, models[model], len(cases), dict(counts))
    differences, stock_delta = [], []
    n = len(cases)
    for a, b, c in zip(rows[:n], rows[n:2*n], rows[2*n:]):
        require(a["sha256"] == b["sha256"] == c["sha256"] and
                a["herd_hash"] == b["herd_hash"] == c["herd_hash"], "input mismatch")
        if a["outcome"] != c["outcome"]:
            differences.append(a["label"])
        if b["outcome"] != c["outcome"]:
            stock_delta.append(a["label"])
    report = dict(host=platform.node(), arch=platform.machine(), version=version,
                  version_herd=HERD, version_arm=ARM, binary_sha256=sha(exe), models=models,
                  generator_sha256=sha(Path(__file__)), arm_vs_event=differences,
                  stock_vs_event=stock_delta, results=rows)
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print("PASS", len(rows), "model/test combinations,", len(differences), "Arm vs event-order",
          len(stock_delta), "stock sc.cat vs event-order")


if __name__ == "__main__":
    main()
