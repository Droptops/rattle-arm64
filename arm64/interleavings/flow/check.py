#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the graph-driven ARM64 counter with independent negative controls."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[3] / "target/release"
ANTT = Path(os.getenv("ANTT", TOOLS / "antt")).resolve()
CORE = Path(os.getenv("ANTT_CORE", TOOLS / "antt-core")).resolve()
LIMITS = ["--step-limit", "10000000000", "--memory-limit", "12GiB", "-j", "3"]
NAMES = [
    "Packets.previous", "Packets.content", "Packets.reads", "Step.prior", "Step.correct",
    "Step.prepared", "Step.safe", "Step.drops", "Schedule.holds", "Schedule.monotone",
    "Schedule.eventual", "Observation.bounds", "Observation.waited", "Observation.tables",
    "Observation.prefix", "Observation.explains", "Observation.terminal", "Certificate.compiled",
    "Witness.allowed", "Witness.packet", "Witness.sample", "Witness.result", "Embed.any_read",
    "Embed.lag", "Embed.leap", "Embed.embed", "Embed.fair", "Embed.alive",
]
BYPASSES = [
    "ManyArm.Certificate.compiled", "ManyArm.Binding.linked", "ManyArm.Ready.ready",
    "ManyArm.Observation.prefix", "ManyArm.Observation.explains", "ManyArm.Schedule.eventual",
    "RattleRefinement.Example.compiled",
]
CASES = [
    ("Packets", "b.p.src (b.f (suc i)) ≡ b.f i", "b.p.src (b.f (suc i)) ≡ b.f (suc i)", "previous"),
    ("Packets", "(floor ≤ b.p.observed r)", "(floor ≡ b.p.observed r)", "reads"),
    ("Packets", "(b.p.observed r ≤ w)", "(b.p.observed r ≡ w)", "reads"),
    ("Step", "→ v ≡ p.word", "→ v ≡ suc p.word", "prior"),
    ("Step", "update p acquire v = record p { seen = v", "update p acquire v = record p { seen = suc v", "correct"),
    ("Step", "update p atomic v = record p { word = v", "update p atomic v = record p { word = suc v", "correct"),
    ("Schedule", "≤ phase (suc t)", "< phase (suc t)", "increases"),
    ("Observation", "(u : ℕ) × ((t : ℕ) → u ≤ t", "(u : ℕ) × ((t : ℕ) → 0 ≤ t", "terminal"),
    ("Certificate", "IsCompiledFrom n (E.emit n)", "IsCompiledFrom n (E.emit 2)", "compiled"),
    ("Witness", "src (suc w) ≡ v", "src (suc w) ≡ w", "last"),
    ("Embed", "lag : T.Legal (example 0)", "lag : T.Legal (example 2)", "lag"),
    ("Embed", "leap : T.Legal (example 0) T.acquire 2", "leap : T.Legal (example 0) T.acquire 3", "leap"),
]


def replay(work, env, check):
    subprocess.run(check, env=env, check=True, timeout=600)
    names = ["ArmFlow." + n for n in NAMES]
    show = [arg for name in names for arg in ("--show", name)]
    report = work / "kernel.log"
    # Unrelated imported modules mention these two declarations. Check the
    # transitive dependency report for every named theorem individually.
    with report.open("wb") as out:
        result = subprocess.run(
            [CORE, "--kernel", "both", "--allow-native-ext", "nat,char,string",
             "--allow-axioms", "Prim.Axiom.ac,Prim.Axiom.lem", *LIMITS, *show, work / "cache"],
            env=env, stdout=out, stderr=subprocess.STDOUT, timeout=600)
    if result.returncode:
        with report.open("rb") as f:
            f.seek(max(0, report.stat().st_size - 4000))
            print(f.read().decode(errors="replace"))
        result.check_returncode()
    checked, kernels = [], []
    previous = ""
    forbidden = re.compile("|".join(re.escape('"' + name + '"') for name in BYPASSES))
    with report.open() as lines:
        for line in lines:
            line = line.rstrip()
            bad = forbidden.search(line)
            if bad:
                raise RuntimeError(f"Pre-existing behavioral proof in dependency list: {bad[0]}")
            if line.startswith(("checked:", "kernel:", "passed")):
                print(line)
            if line.startswith("kernel:"):
                kernels.append(line)
            if line.startswith("-- it rests on "):
                if not line.endswith("axioms: none"):
                    raise RuntimeError(line)
                print(previous, line, sep="\n")
                checked.append(previous.split('"')[1])
            previous = line
    if kernels != ["kernel: new", "kernel: proved"] or previous != "passed" or checked != names:
        raise RuntimeError(f"Incomplete kernel replay {kernels} {checked} {previous}")
    print("PASS both kernels, no previous target compilation or behavior certificate in selected dependencies")


def test(work):
    env = dict(os.environ, ANTT_CACHE_DIR=str(work / "cache"))
    project = json.loads((HERE / "antt-project.json").read_text())
    project["mounts"] = {k: str((HERE / v).resolve()) for k, v in project["mounts"].items()}
    (work / "antt-project.json").write_text(json.dumps(project))
    src = work / "src"
    shutil.copytree(HERE / "src", src)
    check = [ANTT, "check", *LIMITS, src]
    replay(work, env, check)
    for module, old, new, goal in CASES:
        path = src / (module + ".antt")
        text = path.read_text()
        if old == new or text.count(old) != 1:
            raise ValueError(f"Control needs updating for {module} {old}")
        path.write_text(text.replace(old, new))
        result = subprocess.run(check, env=env, timeout=240, capture_output=True, text=True)
        path.write_text(text)
        errors = result.stdout + result.stderr
        match = re.search(r"(TacticRefused|TypeMismatch|NoProofFound): .*?in `" + goal + r"`", errors)
        if result.returncode != 1 or not match:
            raise RuntimeError(f"Expected rejection in {goal}\n{errors[:1700]}")
        print(f"PASS rejected change to {module}.{goal} ({match[1]}): {old} -> {new}")
    print(f"PASS {len(NAMES)} axiom-free kernel reports and {len(CASES)} rejected changes")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="armflow-") as folder:
        test(Path(folder))
