#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check scheduler, kill, and fault behavior in the A64 model only.

No native test process receives a signal. Proofs operate on three A64 words
for mov w0, #42; mov x8, #93; svc #0, or an empty invalid instruction stream.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ARM = Path(__file__).resolve().parents[1]
TOOLS = ARM.parents[1] / "target/release"
ANTT = Path(os.environ.get("ANTT", TOOLS / "antt")).resolve()
CORE = Path(os.environ.get("ANTT_CORE", TOOLS / "antt-core")).resolve()
LIMITS = ["--step-limit", "10000000000", "--memory-limit", "12GiB", "-j", "4"]

CASES = """from Prim.Native.Nat use ℕ, suc, zero
use RattleArmProof.Process as P
use RattleArmProof.Machine as M
from RattleArmProof.Fair use Shape, blank
from RattleBehavior.Behavior use running, exited
from std.List use List, [], ◌∷◌
from std.Logic use ◌⊎◌
from std.Path use refl, ◌≡◌

abbrev code : List ℕ
code = [ 0x52800540, 0xd2800ba8, 0xd4000001 ]

pub proof : M.Exits code 42
proof = M.sound 3 code 42 refl

-- Delay the first two instructions. The signal arrives after exit.
abbrev actions : ℕ → P.Action
actions zero = P.idle
actions (suc (suc zero)) = P.idle
actions (suc (suc (suc (suc (suc zero))))) = P.sigkill
actions _ = P.progress

abbrev delayed : P.Run code
delayed = P.schedule code actions

pub until_exit : P.behavior delayed 4 ≡ blank running
until_exit = refl

pub post_exit : P.behavior delayed 7 ≡ blank (exited 42)
post_exit = refl

-- Interrupt the active process after one instruction and one idle cycle.
abbrev fatal : ℕ → P.Action
fatal zero = P.progress
fatal (suc zero) = P.idle
fatal (suc (suc zero)) = P.sigkill
fatal _ = P.progress

pub killed_state : (P.schedule code fatal).state 6 ≡ P.killed
killed_state = refl

pub killed_visible : P.behavior (P.schedule code fatal) 5 ≡ blank running
killed_visible = refl

pub fault_preserved : (P.schedule [] fatal).state 5 ≡ P.live M.crashed
fault_preserved = refl

pub killed_safe : (P.schedule code fatal).state 6 ≡ P.live M.crashed → ⊥
killed_safe = P.safe proof (P.reachable (P.schedule code fatal) 6)

pub normal_shape : Shape (P.behavior (P.exists_run code)) 42
normal_shape = P.shape (P.exists_run code) proof (P.fair code) (P.not_killed code)

pub invariant : (r : P.Run code) (t : ℕ)
    → (P.behavior r t ≡ blank running) ⊎ (P.behavior r t ≡ blank (exited 42))
invariant r t = P.observed proof (P.reachable r t)

pub killed_fair : P.Fair (P.schedule code fatal)
killed_fair zero _ _ = P.selects _ refl
killed_fair (suc zero) _ _ = P.later _ refl (P.kills _ refl)
killed_fair (suc (suc zero)) _ _ = P.kills _ refl
killed_fair (suc (suc (suc _))) _ _ = P.selects _ refl

pub interrupted : P.NeverKilled (P.schedule code fatal) → ⊥
interrupted never = never 3 refl

abbrev idle : ℕ → P.Action
idle _ = P.idle

no_choice : {t : ℕ} → P.NextChoice idle t → ⊥
no_choice (P.selects _ bad) = cc only bad
no_choice (P.kills _ bad) = cc only bad
no_choice (P.later _ _ rest) = no_choice rest

pub starvation : P.Fair (P.schedule code idle) → ⊥
starvation fair = no_choice (fair 0 M.initial refl)
"""

# A wrong observation must be rejected as a type error in the changed theorem.
MUTATIONS = [
    ("until_exit", "delayed 4 ≡ blank running", "delayed 4 ≡ blank (exited 42)"),
    ("post_exit", "delayed 7 ≡ blank (exited 42)", "delayed 7 ≡ blank running"),
    ("killed_visible", "fatal) 5 ≡ blank running", "fatal) 5 ≡ blank (exited 42)"),
    ("fault_preserved", "fatal).state 5 ≡ P.live M.crashed", "fatal).state 5 ≡ P.killed"),
]


def main(folder):
    proof = ARM / "proof"
    project = json.loads((proof / "antt-project.json").read_text())
    project["mounts"] = {name: str((proof / link).resolve())
                         for name, link in project["mounts"].items()}
    (folder / "antt-project.json").write_text(json.dumps(project))
    src = folder / "src"
    src.mkdir()
    modules = ["Machine", "Fair", "Process"]
    for name in modules:
        shutil.copyfile(proof / "src" / (name + ".antt"), src / (name + ".antt"))
    (src / "Lib.antt").write_text("".join(f"pub mod {m}\n" for m in modules + ["Controls"]))
    test = src / "Controls.antt"
    test.write_text(CASES)

    # Directory checking puts the tests themselves into the fresh cache.
    cache = folder / "cache"
    env = dict(os.environ, ANTT_CACHE_DIR=str(cache))
    check = [ANTT, "check", *LIMITS, src]
    subprocess.run(check, env=env, check=True, timeout=360)
    names = [line.split()[1] for line in CASES.splitlines() if line.startswith("pub ")]
    show = [arg for name in names for arg in ("--show", "RattleArmProof.Controls." + name)]
    subprocess.run([CORE, "--kernel", "both", "--allow-native-ext", "nat,char,string",
                    *LIMITS, *show, cache], env=env, check=True, timeout=360)
    print(f"PASS both kernels checked {len(names)} process claims")

    for name, old, wrong in MUTATIONS:
        if CASES.count(old) != 1:
            raise RuntimeError(f"expected a single mutation point for {name}")
        test.write_text(CASES.replace(old, wrong))
        rejected = subprocess.run(check, env=env, capture_output=True, text=True, timeout=360)
        diagnostic = rejected.stdout + rejected.stderr
        if rejected.returncode != 1 or "TypeMismatch" not in diagnostic or name not in diagnostic:
            raise RuntimeError(f"incorrect {name} was not rejected as expected: {diagnostic[:800]}")
        print(f"PASS rejected incorrect {name} (TypeMismatch, exit 1)")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="rattle-process-") as tmp:
        main(Path(tmp))
