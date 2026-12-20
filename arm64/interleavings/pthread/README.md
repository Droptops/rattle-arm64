# One glibc worker and one joiner under varying schedules

From `.work/src` after the [native build](../../README.md#build-the-native-tools), run `python3 -Bu arm64/interleavings/pthread/check.py`.
The script uses the sibling `target/release/{antt,antt-core}` or the
`ANTT` and `ANTT_CORE` environment variables. It needs a native AArch64
Linux machine with GCC, Python 3, binutils, strace with fault injection,
clone3 support and the pinned Ubuntu glibc. It operates on temporary
files and traces only its own probes.

## What the theorem says

`PthreadRace.checked clock env slot v a` constructs an execution ending
in a successful join, for every clock and opposing-memory history in
this model. `PthreadRace.delivered` proves the delivery property for
every execution from that initial state. The parent returns 0 with SP
restored and the TID marked consumed. The job cell contains v. A supplied
result slot contains the worker's return value a. With NULL the sentinel
is intact. These payloads are symbolic naturals, interpreted as 64-bit
words for the machine. The model has two threads and a single valid
join. It starts at a prepared creation frame with successful clone3.

- `Environment` supplies arbitrary values for the other thread's private
  cells before each instruction of the racing phases. An address journal
  checks every modeled store. The parent writes only parent cells up
  to its observation of zero. The worker writes only worker cells up to
  SYS_exit, including the publication slots. `disjoint` proves separation
  of those sets and the parent's exclusion from the kernel TID location.
- `Worker` executes the child trampoline, dispatch, callback return and
  exit path. `Parent` executes the parent creation tail, join entry,
  blocking path and retries. It permits either zero or the live TID at
  the initial validation load. Every subsequent LDAR is separately
  timed. A positive read leads to the actual shared WAIT_BITSET syscall
  with expected TID 12345 even when the in-memory TID has changed by
  syscall entry. On the first zero acquire the parent uses the worker's
  final memory for all worker-owned cells. It executes the remaining
  join, descriptor consumption and stack-cache release instructions.
- `Schedule.Clock` places the validation read, acquire, kernel comparison
  and reply on an increasing natural-number timeline. The worker clears
  by a finite tick. Ties mean the clear happens first. Clearing before
  the comparison forces EAGAIN. Otherwise a reply can be an interruption
  or a wake, including a spurious wake before the clear. A comparison
  that succeeds is assumed to complete eventually. Times for unused
  attempts can be padded indefinitely.
- `Schedule.Execution` uses timing inequalities and transitions computed
  by the interpreter. It makes no success or register-invariant assumptions.
  `Schedule.total` constructs a finite execution by progress in clock
  time, with no fixed retry limit. `Schedule.every` derives an audit of
  every wait and reply including arguments, write footprints, cancellation
  toggles and atomic events. `no_lost_wake` proves that a clear by the
  reply rules out another wait. `instance_at` supplies witnesses for
  every clear tick. `worker_first` also feeds the worker's whole terminal
  memory directly to the creator before its first post-clone step.
- Separate proofs cover ENOSYS caching, raw clone arguments and child
  trampoline, successful parent return, EAGAIN and ENOMEM cleanup and
  failed legacy clone. `Errors` checks synthetic ESRCH, EINVAL and
  EDEADLK branches. From any certified pending wait, ETIMEDOUT and
  EOVERFLOW without further interference return without consuming the
  TID, and EFAULT reaches a fatal function boundary. These alternatives
  are outside the ordinary success theorem.

## Evidence and boundaries

`project.py` builds a temporary `GlibcJoin` mount from
[the original libc project](../../general/libc/README.md), adds a
write-only journal to the CPU and exposes selected definitions. It
generates `PthreadRace` alongside that mount. The original extractor
pins the complete ELF, symbols and executable segment. The supplemental
fetch table uses the same SHA-256 check. There are 901 original and
143 additional selected AArch64 words including unused alternatives.
`Extra` extends the small decoder for the additional paths. The script
uses a fresh cache, checks both AnTT kernels with native naturals and
requires empty transitive axiom lists on all displayed roots. Four
instruction mutations and three model mutations must each fail at a
named declaration. Mutated instructions never run on hardware.

The native probe checks both result modes, a pre-cleared TID without
a futex wait, a blocking wait and 32 free races. A strace entry delay
lets the kernel itself return EAGAIN. Other cases inject replies for
spurious wake, EINTR, timeout, overflow, create refusal and cached
clone fallback. The trace must contain the expected syscall arguments
and retries. These observations corroborate API and syscall behavior.
They do not record all instruction interleavings. Timing-sensitive
checks fail if the intended race was missed.

This is a projection onto private-cell interference and the TID events.
It does not prove that arbitrary physical Arm or Linux executions refine
the projection. The clock assumes worker exit, publication visible on
acquire of zero, scheduler progress and finite syscall replies. It does
not address starvation, weak-memory visibility, actual cancellation,
concurrent joiners, multiple workers, contended libc locks, TLS
destructors, aliasing or arbitrary layouts. The original normalized
slot-memory model, LSE decoder, allocator and loader assumptions apply.
The creation prefix before 0x85dd0, user callback store and return,
formatted output, tunable lookup, freeres and OS effects are supplied
at explicit boundaries. The proof covers the selected pthread paths
independently of Rattle source compilation.
