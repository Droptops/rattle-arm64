#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay linked atomic payload proofs without executing the input programs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
FLAGS = ["-j", "3", "--step-limit", "100000000"]
OPS = {"rt_atomic_load": "load", "rt_atomic_store": "store",
       "rt_atomic_cas": "cas", "rt_atomic_fetch_add": "add"}


def tool(name):
    override = os.getenv(name.upper().replace("-", "_"))
    if override:
        return override
    for root in (HERE.parents[2], HERE.parents[3]):
        path = root / "target/release" / name
        if path.is_file():
            return str(path)
    return shutil.which(name) or name


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def extract(path):
    elf = path.read_bytes()
    require(elf[:7] == b"\x7fELF\x02\x01\x01" and struct.unpack_from("<HH", elf, 16) == (3, 183),
            "expected a little-endian AArch64 PIE")
    table, = struct.unpack_from("<Q", elf, 32)
    size, n = struct.unpack_from("<HH", elf, 54)
    require(size == 56 and table + n * size <= len(elf), "ELF program headers")
    rx = []
    for j in range(n):
        ty, flags, off, addr, _, count, mem, _ = struct.unpack_from("<II6Q", elf, table + j * size)
        if ty == 1:
            require(count <= mem and off + count <= len(elf), "mapping bounds")
            if flags & 1:
                require(flags == 5, "writable or unreadable text")
                rx.append((addr, addr + count, off))
    require(len(rx) == 1, "expected one executable segment")
    base, end, off = rx[0]
    syms = {}
    for line in subprocess.check_output(["nm", "-nS", "--defined-only", path], text=True).splitlines():
        fields = line.split()
        if len(fields) == 4 and fields[2] in "tTbB":
            addr, length, ty, name = fields
            require(name not in syms, "duplicate symbol " + name)
            syms[name] = (int(addr, 16), int(length, 16), ty)
    sections = {}

    def piece(name):
        addr, count, ty = syms[name]
        require(ty in "tT" and base <= addr < addr + count <= end and addr % 4 == count % 4 == 0, name)
        for prev, (a, words) in sections.items():
            require(addr + count <= a or a + 4 * len(words) <= addr, "overlap " + prev)
        words = list(struct.unpack_from(f"<{count//4}I", elf, off + addr - base))
        sections[name] = (addr, words)
        return addr, words

    sites = []
    rows = []
    for name, op in OPS.items():
        if name not in syms:
            continue
        start, words = piece(name)
        text = subprocess.check_output(["objdump", "-d", "--disassemble=" + name, path], text=True)
        for width in (1, 2, 4, 8):
            helper = None
            target = flag = 0
            if op in ("load", "store"):
                ins = ("ldar" if op == "load" else "stlr") + {1: "b", 2: "h"}.get(width, "")
                reg = "x" if width == 8 else "w"
                pat = rf"^\s*([0-9a-f]+):\s+([0-9a-f]{{8}})\s+{ins}\s+{reg}\d+,"
            else:
                stem = "cas" if op == "cas" else "ldadd"
                helper = f"__aarch64_{stem}{width}_acq_rel"
                target, body = piece(helper)
                flag, length, ty = syms["__aarch64_have_lse_atomics"]
                require(ty in "bB" and length == 1, "LSE flag")
                pat = rf"^\s*([0-9a-f]+):\s+([0-9a-f]{{8}})\s+bl\s+[0-9a-f]+\s+<{helper}>"
            matches = re.findall(pat, text, re.M)
            require(len(matches) == 1, f"expected exactly one {name} site of width {width}")
            pc, call = [int(v, 16) for v in matches[0]]
            idx = (pc - start) // 4
            require(0 <= idx < len(words) and start + 4 * idx == pc and call == words[idx], "bad PC")
            location = target + 16 if helper else pc
            word = body[4] if helper else call
            rows.append((op, width, location, word))
            sites.append(dict(kind=op, width=width, body=name, start=start, index=idx,
                              helper=helper, target=target, flag=flag))
    require(sites, "no supported atomic wrapper in ELF")
    print("ELF", sha(elf), path, len(sites), "payload sites")
    for op, width, pc, word in rows:
        print(f"  {op} {width}B pc=0x{pc:x} word=0x{word:08x}")
    return sections, sites


