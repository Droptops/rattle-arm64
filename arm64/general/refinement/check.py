#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the simulation rule and an ARM64 instance with independent negative controls."""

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
    "Clock.hit", "Clock.cofinal", "Clock.monotone", "Clock.increment",
    "Local.paid", "Local.at_time", "Local.prefix", "Local.fair", "Local.explain", "Local.allows",
    "Rule.runs_as", "Rule.compiled", "Invariant.holds", "Invariant.diagram",
    "Invariant.progress", "Invariant.allows", "Windows.diagram", "Windows.progress",
    "Workers.diagram", "Workers.progress", "Example.obligations", "Example.compiled",
    "Example.two_writers", "Example.realize",
]
BYPASSES = [
    "ManyArm.Certificate.compiled", "ManyArm.Binding.linked", "ManyArm.Ready.ready",
    "ManyArm.Observation.prefix", "ManyArm.Observation.explains",
    "RattleManyFair.explain", "RattleManyFair.may_show",
    "RattleManyFair.Bridge.explain", "RattleManyFair.Bridge.may_show",
]
CASES = [
    ("Clock", "stamp t + suc (width t)", "stamp t + width t", "cofinal"),
    ("Local", "used (C.at 0 0) ≡ λ _. 0", "used (C.at 0 0) ≡ λ _. 1", "paid"),
    ("Local", "used (C.next width p) ≡ usage_after src.config (F.mover (edge p valid)) (used p)",
     "used (C.next width p) ≡ used p", "paid"),
    ("Local", "seen.ledger.refused_threads)", "1 + seen.ledger.refused_threads)", "at_time"),
    ("Local", "× (t ≤ p.tick) ×", "× (0 ≤ p.tick) ×", "fair"),
    ("Local", "fresh cutoff p)", "fresh 0 p)", "fair"),
    ("Local", "clock = C.stamp d.width", "clock = λ _. 0", "explain"),
    ("Invariant", "m.update (C.cursor m.width i) (trace i)", "trace i", "holds"),
    ("Invariant", "× m.events.service p id", "× m.events.service p 0", "progress"),
    ("Windows", "mark t ≤ mark (suc t)", "mark (suc t) ≤ mark t", "adjacent"),
    ("Workers", "finish _ = it.since + w.time", "finish _ = w.time", "reached"),
    ("Example", "entry = (Mir.parent n, refl", "entry = (Mir.child, refl", "obligations"),
    ("Example", "2 (E.emit 2)", "2 (E.emit 3)", "two_writers"),
    ("Example", "result = P.answer n (T.policy n o)", "result = P.answer n (T.policy n O.success)", "realize"),
]


def replay(work, env, check):
    subprocess.run(check, env=env, check=True, timeout=600)
    names = ["RattleRefinement." + n for n in NAMES]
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
    print("PASS both kernels, no previous compilation or behavior certificate in selected dependencies")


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
    with tempfile.TemporaryDirectory(prefix="refinement-") as folder:
        test(Path(folder))
