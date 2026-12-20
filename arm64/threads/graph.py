#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Untrusted producer of finite closure witnesses, replayed by both AnTT kernels.

The machine, reachability, scheduler and descent proof do not call this code.
The generator uses an independent description of the intended control flow.
Every successor, register, program word and permission is checked in AnTT.
"""
from dataclasses import dataclass, replace as set_fields

UNKNOWN, PAGE, TID, ERROR = "unknown", "page", "tid", "negative"
MASK = 2**64 - 1


@dataclass(frozen=True)
class Core:
    pc: int = 0
    regs: tuple = (UNKNOWN,) * 9

    def write(self, reg, val):
        regs = list(self.regs)
        regs[reg] = val
        return Core(self.pc + 1, tuple(regs))

    def go(self, pc):
        return Core(pc, self.regs)


@dataclass(frozen=True)
class State:
    parent: Core = Core()
    child: Core | None = None
    sleeping: bool = False
    stage: str = "boot"
    memory: int = 0
    visible: int = 0
    status: int | None = None

    def focus(self):
        return "writer" if self.child is not None else ("publish" if self.memory != self.visible else "reader")


def move(s, a, outcome, value, op):
    if s.status is not None:
        return s
    if a == "publish":
        return set_fields(s, visible=s.memory)
    if a == "interrupt":
        return set_fields(s, sleeping=False)
    writer = a == "writer"
    c = s.child if writer else s.parent
    if not c or (s.sleeping and not writer):
        return s
    def update(cpu, **changes):
        return set_fields(s, **({"child": cpu} if writer else {"parent": cpu}), **changes)
    pc, x = c.pc, c.regs
    constants = {
        0:(0,0), 1:(1,4096), 2:(2,3), 3:(3,34), 4:(4,MASK), 5:(5,0), 6:(8,222),
        10:(0,0xf00), 11:(0,0x50f00), 12:(1,0), 13:(2,0), 14:(3,0), 15:(4,0),
        16:(8,220), 19:(8,98), 24:(1,128), 27:(0,1), 29:(0,2), 30:(8,94),
        32:(1,value), 35:(1,129), 36:(2,1), 38:(0,0), 39:(8,93)
    }
    if pc in constants:
        return update(c.write(*constants[pc]))
    if pc == 7:
        return update(c.write(0, ERROR if outcome=="refused" else PAGE), stage="mapped")
    if pc == 8:
        return update(c.go(27 if x[0] == ERROR else 9))
    if pc == 9:
        return update(c.write(6, x[0]))
    if pc == 17:
        if outcome == "denied":
            return update(c.write(0, ERROR), stage="cloned")
        return update(c.write(0, TID), stage="cloned", child=c.write(0, 0))
    if pc == 18:
        return update(c.go(29 if x[0] == ERROR else 19))
    if pc == 20:
        return update(c.go(32 if x[0] == 0 else 21))
    if pc == 21:
        return update(c.write(0, s.visible))
    if pc == 22:
        return update(c.go(30 if x[0] else 23))
    if pc in (23,34):
        return update(c.write(0, x[6]))
    if pc == 25:
        return update(c.write(0, UNKNOWN), sleeping=(s.memory == 0))
    if pc == 26:
        return update(c.go(21))
    if pc == 28:
        return update(c.go(30))
    if pc == 31:
        return update(c, status=x[0])
    if pc == 33:
        if op == "store":
            return update(c.go(34), memory=x[1])
        if op == "flag":
            word = (x[1] + s.memory) & 0xffffffff
        elif op == "swap":
            word = x[1]
        elif op == "cas":
            word = x[1] if x[0] == s.memory else s.memory
        else:
            raise ValueError(op)
        return update(c.write(0, s.memory), memory=word)
    if pc == 37:
        return update(c.write(0, UNKNOWN), sleeping=False)
    if pc == 40:
        return update(None)
    raise ValueError((a,s))


EVENTS = ("reader", "writer", "publish", "interrupt")
ACTIONS = ("(issue reader)", "(issue writer)", "publish", "interrupt", "idle", "kill")


def explore(outcome, value, op):
    states = [State()]
    ids = {states[0]: 0}
    edges = []
    for i, s in enumerate(states):
        targets = []
        for event in EVENTS:
            after = move(s, event, outcome, value, op)
            if after not in ids:
                ids[after] = len(states)
                states.append(after)
                if len(states) > 2000:
                    raise ValueError("state space exceeded")
            targets.append(ids[after])
        edges.append(targets + [i, i])
    costs = [0]*len(states)
    for _ in range(len(states) + 1):
        changed = False
        for i in reversed(range(len(states))):
            s = states[i]
            if s.status is None:
                need = max(costs[j]+int(a==s.focus() or states[j].focus()!=s.focus())
                           for a, j in zip(EVENTS,edges[i]))
                if need > costs[i]:
                    costs[i], changed = need, True
        if not changed:
            return states, edges, costs
    raise ValueError("no rank function")


def word(x):
    return f"number {x}" if type(x) is int else x


def boolean(x):
    return "true" if x else "false"


def emit(words, value, op, outcome):
    states, edges, costs = explore(outcome, value, op)
    cpus = {}
    def name(c):
        if c not in cpus:
            cpus[c] = f"c{len(cpus)}"
        return cpus[c]
    for s in states:
        name(s.parent)
        if s.child is not None:
            name(s.child)
    text = ["""-- SPDX-License-Identifier: Apache-2.0
