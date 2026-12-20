#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independent ARM instruction and graph mutation checks. No mutant runs natively."""
import json
import os
from pathlib import Path
import runpy
import struct
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
THREADS = HERE.parent
ROOT = THREADS.parents[1]
TOOLS = ROOT.parent / "target/release"
NATIVE = runpy.run_path(str(HERE / "check.py"))
GRAPH = runpy.run_path(str(THREADS / "graph.py"))
LIMITS = ["--step-limit", "2000000000", "--memory-limit", "8GiB",
          "--process-memory", "12GiB", "-j", "3"]
HEADER = """from Prim.Native.Nat use ℕ
from std.Bool use true, false
from std.List use List, [], ◌∷◌
from std.Path use ◌≡◌, refl
from native.List use get_or
from std.Option use none, some
use A64Threads.Machine as M
use A64Threads.Graph as G
use RattleThreadFair.Observation as O

abbrev old_word : M.State → M.Reg
old_word s = elim s.child [
  | none ↦ M.unknown
  | some c ↦ get_or c.regs 0 M.unknown
]

abbrev walk : List ℕ → O.Outcome → List M.Action → M.State → M.State
walk _ _ [] s = s
walk code result (a ∷ rest) s = walk code result rest (M.step code result s a)

abbrev r : M.Action
r = M.issue M.reader
abbrev w : M.Action
w = M.issue M.writer
"""


