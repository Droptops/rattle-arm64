# GeneralMemory

[GeneralMemory.linearize](src/Lib.antt) constructs a single total order for a **finite** collection of memory instructions whose program-order pairs are covered by the selected Arm ordering rules. The instruction, location and thread counts have no fixed bound. RMWs have one position each. Every read gets the value of the latest earlier write at its location, including when the same thread writes there multiple times. This is a sequential-consistency result for the covered instructions. It makes no real-time precedence or scheduling claim.

## Replay

After the [native build](../../README.md#build-the-native-tools), run the checker from `.work/src`.

```sh
python3 -B arm64/general/memory/check.py
```

The script uses the local `std` and `native` mounts, a fresh temporary cache, and the native natural-number extension. It finds the binaries in the repository or enclosing workspace's `target/release`, then on PATH. Optional `ANTT` and `ANTT_CORE` overrides are supported. No herd installation, network or external data are needed. Both kernels checked 3,067 items, including 93 local declarations. All 20 audited roots report no axioms. The script requires proof rejection for each of 16 mutations of the copied sources. See the [Spark replay](evidence/kernel.log).

## Proof interface

```text
GeneralMemory.linearize (p : Program) (g : Arm p) (covered : Covered p)
    → Serial p (height p g)
```

* [Relations](src/Relations.antt) defines the finite graph. Slots increase in program order within a thread. Slots on different threads have arbitrary relative indices. Each read has a supplied reads-from source. Write ranks at a location are unique. They need not be consecutive. A slot with both read and write bits set is an RMW. A failed CAS has only a read. Initialization writes precede the other writes by coherence rank and have separate thread identities in the intended extraction.
* `Arm p` supplies source validity, location agreement, value transmission, rank uniqueness and a decidable irreflexive transitive relation containing the selected restrictions of ordered-before. Its internal visibility and atomicity hypotheses use actual thread identities. No total ordering between unrelated instructions is assumed.
* `Covered p` requires a barrier-ordering justification for every same-thread pair of active memory events at distinct slots in program order. `GeneralMemory.strong` discharges it when all reads are RCsc acquire and all writes are release. `GeneralMemory.fenced` handles full DMB separation. The general theorem also accepts mixed proofs. RCpc acquire orders subsequent memory events but does not supply a release-to-RCsc-acquire edge. DMB LD requires a returning read. DMB ST covers a write followed by a write.
* [Order](src/Order.antt) takes the write event of each RMW and the sole event of other instructions as representatives. Counting representatives ordered before a given representative gives a strictly increasing height along each such edge, by transitivity and irreflexivity. Ties break by slot number. [Lib](src/Lib.antt) proves that program order, coherence and reads-from are preserved and no intervening write can replace the selected source. From-read edges out of an RMW lift through the no-gap proof to coherence edges unless both endpoints belong to the same instruction.
* [Laws](src/Laws.antt) proves `immediate` for each RMW even without the coverage hypothesis. A candidate internal middle write would have to be both at or after the read slot and strictly before that slot. `visible`, `message`, `handoff` and `relay` exclude stale external payload reads through ordered paths including arbitrary chains of release/acquire, RMW and fence edges. `delivered` identifies the exact payload when the publishing write has no coherence successor.
* [Witness](src/Witness.antt) constructs strong graphs for any positive number of locations, arbitrary subsequent RMW count, arbitrary thread assignment and arbitrary stored-value labels. [Example](src/Example.antt) constructs a two-address plain store-buffering graph with both reads returning zero. `GeneralMemory.non_serial` proves that no total-order key can serialize this graph. These are graph witnesses, independent of the herd7 run.

The selected rules follow the pinned [ArmARM-N.a](https://github.com/herd/herdtools7/releases/tag/ArmARM-N.a-concurrency) model in [herdtools7 7.59](https://github.com/herd/herdtools7/tree/6a13e0317dd86e475fbda7ace20e49509e2060c3). See [aob, bob and local order](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/aarch64hwreqs.cat#L121-L181), [external communication](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/aarch64.cat#L91-L103), [ob, coRW, coWM and atomic](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/aarch64.cat#L146-L177), and [from-read](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/cos-no-opt.cat#L9-L16).

## Boundary

This is a manual projection of the rules for explicit, aligned, single-copy, non-overlapping, matching-width accesses to coherent normal cacheable memory with stable translation. Extraction of slots, events, labels, initial writes, thread identities, communication and order from actual executions is assumed. The proof does not parse CAT, derive opcode or source-language semantics, guarantee execution of any particular graph by hardware, or verify Linux or glibc. It does not address arbitrary data races, overlapping accesses, device memory, virtual-memory changes, signals, liveness or infinite executions. A graph accepted by this fragment can still violate other architectural rules. The assumptions on all program-order pairs are material to the serial theorem.

## Full CAT experiments

[herd.py](herd.py) generates 72 tests. They include two-, three- and four-thread store-buffering rings, directional fence combinations, three- and four-thread relays, intervening atomic updates and repeated same-thread writes. It verifies pinned model digests against the [existing build](../../many/herd/README.md), including all 15 files in the tagged Arm snapshot. Use the herd build directory from that guide. From `.work/src`, run the generator with a new output path.

```sh
python3 -B arm64/general/memory/herd.py ../herd-build "$(mktemp -d)/memory-results"
```

The GX10 results use the full application-level AArch64 CAT model with herd7's default instruction semantics. Each entry counts predicates, not hardware frequencies.

| Model | Never | Sometimes |
|---|---:|---:|
| [Pinned Arm N.a](evidence/aarch64.cat.log) | 31 | 41 |
| [Upstream sc.cat](evidence/sc.cat.log) | 57 | 15 |
| [Auxiliary event-order check](evidence/event-order.cat.log) | 64 | 8 |

The [report](evidence/report.json) records all 216 checks, input hashes, outcomes, tool version and model digests. Thirty-three predicates differ between Arm and the auxiliary comparison. Seven also distinguish the two controls. Specifically, the stock [sc.cat](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/sc.cat#L6-L11) allows stale data in six RMW relay cases and a lost update in `REPEAT_LOST` with this AArch64 event encoding. Its acyclicity expression has no explicit RMW edge and its atomic condition uses only external middle edges. The separate [local control](evidence/event-order.cat) explicitly includes RMW edges and forbids intervening writes via any from-read and coherence path. Both the pinned Arm model and this local control forbid those seven outcomes. The local control is a diagnostic, with no proved equivalence to the AnTT serial predicate. None of the stock model files were changed.
