# Two-thread Rattle MIR

Run `python3 -Bu arm64/threads/mir/check.py` from `.work/src` after the [native build](../../README.md#build-the-native-tools). It uses the native AnTT binaries in the sibling `target/release`
directory, with overrides via `ANTT` and `ANTT_CORE`. It starts with an
empty cache, replays both kernels, checks the axiom dependencies of 18
results and tests four deliberately altered programs or witnesses in
temporary copies. The replay enables native natural numbers, characters and
strings.

## Program

`Program.antt` constructs the Rattle MIR functions directly. The program has
no statics, foreign code, command-line input or file I/O. The main function
asks for a 4096-byte mapping and starts a child with a raw pointer to that
mapping and a zero stack-size request. The child publishes the byte
parameter `k` using a release store to the shared 32-bit word and wakes
one waiter. The parent waits on zero, reads the word with acquire ordering
and retries until it reads `k`. Refused mapping and refused spawn return
1 and 2 respectively.

## Checked scope

* `Guarantee.adequate_at` uses separation logic. The aligned zero word comes
  from the first four bytes of the actual fresh mapping. The parent shares
  the atomic invariant with the child and keeps it across retries. The
  shared page stays live until process exit.
* `Verified.verified_at` proves upstream `IsVerified` for every `k < 256`.
  `Verified.same_at` identifies the program used by the separation proof
  with the typed, linked MIR. Every normal return is 1, 2 or `k`. There
  are no I/O calls, faults or user panics. For positive `k`,
  `Verified.never_zero` excludes returning the initial zero even after
  spurious wakeups. `Verified.safe_at` exposes the resulting upstream
  `IsSafe` fact to the compiler proof.
* The claim is partial. It does not require termination, joining the child,
  or the availability of system resources. Upstream resource aborts remain
  possible. The return-value clause alone does not distinguish the reason
  for each status.
* `Lib.antt` supplies concrete `MayEnd` runs with exact event traces for
  success and both refusal paths at 42, including child-first and
  spurious-wakeup schedules. `Refusal.antt` adds a scheduling choice for
  the existing `StepBy.spawn_fails` rule. No transition rule changes.
  The exported step terms also support replay at other payloads. The
  separate fair-execution bridge uses positive payloads 1 through 255.

These statements concern the specified MIR. Native instruction execution
and compiler refinement are separate obligations.