-- Generated finite certificate. All transitions checked against Machine.step.
from Prim.Native.Nat use ℕ
from A64Threads.Graph use Graph, Node, Valid, Edge, thread, propagation
from A64Threads.Machine use
    Action, CPU, active, boot, cloned, exited, idle, interrupt, issue, kill, mapped,
    negative, number, page, publish, reader, tid, unknown, writer
from RattleThreadFair.Observation use """ + outcome + """
from std.Bool use true, false
from std.List use List, [], ◌∷◌
from std.Logic use inl, inr
from std.Option use none, some
from std.Path use refl
abbrev pub code : List ℕ""",
        'code = [ ' + ', '.join(f"0x{w:08x}" for w in words) + ' ]',
        "pub data Id : Type 0 where"]
    if outcome == "success":
        text[0] = text[0].replace("negative, ", "")
    else:
        for unused in (", propagation", "tid, ", "true, ", ", some"):
            text[0] = text[0].replace(unused, "")
        if outcome == "refused":
            text[0] = text[0].replace("cloned, ", "").replace("page, ", "")
    for i in range(0,len(states),10):
        text.append("  " + " ".join(f"i{j}" for j in range(i,min(len(states),i+10)))+" : Id")
    for c, tag in cpus.items():
        text += [f"abbrev {tag} : CPU", f"{tag} = record {{ pc = {c.pc}; regs = [ " +
                 ", ".join(map(word, c.regs))+" ] }"]
    text.append("abbrev pub row : Id → Node")
    for i, s in enumerate(states):
        child = "some "+name(s.child) if s.child is not None else "none"
        status = "active" if s.status is None else f"exited {s.status}"
        text.append(f"""row i{i} = record {{
  machine = record {{ parent = {name(s.parent)}; child = {child}; sleeping = {boolean(s.sleeping)};
    stage = {s.stage}; memory = {s.memory}; visible = {s.visible}; status = {status} }};
  fuel = {costs[i]}; focus = {'propagation' if s.focus()=='publish' else 'thread '+s.focus()};
}}""")
    text.append(f"valid : (i : Id) → Valid code {value} {outcome} (row i)")
    for i in range(len(states)):
        text.append(f"""valid i{i} = record {{
  safe = refl; subset = refl; rights = refl; waits = refl; first_write = refl;
  observation = refl; enabled = refl; finished = refl;
}}""")
    text.append(f"advance : (i : Id) (a : Action) → (j : Id) × Edge code {outcome} (row i) a (row j)")
    for i, js in enumerate(edges):
        for a, j in zip(ACTIONS, js):
            dec = ("inr (inl refl)" if states[i].status is not None else
                   "inl refl" if costs[j] < costs[i] else "inr (inr (refl, refl, refl))")
            text.append(f"advance i{i} {a} = (i{j}, record {{ step = refl; order = refl; decrease = {dec} }})")
    text += [f"pub closure : Graph code {value} {outcome}", """closure = record {
  Id = Id; row = row; root = i0; start = refl; valid = valid; advance = advance;
}"""]
    return "\n".join(text)+"\n"
