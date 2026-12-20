# Accepted Arm executions in AnTT

[ArmProjection](src/Lib.antt) connects actual execution graphs exported by the pinned Arm model to [GeneralMemory](../../general/memory/README.md). The GX10 ran unmodified herdtools7 7.59 with the full application-level [Arm N.a CAT](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/aarch64.cat). The Spark replayed the resulting concrete proofs with both native AnTT kernels.

| Replay result | Count |
|---|---:|
| AArch64 litmus programs | 90 |
| Accepted executions shown by herd7 | 1,014 |
| Distinct projected memory tables | 530 |
| Executions admitting a serial order | 979 |
| Executions with a proved contradiction for every serial order | 35 |
| Axiom-free theorem roots audited | 1,067 |
| Deliberate changes rejected during elaboration | 11 |

These counts refer to execution graphs. Several executions can have the same final registers or memory. The 35 nonserializable graphs include plain store buffering, load buffering, independent reads of independent writes, partially fenced messages, and RCpc loads following release stores. For example, the two-thread plain store-buffering case has both loads reading the initial value. Each read would therefore have to precede the other thread’s store in a serial order. Together with the two program-order edges this forms a cycle.

## Replay the archived graphs

After the [native build](../../README.md#build-the-native-tools), run the checker from `.work/src`.

```sh
python3 -Bu arm64/interleavings/arm/check.py
```

The default [raw capture](evidence/capture.tar.gz) is pinned by SHA-256 and contains all inputs, raw DOT graphs, the original observation log and a manifest. Replay needs no herd installation or network. The [checker](check.py) uses a fresh private cache, three jobs and the native natural-number extension. It locates the tools in the repository or workspace `target/release`, then PATH. `ANTT` and `ANTT_CORE` are optional overrides. Add `--save DIR` for the generated AnTT module and the mapping from each test and execution number to its checked declarations. The [Spark log](evidence/arm.log) records the source digest and result.

## Generate a fresh capture

Follow the [herd build guide](../../many/herd/README.md) to create `../herd-build`. Use a new output path. From `.work/src`, run the following commands.

```sh
out="$(mktemp -d)/arm-recapture"
python3 -B arm64/interleavings/arm/capture.py ../herd-build "$out"
python3 -Bu arm64/interleavings/arm/check.py --capture "$out/capture.tar.gz"
```

An explicit alternative capture is an external input. A fresh archive can differ in timestamps and execution times. [capture.py](capture.py) verifies the source archive, CAT file digests and all 15 files of the [tagged Arm N.a snapshot](https://github.com/herd/herdtools7/releases/tag/ArmARM-N.a-concurrency). It reuses 72 [cross-address tests](../../general/memory/herd.py) and adds 18 tests for repeated reads, competing writes, independent observers and load buffering with and without data dependencies. It requests every accepted graph, individual initialization events and unreduced ordered-before, program-order, reads-from, from-read, coherence and RMW relations. No CAT file is patched. The run yielded 49 Sometimes and 41 Never predicate classifications.

## Proof boundary

1. [project.py](project.py) parses each exported graph. The host checks the graph count against positive plus negative witnesses per input. It checks program order against thread and instruction identifiers, groups paired RMW events, verifies reads-from values and addresses, reconstructs the entire per-location coherence order, and compares from-read with the computed relation. Initialization writes receive separate synthetic identities. The parser rejects incomplete or ambiguous tables. The capture contains 29,557 ordered-before edges, 4,768 reads-from edges and 1,518 RMW pairs.
2. `ArmProjection.certify` works for arbitrary finite graphs. A successful Boolean check constructs a `GeneralMemory.Relations.Arm` proof. It checks the actual ordered-before rows for irreflexivity and transitivity, using proved bit-set inclusion for every edge. It checks the [RMW and barrier rules](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/aarch64hwreqs.cat#L121-L138), required external communication, internal order, reads-from data and uniqueness of write ranks. It rules out any middle write between the source and destination of an RMW, a sufficient condition for the [atomic requirement](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/aarch64.cat#L160-L177).
3. `ArmProjection.accepted` also checks the [explicit read hazard](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/aarch64.cat#L57-L61). `monotone` proves that two same-thread reads of one location cannot move backwards in coherence rank, including plain loads, internal sources and arbitrary numbers of writers. `stable` proves equal ranks give equal observed values. No global serial-order premise is used. The returned Arm relation is proved equal to the input edge table on the represented domain.
4. Identical packed tables share one kernel proof. Each of the 530 distinct tables also has a separate serializability result. For 495, the host proposes a topological order and `possible` verifies a witness and transports its serial-order facts back to the original program, preserving all read sources, values and coherence ranks. For the other 35, a checked cycle of program order, reads-from, coherence and non-self from-read edges contradicts every serial order. The auxiliary order used by `possible` is separate from the exported Arm relation.

The finite certificate format assumes explicit, aligned, matching-width, single-copy accesses to normal coherent memory with stable address translation. The compact transport uses byte-sized labels and values and up to 256 instruction slots. The generic theorems have no such fixed size bound. The interpreter, graph export, parsing and association with actual architectural events remain trusted. AnTT checks the projected relations and their consequences. It does not implement the complete CAT language, prove herd7 correct, classify every possible program, or establish a source-to-hardware refinement. These straight-line litmus runs do not establish progress, full-system behavior, glibc correctness or weak-memory fairness.
