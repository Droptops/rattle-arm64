#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Validate selected bundled examples before executing a sealed copy of each image."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SAMPLES = ("pair", "dynamic", "compete", "pipeline", "spark", "futex", "pipe", "copy", "pages")
PINS = dict(line.split()[::-1] for line in (HERE/"examples.sha256").read_text().splitlines())


def check(cond, detail):
    if not cond:
        raise RuntimeError(detail)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def sealed(path, expected):
    data = path.read_bytes()
    check(digest(data) == expected, "changed ELF")
    fd = os.memfd_create("rattle-example", os.MFD_ALLOW_SEALING | os.MFD_CLOEXEC)
    with os.fdopen(fd, "wb", closefd=False) as out:
        out.write(data)
    os.fchmod(fd, 0o500)
    flags = fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL
    fcntl.fcntl(fd, fcntl.F_ADD_SEALS, flags)
    check(fcntl.fcntl(fd, fcntl.F_GET_SEALS) & flags == flags, "sealing failed")
    check(os.pread(fd,len(data),0) == data, "sealed image mismatch")
    return fd


def native(name, work, stress):
    sha = json.loads((work/"facts.json").read_text())["image"]
    fd = sealed(work/"app", sha)
    sample = bytes(range(256))*526 if name == "copy" else b""
    output = b"42\n" if name == "spark" else sample
    code = {"pages":7, "copy":0}.get(name,42)
    command = [f"/proc/self/fd/{fd}"]
    env = {"LC_ALL":"C","LD_BIND_NOW":"1"}
    try:
        def run(prefix, expected, debug=False):
            r = subprocess.run(prefix+command, pass_fds=(fd,), env=dict(env,LD_DEBUG="bindings") if debug else env,
                               input=sample, capture_output=True, timeout=25)
            check(r.returncode == expected and r.stdout == output and (debug or not r.stderr),
                  (name,r.returncode,r.stdout[:80],r.stderr[-340:]))
            return r.stderr.decode("utf-8", "replace")
        reps = 10 if stress else 1
        for _ in range(reps):
            run([], code)
        print("PASS sealed", name, "exit", code, "runs", reps, "stdout bytes", len(output), "sha256", sha)
        if name != "pages":
            bindings = run([], code, True).splitlines()
            for fn in ("pthread_create","pthread_join"):
                check(any("binding file /proc/self/fd/" in row and "libc.so.6" in row and
                          fn in row and "GLIBC_2.34" in row for row in bindings), f"missing binding {fn}")
            print("PASS observed GLIBC_2.34 bindings for pthread_create / pthread_join")
        if name == "dynamic" and stress:
            trace = work/"parent.strace"
            rows = []
            def trial(n, fail=0):
                # Inject only in the new traced process. Children are not traced.
                call = ["/usr/bin/strace","--kill-on-exit","-qq","-o",str(trace),"-e","trace=clone3,getpid",
                        "-e",f"inject=getpid:retval={(63+n)*64}"]
                if fail:
                    call.extend(["-e",f"inject=clone3:error=EAGAIN:when={fail}"])
                run(call, 2 if fail else 42)
                observations = trace.read_text()
                count = len(re.findall("^clone3\\(", observations, re.M))
                check("INJECTED" in observations and count == (fail or n) and
                      observations.count("EAGAIN") == int(bool(fail)), observations[:900])
                rows.append([n,fail,count,2 if fail else 42])
            for n in range(1,65):
                trial(n)
            for fail in range(1,65):
                trial(64,fail)
            (work/"counts.json").write_text(json.dumps(rows))
            print("PASS dynamic 1..64 successful counts and all 64 first refusal positions at n=64",
                  "created",sum(count-int(bool(f)) for _,f,count,_ in rows))
    finally:
        os.close(fd)


def example(name, work, stress):
    rel = ("samples/" if name in SAMPLES[:4] else "../linux/examples/")+name+".rt"
    src = HERE/rel
    check(digest(src.read_bytes()) == PINS[rel], "expected bundled example " + name)
    opts = [] if name == "pages" else ["--pthread"]
    print(f"Checking {name} on {platform.node()} ({platform.machine()})", flush=True)
    r = subprocess.run(["python3","-Bu",HERE/"validate.py",src,work,*opts],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=2000)
    if r.returncode:
        print(r.stdout[-3000:])
        r.check_returncode()
    (work/"translation.log").write_text(r.stdout)
    check(digest((work/"input.rt").read_bytes()) == PINS[rel], "changed input")
    for line in r.stdout.splitlines():
        if stress or line.startswith(("kernel:","checked:","Translation.roundtrip ",
                                     "Translation.validated ","Translation.remove ","Translation.full_worker ",
                                     "Translation.returned_index ","Translation.final_read ","PASS ")):
            print(line)
    native(name,work,stress)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=SAMPLES+("all",), nargs="?", default="pair")
    parser.add_argument("--save", type=Path, help="fresh directory to retain compact results")
    args = parser.parse_args()
    os.umask(0o077)
    all_cases = args.name == "all"
    if args.save:
        args.save.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(prefix="rattle-arm-") as scratch:
        root = Path(scratch)
        for name in SAMPLES if all_cases else (args.name,):
            work = root/name
            example(name,work,all_cases)
            if args.save:
                folder = args.save/name
                folder.mkdir()
                for file in ("input.rt","facts.json","wrappers.json","src/Lib.antt","translation.log","counts.json"):
                    if (work/file).exists():
                        shutil.copy2(work/file,folder)
                if (work/"linked/src/Lib.antt").exists():
                    shutil.copy2(work/"linked/src/Lib.antt",folder/"LinkedAtomics.antt")
        if all_cases:
            subprocess.run(["python3","-Bu",HERE/"counter_controls.py",root/"dynamic"], check=True)
            for script in ("mutations.py","wrapper_controls.py"):
                subprocess.run(["python3","-Bu",HERE/script,root/"pair"],check=True)
            subprocess.run(["python3","-Bu",HERE/"atomics/check.py",root/"compete/app",root/"dynamic/app"],
                           check=True)
    print("Scope is linked instruction and path validation. General IsCompiledFrom remains open.")


if __name__ == "__main__":
    main()
