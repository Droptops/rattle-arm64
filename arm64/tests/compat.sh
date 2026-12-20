#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Both conversions and inverse identities must be checked against the
# original Linux theorem, including the applied x86 platform argument.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
exec nice -n 10 python3 -Bu - <<'PY'
from pathlib import Path
import hashlib
import json
import os
import platform
import subprocess
import tempfile


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


if (platform.system(), platform.machine()) != ("Linux", "aarch64"):
    raise SystemExit("Requires native AArch64 Linux")
tools = Path.cwd().parent / "target/release"
antt = Path(os.getenv("ANTT", tools / "antt")).resolve()
core = Path(os.getenv("ANTT_CORE", tools / "antt-core")).resolve()
for tool in (antt, core):
    with tool.open("rb") as f:
        header = f.read(20)
    require(header[:6] == b"\x7fELF\x02\x01" and header[18:20] == b"\xb7\x00",
            f"Expected AArch64 ELF64 at {tool}")

project = Path("arm64/compat")
mounts = json.loads((project / "antt-project.json").read_text())["mounts"]
linux = (project / mounts["Rattle.linux"]).resolve()
upstream = Path("rattle/compiler/backend/refinement/linux/specs/Executable.antt")
link = linux / "src/specs/Executable.antt"
require(linux == Path("rattle/build/mounts/linux").resolve() and
        link.is_symlink() and link.resolve(strict=True) == upstream.resolve(strict=True),
        "The Linux mount must link directly to the original Executable.antt")
require((project / mounts["RattleArmProof"]).resolve() == Path("arm64/proof").resolve(),
        "Unexpected ARM proof mount")
print("PASS mounted Executable.antt resolves to", upstream)
for path in (upstream, Path("arm64/proof/src/Backend.antt"), project / "src/Lib.antt"):
    print(hashlib.sha256(path.read_bytes()).hexdigest(), path)

names = ["to_upstream", "from_upstream", "upstream_roundtrip", "platform_roundtrip", "excludes_arm"]
show = [flag for name in names for flag in ("--show", "RattleArmCompat." + name)]
limits = ["--step-limit", "2000000000", "--memory-limit", "12GiB",
          "--process-memory", "20GiB", "-j", "4"]

# Check the public types as well as the proofs. Each conversion has to use
# the original predicate on one side and the x86 specialization on the other.
linux_type = '"Mounted_linux.specs.Executable.IsCompiledFrom" defaults program main file'
shared_type = '"RattleArmProof.Backend.IsCompiledFrom" "RattleArmCompat.x86" defaults program main file'


def round_trip(predicate, outer, inner):
    args = "defaults program main file"
    return (f'(proof : {predicate}) → "std.Path.◌≡◌" {{0}} ({predicate}) '
            f'("RattleArmCompat.{outer}" {args} ("RattleArmCompat.{inner}" {args} proof)) proof')


expected = [
    shared_type + " → " + linux_type,
    linux_type + " → " + shared_type,
    round_trip(linux_type, names[0], names[1]),
    round_trip(shared_type, names[1], names[0]),
    '"std.Path.◌≡◌" {0} "RattleLanguage.Target.Target" program.declarations.target "RattleArm.arm64" → '
    + linux_type + ' → "Prim.⊥"',
]
parameters = ('(defaults : "RattleBehavior.Budget.RuntimeConfig") → '
              '(program : "RattleDenotation.Program.Program") → '
              '(main : "RattleLanguage.Syntax.FunctionId") → (file : "X86User.Abi.Elf.File") → ')

with tempfile.TemporaryDirectory(prefix="rattle-compat-") as tmp:
    cache = Path(tmp) / "cache"
    os.environ["ANTT_CACHE_DIR"] = str(cache)
    subprocess.run([antt, "check", *limits, project / "src"], check=True, timeout=300)
    # The complete --show output contains the transitive closure of each
    # theorem. Stream through it once, keeping only the named reports.
    listing = Path(tmp) / "kernel.log"
    with listing.open("wb") as out:
        check = subprocess.run([core, "--kernel", "both", "--allow-native-ext", "nat,char,string",
                                *limits, *show, cache], stdout=out, timeout=300)
    if check.returncode:
        with listing.open("rb") as out:
            out.seek(max(0, listing.stat().st_size - 2000))
            raise SystemExit(out.read().decode("utf-8", "replace") or "Kernel replay failed")
    kernels, results = [], []
    previous = ""
    with listing.open(encoding="utf-8") as out:
        for raw in out:
            line = raw.rstrip()
            if line.startswith(("kernel:", "checked:", "native extensions enabled:")):
                print(line)
            if line.startswith("kernel:"):
                kernels.append(line)
            if line.startswith("-- it rests on "):
                require(len(results) < len(names), "Unexpected theorem report")
                name = names[len(results)]
                statement = f'"RattleArmCompat.{name}" : ' + parameters + expected[len(results)]
                require(previous == statement, f"Unexpected theorem type for {name}\n{previous}")
                require(line.endswith("; axioms: none"), f"Unexpected axiom dependency for {name}")
                results.append(name)
                print(previous)
                print(line)
            previous = line
    require(kernels == ["kernel: new", "kernel: proved"] and results == names and previous == "passed",
            "Missing compatibility theorem or kernel verdict")
    print("PASS x86 Linux compatibility, both directions, both round trips and original target exclusion")
PY
