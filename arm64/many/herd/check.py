#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check an explicitly selected upstream Arm CAT and a separate SC control."""
import argparse
import collections
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import tempfile

SUITE = Path(__file__).resolve().parent
HERD = "6a13e0317dd86e475fbda7ace20e49509e2060c3"
ARM = "d23efd27bbd1cd0220e7502036875ba262fee3e9"
ARCHIVE = "871aba56371f157d7b067cbdd104fda0c65ea2f70dea823e5f383d42db27b4da"


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(args, cwd):
    p = subprocess.run(args, cwd=cwd, text=True, capture_output=True, timeout=60,
                       env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": str(cwd)})
    require(p.returncode == 0 and not p.stderr, (args, p.stderr, p.stdout[-300:]))
    return p.stdout


def parse(raw, label, expected):
    found = re.findall(r"^Observation (\S+) (Never|Always|Sometimes) (\d+) (\d+)$", raw, re.M)
    require(len(found) == 1, (label, raw))
    name, observed, pos, neg = found[0]
    candidates = re.findall(r"^Candidates (\S+) (\d+)$", raw, re.M)
    states = re.findall(r"^States (\d+)$", raw, re.M)
    hashes = re.findall(r"^Hash=([0-9a-f]{32})$", raw, re.M)
    require(len(states) == len(candidates) == len(hashes) == 1 and candidates[0][0] == name, raw)
    pos, neg = int(pos), int(neg)
    require(observed == expected and int(states[0]) > 0 and pos + neg > 0 and
            observed == ("Never" if pos == 0 else "Always" if neg == 0 else "Sometimes"),
            (label, expected, raw))
    return dict(name=name, observation=observed, positive=pos, negative=neg,
                states=int(states[0]), candidates=int(candidates[0][1]), herd_hash=hashes[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("output", type=Path, help="new directory")
    args = parser.parse_args()
    build = args.build.resolve()
    src = build / "src"
    exe = src / "_build/default/herd/herd.exe"
    lib = src / "herd/libdir"
    require(sha(build / "downloads/source.tar.gz") == ARCHIVE, "wrong source archive")
    models = {}
    for line in (SUITE / "models.sha256").read_text().splitlines():
        digest, name = line.split()
        require(sha(lib / name) == digest, f"changed model {name}")
        models[name] = digest
    upstream = sorted((lib / "aarch64/ArmARM-N.a").glob("*.cat"))
    require(len(upstream) == 15, "unexpected Arm release file list")
    for model in upstream:
        require(sha(model) == sha(build / "arm-tag" / model.name) == models[model.name],
                f"Arm release mismatch {model.name}")
    cases = json.loads((SUITE / "expect.json").read_text())
    require(len(cases) == 54 and {p.stem for p in (SUITE / "tests").glob("*.litmus")} ==
            {label.split("/")[1] for label in cases if label.startswith("tests/")}, "test inventory")
    args.output.mkdir()
    rows = []
    with tempfile.TemporaryDirectory(prefix="herd-replay-") as tmp:
        version = run([exe, "-version"], tmp).strip()
        require(version.startswith("7.59,"), version)
        print(version, platform.node(), platform.machine())
        print("15 ArmARM-N.a CATs match tagged release", ARM)
        print("aarch64.cat", models["aarch64.cat"])
        for idx, model in enumerate(("aarch64.cat", "sc.cat")):
            tallies = collections.Counter()
            with (args.output / (model + ".log")).open("w") as stream:
                for label, predicted in cases.items():
                    group, case = label.split("/")
                    folder = src / "readers-guide/litmus-tests" if group == "guide" else SUITE / "tests"
                    path = folder / (case + ".litmus")
                    require(path.read_text().startswith("AArch64 "), label)
                    raw = run([exe, "-set-libdir", lib, "-model", lib / model,
                               "-candidates", "true", path], tmp)
                    stream.write(f"=== {label} ===\n{raw}")
                    parsed = parse(raw, label, predicted[idx])
                    require(parsed["name"].lower() == case.lower(), raw)
                    rows.append(dict(case=label, model=model, sha256=sha(path), **parsed))
                    tallies[parsed["observation"]] += 1
            print("PASS", model, len(cases), "cases", dict(tallies))
    deltas = []
    for a, b in zip(rows[:len(cases)], rows[len(cases):]):
        require((a["case"], a["sha256"], a["herd_hash"]) == (b["case"], b["sha256"], b["herd_hash"]),
                "different inputs in control run")
        if a["observation"] != b["observation"]:
            deltas.append(a["case"])
    require(len(deltas) == 18, deltas)
    print("Arm Sometimes, SC Never", len(deltas), ", ".join(deltas))
    report = dict(version=version, host=platform.node(), arch=platform.machine(),
                  kernel=platform.release(), herd_commit=HERD, arm_commit=ARM, archive_sha256=ARCHIVE,
                  binary_sha256=sha(exe), models=models, expectations_sha256=sha(SUITE / "expect.json"),
                  differences=deltas, results=rows)
    (args.output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print("PASS", len(rows), "model/test combinations")


if __name__ == "__main__":
    main()
