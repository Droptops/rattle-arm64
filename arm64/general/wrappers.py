# SPDX-License-Identifier: Apache-2.0
"""Extract PIE worker, thread registry and PLT words for a checked single-job trace."""
import json
from pathlib import Path
import re
import runpy
import struct
import subprocess

HERE = Path(__file__).resolve().parent
LIB = runpy.run_path(str(HERE/"libc/extract.py"))
V = runpy.run_path(str(HERE/"validate.py"))
check = V["check"]
BASE = 0x880000
EXPORTS = {
    "calloc": 0x97840,
    "pthread_mutex_lock": 0x889d0,
    "pthread_create": 0x85940,
    "pthread_mutex_unlock": 0x8a554,
    "pthread_self": 0x8c670,
    "pthread_join": 0x86ff0,
    "free": 0x96d20,
}


def extract(path, facts):
    elf = path.read_bytes()
    check(V["sha"](elf) == facts["image"], "different wrapper executable")
    base, end, off = V["text_segments"](elf)
    syms = V["symbols"](path)
    def words(start, size):
        check(base <= start < start+size <= end and start%4 == size%4 == 0, "bad text span")
        return list(struct.unpack_from(f"<{size//4}I", elf, off+start-base))

    fields = {}
    for name, prefix, n in [("worker","callback",12), ("rt_spawn","spawn",60), ("rt_join","join",42)]:
        pc, size = syms[name]
        check(size == n*4, "unsupported wrapper layout " + name)
        fields[prefix+"PC"] = BASE + pc
        fields[prefix+"Text"] = words(pc, size)
    check(syms["rt_dispatch"][0] == 4*facts["dispatch"], "dispatcher PC")
    fields["faultPC"] = BASE + syms["fault"][0]
    nm = subprocess.check_output(["nm", "-nS", path], text=True)
    for name in ("next_id", "workers", "mutex"):
        hits = re.findall(r"^([a-f0-9]+) [a-f0-9]+ [bd] "+name+r"$", nm, re.M)
        check(len(hits) == 1, "missing registry " + name)
        fields["addr_"+name] = BASE + int(hits[0],16)
    plt = subprocess.check_output(["objdump", "-d", "-j", ".plt", path], text=True)
    slots = subprocess.check_output(["readelf", "-Wr", path], text=True)
    exports = subprocess.check_output(["readelf", "-Ws", LIB["LIB"]], text=True)
    blocks = []
    for name, addr in EXPORTS.items():
        version = "GLIBC_2.34" if name in ("pthread_create","pthread_join") else "GLIBC_2.17"
        sym = re.escape(name + "@" + version)
        check(re.search(rf"\s0*{addr:x}\s+\d+ FUNC .* {re.escape(name+'@@'+version)}$", exports, re.M),
              "unrecognized glibc symbol " + name)
        reloc = re.findall(rf"^([0-9a-f]+)\s+\S+\s+R_AARCH64_JUMP_SLOT\s+0+ {sym} \+ 0$", slots, re.M)
        labels = re.findall(rf"^([0-9a-f]+) <{name}@plt>:$", plt, re.M)
        check(len(reloc) == len(labels) == 1, "expected one jump slot " + name)
        pc = int(labels[0],16)
        blocks.append(pc)
        fields["got_"+name] = BASE + int(reloc[0],16)
        code = words(pc,16)
        check(code[0] & 0x9f00001f == 0x90000010 and code[1] & 0xffc003ff == 0xf9400211
              and code[2] & 0xffc003ff == 0x91000210 and code[3] == 0xd61f0220, "PLT format")
    check(len(set(blocks)) == len(blocks), "PLT overlap")
    fields["pltPC"] = BASE + min(blocks)
    fields["pltText"] = words(min(blocks), max(blocks)+16-min(blocks))
    return fields


def attach(work, module, facts):
    data = extract(work/"app", facts)

    lib = work/"glibc"
    LIB["generate_project"](lib)
    # The only symbolic child callback address in the pinned model is a
    # relocation. Instantiate it with this PIE's actual worker offset.
    file = lib/"src/Create.antt"
    src = file.read_text()
    check(src.count("callback = 0x880e40") == 1, "callback definition changed")
    file.write_text(src.replace("callback = 0x880e40", f"callback = {data['callbackPC']}"))
    project = work/"antt-project.json"
    cfg = json.loads(project.read_text())
    cfg["mounts"]["GlibcJoin"] = str(lib)
    worker = ""
    if V["sha"]((work/"input.rt").read_bytes()) == "37c5e6406bd059818e2ecee84b434638796e445ccf5d7526e8d6151a999f4313":
        atoms = runpy.run_path(str(HERE/"atomics/check.py"))
        sections, sites = atoms["extract"](work/"app")
        check(sites[7]["kind"] == "add" and sites[7]["width"] == 8, "wrong add site")
        linked = work/"linked"
        (linked/"src").mkdir(parents=True)
        package = json.loads((HERE/"atomics/antt-project.json").read_text())
        package["name"] = "LinkedAtomics"
        mounts = {k: str((HERE/"atomics"/d).resolve()) for k,d in package["mounts"].items()}
        mounts["GeneralAtomics"] = str(HERE/"atomics")
        package["mounts"] = mounts
        (linked/"antt-project.json").write_text(json.dumps(package))
        (linked/"src/Lib.antt").write_text(atoms["generate"](sections,sites).replace(
            "abbrev site7 :", "abbrev pub site7 :"))
        cfg["mounts"].update(mounts, LinkedAtomics=str(linked))
        nm = subprocess.check_output(["nm", "-nS", work/"app"], text=True)
        data["addr_live"] = BASE + int(re.search(r"^([a-f0-9]+) 0*8 b live$", nm, re.M)[1], 16)
        worker = (HERE/"counter.antt.in").read_text()
    (work/"wrappers.json").write_text(json.dumps(data, indent=2))
    project.write_text(json.dumps(cfg))
    extra = {}
    for key, val in data.items():
        ty = "List ℕ" if isinstance(val, list) else "ℕ"
        value = V["integer_list"](val) if isinstance(val, list) else val
        module += f"\nabbrev pub {key} : {ty}\n{key} = {value}\n"
        extra["Translation."+key] = val if isinstance(val, list) else [val]
    before, after = (HERE/"wrappers.antt.in").read_text().split("-- INSERT TRANSLATION")
    complete = before + module + after
    if worker:
        complete = worker.replace("-- INSERT WORKER",complete)
    return complete, extra
