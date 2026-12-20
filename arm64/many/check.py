#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Assemble and prove the exact Linux/AArch64 images for a symbolic family of writers."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
CERT = runpy.run_path(str(HERE.parent / "rattle-cert"))
TOOLS = CERT["TOOLS"]
NATIVE = runpy.run_path(str(HERE / "native/check.py"))
LIMITS = ["--step-limit", "5000000000", "--memory-limit", "8GiB",
          "--process-memory", "11GiB", "-j", "4"]
ROOTS = ["RattleManyMir.Verified.verified_at", "RattleManyMir.Verified.safe_at",
         "RattleManyFair.witness", "RattleManyFair.explain", "ManyBlocks.checked",
         "ManyArm.Image.loaded", "ManyArm.Invariant.preserve", "ManyArm.Schedule.eventual",
         "ManyArm.Observation.terminal", "ManyArm.Ready.ready", "ManyArm.Certificate.compiled",
         "ManyArm.Binding.linked", "ManyArm.Dispatch.every", "ManyIdentities.history",
         "ManyIdentities.served", "ManyIdentities.forward", "ManyCoherence.from_fragment",
         "ManySystem.Graph.update", "ManySystem.Graph.reading", "ManySystem.Graph.projects",
         "ManySystem.competing", "ManySystem.Race.fits", "ManySystem.Race.outcome", "ManyJoinLink.refine",
         "ManyDrain.Link.total", "ManyDrain.Witness.partial", "ManyDrain.Witness.success",
         "ManySystem.Platform.compiled", "ManySystem.terminal", "ManySystem.agree",
         "ManySystem.linked"]
TEST = (1, 2, 3, 4, 7, 8, 15, 16, 31, 32, 63, 64, 127, 128, 255, 256, 65535, 65536,
        16777215, 16777216, 2147483647, 2147483648, 4294967295)


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def project(work):
    doc = json.loads((HERE / "system/antt-project.json").read_text())
    doc["name"] = "ManyImages"
    doc["mounts"] = {k: str((HERE / "system" / v).resolve()) for k, v in doc["mounts"].items()}
    doc["mounts"]["ManySystem"] = str(HERE / "system")
    (work / "antt-project.json").write_text(json.dumps(doc))
    (work / "src").mkdir()


def generate(n, elf):
    data = ", ".join(map(str, elf))
    return f"""from Prim.Native.Nat use ℕ
from std.List use List, [], ◌∷◌
from std.Path use refl, subst, ◌≡◌
use ManySystem.Platform as C
use ManyArm.Image as E
use ManySystem as B

abbrev pub file : List ℕ
file = [ {data} ]

pub exact : E.emit {n} ≡ file
exact = refl

pub compiled : C.IsCompiledFrom {n} file
compiled = subst (C.IsCompiledFrom {n}) exact (B.linked {n} omega omega).proved
"""


def kernel_bytes(mod, elf):
    # Check the complete byte list displayed by the kernel for each closed file.
    cells = [f'"std.List.Defs.◌∷◌" (\\nat {b})' for b in elf]
    return f'"{mod}.file" = ' + " (".join(cells) + ' "std.List.Defs.[]"' + ")" * (len(elf)-1)


