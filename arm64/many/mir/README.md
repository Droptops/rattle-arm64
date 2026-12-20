# Any number of writers in Rattle MIR

Run `python3 -Bu arm64/many/mir/check.py` from `.work/src` on AArch64 Linux with the
[native AnTT tools](../../README.md#build-the-native-tools) in the sibling `target/release` directory, or set
`ANTT` and `ANTT_CORE`. The script uses a temporary cache, checks 22
named results for axiom dependencies with both kernels, then verifies
that six altered claims or programs fail. It uses the native extensions
for naturals, characters and strings.

## Program and contract

`Program.program_at n` constructs a closed, hand-written MIR program.
The parent asks for one 4096-byte page and attempts to spawn exactly
`n` workers unless the map or a prior spawn fails. The number of spawn
statements is a compile-time natural. Each worker stores 42 to the same
atomic 32-bit word, wakes one waiter and returns. The parent waits on
zero, reads with acquire ordering, and retries until it sees 42.
Mapping failure returns 1. Any refused spawn returns 2 immediately.

`Guarantee.adequate_at` proves the separation-logic specification by
induction. Every spawn gets the persistent atomic invariant for the
same aligned word and the parent keeps its copy. The remaining locals
and the thread obligations are preserved. The shared mapping lives
until process exit.

`Verified.verified_at n` and `Verified.safe_at n` hold for every natural
number of workers, including zero. Normal returns are limited to
1, 2 and 42. No I/O, memory fault or user panic is permitted. The
claim allows resource aborts, has no termination requirement and does
not require joining children. With zero workers the parent can wait
indefinitely on a successful mapping.

## Actual executions

`Spawns.build n i rest` proves a sequence of upstream machine steps
from main's start to the state after any `i` successful spawn attempts
when `n = i + rest`. The proof explicitly tracks the shared history
and each worker's initial view. The unbounded induction applies to
the spawn prefix. Fixed-length execution scripts cover initialization
and the final request or worker action.

* `map_refusal n` returns 1 with a single refused 4096-byte map.
* `spawn_refusal n i` returns 2 with a single refused zero-size spawn
  after any number `i < n` of successful spawns.
* `success n` requires a positive count. One worker writes and wakes
  the parent, and the program returns 42 with no external events.
* Two-worker schedules additionally cover a spurious wakeup, both
  workers writing before a wake, and a worker publishing before a
  later spawn refusal.

The upstream operation rules are unchanged. `Refusal` chooses the
existing spawn failure rule when the script requests it. The partial
contract alone does not associate an exit status with its cause.
The executable and its event accounting are checked separately.