def require(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def literal(values):
    return "[ " + ", ".join(map(str, values)) + " ]"


def words(work):
    result = {}
    for name in NATIVE["IMAGES"]:
        elf = NATIVE["build"](work, name, None)
        result[name] = [w for w, in struct.iter_unpack("<I", elf[176:])]
    return result


def project(work, name):
    mounts = {"A64Threads": THREADS / "isa", "RattleThreadFair": THREADS / "fair",
              "std": ROOT / "antt/lib", "native": ROOT / "antt/lib/native"}
    config = {"name": name, "mounts": {k: str(v) for k, v in mounts.items()},
              "native-extensions": ["nat", "char", "string"]}
    (work / "antt-project.json").write_text(json.dumps(config))
    (work / "src").mkdir()


def check(work, text, reject=None, label=None, error="TypeMismatch"):
    source = work / "src/Lib.antt"
    source.write_text(text)
    env = dict(os.environ, ANTT_CACHE_DIR=str(work / "cache"))
    p = subprocess.run([TOOLS / "antt", "check", *LIMITS, work / "src"], env=env,
                       text=True, capture_output=True, timeout=240)
    log = p.stdout + p.stderr
    if reject is None:
        require(p.returncode == 0 and "0 with holes" in log, log[-3000:])
        return log
    bad = [line for line in log.splitlines() if f"{error}: in `{reject}`" in line]
    require(p.returncode == 1 and bad, f"expected {error} in {reject}\n{log[-2400:]}")
    print("PASS rejected", label or reject, bad[0][bad[0].index(error):][:170], flush=True)


def probe(label, code, script, assertion, result="success"):
    actions = {"r": "r", "w": "w", "i": "M.interrupt", "p": "M.publish"}
    seq = literal(actions[c] for c in script)
    return f"""
abbrev code{label} : List ℕ
code{label} = {literal(map(hex, code))}
abbrev state{label} : M.State
state{label} = walk code{label} O.{result} {seq} M.initial
pub {label} : {assertion}
{label} = refl
""".replace("@s", f"state{label}").replace("@c", f"code{label}")


def cases(images):
    flag, store = images["flag"], images["store"]
    r, w = "r", "w"
    blocked = r * 26
    write = r * 18 + w * 5
    release = r * 18 + w * 4
    woke = blocked + w * 12
    done = woke + "p" + r * 5
    # Independent schedules start at M.initial and run instruction-by-instruction.
    # A scalar result alone cannot distinguish blocking, EAGAIN and early release.
    positive = []
    for name, code in images.items():
        for label, path, assertion, outcome in (
            ("Map", r * 13, "@s.status ≡ M.exited 1", "refused"),
            ("Clone", r * 22, "@s.status ≡ M.exited 2", "denied"),
            ("Queued", blocked, "@s.sleeping ≡ true", "success"),
            ("Woken", woke, "@s.sleeping ≡ false", "success"),
            ("Lag", woke + r * 12, "@s.visible ≡ 0", "success"),
            ("Propagation", woke, "G.enabled @s G.propagation ≡ true", "success"),
            ("Late", woke + r * 12 + "p" + r * 5, "@s.status ≡ M.exited 42", "success"),
            ("Blocked", done, "@s.status ≡ M.exited 42", "success"),
            ("Resume", blocked + "i", "@s.sleeping ≡ false", "success"),
            ("Reblock", blocked + "i" + r * 6, "@s.sleeping ≡ true", "success"),
            ("Retry", r * 23 + w * 12 + "p" + r * 8, "@s.status ≡ M.exited 42", "success"),
            ("Skip", r * 18 + w * 12 + "p" + r * 7, "@s.status ≡ M.exited 42", "success"),
            ("Atomic", write, "@s.memory ≡ 42", "success"),
            ("Stale", write + r * 5, "@s.parent.pc ≡ 23", "success"),
            ("Visible", write + "p" + r * 5, "@s.parent.pc ≡ 30", "success"),
            ("First", release, "G.zero_old @c @s ≡ true", "success"),
        ):
            positive.append(probe(name + label, code, path, assertion, outcome))
    negative = []
    for label, base, pc, change, path, assertion in (
        ("wrongLoad", flag, 21, 0xb94000c0, r * 22, "M.defined @s ≡ true"),
        ("wrongStore", store, 33, 0xb90000c1, write, "M.defined @s ≡ true"),
        ("relaxedAdd", flag, 33, 0xb82100c0, write, "M.defined @s ≡ true"),
        ("wrongFlags", flag, 10, 0x5281c000, r * 18, "M.defined @s ≡ true"),
        ("badPage", flag, 9, 0xd2800006, r * 21, "M.authorized @c O.success @s ≡ true"),
        ("wrongWaitKey", flag, 23, 0xd2800000, r * 25, "M.authorized @c O.success @s ≡ true"),
        ("publicWait", flag, 24, 0xd2800001, blocked, "M.defined @s ≡ true"),
        ("wrongWakeKey", store, 34, 0xd2800000, blocked + w * 8,
         "M.authorized @c O.success @s ≡ true"),
        ("wakeZero", flag, 36, 0xd2800002, blocked + w * 9, "M.defined @s ≡ true"),
        ("wrongValue", flag, 32, 0x52800561, done, "@s.status ≡ M.exited 42"),
        ("missingWake", store, 37, 0xd2800000, woke + "p", "M.runnable @s M.reader ≡ true"),
    ):
        mutant = list(base)
        require(mutant[pc] != change, label)
        mutant[pc] = change
        negative.append((label, probe(label, mutant, path, assertion)))
        if label == "missingWake":
            # Skipping SVC leaves a well-decoded, live process with no runnable
            # side, even though a later interrupt could happen to rescue it.
            positive += [probe("stuck" + key, mutant, woke + "p", query) for key, query in (
                ("Defined", "M.defined @s ≡ true"), ("Running", "M.running @s ≡ true"),
                ("Parent", "M.runnable @s M.reader ≡ false"),
                ("Child", "M.runnable @s M.writer ≡ false"),
                ("Propagation", "G.enabled @s G.propagation ≡ false"))]
    for label, path, query in (
        ("interruptIgnored", blocked + "i", "@s.sleeping ≡ true"),
        ("staleForbidden", write, "@s.visible ≡ 42"),
        ("publishIgnored", write + "p", "@s.visible ≡ 0"),
        ("prematureWakePublish", woke, "@s.visible ≡ 42"),
        ("prematureMismatchPublish", woke + r * 6, "@s.visible ≡ 42"),
        ("falsePropagation", woke + "p", "G.enabled @s G.propagation ≡ true"),
        ("lostWake", r * 23 + w * 5 + r * 3, "@s.sleeping ≡ true"),
        ("dirtyAdd", release, "G.zero_old @c (record @s { memory = 1 }) ≡ true"),
    ):
        negative.append((label, probe(label, flag, path, query)))
    # Deliberately outside the reachable graph. W0 contains zero at PC 33.
    # A nonzero word must distinguish add, store, swap, and failed comparison.
    for name, want, old in (("flag", 49, 7), ("store", 42, 0), ("swap", 42, 7), ("cas", 7, 7)):
        step = "(M.step @c O.success (record @s { memory = 7 }) w)"
        positive.append(probe(name+"Dirty", images[name], release, f"{step}.memory ≡ {want}"))
        positive.append(probe(name+"Old", images[name], release, f"old_word {step} ≡ M.number {old}"))
    positive.append(probe("wrapAdd", flag, release,
        "(M.step @c O.success (record @s { memory = 0xffffffff }) w).memory ≡ 41"))
    for label, name, assertion in [
        ("casAlwaysWrites", "cas", f"{step}.memory ≡ 42"),
        ("casLosesOld", "cas", f"old_word {step} ≡ M.number 0"),
        ("swapAdds", "swap", f"{step}.memory ≡ 49"),
        ("swapLosesOld", "swap", f"old_word {step} ≡ M.number 0"),
        ("addStores", "flag", f"{step}.memory ≡ 42"),
    ]:
        negative.append((label, probe(label, images[name], release, assertion)))
    return positive, negative


def replay(work):
    cache = work / "cache"
    p = subprocess.run([TOOLS / "antt-core", "--kernel", "both", "--allow-native-ext",
                        "nat,char,string", "--allow-axioms", "Prim.Axiom.ac,Prim.Axiom.lem",
                        *LIMITS, "--show", "ThreadNegative.closure", cache],
                       env=dict(os.environ, ANTT_CACHE_DIR=str(cache)), text=True,
                       capture_output=True, timeout=240)
    output = p.stdout + p.stderr
    lines = [line for line in output.splitlines()
             if line.startswith(("kernel:", "checked:", "passed", "-- it rests on "))]
    require(p.returncode == 0 and lines[:2] == ["kernel: new", "kernel: proved"]
            and lines[-1] == "passed" and any(l.endswith("axioms: none") for l in lines)
            and '"ThreadNegative.closure" : "A64Threads.Graph.Graph"' in output, output[-1800:])
    print("PASS unmodified graph replay", *lines, sep=" | ", flush=True)


def replace_once(text, before, after):
    require(before != after and text.count(before) == 1, f"missing unique mutation target: {before}")
    return text.replace(before, after)


def graph_tests(work, images):
    def emit(name, result="success"):
        return GRAPH["emit"](images[name], 42, name, result)

    # Check the complete generated certificates before testing malformed copies.
    # Unlike the ELF identity test, changing PC 33 between STLR and LDADDAL
    # can actually preserve all states. Both the shared word and W0 are zero.
    good = {}
    for key in NATIVE["IMAGES"]:
        for result in ("success", "refused", "denied"):
            original = emit(key, result)
            good[key, result] = original
            check(work, original)
            print("PASS intact", key, result, original.count(" = record {\n  machine ="), "nodes", flush=True)
            if result == "success":
                replay(work)
    original = good["flag", "success"]
    require(replace_once(original, "0xb8e100c0", "0x889ffcc1") == good["store", "success"],
            "generator changed more than the release instruction")

    tested = 0

    def reject(label, text, goal="advance", error="TypeMismatch"):
        nonlocal tested
        check(work, text, goal, label, error)
        tested += 1

    # Keep the original expected graph and replace exactly one code word.
    # The independent path probes above also run the altered semantics, so
    # these are not just a comparison against a frozen list of ELF bytes.
    for label, key, result, pc, word, goal in (
        ("load-without-acquire", "flag", "success", 21, 0xb94000c0, "valid"),
        ("store-without-release", "store", "success", 33, 0xb90000c1, "valid"),
        ("relaxed-add", "flag", "success", 33, 0xb82100c0, "valid"),
        ("relaxed-swap", "swap", "success", 33, 0xb82180c0, "valid"),
        ("relaxed-cas", "cas", "success", 33, 0x88a07cc1, "valid"),
        ("remove-wake-svc", "store", "success", 37, 0xd2800000, "advance"),
        ("wrong-wait-key", "flag", "success", 23, 0xd2800000, "advance"),
        ("non-private-wait", "flag", "success", 24, 0xd2800001, "advance"),
        ("wrong-wake-key", "store", "success", 34, 0xd2800000, "advance"),
        ("wake-zero", "store", "success", 36, 0xd2800002, "advance"),
        ("wrong-result", "flag", "success", 32, 0x52800561, "advance"),
        ("wrong-clone-flags", "store", "success", 10, 0x5281c000, "advance"),
        ("map-error-code", "flag", "refused", 27, 0x52800040, "advance"),
        ("clone-error-code", "store", "denied", 29, 0x52800020, "advance"),
    ):
        code = images[key].copy()
        code[pc] = word
        original_words = literal(f"0x{x:08x}" for x in images[key])
        changed_words = literal(f"0x{x:08x}" for x in code)
        reject(label, replace_once(good[key, result], original_words, changed_words), goal)

    # Select rows by their semantic properties, not by hardcoded BFS numbers.
    states, edges, costs = GRAPH["explore"]("success", 42, "flag")
    asleep = next(i for i, s in enumerate(states) if s.sleeping)
    stale = next(i for i, s in enumerate(states) if s.visible != s.memory)
    atomic = next(i for i, s in enumerate(states) if s.child and s.child.pc == 33)

    def row(i, before, after):
        begin = original.index(f"row i{i} = record {{")
        end = original.index("\n}", begin)
        return original[:begin] + replace_once(original[begin:end], before, after) + original[end:]

    reject("false-initial-state", replace_once(original, "root = i0;", "root = i1;"), "closure")
    reject("focus-asleep", row(asleep, "focus = thread writer", "focus = thread reader"), "valid")
    reject("focus-no-write", row(0, "focus = thread reader", "focus = propagation"), "valid")
    reject("nonzero-before-add", row(atomic, "memory = 0", "memory = 1"), "valid")
    for action, index in (("interrupt", asleep), ("publish", stale)):
        target = edges[index][GRAPH["EVENTS"].index(action)]
        require(index != target, "expected a non-stuttering edge")
        start = f"advance i{index} {action} = "
        clause = next(l for l in original.splitlines(keepends=True) if l.startswith(start))
        reject("omit-" + action, replace_once(original, clause, ""), error="MissingCases")
        # Preserve a valid argument for stuttering fuel. Only the step is false.
        redirect = (f"{start}(i{index}, record {{ step = refl; order = refl; "
                    "decrease = inr (inr (refl, refl, refl)) })\n")
        reject("discard-" + action, replace_once(original, clause, redirect))
    # The machine step and chosen side are correct but selected progress
    # cannot claim an unchanged rank. This must fail solely on Descent.
    stalled = row(0, f"fuel = {costs[0]}", f"fuel = {costs[1]}")
    first = next(l for l in stalled.splitlines() if l.startswith("advance i0 (issue reader)"))
    reject("stall-selected-reader", replace_once(stalled, first,
           replace_once(first, "decrease = inl refl", "decrease = inr (inr (refl, refl, refl))")))
    print(f"PASS 12 intact graphs and {tested} rejected graph mutations", flush=True)


def main():
    os.nice(10)
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="rattle-thread-negative-") as tmp:
        work = Path(tmp)
        images = words(work)
        project(work, "ThreadNegative")
        good, bad = cases(images)
        check(work, HEADER + "\n".join(good))
        print("PASS", len(good), "independent concrete checks", flush=True)
        for name, text in bad:
            check(work, HEADER + text, name)
        print("PASS", len(bad), "rejected independent mutations")
        graph_tests(work, images)


if __name__ == "__main__":
    main()