def replay(work, roots, files):
    cache = work / "cache"
    env = dict(os.environ, ANTT_CACHE_DIR=str(cache))
    with (work / "elaboration.log").open("w") as out:
        result = subprocess.run([TOOLS / "antt", "check", *LIMITS, work / "src"],
                                stdout=out, stderr=subprocess.STDOUT, env=env, timeout=1800)
    log = (work / "elaboration.log").read_text()
    if result.returncode:
        print(log[-4000:])
        result.check_returncode()
    print(log.strip().splitlines()[-1], flush=True)
    show = [opt for name in roots for opt in ("--show", name)]
    listing = work / "listing"
    with listing.open("wb") as out:
        subprocess.run([TOOLS / "antt-core", "--kernel", "both", "--allow-native-ext",
                        "nat,char,string", "--allow-axioms", "Prim.Axiom.ac,Prim.Axiom.lem",
                        *LIMITS, *show, cache], env=env, stdout=out, check=True, timeout=1800)
    kernels, shown, prev, seen = [], [], "", set()
    with listing.open() as f:
        for line in f:
            line = line.strip()
            if line.startswith(("kernel:", "checked:", "native extensions enabled:", "passed")):
                print(line)
            if line.startswith("kernel:"):
                kernels.append(line)
            definition = re.match(r'^"(ManyImages\.W[0-9]+)\.file" = ', line)
            if definition:
                mod = definition[1]
                require(files.get(mod) == line, "kernel file mismatch " + mod)
                seen.add(mod)
            if line.startswith("-- it rests on "):
                name = prev.split('"')[1]
                if name in roots and roots[name]:
                    require(prev == roots[name], "wrong theorem " + prev)
                require(line.endswith("; axioms: none"), f"axiom dependencies for {name}")
                print(name, line) if name.endswith(".file") else print(prev, line, sep="\n")
                shown.append(name)
            prev = line
    require(seen == files.keys(), f"missing exact image reports {files.keys() - seen}")
    print("PASS all", len(seen), "kernel byte lists match the assembled files")
    require(kernels == ["kernel: new", "kernel: proved"] and prev == "passed" and shown == list(roots),
            f"incomplete replay {kernels} {shown}")


def certify(work, values, run):
    project(work)
    roots, files, modules, images = dict.fromkeys(ROOTS), {}, [], {}
    for name, result in [("ManyArm.Certificate.compiled", '"ManyArm.Certificate.IsCompiledFrom" n ("ManyArm.Image.emit" n)'),
                         ("ManySystem.Platform.compiled", '"ManySystem.Platform.IsCompiledFrom" n ("ManyArm.Image.emit" n)'),
                         ("ManySystem.linked", '"ManySystem.Certified" n')]:
        roots[name] = (f'"{name}" : (n : "Prim.Native.Nat.ℕ") → "Prim.Native.Nat.◌<◌" (\\nat 0) n → '
                       '"Prim.Native.Nat.◌<◌" n (\\nat 4294967296) → ' + result)
    if run:
        NATIVE["N"]["host"]()
    for n in values:
        elf = NATIVE["assemble"](work, n)
        tag = f"W{n}"
        mod = f"ManyImages.{tag}"
        modules.append("pub mod " + tag)
        (work / f"src/{tag}.antt").write_text(generate(n, elf))
        files[mod] = kernel_bytes(mod, elf)
        roots[mod + ".file"] = None
        roots[mod + ".compiled"] = (
            f'"{mod}.compiled" : "ManySystem.Platform.IsCompiledFrom" (\\nat {n}) "{mod}.file"')
        images[n] = elf
    (work / "src/Lib.antt").write_text("\n".join(modules) + "\n")
    replay(work, roots, files)
    print("PASS linked crate, IsVerified, IsSafe, ARM64 port IsCompiledFrom for all 1..4294967295")
    print("Scope: counted clone workers, one u32 word, weakly fair actions and publication")
    for n, elf in images.items():
        print("PASS exact", n, "writers", len(elf), "bytes SHA256", hashlib.sha256(elf).hexdigest())
        if run:
            NATIVE["execute"](elf, n)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("writers", nargs="?", type=int)
    parser.add_argument("--matrix", action="store_true", help="prove boundary images without executing")
    parser.add_argument("--prove-only", action="store_true")
    opts = parser.parse_args()
    if opts.matrix:
        if opts.writers is not None:
            parser.error("omit the count for --matrix")
        values, run = TEST, False
    else:
        if opts.writers is None or not 0 < opts.writers < 2**32:
            parser.error("choose a count in 1..4294967295 or --matrix")
        values, run = [opts.writers], not opts.prove_only
        if run and opts.writers > NATIVE["CAP"]:
            parser.error("native execution capped at 128 workers, use --prove-only for larger counts")
    with tempfile.TemporaryDirectory(prefix="many-proof-") as path:
        certify(Path(path), values, run)


if __name__ == "__main__":
    main()
