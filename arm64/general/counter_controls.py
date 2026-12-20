#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Perturb the worker proof inputs for dynamic.rt in an independent directory."""
from pathlib import Path
import json
import runpy
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
v = runpy.run_path(str(HERE/"validate.py"))


def test(folder, temp):
    path = temp/"src"
    path.mkdir()
    (temp/"antt-project.json").write_bytes((folder/"antt-project.json").read_bytes())
    spec = (folder/"src/Lib.antt").read_text()
    info = json.loads((folder/"facts.json").read_text())
    raw = (folder/"input.rt").read_bytes()
    v["check"](raw == (HERE/"samples/dynamic.rt").read_bytes(), "wrong example")
    env = v["elaborate"](temp, spec)
    word_list = info["functions"][0][2]
    cases = []
    for idx, old, new, goal in [(58, 0xd2800029, 0xd2800049, "arguments"),
                                  (95, 0x97fffee3, 0x97fffee4, "arguments"),
                                  (96, 0xaa0003e9, 0xaa0103e9, "effects")]:
        v["check"](word_list[idx] == old, "changed worker layout")
        changed = word_list.copy()
        changed[idx] = new
        cases.append((v["integer_list"](word_list),v["integer_list"](changed),goal))
    cases.extend([
        ("AT.site7.flag) 1", "AT.site7.flag) 0", "arguments"),
        ("0x640008 520", "0x640008 7", "arguments"),
        ("((old + c.reg 0) % M.D)", "((old + 2) % M.D)", "effects"),
        ("(collected (t.old (f (suc i))) es last).reg 0 ≡ i",
         "(collected (t.old (f (suc i))) es last).reg 0 ≡ suc i","returned_index"),
        ("→ t.old r ≡ n","→ t.old r ≡ suc n","final_read"),
    ])
    for i, (old,new,goal) in enumerate(cases):
        v["check"](spec.count(old) == 1, "ambiguous test " + str(i))
        (path/"Lib.antt").write_text(spec.replace(old, new))
        bad = subprocess.run([v["TOOLS"]/"antt","check",*v["LIMITS"],path],text=True,env=env,
                             capture_output=True,timeout=360)
        errors = bad.stdout+bad.stderr
        v["check"](bad.returncode == 1 and "TypeMismatch: in "+chr(96)+goal+chr(96) in errors,
                   f"unexpected failure {i} {goal}\n"+errors[:1250])
        print("PASS rejected dynamic control", i, goal, flush=True)
    print("PASS",len(cases),"worker proof mutations")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="rattle-worker-") as work:
        test(Path(sys.argv[1]).resolve(), Path(work))
