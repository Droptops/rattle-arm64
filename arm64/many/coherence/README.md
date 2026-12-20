# One coherent counter on Arm

[ManyCoherence.from_fragment](src/Lib.antt) proves a safety property for every finite execution represented by the event fragment below. The number of workers may range from 1 to 4,294,967,295. The number of parent loads has no fixed bound. The result gives a local correspondence to [ManyArm.Machine](../isa/src/Machine.antt) and the [instruction decoder](../blocks/src/Lib.antt).

For worker writes in coherence order, write number `k` reads the value `k - 1` and writes `k`. The old values are pairwise distinct and no addition wraps. Every parent load reads zero or the result of one of those writes. A later load may see the same value or a larger one. Stale reads and jumps over arbitrarily many ranks remain possible in the memory fragment.

## Interface

```text
ManyCoherence.from_fragment
  (n : ℕ) (g : ManyCoherence.Cat.Trace)
  (pos : 0 < n)
  (shape : ManyCoherence.Relations.Shape n g)
  (requirements : ManyCoherence.Relations.Axioms g)
  → ManyCoherence.Counter n g
```

The [trace](src/Cat.antt) enumerates a strict total write coherence order with the initialization at rank 0. Index `i` in `[0, writers)` identifies the RMW whose write has rank `i + 1`. An independent owner function records worker identity. The input includes arbitrary choices `source i` and `selected j` of the write read by RMW `i` and parent load `j`. Values at out-of-range indices do not matter. No premise fixes the worker's predecessor or orders the parent’s choices.

[Relations.Shape](src/Relations.antt) states the count and width limits, distinct worker owners, in-range sources, a zero initial value, and the modulo-2³² update rule. `Relations.Axioms` is a record of three explicit hypotheses about this graph. Its name refers to Arm requirements. All three are parameters of the theorem. No logical axiom declaration is used.

## Arm clauses

The reference is [herdtools7 7.59](https://github.com/herd/herdtools7/tree/6a13e0317dd86e475fbda7ace20e49509e2060c3), matched to [ArmARM-N.a-concurrency](https://github.com/herd/herdtools7/releases/tag/ArmARM-N.a-concurrency). See [model hashes](../herd/models.sha256) and the separate [herd7 replay](../herd/README.md). [Relations.antt](src/Relations.antt) is a manual specialization of the following relations.

| Source | Role in the proof |
|---|---|
| [coherence order, from-read](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/cos-no-opt.cat#L5-L16), [optimized variant](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/cos-ok-opt.cat#L35-L42), [coherence-after](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/cos.cat#L9-L10) | `co` is strict rank order. An `fr` edge goes from a read to a write after its source. Typed read and write endpoints are disjoint, so removing identity from this composition changes nothing. `ca` comprises `fr` and `co`. |
| [aob](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/aarch64hwreqs.cat#L121-L125), [lob and local-hw-reqs](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/aarch64hwreqs.cat#L159-L181) | Each explicit RMW read is ordered before its write. |
| [Exp-obs and hw-reqs](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/aarch64.cat#L91-L103), [Exp-haz-ob](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/aarch64.cat#L57-L61) | Cross-thread `rf`, `co` and `fr` produce ordered edges. For two same-location parent reads in program order, an external `fr` edge from the second orders the first before its target. The optional single-copy class factors take their identity alternatives. |
| [ob, external, coRW, atomic](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/aarch64.cat#L146-L177) | The transitive closure of these edges must be irreflexive. `coRW` forbids an RMW from reading its own write. An intervening `fr ; co` path between RMW endpoints requires an internal `fri ; [Exp & W] ; coi` witness. |

`Relations.project` proves that these requirements imply [Cat.Conditions](src/Cat.antt). The exception to atomicity can use a *different* middle write from the violating path. It still requires the same worker to own that earlier write and the RMW write, contrary to distinct owners. A future source would close a cycle through the RMW order, external coherence and external reads-from. The remaining source is exactly the predecessor. Induction on the rank then removes the modulo operation. A parent regression would close a cycle from the earlier source to the earlier read and back through the same-location hazard edge.

## Pool correspondence

* `Counter.commit` takes a pool whose `word` is below the number of writes in the graph. It checks the old and new value at that prefix, reuses the decoded MOV and LDADDAL at PCs 37 and 38, and proves the enabled add transition for any live control point.
* `Counter.first` starts with zero visibility. `Counter.later` starts at a prior load’s selected rank. If the required write belongs to the current prefix, both construct a finite sequence of enabled `ManyArm.Machine.step` publication transitions to the requested rank. They match LDAR and CBNZ at PCs 24 and 25 to the parent’s poll decision. A zero-length sequence is allowed.
* The selected source must be in the supplied prefix. The graph alone supplies no Linux timeline. The statement constructs local steps at a poll boundary and leaves interrupt, clone, wake, kernel compare and exit ordering to the machine model. It does not assert that every hypothetical list of load values follows the binary’s exit branch.

## Assumptions and scope

The input represents a naturally aligned 32-bit word in normal, coherent, shareable, cacheable memory, with stable address translation. Assume single-copy accesses of matching size, one zero initialization, one completed LDADDAL per contributing worker, and no other writes to that word. Each LDADDAL contributes distinct read and write events connected by `rmw`. Parent LDAR events have program order, with no parent store. The graph contains all counter writes needed by its reads and their coherence predecessors. Its write count is at most the requested worker count. This also permits fewer completed workers after early group exit or clone failure.

Extraction of these events from an architectural execution, the correspondence with the full CAT definitions and support for the target instructions are assumptions. This proof contains no CAT parser or checked proof of equivalence to herd7. It omits other locations, mixed-size overlapping accesses, device memory, translation changes and other system features. It neither models kernel memory events nor establishes fairness or eventual visibility. Multiple parent loads may remain at zero throughout an arbitrary finite fragment.

## Replay

After the [native build](../../README.md#build-the-native-tools), run the checker from `.work/src`.

```sh
python3 -B arm64/many/coherence/check.py
```

The script uses an empty private cache, replays both kernels with the native natural, character and string extensions, and checks 17 roots for axiom-free dependencies. [Controls.antt](src/Controls.antt) constructs a witness for every finite bounded monotone parent selection and proves exclusions for self-reading, reading a later write, lost updates, decreasing parent reads and the out-of-range wrap case. Its example sequence 0, 7, 7 tests only the memory fragment. The checker then modifies private copies of the sources and requires 13 specific proof rejections. The mutations test proof sensitivity, separate from the independent herd7 litmus tests.
