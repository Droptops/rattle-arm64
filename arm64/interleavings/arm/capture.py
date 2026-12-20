#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Capture every accepted execution with the unmodified pinned Arm model."""
import argparse
import gzip
import json
from pathlib import Path
import platform
import re
import runpy
import sys
import tempfile
import tarfile
from project import tables, require, sha

HERE = Path(__file__).resolve().parent
GENERATOR = "ff96d8cc79be8e52257dab442ec046ee0f5ff238843d0504048ba41c84be5317"


def extra(table):
    for load, store in (("LDR", "STR"), ("LDAR", "STLR"), ("LDAPR", "STLR"),
                        ("LDR", "SWPAL"), ("LDR", "LDADDAL")):
        pre = "MOV W1,#1"
        write = store + (" W1,[X6]" if store.startswith("ST") else " W1,W2,[X6]")
        for a, b in ((1, 0), (0, 1)):
            yield table(f"CO_{store}_{load}_{a}{b}", [["x"], ["x"]],
                        [[pre, write], [f"{load} W0,[X6]", f"{load} W1,[X6]"]],
                        rf"1:X0={a} /\ 1:X1={b}", a == 0)
    for a, b, c in ((1, 2, 1), (1, 1, 2)):
        yield table(f"THREE_{a}{b}{c}", [["x"]] * 3,
                    [["MOV W1,#1", "STR W1,[X6]"], ["MOV W1,#2", "STR W1,[X6]"],
                     ["LDR W0,[X6]", "LDR W1,[X6]", "LDR W2,[X6]"]],
                    rf"2:X0={a} /\ 2:X1={b} /\ 2:X2={c}", b == a)
    for label, read in (("PLAIN", ["LDR W0,[X6]", "LDR W1,[X7]"]),
                        ("LD", ["LDR W0,[X6]", "DMB LD", "LDR W1,[X7]"]),
                        ("ACQ", ["LDAR W0,[X6]", "LDR W1,[X7]"])):
        yield table("IRIW_" + label, [["x"], ["y"], ["x", "y"], ["y", "x"]],
                    [["MOV W1,#1", "STR W1,[X6]"], ["MOV W1,#1", "STR W1,[X6]"], read, read],
                    r"2:X0=1 /\ 2:X1=0 /\ 3:X0=1 /\ 3:X1=0", label == "PLAIN")
    for label, thread in (("PLAIN", ["LDR W0,[X6]", "MOV W1,#1", "STR W1,[X7]"]),
                          ("DEPEND", ["LDR W0,[X6]", "STR W0,[X7]"]),
                          ("ACQ", ["LDAR W0,[X6]", "MOV W1,#1", "STR W1,[X7]"])):
        yield table("LB_" + label, [["x", "y"], ["y", "x"]], [thread, thread],
                    r"0:X0=1 /\ 1:X0=1", label == "PLAIN")


def capture(args):
    require(sha(args.generator.read_bytes()) == GENERATOR, "generator mismatch")
    gen = runpy.run_path(str(args.generator))
    work = args.build.resolve()
    out = args.output.resolve()
    exe = work / "src/_build/default/herd/herd.exe"
    lib = work / "src/herd/libdir"
    require(sha(args.pins.read_bytes()) == gen["PINS"], "model pin list")
    require(sha((work / "downloads/source.tar.gz").read_bytes()) == gen["ARCHIVE"], "source")
    models = {}
    for line in args.pins.read_text().splitlines():
        digest, name = line.split()
        require(sha((lib / name).read_bytes()) == digest, "model mismatch " + name)
        models[name] = digest
    snapshot = sorted((lib / "aarch64/ArmARM-N.a").glob("*.cat"))
    require(len(snapshot) == 15, "model inventory")
    for path in snapshot:
        require(sha(path.read_bytes()) == sha((work / "arm-tag" / path.name).read_bytes())
                == models[path.name], "tagged release mismatch")
    cases = list(gen["examples"]()) + list(extra(gen["table"]))
    require(len(cases) == len({name for name, _, _ in cases}) == 90, "input inventory")
    out.mkdir()
    dot = out / "graphs"
    tests = out / "tests"
    tests.mkdir()
    dot.mkdir()
    paths, records = [], {}
    for name, text, expected in cases:
        path = tests / (name + ".litmus")
        path.write_text(text)
        paths.append(path)
        records[name] = dict(sha256=sha(path.read_bytes()), predicate=expected[0])
    run = gen["run"]
    with tempfile.TemporaryDirectory(prefix="arm-projection-") as tmp:
        version = run([exe, "-version"], tmp).strip()
        require(version.startswith("7.59,"), version)
        print(version, platform.node(), platform.machine())
        print("15 tagged Arm N.a files matched", gen["ARM"])
        print("aarch64.cat", models["aarch64.cat"])
        show = "ob,rf,co,fr,rmw,po"
        options = ["-candidates", "true", "-show", "all", "-showinitrf", "true",
                   "-oneinit", "false", "-showevents", "memf", "-doshow", show, "-showraw", show]
        raw = run([exe, "-set-libdir", lib, "-model", lib / "aarch64.cat", "-o", dot,
                   *options, *paths], tmp)
    (dot / "observations.log").write_text(raw)
    seen = re.findall(r"^Observation (\S+) (\w+) (\d+) (\d+)$", raw, re.M)
    require(len(seen) == len(cases) and {k for k, *_ in seen} == set(records), "test count")
    for name, actual, yes, no in seen:
        require(actual == records[name]["predicate"], (name, actual, records[name]["predicate"]))
        require(int(yes) + int(no) > 0, "no accepted execution")
        records[name].update(positive=int(yes), negative=int(no),
                             graph_sha256=sha((dot / (name+".dot")).read_bytes()))
    data = tables(dot)
    report = dict(host=platform.node(), arch=platform.machine(), herd=version, herd_commit=gen["HERD"],
                  arm_commit=gen["ARM"], binary_sha256=sha(exe.read_bytes()), models=models,
                  args=options, tests=records, graphs=len(data),
                  observations_sha256=sha((dot / "observations.log").read_bytes()))
    (out / "manifest.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    # Include raw DOTs and inputs. Replay opens these as text and never runs a test binary.
    with tarfile.open(out / "capture.tar.gz", "w:gz") as archive:
        for file in sorted([*paths, *dot.glob("*"), out / "manifest.json"]):
            archive.add(file, arcname=str(file.relative_to(out)))
    print("PASS", len(cases), "tests", len(data), "accepted executions",
          len({tuple(item['fields']) for item in data.values()}), "distinct tables")
    print("capture.tar.gz", sha((out / "capture.tar.gz").read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--generator", type=Path, default=HERE.parents[1] / "general/memory/herd.py")
    parser.add_argument("--pins", type=Path, default=HERE.parents[1] / "many/herd/models.sha256")
    capture(parser.parse_args())
