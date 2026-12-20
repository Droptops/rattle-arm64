#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay scheduler refinement and queue examples with independent negative controls."""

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
    "Scheduler.persistent", "Scheduler.eventually",
    "Local.preserve", "Local.next", "Local.model", "Local.recurs",
    "Compile.canonical_schedule", "Compile.simulate", "Compile.compiled",
    "Queue.law", "Queue.stable", "Queue.inspect", "Queue.local",
    "Queue.prefix", "Queue.allowed", "Replay.fair", "Replay.extend",
    "Replay.replay", "Replay.realize", "Examples.witness", "Examples.success",
    "Examples.refused", "Examples.denied", "Examples.competing", "Examples.early",
    "Examples.retry",
]
BYPASSES = [
    "RattleRefinement.Example.compiled", "RattleRefinement.Workers.diagram",
    "ManyArm.Certificate.compiled", "ManyArm.Observation.explains",
    "RattleManyFair.explain", "RattleManyFair.may_show",
    "RattleManyFair.Bridge.explain", "RattleManyFair.Bridge.may_show",
]
CASES = [
    ("Scheduler", "p.rank y d < p.rank x d", "p.rank y d ≤ p.rank x d", "descend"),
    ("Scheduler", "s.grants e (p.focus x d)", "s.grants e (p.focus y d)", "descend"),
    ("Scheduler", "→ p.clear y k ≡ true", "→ p.clear x k ≡ true", "forward"),
    ("Scheduler", "eventually t = terminate (rank t) t omega", "eventually t = terminate (rank 0) 0 omega", "eventually"),
    ("Local", "m.touches e k id ≡ false", "m.touches e k id ≡ true", "preserve"),
    ("Local", "view e 0 ≡ boundary x", "view e 0 ≡ boundary y", "next"),
    ("Local", "S.thread id) fair t", "S.thread 0) fair t", "recurs"),
    ("Local", "S.visibility k) fair 0", "S.visibility 0) fair 0", "recurs"),
    ("Local", "m.update (r.step pt.tick) pt.slot;", "m.update (r.step pt.tick) 0;", "model"),
    ("Compile", "sys.state r (suc t)", "sys.state r t", "path"),
    ("Compile", "B.IsCompiledFrom p cfg prog main file", "B.IsCompiledFrom p cfg prog (suc main) file", "compiled"),
    ("Queue", "k - x.watermark", "x.watermark - k", "respond"),
    ("Queue", "y.delay i ≤ x.delay i", "y.delay i ≤ suc (x.delay i)", "respond"),
    ("Queue", "publish = ltb x.watermark y.watermark", "publish = leb x.watermark y.watermark", "respond"),
    ("Queue", "refused_threads = denied (M.trace_of x.state)", "refused_threads = 0", "inspect"),
    ("Queue", "selected (some (who, _)) i = eqb who i", "selected (some (who, _)) i = eqb who 0", "occurred"),
    ("Replay", "front x used (timeline rest (usage_after src.config (F.mover e) used))",
     "front x used (timeline rest used)", "replay"),
    ("Replay", "front _ _ tail (suc t) = tail t",
     "front _ _ tail (suc t) = tail (suc t)", "extend"),
    ("Replay", "time = suc h.time", "time = h.time", "extend"),
    ("Replay", "end = task final shown used delays", "end = λ _. task final shown used delays 0", "suffix"),
    ("Examples", "Hit 42 []", "Hit 41 []", "success"),
    ("Examples", "Hit 2 [ spawn_refused 0 ]", "Hit 2 [ spawn_refused 1 ]", "denied"),
]


def replay(work, env, check, roots, flags):
    subprocess.run(check, env=env, check=True, timeout=600)
    names = ["RattleInterleave." + n for n in roots]
    show = [arg for name in names for arg in ("--show", name)]
    report = work / "kernel.log"
    # Require an empty transitive axiom set for every named theorem.
    with report.open("wb") as out:
        result = subprocess.run(
            [CORE, "--kernel", "both", "--allow-native-ext", "nat,char,string",
             *flags, *LIMITS, *show, work / "cache"],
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
    print("Checking the generic rule and Queue without an axiom allow-list")
    lib = src / "Lib.antt"
    example = src / "Examples.antt"
    lib.write_text(lib.read_text().replace("pub mod Examples\n", ""))
    example.unlink()
    replay(work, env, check, [n for n in NAMES if not n.startswith("Examples.")], [])
    print("Checking worker examples and all selected roots")
    # Imports from RattleManyMir load modules containing these declarations.
    # They must still be absent from every root's dependency closure.
    shutil.copyfile(HERE / "src/Lib.antt", lib)
    shutil.copyfile(HERE / "src/Examples.antt", example)
    replay(work, env, check, NAMES, ["--allow-axioms", "Prim.Axiom.ac,Prim.Axiom.lem"])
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
    with tempfile.TemporaryDirectory(prefix="interleavings-") as folder:
        test(Path(folder))
