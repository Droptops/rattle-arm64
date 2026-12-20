#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Validate every projected herd execution and separately prove or refute serializability."""
import argparse
from collections import Counter
from graphlib import CycleError, TopologicalSorter
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
from project import tables, require, sha

HERE = Path(__file__).resolve().parent
EXPECTED = "142ef708818a4dd19a647c6f2cc3e478595fadbce5572095f0023abe6c47ed40"
FLAGS = ["-j", "3", "--step-limit", "500000000", "--process-memory", "5GiB"]


def tool(name):
    override = os.getenv(name.upper().replace("-", "_"))
    if override:
        return override
    for folder in (HERE.parents[2], HERE.parents[3]):
        path = folder / "target/release" / name
        if path.is_file():
            return str(path)
    return shutil.which(name) or name


def load(work, archive):
    digest = sha(archive.read_bytes())
    if archive == HERE / "evidence/capture.tar.gz":
        require(digest == EXPECTED, "pinned capture changed")
    print("Capture SHA256", digest)
    with tarfile.open(archive, "r:gz") as bundle:
        for entry in bundle:
            require(entry.isfile() and re.fullmatch(
                r"manifest.json|graphs/observations.log|graphs/\w+\.dot|tests/\w+\.litmus", entry.name),
                entry.name)
            path = work / entry.name
            require(not path.exists(), "duplicate entry")
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(bundle.extractfile(entry).read())
    manifest = json.loads((work/"manifest.json").read_text())
    require(manifest["models"]["aarch64.cat"] ==
            "c5040e8b7de20a68d9e0ee67e950013d85c1747fd63983faf9ce830651cfef1b", "Arm model")
    require(sha((work/"graphs/observations.log").read_bytes()) ==
            manifest["observations_sha256"], "observation digest")
    for k, row in manifest["tests"].items():
        require(sha((work / "graphs" / (k+".dot")).read_bytes()) == row["graph_sha256"], k)
        require(sha((work / "tests" / (k+".litmus")).read_bytes()) == row["sha256"], k)
    result = tables(work/"graphs")
    require(len(result) == manifest["graphs"] and len(manifest["tests"]) == 90, "inventory")
    print(manifest["host"], manifest["herd"], manifest["models"]["aarch64.cat"])
    print("Graph inventory", len(manifest["tests"]), "programs", len(result), "executions")
    print("Extracted edges", dict(sum((Counter(x["relations"]) for x in result.values()), Counter())))
    return result


def byte(x, i):
    return (x >> (8*i)) & 255


def bit(x, i):
    return (x >> i) & 1


def classify(row):
    n, owner, loc, reads, writes, _, _, _, _, src, rank, _, _, _ = row
    edges = {}
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            if (bit(reads|writes, i) and bit(reads|writes, j) and i < j and byte(owner,i) == byte(owner,j)):
                edges[i,j] = "po"
            if bit(reads,j) and byte(src,j) == i:
                edges[i,j] = "rf"
            if not bit(writes,j) or byte(loc,i) != byte(loc,j):
                continue
            if bit(writes,i) and byte(rank,i) < byte(rank,j):
                edges[i,j] = "co"
            if bit(reads,i) and byte(rank,byte(src,i)) < byte(rank,j):
                edges[i,j] = "fr"
    topo = TopologicalSorter()
    for i in range(n):
        topo.add(i)
    for a,b in edges:
        topo.add(b,a)
    try:
        order = list(topo.static_order())
    except CycleError as err:
        cycle = err.args[1]
        return None, [(a,b,edges[a,b]) for a,b in zip(cycle,cycle[1:])]
    # A fresh comparison relation for a serial witness, never substituted
    # for the actual extracted Arm ordered-before rows.
    slots = [2*i+k for i in order for k in (0,1)]
    bits = sum(1 << (x*2*n+y) for pos,x in enumerate(slots) for y in slots[pos+1:])
    return bits, None


HEADER = """use ArmProjection as P
use GeneralMemory as M
from Prim.Native.Nat use ℕ
from std.Path use refl
"""


def graph(i, fields):
    return f"""abbrev pub g{i} : P.Graph
g{i} = P.unpack {' '.join(map(str,fields))}
pub accepted{i} : P.Certified g{i}
unfolding native.Bits.test_bit
accepted{i} = P.accepted g{i} refl refl
"""


def proof(i, fields):
    bits, cycle = classify(fields)
    if not cycle:
        return True, f"""pub serial{i} : (h : ℕ → ℕ) × M.Serial g{i}.program h
unfolding native.Bits.test_bit
serial{i} = P.possible g{i} {bits} refl
"""
    target = cycle[-1][1]
    path = ""
    for a,b,kind in reversed(cycle):
        args = " refl" * {"po":3, "rf":2, "co":4, "fr":5}[kind]
        edge = f"(P.{kind}Edge g{i}.program {a} {b}{args})"
        path = edge if not path else f"(P.chain g{i}.program {a} {b} {target} {edge} {path})"
    return False, f"""pub weak{i} : (h : ℕ → ℕ) → M.Serial g{i}.program h → ⊥
unfolding native.Bits.test_bit
weak{i} = P.refute g{i}.program {target} {path}
"""


