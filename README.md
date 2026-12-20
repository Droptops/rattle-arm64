# Rattle on ARM64 Linux

Compile small Rattle programs directly on a DGX Spark or ASUS GX10. Native
AnTT runs the Rattle reference frontend. The ARM64 backend emits AArch64
assembly, and GNU binutils builds a Linux executable. Both the tools and the
resulting programs run on the ARM CPU without x86 emulation or a GPU.

This independent research port uses [Anthropic's Rattle at 3237c14](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56).
It supports a subset of the language and specific verification results.
**Use trusted inputs only.** The upstream x86-64 bootstrap and its correctness
guarantees do not carry over automatically.

## Run the examples

Use native AArch64 Linux with 4 KiB pages, Bash, Git, rsync, Python 3.12,
rustup, GCC, GNU binutils, make, file and standard GNU utilities. The tested
system ran Ubuntu 24.04. Use a filesystem that permits execution of temporary
files. The first build downloads the pinned upstream source, Rust nightly
and locked Cargo dependencies.

```bash
git clone https://github.com/Droptops/rattle-arm64.git
cd rattle-arm64
./run.sh build
./run.sh demo
./run.sh cert euclid
```

The demo compiles four scalar programs and checks their exit codes. The
certificate command separately checks the [Euclid contract](arm64/claims/euclid.rt)
and the exact executable with both AnTT kernels before running it. The
greatest common divisor of 252 and 105 is **21**.

| Scalar demo | Operation | Expected exit |
| --- | --- | ---: |
| [answer](arm64/examples/answer.rt) | Multiply 6 by 7 | 42 |
| [larger](arm64/examples/larger.rt) | Compare 23 and 42 | 42 |
| [triangular](arm64/examples/triangular.rt) | Sum 1 through 10 | 55 |
| [euclid](arm64/examples/euclid.rt) | Compute a greatest common divisor | 21 |

## What the checks cover

| Command from this directory | Scope |
| --- | --- |
| `./run.sh verify` | [Frontend, layout and native execution tests](arm64/README.md), including invalid inputs and C comparisons. |
| `./run.sh cert euclid` | [Per-image scalar proof](arm64/VERIFICATION.md) for a single thread, no input and Linux exit. |
| `./run.sh interleavings` | [Four v8 suites](arm64/interleavings/README.md) for the worker counter, projected Arm executions, MIR refinement and selected pthread paths. |
| `python3 -B scripts/audit.py` | [Recorded Spark and GX10 results](evidence/README.md). Runs offline on any CPU without rechecking proofs. |

The [counter theorem](arm64/interleavings/flow/README.md) covers one program
family for positive 32-bit worker counts under explicit memory and progress
assumptions. The [1,014 captured executions](arm64/interleavings/arm/README.md)
and [glibc probes](arm64/interleavings/pthread/README.md) answer separate
questions. General verified compilation of arbitrary multithreaded programs
and full Arm memory-model coverage remain open.

The pthread suite needs child tracing, strace fault injection, clone3 and the
exact AArch64 glibc image identified in the [Spark record](evidence/DGX-Spark.txt).
On other builds, run the independent suites from `.work/src` after building.

```bash
cd .work/src
python3 -Bu arm64/interleavings/flow/check.py
python3 -Bu arm64/interleavings/arm/check.py
python3 -Bu arm64/interleavings/mir/check.py
```

## Source layout

Edit [arm64/](arm64/README.md) in this repository. [prepare.sh](prepare.sh)
fetches the pinned upstream commit into `.work/src`, applies a
[two-file patch](patches/reference-target.patch) to pass the target to
reference layout checks, then synchronizes the port into that checkout.
Existing callers still default to x86-64. Native commands refresh the
generated copy, so edits under `.work/src/arm64` will be overwritten.
The build keeps the tools in `.work/target/release`. Set `JOBS=2` before
`./run.sh build` to limit Cargo parallelism.

The [Linux examples](arm64/linux/README.md), [two-thread proofs](arm64/threads/README.md),
[multiple workers](arm64/many/README.md) and [general refinement rules](arm64/general/README.md)
have their own guides. Commands in those guides use the prepared tree.

## Attribution

Rattle and AnTT are upstream work by Anthropic PBC. This repository adds
the ARM64 backend, platform models, tests and replay tools. It distributes
the port and reference frontend changes under [Apache 2.0](LICENSE).
See [NOTICE](NOTICE) and the [upstream notices](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/NOTICE).
