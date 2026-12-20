#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Emit proof terms for a concrete worker count. Every path is kernel checked."""
import argparse

IMPORTS = """-- SPDX-License-Identifier: Apache-2.0
-- Generated MIR witnesses. Denial i follows i successful spawns.
use RattleManyFair.Observation as O
use RattleManyFair.Bridge as B
use RattleManyFair.Cases as C
use RattleManyMir as M
from RattleTrees.Proofs.Tree use root-node
from std.Path use refl
"""


def path(n, steps, time):
    return f"""record {{
  path = (M.start_at {n}, M.begins_at {n}, {steps});
  time = {time};
  began = refl;
  one = refl;
  running_at = refl;
  bytes = rw root-node omega;
  threads = rw root-node omega;
}}"""


def emit(n):
    """Return an AnTT module containing a witness for every admissible result."""
    if type(n) is not int or n < 1:
        raise ValueError("A successful run needs at least one child")
    parts = [IMPORTS, f"pub no_page : B.Witness {n} O.refused",
             "no_page = " + path(n, f"M.refused_steps {n}", 2),
             f"pub completed : B.Witness {n} O.success",
             "completed = " + path(n, f"M.mapped_steps {n}", n + 3)]
    # Use short, independently checkable groups to avoid a deeply nested
    # generated term when compiling programs with many workers.
    for start in range(0, n, 16):
        stop = min(start + 16, n)
        parts.append(f"denied_to_{stop} : C.All {n} {stop}")
        tail = "tt" if start == 0 else f"denied_to_{start}"
        for i in range(start, stop):
            tail = "(" + path(n, f"M.denied_steps {n} {i}", i + 4) + ", " + tail + ")"
        parts.append(f"denied_to_{stop} = {tail}")
    parts.append(f"""
pub witness : (result : O.Outcome) → O.admissible {n} result → B.Witness {n} result
witness O.refused _ = no_page
witness O.success _ = completed
witness (O.denied i) h = C.pick {n} {n} denied_to_{n} i h
""")
    return "\n".join(parts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workers", type=int)
    print(emit(parser.parse_args().workers), end="")
