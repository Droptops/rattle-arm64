# ARM64 Linux MIR proofs

After the [native build](../../README.md#build-the-native-tools), run the following command from `.work/src`.

```sh
python3 -Bu arm64/linux/proof/check.py
```

This requires the generated upstream call table, the checkout's mounted dependencies,
and the native AnTT tools. Set `ANTT` and `ANTT_CORE` to override their locations.
The harness starts with an empty cache and stages the Linux host and the
`Close.antt` application in a temporary directory. It replays the combined
cache with both kernels, requiring each of 29 named results to report no
axiom dependencies. The checks enable native natural number, character and
string operations.

The proofs use `RattleArmLinux.arm64` and upstream logical `linux_calls`.
Mapping, threads and system calls are enabled. Thread locals are disabled.

| Module | What the kernel checks |
| --- | --- |
| `Memory` | Upstream `IsVerified` for a one-byte mapping, store, remap to two bytes and read. Remap refusal preserves the original byte. Initial refusal can abort with heap overflow. A normal return must be 7. |
| `Heap` | `IsVerified` and `IsSafe` for a one-byte mapping kept until exit. The postcondition allows 1 or 7. Separate executions show 1 with a refusal event and 7 with an empty trace. |
| `Calls` | `IsVerified` under an unconfined total contract for `exit_group`. A concrete run requests exit with 1. A separate typed MIR example reads byte 65 from fd 0, writes it to fd 1, unmaps and returns 7 in one execution. |
| `Threads` | Two typed schedules for a parent and child using a sequentially consistent atomic increment, wait, wake and load. Both admit return 42. Two well-typed variants refute termination without a wake and safety with a racing plain store. |
| `Counter` | Upstream `IsAdequate` for the two-thread compare-exchange counter. A normal return is 2. |
| `Joining` | `IsAdequate` for the one- and two-child handle programs linked with the paging and spinning crates. Normal status is 0 or 1. |
| `Copy` and `Close.antt` | `IsAdequate` for upstream cat, instantiated with the derived read/write signatures. Output stays a prefix of input. Status 0 requires EOF and complete copying, and status 1 requires an I/O error. A witness copies one byte and reaches EOF. |

`IsVerified` combines whole-program typing, loading and correctness for
the indicated claim. Total claims carry upstream resource and fairness
conditions. `IsAdequate` is the contracts library's execution guarantee.
`MayEnd` witnesses a possible run. Each result concerns its specific MIR
program. The tests use the upstream executable MIR interpreter and its
soundness theorem for concrete runs. They do not establish native code
generation, the C runtime, the kernel syscall ABI or arbitrary programs.
