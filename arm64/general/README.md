# Rattle on ARM64 Linux, verification checkpoint 7

DGX Spark and ASUS GX10 · December 18, 2026 · [Rattle base 3237c14](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56)

**General multithreaded IsCompiledFrom remains open.** The local ARM64 port has a compilation theorem for the counted-worker MIR family. This checkpoint supplies a general proof rule, independent checking of linked application instructions, a proof of an actual worker body, selected pthread machine-code paths, and multi-location memory results. The nine source examples do not carry the full compiler certificate.

## Run the native examples

[Build the native tools](../README.md#build-the-native-tools) and run these commands from `.work/src`. Check the [Linux runtime prerequisites](../linux/README.md#reproduction) and [glibc version](libc/README.md) first.

```bash
python3 -Bu arm64/general/demo.py dynamic
python3 -Bu arm64/general/demo.py compete
arm64/many/demo.sh 8
```

The first two commands recompile the example, replay both proof kernels and run a sealed copy of the checked image. A successful demo returns zero to the shell. The final command exercises the previous raw Linux compiler certificate.

To check the application without launching it, pass a trusted source file and a new output path to the validator.

```bash
out="$(mktemp -d)/review"
python3 -Bu arm64/general/validate.py --pthread arm64/general/samples/dynamic.rt "$out"
```

Omit `--pthread` for a program without the joinable runtime. The supported source language is the existing experimental Linux frontend and scalar ABI. The additional pthread option expects the pinned glibc, wrapper layout and symbols. It fails closed on unsupported layouts. Each output has the private input copy, MIR hints, linked ELF, extracted facts, generated AnTT module, cache and kernel listing. The Python extraction, mounts and drivers are trusted. The artifact directory is intended for local review.

## What the proofs say

| Component | Checked conclusion | Remaining premise or restriction |
| --- | --- | --- |
| [General refinement](refinement/README.md) | From local MIR steps, cost accounting, target state obligations and progress, derive the ARM64 port's full `Backend.IsCompiledFrom`. The counted-worker instance supplies these witnesses for every positive 32-bit count, including partial launch failure. | A different program or machine needs its own simulation. This is the port's parametric Linux theorem. Upstream x86-specific machine definitions stay separate. |
| [Application text](compiler/src/Binding.antt) | Recompile the exact source and generated ABI with the reference frontend inside AnTT. Derive all app words independently from structured MIR, resolve workers by name and check branch targets, main and worker signatures, prologue, trap and entry. [Dispatch](compiler/src/Dispatch.antt) proves routing for every key and payload, frame separation and alignment. | Linker addresses, symbol extraction, ABI declarations and runtime services come from the host. Emission equality alone gives no behavior guarantee. |
| [Arithmetic](alu/README.md) | For all 16 supported binary operations on u64 operands the emitted block produces the reference MIR arithmetic answer or branches to the specified trap. | Operands start in the designated registers. Other widths and whole-function execution require further work. |
| [Pthread wrappers](wrappers.antt.in) | Follow the linked AArch64 registry, dispatch, worker result, free and return paths. Show result preservation for arbitrary supplied callback return values and finite modeled join retries. Also check NULL allocation, EAGAIN create, self-join and EINVAL join paths. Prove lookup and unlink for a matching entry at any finite depth. | The whole path uses one job from an empty registry. The lookup theorem starts at the locked search loop. It requires a valid search path, mapped nodes with nonwrapping addresses and a successful non-self identity check. Mutexes, allocation and resolved PLT bindings are contracts. |
| [Installed glibc](libc/README.md) | Extract 901 executable words from the pinned libc and decode the executed subset. Check the prepared create tail through clone3, a child path, job publication and ordinary join from entry through return with or without a result slot. | A single layout and schedule, successful syscall effects, several ABI helpers, a prepared descriptor and stack. Other creation paths, arbitrary interleavings and the complete library are open. |
| [Dynamic worker](counter.antt.in) | Execute the linked dispatch, Rattle worker, bounds-checking fetch-add routine, 64-bit LSE helper, return and job transfer. For each event in a unit-increment chain the projected join returns its zero-based coherence index. A final read connected by an ordering path to the last write returns the count if no later write exists. | One normalized live region of 520 bytes at 4 GiB, an LSE-enabled path, successful locks, the supplied old value at the RMW and the event-graph premises. Each job uses the single-job projection. The main loop and derivation of synchronization edges from Linux joins remain open. |
| [Multi-location memory](memory/README.md) and [linked atomics](atomics/README.md) | A serial witness for finite covered graphs, exact linked atomic sites, a unit-add result and a unique winner for any nonempty CAS(0,42) contest under the stated assumptions. | Supplied aligned event graph, initialization, site reachability and operands. No derivation of the complete Arm architecture, LL/SC fallback, mixed-size or infinite executions. |

The linked checks use the actual instruction words with normalized addresses. The model interprets only the forms needed by the selected paths. It represents machine values with natural numbers. The machine interpretation assumes inputs within register width. It passes specified fields between normalized states, including the result cell. It does not prove that the complete memory maps of two ABIs coincide. For `dynamic.rt` the extra proof is selected by the exact checked-in source digest. Other workers receive the common word, dispatch and wrapper checks.

## Tests and evidence

| Example | Native success |
| --- | --- |
| pair | Two distinct workers share two words and join for exit 42 |
| dynamic | 1 to 64 concurrent additions, reverse joins and cleanup after partial failure |
| compete | Two contenders race on CAS and sum their old values to 42 |
| pipeline | A two-stage futex handoff carries 6 then 42 |
| spark | Reallocation, atomic increments, thread-local values and a write of 42 |
| futex and pipe | Waiting and wakeup or a one-byte Linux pipe, both exit 42 |
| copy and pages | 134,656 bytes copied exactly, or remapped memory preserving byte 7 |

The integration suite repeats every example ten times. It checks real dynamic loader bindings and traces only processes it creates. For `dynamic.rt`, the worker count normally comes from the process ID. The test substitutes that syscall's return to exercise all 64 counts and then forces EAGAIN at each of 64 possible clone3 positions. Successful counts return 42 and incomplete counts return 2. These 128 controlled runs create 4,096 workers per host. The suite checks the observed attempted clone count and process result. This is finite testing.

The GX10 [herd7 replay](memory/evidence/report.json) uses 72 distinct tests with three models, including the pinned ArmARM-N.a application model. All 216 classifications matched expectations. The AnTT memory proofs use a manual projection of selected ordering rules. This distinction matters for weak executions such as store buffering.

## Reproduction

Start in `.work/src` with the native tools built. See [the glibc requirements](libc/README.md). The test suite requires strace and native AArch64 Linux with 4 KiB pages. AnTT uses the native nat, char and string extensions as needed. The refinement and standalone glibc replay commands permit Prim.Axiom.ac and Prim.Axiom.lem for library dependencies. The integrated application checks replay without an axiom allowance. Every audited theorem must report zero transitive axioms.

```sh
arm64/general/verify.sh "$(mktemp -d)/results"
arm64/many/demo.sh 8
```

The [herd7 suite](memory/README.md) has its own replay because it uses a separate pinned herdtools build.

## Next proof obligations

1. Link the projected worker and memory steps to upstream thread and descriptor semantics for a general compiled body, including arbitrary spilling, loops, unsafe behavior and failure outcomes.
2. Establish a concurrent representation invariant for allocator, job list, mutex, TLS, stack management and cancellation across libc paths. Supply complete Linux transition, resource and liveness arguments for those paths.
3. Derive the projected Arm graph from a full architectural execution, account for overlapping accesses and exclusives, and prove progress for unbounded histories. Instantiate the general rule with the resulting witnesses for every supported source program and launch.
