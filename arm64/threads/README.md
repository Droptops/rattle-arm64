# Threaded Rattle on ARM64 Linux

DGX Spark · December 18, 2026 · [Rattle base 3237c14](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56)

Both AnTT kernels checked **one quantified ARM64 compiler theorem for 255 two-thread Rattle MIR programs and four ways of emitting each one**. All 1,020 executable images ran natively and returned the expected byte. The program is a single producer handing a nonzero value to one consumer through one aligned 32-bit flag. The proof covers unbounded retries and delays, including interrupted waits, late visibility and both resource failures.

The certificate applies to this family of closed MIR programs. The existing general `rattle-linux` frontend and pthread runtime remain experimental. The proof does not establish correctness for arbitrary threaded Rattle source, multiple writers or the complete ARM memory model.

## Run the native examples

[Build the native tools](../README.md#build-the-native-tools) and run these commands from `.work/src` on AArch64 Linux with FEAT_LSE and 4 KiB pages.

```bash
arm64/threads/demo.sh
arm64/threads/demo.sh 99
```

The demo assembles, checks both kernels with a fresh cache and runs four sealed 340-byte ELF images. The default value is 42. Use 1 through 255. Zero means the flag is still clear. The wrapper reports the child program's exit code and returns zero when all checks pass.

```bash
python3 -Bu arm64/threads/check.py --all --run
arm64/threads/verify.sh
```

The first command regenerates the universal theorem and executes every checked image. The second also runs independent assembly, tracing, instruction tests and deliberate mutations. Use `--save NEW_DIRECTORY` with the certificate command to preserve the generated AnTT project, binaries, cache, kernel listing and receipts. The complete project takes about 3.4 GiB. Without that flag the temporary project is removed automatically.

## What the compiler theorem says

```text
ThreadImages.Universal.compiled
  (k : ℕ) → 1 ≤ k → k ≤ 255 → (op : A64Threads.Emitter.Op)
  → A64Threads.Certificate.IsCompiledFrom k (A64Threads.Emitter.emit op k)
```

- `mir/src/Program.antt` constructs the two Rattle functions. The parent requests one 4 KiB page, starts one child, waits on zero and reloads until it observes k. The child uses a release store and wakes one waiter. The upstream separation-logic proof establishes partial correctness, typing and safety. Its return contract allows 1, 2 or k. The behavior ledger distinguishes outcomes even if k itself is 1 or 2.
- `isa/src/Binding.antt` and `ThreadImages.Universal.linked` put upstream `IsVerified`, safety and the ARM64 `IsCompiledFrom` result together on exactly the same linked crate and main function. The ARM64 contract uses `arm64/proof/src/Backend.antt`, the platform abstraction of the Linux executable contract. Upstream's original machine-specific theorem is tied to x86.
- `isa/src/Emitter.antt` defines all 41 instruction words and uses the port's pure ELF encoder. The proof checks each literal file against that emitter, parses the file through the separate loader and checks the initial state. It establishes Linux target and call table, main signature, loadability, code and stack permissions and the local-space obligation.
- `isa/src/Certificate.antt` supplies all seven execution obligations. These cover defined execution, instruction support, access rights, waiting for resource returns, descriptor history, explanation of every observed prefix and permission for every surviving fair run. The observations are process status, descriptor trace and resource ledger. The proof allows different internal steps at MIR and machine level.
- `ThreadImages.Universal.ready` exhibits a valid host and startup, a fair repeating schedule and concrete policies realizing each possible outcome. `ThreadImages.Universal.every_fair_run` establishes eventual stable terminal observations on **every** fair, unkilled modeled run. External kill freezes a prefix. No time limit or maximum retry count enters the proof.

| Linux outcome | Process exit | Ledger |
| --- | --- | --- |
| Mapping refused | 1 | One refused mapping, no clone |
| Thread creation refused | 2 | One successful mapping, one refused clone |
| Both succeed | k | One mapping and one clone |

## Atomics and futexes

The ARM64 parent uses `LDAR`. It can return immediately on a nonzero load or call `FUTEX_WAIT_PRIVATE` on zero and loop. The child publishes at instruction 33, then issues `FUTEX_WAKE_PRIVATE` with count one and exits. The parent may finish the process via `exit_group` before the child retires. There is no join or second worker.

| Image | Instruction | Effect with initial word 0 and W0 equal to 0 |
| --- | --- | --- |
| store | STLR | Store k |
| flag | LDADDAL | Add k and return the old zero |
| swap | SWPAL | Exchange k for the old zero |
| cas | CASAL | Compare against zero and store k on a match |

The invariant checks the old word and expected register before every reachable publication. The four lowerings work for this protocol because a single writer sees the original zero. They generally differ when the word already holds a value. The independent instruction probes include CAS mismatches and addition wraparound. No claim is made about a contended compare-and-swap loop.

The model compares and enqueues a waiter atomically against the current word. Mismatch returns immediately. An interrupt can unblock a waiter. A wake unblocks it without forcing the parent's next load to see the new word. A separate publication step advances the parent's view. The scheduler can run either thread, delay publication, stutter, interrupt, or kill. Weak fairness requires service for continuously runnable threads and for an outstanding publication. It does not assume the result or a successful wake.

`graph.py` proposes reachable states and a progress measure. AnTT checks each successor against the independent instruction semantics, each state against its observation and permissions, and each step against the progress argument. Every image has 368 success states, 14 mapping-refusal states and 23 clone-refusal states. Six actions per row give 2,478,600 successor obligations over all images. This finite invariant covers unbounded schedules.

## Assumptions and evidence

The target is little-endian Linux AArch64 with 4 KiB pages and FEAT_LSE. The model uses the static ELF layout, a nonzero fresh low 48-bit page disjoint from code and stack, Linux register preservation and normal raw syscall behavior. The two stackless threads share a mapping through raw clone. They use no TLS, signal handlers, user stack, file I/O or external writer. The model assumes atomic private wait comparison, reliable wake for a valid waiter, synchronous resource responses and a working group exit. It abstracts addresses, positive TIDs and errors, and tracks one location with a lagging reader view. It does not derive those rules from Linux kernel source or an architectural weak-memory specification.

Both kernels checked 624,678 items in the complete run. The harness permits the library declarations of choice and excluded middle, enables native natural numbers, characters and strings, and requires zero transitive axiom dependencies for every reported theorem. The assembly and graph generators are checked against the formal definitions. Kernel implementations, their native extensions and correspondence of the modeled platform to hardware are still trust assumptions.

The driver reads the file definitions printed by the kernel, compares all bytes with the assembled images, checks their identities again and executes sealed file descriptors. A second assembly and run checks matching hashes. Additional traced launches distinguish actual allocation and clone success at values 1 and 2. For payload 42, each variant is tested with a blocked parent, a compare mismatch and a case that skips the wait. Per-process fault injection tests both refusals. Hardware probes check instruction results and page contents separately from concurrency.

## Replay requirements

Use the pinned Rust toolchain, Python 3.10+, GCC, binutils, Git and strace. The native checks trace child processes and apply fault injection only to those children.

The build generates the mounts and places native AnTT binaries in `../target/release`. Replay uses these binaries and fresh proof caches. No GPU or system-wide failure injection is needed.