def generate(sections, sites):
    code = ["-- SPDX-License-Identifier: Apache-2.0", "use GeneralAtomics as G",
            "use GeneralMemory as M", "use GeneralMemory.Relations as A",
            "use GeneralMemory.Order as O", "from Prim.Native.Nat use ℕ, suc, ◌<◌",
            "from std.List use List, [], ◌∷◌", "from std.Path use refl, ◌≡◌"]
    ids = {k: "body" + str(i) for i, k in enumerate(sections)}
    for k, (_, words) in sections.items():
        code.append(f"abbrev {ids[k]} : List ℕ\n{ids[k]} = [ " +
                    ", ".join(hex(w) for w in words) + " ]")
    proofs = "G.empty"
    names = []
    for i, s in enumerate(sites):
        name = f"site{i}"
        helper = ids.get(s["helper"], "[]")
        code.append(f"""abbrev {name} : G.Site
{name} = record {{
    body = {ids[s['body']]}; start = {s['start']}; index = {s['index']};
    helper = {helper}; target = {s['target']}; flag = {s['flag']};
    operation = G.{s['kind']}; width = {s['width']};
}}
proof{i} : G.Checked {name}
proof{i} = record {{ site = refl; exact = refl; size = refl; acquire = refl; release = refl }}
""")
        names.append(name)
    for i in reversed(range(len(sites))):
        proofs = f"G.more site{i} proof{i} ({proofs})"
    code.append("abbrev pub sites : List G.Site\nsites = [ " + ", ".join(names) + " ]")
    code.append("pub checked : G.CheckedAll sites\nchecked = " + proofs)
    code.append("""mod _ (t : G.Trace sites) (g : A.Arm (G.program t)) where
  pub serial : M.Serial (G.program t) (O.height (G.program t) g)
  serial = G.serial t checked g
""")
    if any(s["kind"] == "add" for s in sites):
        code.append("""  mod _ (n : ℕ) (f : ℕ → ℕ) (chain : G.Chain t n f) where
    pub total : (G.program t).stored (f n) ≡ n
    total = G.count t checked g n f chain n omega

    pub old : (i : ℕ) → i < n → t.old (f (suc i)) ≡ i
    old = G.writer t checked g n f chain
""")
    else:
        code[5] = "from Prim.Native.Nat use ℕ"
        code[6] = "from std.List use List, [], ◌∷◌"
        code[7] = "from std.Path use refl"
    if any(s["kind"] == "cas" for s in sites):
        code.append("""  pub winner : (seed : ℕ) (c : G.Contest t seed) (i : ℕ)
      → G.Attempt t seed i → G.Result t checked g seed c
  winner seed c = G.winner t checked g seed c
""")
    return "\n".join(code).rstrip() + "\n"


def check(path, work, save):
    work.mkdir()
    copy = work / "image"
    copy.write_bytes(path.read_bytes())
    sections, sites = extract(copy)
    source = generate(sections, sites)
    project = json.loads((HERE / "antt-project.json").read_text())
    project["name"] = "LinkedAtomics"
    project["mounts"] = {k: str((HERE / d).resolve()) for k, d in project["mounts"].items()}
    project["mounts"]["GeneralAtomics"] = str(HERE)
    (work / "antt-project.json").write_text(json.dumps(project))
    src = work / "src"
    src.mkdir()
    lib = src / "Lib.antt"
    lib.write_text(source)
    if save:
        (save / (sha(copy.read_bytes()) + ".antt")).write_text(source)
    env = dict(os.environ, ANTT_CACHE_DIR=str(work / "cache"))
    cmd = [tool("antt"), "check", *FLAGS, src]
    subprocess.run(cmd, env=env, check=True, timeout=180)
    roots = ["LinkedAtomics.checked", "LinkedAtomics.serial"]
    if any(s["kind"] == "add" for s in sites):
        roots += ["LinkedAtomics.total", "LinkedAtomics.old"]
    if any(s["kind"] == "cas" for s in sites):
        roots.append("LinkedAtomics.winner")
    show = [arg for root in roots for arg in ("--show", root)]
    result = subprocess.run([tool("antt-core"), "--kernel", "both", "--allow-native-ext", "nat",
                             *FLAGS, *show, work / "cache"], env=env, capture_output=True,
                            text=True, check=True, timeout=180)
    lines = result.stdout.splitlines()
    require([x for x in lines if x.startswith("kernel:")] == ["kernel: new", "kernel: proved"]
            and lines[-1] == "passed", "kernel outcome")
    for root in roots:
        pos = [i for i, text in enumerate(lines) if text.startswith(f'"{root}" :')]
        require(pos and lines[pos[-1]+1].endswith("axioms: none"), "missing root " + root)
        print(lines[pos[-1]], lines[pos[-1]+1], sep="\n")
    print("PASS both kernels", len(roots), "axiom-free roots", sha(source.encode()))
    tests = []
    for s in sites:
        helper = s["helper"]
        key, idx = (helper, 4) if helper else (s["body"], s["index"])
        mask = {"load": 0x8000, "store": 0x8000, "cas": 0x400000, "add": 0x800000}[s["kind"]]
        tests.append((key, idx, mask))
        if helper and s["width"] == 8:
            tests.extend([(helper, 2, 1024), (helper, 3, 32), (s["body"], s["index"], 1),
                          (s["body"], s["index"]-1, 32)])
    for key, idx, mask in tests:
        words = sections[key][1]
        words[idx] ^= mask
        lib.write_text(generate(sections, sites))
        words[idx] ^= mask
        result = subprocess.run(cmd, env=env, text=True, capture_output=True, timeout=120)
        log = result.stdout + result.stderr
        require(result.returncode == 1 and re.search(r"(?:TypeMismatch|BoundaryMismatch): .*proof", log),
                f"{key}[{idx}] expected proof refusal {log[:1300]}")
        print("PASS rejected", key, idx, hex(mask))
    print("PASS", len(tests), "instruction mutations")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", nargs="*", type=Path, help="unstripped AArch64 runtime PIEs")
    parser.add_argument("--save", type=Path, help="directory for generated proof sources")
    args = parser.parse_args()
    os.umask(0o077)
    os.nice(12)
    if args.save:
        args.save.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="atomics-") as tmp:
        root = Path(tmp)
        if not args.images:
            for name in ("compete", "dynamic"):
                path = root / name
                subprocess.run([HERE.parents[1] / "linux/rattle-linux", "--experimental",
                                "--emit", "elf", HERE.parent / "samples" / (name + ".rt"), "-o", path],
                               check=True, timeout=600, env=dict(os.environ, ANTT_CACHE_DIR=str(root / "front")))
                args.images.append(path)
        for i, path in enumerate(args.images):
            print("INPUT", path, flush=True)
            check(path.resolve(), root / str(i), args.save)


if __name__ == "__main__":
    main()