def run(work, data, save):
    doc = json.loads((HERE/"antt-project.json").read_text())
    doc["name"] = "ArmExecutions"
    doc["mounts"] = {k:str((HERE/v).resolve()) for k,v in doc["mounts"].items()}
    doc["mounts"]["ArmProjection"] = str(HERE)
    (work/"antt-project.json").write_text(json.dumps(doc))
    src = work / "src"
    src.mkdir()
    module = src/"Lib.antt"
    groups = {}
    for name, row in data.items():
        groups.setdefault(tuple(row["fields"]), []).append(name)
    text, roots, stats, index = HEADER, [], Counter(), {}
    for i, (fields,names) in enumerate(groups.items()):
        serial, result = proof(i,fields)
        text += graph(i,fields) + result
        kind = "serial" if serial else "weak"
        roots.extend([f"ArmExecutions.accepted{i}", f"ArmExecutions.{kind}{i}"])
        stats[kind] += len(names)
        for name in names:
            index[name] = dict(id=i, outcome=kind, sha256=data[name]["sha256"])
    module.write_text(text)
    if save:
        save.mkdir(exist_ok=True, parents=True)
        (save/"Lib.antt").write_text(text)
        (save/"index.json").write_text(json.dumps(index, indent=2, sort_keys=True) + "\n")
    print("Tables", len(groups), "classification proposed", dict(stats), "source", sha(text.encode()), flush=True)
    cache = work/"cache"
    env = dict(os.environ, ANTT_CACHE_DIR=str(cache))
    cmd = [tool("antt"), "check", *FLAGS, src]
    subprocess.run(cmd, env=env, timeout=480, check=True)
    roots += ["ArmProjection." + name for name in
              ("certify", "monotone", "stable", "accepted", "serial", "replay", "refute")]
    show = [arg for root in roots for arg in ("--show",root)]
    report = subprocess.run([tool("antt-core"), "--kernel", "both", *FLAGS, "--allow-native-ext",
                             "nat", *show, cache], timeout=480, env=env, check=True,
                            text=True, capture_output=True)
    lines = report.stdout.splitlines()
    require([x for x in lines if x.startswith("kernel:")] == ["kernel: new", "kernel: proved"]
            and lines[-1] == "passed", "kernel verdicts")
    audited = set()
    for i,line in enumerate(lines):
        if line.startswith(("kernel:", "checked:", "native extensions enabled:")):
            print(line)
        if line.startswith('"') and '" :' in line and lines[i+1].startswith("-- it rests on "):
            require(lines[i+1].endswith("axioms: none"), line)
            audited.add(line.split('"')[1])
    require(set(roots) <= audited, sorted(set(roots)-audited)[:5])
    print("PASS", len(roots), "axiom-free roots in both kernels", len(data),
          "accepted projections", dict(stats), flush=True)
    return cmd, env, module


def controls(data, cmd, env, module):
    bad = {}
    def add(label, row, pos, new):
        if label not in bad:
            copy = list(row)
            require(copy[pos] != new, label)
            copy[pos] = new
            bad[label] = HEADER + graph(0, copy)
    def set_byte(column, i, val):
        return (column & ~(255 << (8*i))) | (val << (8*i))

    for name,item in data.items():
        row = item["fields"]
        n, owner, loc, reads, writes, acq, rcpc, release, fences, src, rank, stored, value, edges = row
        def omit(label, a, b):
            offset = 2*n*a+b
            if bit(edges,offset):
                add(label, row, 13, edges ^ (1 << offset))
        for i in range(n):
            if bit(reads,i):
                w = byte(src,i)
                add("out-of-range rf", row, 9, set_byte(src,i,n))
                add("wrong read value", row, 12, value ^ (1 << (8*i)))
                add("wrong read address", row, 2, set_byte(loc,i,254))
                if byte(owner,i) != byte(owner,w):
                    omit("missing external rf", 2*w+1, 2*i)
                if bit(writes,i):
                    omit("missing RMW order", 2*i, 2*i+1)
            for j in range(n):
                if not bit(writes,j) or byte(loc,i) != byte(loc,j):
                    continue
                ext = byte(owner,i) != byte(owner,j)
                if bit(writes,i) and byte(rank,i) < byte(rank,j):
                    add("tied write ranks", row, 10, set_byte(rank,j,byte(rank,i)))
                    if ext:
                        omit("missing external co", 2*i+1, 2*j+1)
                if bit(reads,i) and byte(rank,byte(src,i)) < byte(rank,j) and ext:
                    omit("missing external fr", 2*i, 2*j+1)
        add("reflexive ob", row, 13, edges | (1 << (2*n+1)))
        if name.startswith("RING2_PLAIN/") and classify(row)[1]:
            add("invented release-acquire ordering", [*row[:5],reads,*row[6:]], 7, writes)
            bad["invented serial witness"] = HEADER + graph(0,row) + """
pub claim : (h : ℕ → ℕ) × M.Serial g0.program h
unfolding native.Bits.test_bit
claim = P.possible g0 0 refl
"""
    require(len(bad) == 11, list(bad))
    for label, source in bad.items():
        module.write_text(source)
        result = subprocess.run(cmd, env=env, text=True, capture_output=True, timeout=90)
        log = result.stdout + result.stderr
        require(result.returncode == 1 and re.search(r"TypeMismatch: in .(accepted0|claim).",log),
                f"{label} expected a type refusal, got {log[:550]}")
        print("PASS rejected", label)
    print("PASS", len(bad), "negative controls")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, default=HERE / "evidence/capture.tar.gz")
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    os.nice(12)
    with tempfile.TemporaryDirectory(prefix="arm-events-") as tmp:
        work = Path(tmp)
        data = load(work, args.capture)
        cmd, env, module = run(work, data, args.save)
        controls(data, cmd, env, module)


if __name__ == "__main__":
    main()
