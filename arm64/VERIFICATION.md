# ARM64 IsCompiledFrom for Rattle on DGX Spark

**Status on December 18, 2026.** Both native AnTT kernel modes checked the ARM64 specialization of `IsCompiledFrom` for twelve closed programs on a DGX Spark. All twelve were replayed and executed natively. This is a local research port based on [anthropics/rattle at 3237c14](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56).

**Scope.** The model covers static AArch64 Linux executables, one thread, no program input, fixed mappings, arbitrary scheduler delays, external termination and exit as the sole Linux service. Full general-purpose ARM64 Linux parity remains open. The theorem is checked separately for each image. It does not prove an arbitrary compiler invocation correct.

## Understanding the result

The original [Linux theorem](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/refinement/linux/specs/Executable.antt#L326-L383) requires x86-64 and specifies its instruction decoder, Linux host, launch and process model. It remains unchanged. This port factors the platform-dependent types and operations into an interface and checks two specializations.

- [Backend.antt](proof/src/Backend.antt) retains the Linux MIR system-call table, entry signature, loadability, code permissions, local storage bound and all seven run obligations. The unmodified [Rattle behavior relation](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/refinement/behavior/src/Behavior.antt) defines what the executable may show.
- [The x86 bridge](compat/src/Lib.antt) converts proofs from the upstream definition into the shared one and back. Both round trips are checked as identities. A fifth proof, `excludes_arm`, shows why the original theorem cannot hold on this port's target. Agreement for the x86 specialization checks the factoring. It gives no automatic justification for the ARM model.
- [Linux.antt](proof/src/Linux.antt) fixes the ARM64 platform. `Linux.compiled` constructs its `IsCompiledFrom` from a decoded image, checked instruction access, an ARM execution trace, a successful upstream MIR execution and the main signature. `Linux.ready` also supplies program safety, a valid launch and an actual fair run without a kill. This prevents the conditional theorem from passing solely because the platform could never start or the safety premise could never hold.

The JSON flags `arm64_IsCompiledFrom: true` and `upstream_IsCompiledFrom: false` distinguish the ARM specialization from the original x86-specific type. Both the program and exact ELF bytes appear in the theorem checked by the two kernel modes. The verifier inspects the named statements in the joint kernel listing and requires zero transitive axiom dependencies for every reported theorem.

## What gets proved for each run

| Obligation | ARM64 proof |
|---|---|
| Defined behavior | Every reachable prefix avoids a machine fault, including prefixes of killed processes. |
| Instruction subset | Each active PC fetches a word in the modeled subset with a defined step. |
| Memory rights | Instruction fetches lie in the image. Data accesses are bounded by the stack and disjoint from the executable mapping for every valid modeled launch. |
| Newly opened memory | Every reachable supervisor call is Linux exit. The program cannot map pages or start another thread. |
| File descriptors | The empty I/O trace respects the inherited descriptor table through upstream `IsRunFrom`. |
| Prefixes | Every reachable observation admits an upstream MIR execution and time explaining the status, event trace and resource ledger. A kill before exit has a running prefix. |
| Fair runs | For every fair run without a kill, one fair MIR run explains the entire sequence using a nondecreasing, unbounded time map. The proof constructs upstream `Explanation` and consequently `Allows` for any hanging-call policy. |

`Proof.every_fair_run` is the constructive witness. `Proof.safe_mir` discharges upstream `IsSafe` from the program verification. The time map can skip internal MIR steps that carry no external observation. The behavior relation is about what an observer can see, and does not pair each ARM instruction with a single MIR instruction.

## Remaining limitations

The assumptions include little-endian A64, 4 KiB pages, immutable code, ordinary returns without guarded control stacks, and the Linux exit ABI. A valid modeled launch supplies at least 64 KiB of usable private stack below an aligned SP, disjoint from code. The model reads the ELF, checks the entry, permissions and payload, then runs a relative-PC machine. Physical CPU behavior and the actual Linux loader and kernel remain trusted. The real executions add evidence on this Spark.

The process model does not implement arbitrary Linux calls and replies, dynamic memory, shared-memory ordering, multithreading, input statics, signal handlers or a general runtime. It models arbitrary stutters and external termination through SIGKILL. A fairness premise rules out starving a live process forever. Empty traces and descriptors are specific to this profile. The ARM target disables unimplemented MIR features. The system-call table is upstream's MIR definition. The backend cannot use this fact to issue x86 syscall numbers on Arm.

The port has no upstream endorsement. The two native kernels share implementation dependencies, including native natural-number, string and character support. [Upstream's checker support statement](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/antt/docs/overview.md) is limited to x86-64 Linux. Native validation does not remove these trust assumptions.

## What you can run

[Build the native tools](README.md#build-the-native-tools) and work from `.work/src`. This command rebuilds the Euclid example, proves the result, checks it again from fresh caches, then runs the checked bytes.

```bash
arm64/cert-demo.sh euclid
```

To build, audit and run a certificate separately, use a new output directory. The wrapper exits successfully when the example returns the expected byte.

```bash
out=$(mktemp -d)
src=arm64/claims/answer.rt
arm64/rattle-cert build "$src" -o "$out/answer"
arm64/rattle-cert check "$out/answer" --source "$src"
arm64/rattle-cert run "$out/answer" --source "$src"
cat "$out/answer/report.json"
```

The source for that example is

```rust
fn main() -> u8 ensures { result ≡ 42 } { 6u8 * 7u8 }
```

A bundle contains `source.rt`, `program`, `Proof.antt`, `report.json` and a diagnostic `check.log`. Each check reads the byte strings, regenerates the proof in a private project, checks it, and compares the canonical proof and manifest. Use `--source` to pin a separate original file. The report and log are local evidence, with no signature or attestation of origin. The checker never executes proof text from the bundle. Run mode executes a private copy of the exact bytes just verified. Use trusted inputs and a trusted checkout.

## How the original program proof fits in

For one closed source file, a particular AArch64 ELF and one byte result, `Proof.whole` joins two results on exactly the same entry point and typed intermediate representation (MIR).

1. **The program satisfies its claim under Rattle semantics.** The statement `Proof.full_mir` expands to the upstream [IsVerified](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/logic/guarantees/src/Verified.antt) predicate on a freestanding ARM64 crate. This includes the genuine type and loading checks, a total claim under Rattle's fairness and environment assumptions, no program I/O, no user panic, and the specified byte on normal return. Rattle's permitted resource failures still apply. The direct strategy also proves a tighter list of possible endings.
2. **The executable refines that program for the modeled observation.** A run in the restricted machine model exists. Every modeled run is fault-free, terminates and stays stopped with exactly the promised byte. For every observed stop there is a successful upstream MIR execution with that status and an empty event trace. This is a per-image statement about termination and exit status for single-threaded, no-input code. The match includes a constructive execution witness, so permitted resource exhaustion in the MIR proof cannot make the executable claim vacuous.

The tool checks exact source bytes with the reference frontend. `Contract.antt` checks the resolved main's parsed clause and interprets the canonical `ensures { result ≡ N }` syntax directly. N must be a decimal byte. The frontend lowers those same bytes to the definitions used by the proofs. `Typed.antt` constructs a single crate from all the emitted functions and the built-in never type. It uses no standard library, foreign code, exported loader symbols, or static data. This is a deliberately small contract language and crate environment.

The proof checks the entire ELF including its header, entry point, segments, and every instruction byte. The Python driver, assembler and linker propose the image. AnTT checks its canonical serialization and execution independently. The bytecode interpreter in `Machine.antt` decodes A64 words, performs stack and register checks and models Linux exit. The finite proof search is bounded by 5,000 instructions, 2,048 scalar MIR evaluation steps and additional witness limits. Running out of fuel causes refusal. `Trace`, `Run`, `Outcome` and `Refines` express the resulting machine theorem without that fuel bound.

## How proof generation works

- `Direct.antt` proves the upstream guarantee by reasoning about execution, scheduling and fair termination. It covers memory-free examples including branches and some nested calls, with up to 64 active thread turns in its proof search.
- `Separation.antt` and the proof templates use the upstream separation logic and link theorem. The driver proposes steps for local variables, scalar arithmetic, branches and specific one-helper call shapes. For the Euclidean algorithm and triangular sum it generates finite loop invariants for the supplied arguments. AnTT checks the initial state, updates, exit and strict decrease. Each generated proof is about one closed call. A different argument list needs its own certificate.
- `Possible.antt` constructs an actual upstream execution for the memory-using cases. `Mir.antt` also checks a scalar evaluator. Neither is sufficient for a certificate by itself.
- The proof modes both require `IsVerified`. Unsupported programs, incorrect contracts, failed proof searches, kernel failures and timeouts produce no new bundle. The older `rattle-arm64 --experimental` command is separate and offers no certification.

The verifier uses a fresh cache and passes the whole generated source directory to AnTT so the leaf theorems are present. It requires both `new` and `proved` and uses `--show` for every reported theorem. The imported separation library declares choice and excluded middle. As in [the upstream bootstrap](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/bootstrap/recheck/recheck.sh#L154-L164), the cache may contain those declarations, while every displayed theorem must report zero transitive axiom dependencies. Both proof strategies import the safety library. Every displayed theorem must pass the same no-axiom test.

## Reproduce the results

Run these commands from `.work/src` after the [native build](README.md#build-the-native-tools). The two reference frontend changes preserve the default target for existing x86 callers.

```bash
bundles="$(mktemp -d)/certificates"

arm64/tests/compat.sh
arm64/tests/certificates.py --save "$bundles" -j 2
arm64/tests/loader.py --bundles "$bundles"
arm64/tests/process.py
arm64/tests/rights.sh
arm64/tests/negative.py
arm64/tests/kernel.sh
arm64/tests/logic.sh
arm64/tests/machine.py
arm64/tests/mir.py
arm64/verify.sh
```

To replay the twelve bundles you just generated, run `arm64/tests/certificates.py --replay "$bundles" -j 2` in the same shell. This rechecks every source against the corresponding file under `arm64/claims` before running its program.

| Program | What it exercises | Expected byte |
|---|---|---:|
| literal, branch, call | A literal, conditional, and zero-argument helper | 42 each |
| answer | Multiplication with temporary storage | 42 |
| select | Comparison and addition | 37 |
| local | Local variable and nested arithmetic | 33 |
| larger, larger_alt | Both outcomes of a two-argument maximum | 42, 83 |
| euclid, euclid_alt | GCD of (252, 105) and (119, 34) | 21, 17 |
| triangular, triangular_alt | Sums through 10 and 7 | 55, 28 |

The original v3 run covered a fresh checkout, compatibility identities, loader and scheduler controls, 14 instruction permission cases and 14 end-to-end refusal cases. A v2 proof cannot serve as a v3 verdict. Generate the bundles locally to inspect their exact ELF digests, kernel checks and native exits.

The checker regression suite, run during v2 against the same native checker binaries, includes 1,114 accepted and 1,177 rejected core fixtures. In 18 rejections the two modes classified the error differently. Both rejected the expected item. Some positive test fixtures intentionally exercise axioms. They are separate from the program certificates. The aggregate logic check covered 1,106 modules and 54,682 items. The instruction checks cover 29 native comparisons and 24 additional model probes. The scalar MIR suite covers 29 cases.
