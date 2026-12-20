#!/usr/bin/env python3
"""A valid power-of-two alignment, but different from the promised one."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1] / "frontend"
with tempfile.TemporaryDirectory() as d:
    folder = Path(d)
    doc = json.loads((root / "antt-project.json").read_text())
    doc["mounts"] = {k: str((root / v).resolve()) for k, v in doc["mounts"].items()}
    (folder / "antt-project.json").write_text(json.dumps(doc))
    src = folder / "src"
    src.mkdir()
    original = (root / "src/Lib.antt").read_text()
    bad = original.replace("int_max_align = 16", "int_max_align = 8").replace(
        "(3, 4, refl, refl)", "(3, 3, refl, refl)")
    if original == bad:
        raise RuntimeError("test failed to alter the profile")
    (src / "Lib.antt").write_text(bad)
    p = subprocess.run([os.environ["ANTT"], "check", "--no-cache", src],
                       text=True, capture_output=True, timeout=120)
    diagnostic = p.stdout + p.stderr
    if p.returncode != 1 or "TypeMismatch" not in diagnostic or "int_compatible" not in diagnostic:
        raise RuntimeError(diagnostic[:1500])
    print("PASS changed integer alignment breaks int_compatible")
