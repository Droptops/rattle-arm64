# Competing writers on ARM64 Linux

DGX Spark and ASUS GX10 · 18 December 2026 · [Rattle base 3237c14](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56)

The ARM64 port now has a **symbolic compiler theorem for a single shared counter protocol**. The proof quantifies over every positive 32-bit worker count. It also covers launch failure after any number of grants below the requested count. The native image is 364 bytes for every count. Only the last four bytes vary.

This is a research port. It does not establish general verified compilation of arbitrary threaded Rattle programs, the GNU pthread library, the Linux kernel, or the full Arm architecture. The source for the theorem is constructed Rattle MIR. The general Rattle text frontend does not issue this certificate.

## Try it

[Build the native tools](../README.md#build-the-native-tools), then run these commands from `.work/src` on a host with FEAT_LSE.

```bash
arm64/many/demo.sh 8
python3 -Bu arm64/many/check.py --prove-only 4294967295
```

The demo assembles the image, runs both AnTT kernels in a fresh cache and executes exactly the checked bytes through a sealed memory file. The wrapper returns 0 on success. Its child normally returns 42. Execution is capped at 128 workers to avoid exhausting host resources. The final command checks the largest count without creating any workers.

| Resource policy | Child exit | Observed behavior |
|---|---:|---|
| Page refused | 1 | One failed request for 4 KiB, no worker |
| Clone refused after i grants | 2 | i + 1 attempts, no further launch, earlier workers may have run |
| Every request granted | 42 | All workers created and at least one increment observed |

## The proof

```text
ManySystem.Platform.compiled
  (n : ℕ) → 0 < n → n < 4294967296
  → ManySystem.Platform.IsCompiledFrom n (ManyArm.Image.emit n)

ManySystem.linked
  (n : ℕ) → 0 < n → n < 4294967296 → ManySystem.Certified n
```

The [integrated result](system/src/Lib.antt) binds the upstream `IsVerified`, safety and the ARM64 `IsCompiledFrom` to the same linked crate, main function and runtime configuration. The port factors the upstream Linux executable contract through [Backend.antt](../proof/src/Backend.antt). Upstream's original machine-specific theorem targets x86. This port uses its own platform definitions and the upstream Rattle observation, safety, budget and fair behavior relations.

1. [MIR](mir/src/Program.antt) models a closed application. Each worker publishes 42 with an atomic store and wakes a waiter. [The ARM64 image](native/count.s) represents readiness by a nonzero counter. Each successful worker can add 1 once using LDADDAL, then wake one private futex waiter. The parent uses LDAR and retries on zero. It calls exit_group after seeing a nonzero value. **Exit may preempt workers before they increment, wake, or exit.** The shared word and individual old values are private. The refinement relates process status, descriptor trace and resource ledger. It cannot justify exposing the counter or returning worker values to an external observer.
2. [The fair MIR witnesses](fair/src/Lib.antt) use actual upstream machine steps, including spawns and refusals. [The loader proof](isa/src/Image.antt) reconstructs the count from the ELF and checks launch and permissions. [The instruction decoder](blocks/src/Lib.antt) interprets the 46 instruction words plus one data word. [Dispatch](isa/src/Dispatch.antt) requires each scheduler transition to be supported by its corresponding block events, including mapped and refused outcomes, register countdown, futex arguments, wait retry, increment and termination.
3. [The scheduler](isa/src/Schedule.antt) admits retries, interruptions, idle steps, external kill, worker actions between launches and delayed propagation. The invariant preserves 0 ≤ retired ≤ wakes ≤ increments ≤ created ≤ n and seen ≤ increments. It also tracks mapped storage before access. [Worker identities](identities/README.md) give a consistent history of logical worker slots by clone order. Eligible workers are interchangeable. Slots are logical indices, independent of OS thread IDs and graph owner names.
4. [The Arm fragment](coherence/README.md) derives unique old values, no wrap, and bounded nondecreasing observations under three explicit relation requirements and graph well-formedness. [The graph interpreter](system/src/Graph.antt) runs an arbitrary finite prefix using the graph's read-from choices and modulo updates. The prefix must fit the scheduled events. A parent read selects the rank reached by the publication steps. It need not select the latest write. The proof derives agreement on values and control flow. [A concrete two-writer run](system/src/Race.antt) reads stale zero, retries, then observes 2 before either wake.
5. [The platform](system/src/Platform.antt) carries this interpretation through all seven RunsAs fields. It covers defined execution, supported instructions, rights, mapping completion, descriptor history, explanation of every reachable prefix and permission for every fair surviving run. A zero-length annotated prefix embeds any original schedule. The remaining suffix uses the same single-word visibility model with no bound on delays or retries. Fairness requires service for continuously enabled classes, including publication. Under that assumption and without a live kill, all such runs eventually stabilize at the policy's terminal status. No physical time bound follows.

## pthreads and memory ordering

The [join protocol](drain/README.md) separately models create, increment, wake, return, join, release and exit. It proves termination, accounting, an upstream explanation and a matching exit status for every fair run. There are explicit witnesses for success, mapping refusal and all partial creation refusals. `ManySystem.agree` matches that status to every surviving fair raw run under the same resource outcome. Their cleanup ledgers intentionally differ.

The [C harness](pthread/README.md) exercises actual pthread_create and pthread_join. It checks worker identities, exactly one copy of each old value, final count, cleanup, blocking and mismatched waits, partial launches and injected kernel errors. Testing this program does not give its binary a compiler certificate. The abstract model assumes progress and successful cleanup. It omits libc internals, stack/TLS allocation, cancellation, detachment, mutexes, condition variables and general pthread programs.

[The GX10 herd7 replay](herd/README.md) separately runs 54 litmus tests against each of the pinned Arm N.a application model and sequential consistency. Eighteen classifications differ. The AnTT proof covers one aligned 32-bit application word with distinct RMW writers. It assumes a valid rank assignment, schedule and graph projection. It does not mechanize the full CAT language, prove the projection of every Arm/Linux execution, or derive eventual visibility from hardware. Cross-location dependencies, mixed-size aliasing, devices and page-table effects remain open.

## Reproduce

Run from `.work/src` on little-endian Linux/AArch64, 4 KiB pages, FEAT_LSE, GNU binutils, GCC, strace, Python 3 and the Rattle Rust toolchain. The native checker binaries live under the checkout's sibling target/release directory.

```sh
arm64/many/demo.sh 8
arm64/many/verify.sh
```

The matrix compares all bytes of 23 assembled files to the kernel's printed definitions and checks the types of the quantified compiler roots. The proof itself does not enumerate counts. Both kernels use native nat, char and string extensions. The integrated checker permits the two upstream classical axioms in the dependency cache and requires every requested theorem to report zero transitive axiom dependencies. Model semantics, correspondence to Linux and the hardware, and the implementations of the checkers and native extensions remain trust boundaries.

The verification runner includes disposable mutations, an independently pinned native test, and GCC sanitizer tests. On these hosts the GCC ThreadSanitizer probe failed during runtime initialization. A separate Clang 18 ThreadSanitizer run succeeded on both hosts. For the optional Clang run, set `RATTLE_CLANG_RESOURCE` to the Clang 18 resource directory containing `lib/linux/libclang_rt.tsan-aarch64.a` before starting `arm64/many/verify.sh`. You can also pass that directory directly to `arm64/many/clang-tsan.sh`. The [Ubuntu runtime package](https://ports.ubuntu.com/ubuntu-ports/pool/universe/l/llvm-toolchain-18/libclang-rt-18-dev_18.1.3-1ubuntu1_arm64.deb) was unpacked privately with SHA-256 `beeaeb2d07108677b2c1b6c4dd18501538e103d585f461cd736cd5f4fc6b98a8`. The [herd7 build and replay](herd/README.md) run separately from `verify.sh`. The runner checks the included herd evidence hashes offline.
