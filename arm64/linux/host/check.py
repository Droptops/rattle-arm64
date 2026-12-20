#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Specialize Linux host facts for RattleArmLinux.arm64 in an isolated project.

The table describes Rattle's logical calls. These proofs cover signatures,
target properties and loader obligations. They do not establish the behavior
of assembly stubs, native syscall numbers or foreign C functions.
"""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
UPSTREAM = ROOT.parents[2] / "rattle/logic/linux/host"
TOOLS = ROOT.parents[3] / "target/release"
NAME = "RattleArmLinuxHost"
LIMITS = ["--step-limit", "10000000000", "--memory-limit", "12GiB", "-j", "4"]
PROOFS = (
    "Proofs.arm64_is_valid", "Proofs.supports_core", "Proofs.supports_atomic_pointers",
    "Loading.known_linux_loader", "Proofs.offered", "Proofs.known_linux",
    "EverySignature.every_signature", "Coverage.read", "Coverage.write",
    "Coverage.coverage", "Coverage.count",
)


def specialize(source):
    return (source.replace("RattleLinuxHost", NAME)
            .replace("from RattleLanguage.Target use x86_64", "from RattleArmLinux use arm64")
            .replace("from RattleLanguage.Target use is_report, x86_64",
                     "from RattleArmLinux use arm64\nfrom RattleLanguage.Target use is_report")
            .replace("x86_64", "arm64").replace("x86-64", "AArch64"))


def generate(destination):
    """Write the importable project directly in an empty or new directory."""
    destination = Path(destination).resolve()
    if destination.exists() and any(destination.iterdir()):
        raise ValueError(f"Use an empty directory for the generated host project: {destination}")
    if not (UPSTREAM.parents[2] / "build/call-table/src/Lib.antt").is_file():
        raise FileNotFoundError("Missing rattle/build/call-table. Run rattle/bootstrap/mounts/generate.sh first.")
    manifest = json.loads((UPSTREAM / "antt-project.json").read_text())
    manifest["name"] = NAME
    mounts = {name: str((UPSTREAM / path).resolve()) for name, path in manifest["mounts"].items()}
    mounts["RattleArmLinux"] = str(ROOT.parent / "frontend")
    mounts["RattleLinuxSignatures"] = str(UPSTREAM.parent / "signatures")
    manifest["mounts"] = mounts
    src = destination / "src"
    src.mkdir(parents=True, exist_ok=True)
    (destination / "antt-project.json").write_text(json.dumps(manifest, indent=2) + "\n")
    for path in sorted((UPSTREAM / "src").glob("*.antt")):
        body = specialize(path.read_text())
        if path.name == "Lib.antt":
            body += "pub mod Coverage\npub mod EverySignature\n"
        (src / path.name).write_text(body)
    test = specialize((UPSTREAM / "tests/src/EverySignature.antt").read_text())
    (src / "EverySignature.antt").write_text(test.replace("every_signature :", "pub every_signature :"))
    (src / "Coverage.antt").write_text((ROOT / "Coverage.antt").read_text())
    return destination


def check(project, cache):
    env = dict(os.environ, ANTT_CACHE_DIR=str(cache))
    antt = Path(env.get("ANTT", TOOLS / "antt")).resolve()
    core = Path(env.get("ANTT_CORE", TOOLS / "antt-core")).resolve()
    subprocess.run([antt, "check", *LIMITS, project / "src"], env=env, check=True, timeout=360)
    # The full dependency graph includes classical logic. Check the transitive
    # axiom closure of each exported theorem separately in the same replay.
    names = [f"{NAME}.{suffix}" for suffix in PROOFS]
    show = [arg for name in names for arg in ("--show", name)]
    replay = subprocess.run(
        [core, "--kernel", "both", "--allow-native-ext", "nat,char,string",
         "--allow-axioms", "Prim.Axiom.ac,Prim.Axiom.lem", *LIMITS, *show, cache],
        env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=360)
    if replay.returncode:
        print(replay.stdout[-5000:])
        replay.check_returncode()
    checked = []
    previous = ""
    for line in replay.stdout.splitlines():
        if line.startswith(("kernel:", "checked:", "passed", '"'+str(cache)+'"')):
            print(line)
        if line.startswith("-- it rests on "):
            if not line.endswith("axioms: none"):
                raise RuntimeError(f"Unexpected axiom in {previous}\n{line}")
            print(previous, line, sep="\n")
            checked.append(previous.split('"')[1])
        previous = line
    if sorted(checked) != sorted(names):
        raise RuntimeError(f"Incomplete kernel report: {checked}")
    print("PASS KnownHost, 301 logical call signatures, report, read and write")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="keep generated project in this empty directory")
    parser.add_argument("--generate-only", action="store_true", help="generate for another proof build")
    args = parser.parse_args()
    if args.generate_only and not args.output:
        parser.error("--generate-only requires --output")
    with tempfile.TemporaryDirectory(prefix="rattle-linux-host-") as work:
        project = generate(args.output or Path(work) / "project")
        print("Generated", NAME, "in", project, flush=True)
        if not args.generate_only:
            check(project, Path(work) / "cache")


if __name__ == "__main__":
    main()
