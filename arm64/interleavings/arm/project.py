#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Project raw herd7 DOT executions to canonical per-instruction memory tables."""
import collections
import hashlib
import json
from pathlib import Path
import re


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def packed(values, bits=8):
    require(all(0 <= v < 1 << bits for v in values), ("column overflow", values))
    return sum(v << (bits*i) for i, v in enumerate(values))


NODE = re.compile(r'^eiid(\d+) \[label="[\w]+: ([^"\\]+)\\l(Init|proc:P(\d+) poi:(\d+)\\l([^"]+))",')
ACTION = re.compile(r'([RW])\[(\w+)\](AcqPc|Acq|Rel)?(\*)?=(\d+)$')
EDGE = re.compile(r'^eiid(\d+) -> eiid(\d+) \[label="(\w+)",')
FENCE = {"DMB SY": 1, "DMB LD": 2, "DMB ST": 3}


def project(graph):
    nodes = {}
    relations = collections.defaultdict(set)
    slots = collections.defaultdict(dict)
    for line in graph.splitlines():
        if not line.startswith("eiid"):
            continue
        edge = EDGE.match(line)
        if edge:
            x, y, name = edge.groups()
            require(name in ("po", "rf", "fr", "co", "ob", "rmw", "ca", "iico_data", "iico_order", "data"),
                    "unexpected relation " + name)
            relations[name].add((int(x), int(y)))
            continue
        node = NODE.match(line)
        require(node, "unknown node " + line)
        event, text, label, thread, poi, ins = node.groups()
        key = int(event)
        init = label == "Init"
        owner = -1-key if init else int(thread)
        order = 0 if init else int(poi)
        if text in FENCE:
            require(text == ins and not init, text)
            mode, loc, tag, star, value = "F", "", "", False, FENCE[text]
        else:
            hit = ACTION.fullmatch(text)
            require(hit, text)
            mode, loc, tag, star, value = hit.groups()
            require((init and mode == "W" and not tag and not star)
                    or (not init and re.match(r"^[A-Z]+ W\d+,", ins)), line)
            require(tag in (None, "Acq", "AcqPc") if mode == "R" else tag in (None, "Rel"), line)
            value = int(value)
        slot = (owner, order)
        require(key not in nodes and mode not in slots[slot], "duplicate event")
        nodes[key] = dict(slot=slot, mode=mode, loc=loc, tag=tag, value=value,
                          rmw=bool(star), ins=ins or "Init")
        slots[slot][mode] = key

    require(nodes, "empty graph")
    for pairs in relations.values():
        require(all(a in nodes and b in nodes for a, b in pairs), "dangling edge")
    keys = sorted(slots)
    require(len(keys) <= 256, "index overflow")
    owner = {who: i for i, who in enumerate(sorted({x for x, _ in keys}))}
    address = {loc: i for i, loc in enumerate(sorted({n['loc'] for n in nodes.values()} - {""}))}
    numbers = {key: i for i, key in enumerate(keys)}
    pos = {e: numbers[node['slot']] for e, node in nodes.items()}
    def code(e):
        return 2*pos[e] + int(nodes[e]["mode"] == "W")
    def events(mode):
        return {e for e, node in nodes.items() if node['mode'] == mode}
    writes, reads = events("W"), events("R")
    require(relations["po"] == {(a,b) for a in nodes for b in nodes
           if nodes[a]["slot"][0] == nodes[b]["slot"][0] and pos[a] < pos[b]}, "po")
    paired = set()
    for slot in slots.values():
        if len(slot) == 1:
            continue
        require(set(slot) == {"R", "W"}, "not a single RMW slot")
        a, b = slot["R"], slot["W"]
        l, r = nodes[a], nodes[b]
        require(l["loc"] == r["loc"] and l["ins"] == r["ins"] and l["rmw"] and r["rmw"], "RMW halves")
        paired.add((a, b))
    require(paired == relations["rmw"], "rmw")
    source = {r: w for w, r in relations["rf"]}
    require(len(source) == len(relations["rf"]) and set(source) == reads and
            set(source.values()) <= writes, "rf")
    for r, w in source.items():
        require(nodes[r]["loc"] == nodes[w]["loc"] and nodes[r]["value"] == nodes[w]["value"], "rf data")
    ranks = {w: sum(b == w for a, b in relations["co"]) for w in writes}
    for addr in address:
        ws = [w for w in writes if nodes[w]["loc"] == addr]
        require(sorted(ranks[w] for w in ws) == list(range(len(ws))) and
                [ranks[w] for w in ws if nodes[w]["ins"] == "Init"] == [0], "co ranks")
    require(relations["co"] == {(a,b) for a in writes for b in writes
           if nodes[a]["loc"] == nodes[b]["loc"] and ranks[a] < ranks[b]}, "co edges")
    require(relations["fr"] == {(r,b) for r in reads for b in writes
           if (source[r], b) in relations["co"]}, "fr edges")
    memory = reads | writes
    ordered = {(a,b) for a, b in relations["ob"] if a in memory and b in memory}
    require(relations["data"] <= ordered, "uncovered data dependency")
    require(ordered == relations["ob"], "unexpected non-memory ob edge")
    def col(f, bits=8):
        return packed([f(slots[s]) for s in keys], bits)
    def is_tag(mode, tag):
        return col(lambda s: int(mode in s and nodes[s[mode]]["tag"] == tag), 1)
    def datum(mode):
        return col(lambda s: nodes[s[mode]]["value"] if mode in s else 0)
    fields = [len(keys), packed([owner[k] for k,_ in keys]),
              col(lambda s: address.get(nodes[next(iter(s.values()))]["loc"], 0)),
              col(lambda s: int("R" in s), 1), col(lambda s: int("W" in s), 1),
              is_tag("R", "Acq"), is_tag("R", "AcqPc"), is_tag("W", "Rel"),
              datum("F"), col(lambda s: pos[source[s["R"]]] if "R" in s else 0),
              col(lambda s: ranks[s["W"]] if "W" in s else 0), datum("W"), datum("R"),
              sum(1 << (code(a)*2*len(keys) + code(b)) for a,b in ordered)]
    sizes = {k: len(relations[k]) for k in ("po", "rf", "fr", "co", "ob", "rmw")}
    return fields, sizes


def tables(folder):
    outputs = {}
    raw = (folder/"observations.log").read_text()
    counts = {k: (int(a), int(b)) for k,a,b in
              re.findall(r"^Observation (\S+) \w+ (\d+) (\d+)$", raw, re.M)}
    files = sorted(folder.glob("*.dot"))
    require(set(counts) == {file.stem for file in files}, "DOT inventory")
    for file in files:
        data = file.read_text()
        graphs = data.split("digraph G {")
        require(not graphs[0].strip() and len(graphs)-1 == sum(counts[file.stem]), file.name)
        for i, graph in enumerate(graphs[1:]):
            key = f"{file.stem}/{i}"
            try:
                fields, sizes = project(graph)
            except Exception as err:
                raise RuntimeError(key) from err
            outputs[key] = dict(fields=fields, relations=sizes, sha256=sha(graph.encode()))
    return outputs


if __name__ == "__main__":
    import sys
    result = tables(Path(sys.argv[1]))
    print(len(result), len({tuple(row["fields"]) for row in result.values()}))
    print(json.dumps(next(iter(result.values()))))
    print(collections.Counter(row["fields"][0] for row in result.values()))
