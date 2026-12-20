# Fair completion of the abstract join protocol

Run `python3 -Bu arm64/many/drain/check.py` from `.work/src` after the [native build](../../README.md#build-the-native-tools) on
little-endian Linux/AArch64. It uses the native AnTT tools under the
checkout's sibling `target/release` directory, or `ANTT` and `ANTT_CORE`.
It builds in a fresh temporary cache and runs both kernels. It checks
that each of 12 named results has no transitive axiom dependencies.
The kernels use the native natural number, character and string
extensions. Five broken variants are checked in disposable copies.

## What is proved

`ManyDrain.Link.total` applies to any request count from 1 to 2³²−1,
a `Progress.Run` starting at boot, and `Progress.Fair`. It derives a
time after which the process is stopped, a stable terminal state, a
`ManyJoinLink.Refinement` including an actual upstream MIR `MayEnd`,
a `MayShow` for every snapshot and an upstream `Explanation` for the
whole behavior. The caller supplies neither the exit nor a timeline.

* `Machine` distinguishes mapping, successful and refused creates,
  nonzero observation, atomic increment, wake, return, join, page
  release and exit. Workers may run between create calls and while
  the parent is cleaning up after a failed create. After a refusal
  every worker already created must still complete and be joined.
* Every step may pause instead. Fairness requires that from every
  time there is a later or equal time when either no action is enabled
  or some action actually completes. It imposes no deadline or order
  on individual workers. The proof shows that every nonterminal state
  has an enabled action, and each action strictly lowers a natural
  number initially equal to 5n + 4. This bounds completed actions,
  while allowing arbitrarily many finite pauses.
* `View.snapshot` reads only the current state. It counts one request
  for the 4 KiB mapping, one for each create attempt (including a
  refusal), applicable refusal counts, and one unmapping once the page
  is released. The initial state has an empty ledger. There is no
  external I/O. `Link` derives the release time and the observation
  timeline from the run and proves equality at every time, including
  pauses after page release and before exit.
* `Witness` replays every finite `ManyJoin.Exit` as a fair run. It
  constructs instances for mapping failure (1), refusal after each
  possible successful prefix (2), and full success (42). This checks
  that all these classes of runs exist.

## Boundary

This is an application-level machine. It uses the interchangeable
worker counts of [ManyJoin](../pthread/README.md), atomic transitions,
normal worker returns, successful wakes, joins and cleanup. Blocking,
retries, zero reads and other delays between completed actions are
pauses. Fairness excludes an infinite stall, including permanent
blocking or starvation after other workers have finished.

The upstream explanation concerns the observable status, trace and
resource ledger. It may use a different internal schedule. The source
can return before other workers have finished. Its resource accounting
allows the additional unmap once a spawn has been attempted, as proved
by `ManyJoinLink.Unmap.lift`. The proof gives no correspondence of
individual pthread IDs or private memory states. It does not establish
that C, libc, futexes or a Linux scheduler implement the abstract steps
or fairness premise. Library-internal allocations and the separate
raw-clone ELF family are outside this model.
