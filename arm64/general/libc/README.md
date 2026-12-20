# Checking the installed glibc pthread path on AArch64

From `.work/src` after the [native build](../../README.md#build-the-native-tools), run `python3 -Bu arm64/general/libc/check.py`.
The replay needs the native AnTT binaries in the sibling `target/release`
directory (or `ANTT` and `ANTT_CORE`), Python, GCC, binutils, strace
and the pinned Ubuntu ARM64 glibc. The native probe expects the Spark's
4 KiB page size, default 8 MiB pthread stack, rseq, LSE and clone3. It
only traces processes it launches. The test suite creates temporary
directories for all generated source, caches and native artifacts.

## Which bytes are checked

`extract.py` checks the installed `/usr/lib/aarch64-linux-gnu/libc.so.6`
against Ubuntu's `libc6:arm64 2.39-0ubuntu8.13` image.

- SHA-256 `6eed7e5389a9d692988c624d153b1b963a3d4a8759985b0d6db215c7514f7c4e`
- ELF build ID `bdc1d7ba27eca48615c2a0dd25de151c9cdd1ef0`
- Dynamic symbols `pthread_join@@GLIBC_2.34` at 0x86ff0 and
  `pthread_create@@GLIBC_2.34` at 0x85940
- The thread debugging table confirms descriptor offsets of 208 for
  the TID and 1080 for the start function. The matching debug package
  on the Spark supplies private helper names and addresses. If the
  debug file is absent, private offsets rely on the complete DSO hash.

The extractor validates ELF64 little-endian AArch64, the executable
PT_LOAD mapping, symbols and selected ranges. It creates `Image.antt`
in the temporary project using 901 words of actual executable data.
AnTT builds each word from the four bytes in little-endian order and
fetches by byte PC. Some of these words are alternate paths and padding.
The executed paths form a subset. No libc byte array is checked into the
project. To mount this library from another proof, call
`extract.generate_project(destination)` and mount the destination as
`GlibcJoin`.

`check.py` elaborates the generated project from a fresh cache, runs the
new and proved kernels over that cache, and checks transitive axiom
reports for 25 named results. Both kernels use the native natural number
extension. The seven negative controls mutate only private copies of
the bytes. The tests require rejection in the intended proofs for
removing acquire semantics, changing the futex number, omitting unlock,
losing CLONE_CHILD_CLEARTID, dropping the result store, changing the
rseq number and using exit_group in the child.

## Proofs and scope

`Machine.antt` defines a small-step interpreter for the AArch64 forms
used here. It tracks register values, PC, NZCV predicates used by this
path, SP, TP, memory slots, syscall and external-code boundaries, and a
log of atomic accesses and barriers. Calls push through ordinary register
and stack instructions. An SVC leaves the PC at the following instruction.
An unmapped fetch stops at the target. The theorems check the expected
stop and PC, including helper destinations and return sites.

- `Loop.fast` and `Loop.discarded` execute the already-exited case from
  the public join symbol to the caller, with and without a result slot.
- `Loop.entered` reaches Linux syscall 98 with address `pd + 208`,
  operation 265 (shared WAIT_BITSET with CLOCK_REALTIME), the observed
  TID, no timeout and bitset 0xffffffff. `Loop.retrying` proves another
  acquire and wait for each modeled reply while the TID stays nonzero.
  `Loop.repeated` inducts over an arbitrary finite list of such replies.
  `Loop.returns` proves the path after the clear, including an acquire
  of zero, cleanup pop, marking the TID consumed, optional result copy,
  stack-cache transfer under the lock, five barriers, release, stack
  canary check, callee-saved registers and zero return. The ordinary
  entry-to-return join paths decode all called libc helpers.
- `Create.request` starts inside pthread_create at 0x85dd0 with the
  stack, descriptor and attributes prepared. It follows create_thread,
  __clone_internal, __clone3_internal and __clone3 to syscall 435 and
  checks all eleven clone_args fields. The parent resumes through signal
  mask restoration and the return from pthread_create. The child gets
  its stack and TP from the request. `Create.child_run` checks the
  trampoline, rseq, robust list, signal masking, user dispatch, result
  publication, exiting flag, thread count decrement and exit syscall.
  `Create.layout` checks the stack discard arguments.
- `Shared.joins` uses one schedule. The parent reaches its first wait
  before the worker runs. The child sees the parent's memory, and the
  waiting parent receives the child's memory at the exit trap. A proof
  tracks the published result across any finite retries. The last kernel
  step clears only the TID cell and supplies the last syscall result.
- `GlibcJoin.job` instantiates a callback that stores a value to
  `Join.dest - 8` and returns NULL, with job pointer `Join.dest - 32`.
  The proof derives a normal return from pthread_join with a NULL
  output pointer and preservation of that separate application cell.
  The callback store is an explicit interface assumption in this library.

## Assumptions

These are executable proofs for one concrete normalized layout. Libc
uses base zero, the chosen child TID is 12345, and the stack mapping is
0x810000 bytes including its guard. Worker arguments and results are
symbolic, interpreted as machine words for hardware use. Memory is a
map of non-overlapping scalar slots at the addresses used here. There
is no proof of arbitrary relocation, aliasing, memory protection, byte
overlap, weak-memory ordering or correspondence of the interpreter with
a complete Arm specification. The decoder implements only the forms
needed for these pinned bytes. It assumes zero saved FP registers at
_setjmp. The extractor, decoding rules and environment are trusted.

The creation prefix up to 0x85dd0, allocation, dynamic loading and the
application code between APIs are outside the execution. The worker
models three non-user helpers by explicit returns. It skips private
formatting effects of __snprintf, supplies the disabled VMA naming
tunable via __tunable_get_val, and assumes __libc_thread_freeres returns
without relevant memory changes. The path has no user TLS destructors,
cancellation, competing joiners, lock contention, cache eviction,
clone fallback or failed setup calls.

The proofs assume Linux clone, TLS, syscall replies and clear-child-TID
effects. They do not derive Linux scheduling, eventual exit, kernel
correctness or a guarantee for every interleaving. Replies 0, -EINTR
and -EAGAIN are permitted as an overapproximation. Some combinations
need not be possible on a real kernel. The loop theorem requires a finite
number of retries before the clear.

`probe.c` separately checks real dynamically resolved symbol addresses,
a returned pointer and a NULL join slot, and a worker-written application
value. The harness compares the traced clone, rseq, robust-list, futex,
stack-discard and worker-exit arguments with the selected layout relative
to the actual TCB. The trace corroborates the syscall and API observations. It does not
record the internal instruction stream.
