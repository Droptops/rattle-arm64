# Many-writer pthread checks

This directory exercises the counted ARM64 protocol through Linux pthreads.
It also contains a separate AnTT model for accounting through cleanup.

## Native exercise

Run `python3 -Bu arm64/many/pthread/check.py` from `.work/src` on little-endian Linux/AArch64
with 4096-byte pages and FEAT_LSE. The runner needs GCC, objdump, strace
and the GCC sanitizer runtimes. It builds in a temporary directory,
uses at most four CPUs, and restricts syscall fault injection to its
own new test processes.

`writers.c` maps one zeroed anonymous page. Each worker performs an
acquire-release fetch-add of 1 on the shared 32-bit word, wakes one
private futex waiter and returns. The parent checks the word with an
acquire load and waits on zero. It joins every created worker before
unmapping the page, including after partial creation failure. It checks
the old values form a permutation of 0 through the created count minus
one, verifies worker identities, and compares the final count with the
number joined. A mapping refusal yields status 1 and a creation refusal
yields 2. Success yields 42.

The harness checks counts 1, 2, 3, 8, 32, 64 and 128. Its fixed test
storage supports up to 256 workers. The five schedules include free
execution, simultaneous release from a gate, staggered completion,
delayed publication, and publication forced between the zero load and
the kernel comparison. The last schedule must produce EAGAIN. The
runner checks the generated LDADDAL and LDAR instructions and requires
real blocking and mismatch observations across the test suite.

Refusal tests exercise failures before and after successful creation.
A separate system-call trace injects ENOMEM into the application's mmap
and EAGAIN into the third worker creation after two workers have
published. Trace checks distinguish the application futex by address
from pthreads' internal synchronization.

The test matrix runs under AddressSanitizer and UndefinedBehaviorSanitizer.
The runner probes ThreadSanitizer and reports an unavailable runtime if
its shadow-memory layout conflicts with an existing mapping. That
diagnostic supplies no race-sanitizer evidence.

## Abstract proof

Run `python3 -Bu arm64/many/pthread/proof.py` from `.work/src` with the [native AnTT tools](../../README.md#build-the-native-tools)
available in the sibling `target/release` directory or through `ANTT`
and `ANTT_CORE`. It replays both kernels with a fresh cache and tests
four intentionally broken claims in temporary copies.

For every request count below 2³², `ManyJoin.invariant` bounds the
number of joins, returns, wake calls, increments and created workers.
The increment uses explicit 32-bit modular arithmetic. The proof shows
that no reachable increment wraps. `ManyJoin.audit` proves equality of
all five counts on exit and exactly one occurrence of every expected
old value. `ManyJoin.can_finish` constructs a cleanup sequence from every
draining state. `full` and `declined` cover a positive request and any
possible refused prefix respectively. Two example histories exercise
competing additions and a late refusal.

The model assumes atomic transitions, successful wakes, normal worker
returns and successful joins. It counts interchangeable workers by
phase. It does not model individual pthread IDs, libc, C execution,
Linux scheduling or the underlying futex implementation. Its existence
proof for cleanup gives no wall-clock or scheduler guarantee. Native
tests check the C implementation separately. The counted ELF family in
the parent project uses raw clone and process exit without joining.
