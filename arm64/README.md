# Rattle on ARM64 Linux

The port runs on a native AArch64 Linux CPU. Native AnTT evaluates the reference frontend. A Python backend emits AArch64 assembly, and the GNU assembler and linker produce Linux executables. This path uses no x86 emulation, remote model or GPU.

Choose the [scalar certificates](VERIFICATION.md) for a proof about an exact executable, the [Linux examples](linux/README.md) for the experimental runtime, or the [interleaving proofs](interleavings/README.md) for the concurrent counter. Each has a different proof boundary. General verified compilation for ARM64 remains open.

## Build the native tools

Start in the root of this standalone repository on AArch64 Linux with 4 KiB pages. Install Git, rsync, rustup, Python 3.12, a native C compiler, GNU binutils, Bash and standard Linux tools. Use trusted inputs and a filesystem where you can execute temporary binaries.

```bash
./prepare.sh
cd .work/src
arm64/build.sh
```

The preparation step places the ARM64 sources beside the pinned upstream Rattle sources and applies the two reference frontend changes. The build generates the mounts, downloads the pinned Rust toolchain and locked Cargo dependencies as needed, and builds `antt` and `antt-core` in `../target/release`. It checks that both are AArch64 executables. Upstream's full multistage bootstrap separately targets x86-64.

You can also use `./run.sh build` from the repository root. Run the remaining examples from `.work/src`, where the relative library paths resolve. Edit the standalone repository’s `arm64/` directory. Preparation refreshes its copy under `.work/src` and replaces any changes made there.

## Run the scalar examples

```bash
arm64/demo.sh
arm64/cert-demo.sh euclid
```

The first command compiles four contract-free programs in a temporary directory and checks their exit codes. This experimental driver gives no correctness guarantee. The second command checks the contract and the exact ELF for a separate Euclid example, then runs the verified bytes. Expect 21.

| Program | What it exercises | Result |
| --- | --- | ---: |
| answer.rt | 6 × 7 compiled to a multiply instruction | 42 |
| larger.rt | A function call and conditional on 23 and 42 | 42 |
| triangular.rt | A loop that adds 1 through 10 | 55 |
| euclid.rt | Greatest common divisor of 252 and 105 | 21 |

Rattle is a Rust-like systems language. It lets you write a contract stating what a function must do. In the full toolchain, AnTT checks proofs that the implementation satisfies those claims. Use only trusted, contract-free examples with `rattle-arm64`. The reference frontend deliberately leaves out verification. This driver requires explicit experimental mode and rejects common contract syntax.

## Compile a program

Run in Bash from `.work/src`. The examples return a byte through the process exit code, so 42 is the expected result of the first program. Use a new output name each time.

```bash
out=$(mktemp -d)
arm64/rattle-arm64 --experimental arm64/examples/answer.rt -o "$out/answer"
file "$out/answer"
result=0
"$out/answer" || result=$?
echo "$result"
arm64/rattle-arm64 --experimental arm64/examples/euclid.rt --emit mir -o "$out/gcd.mir"
arm64/rattle-arm64 --experimental arm64/examples/euclid.rt --emit asm -o "$out/gcd.s"
```

The `mir` output is the bridge's scalar serialization of Rattle MIR. Its format is internal to this prototype. Use `objdump -d` on an executable to inspect the assembled machine code.

## How the experimental scalar driver works

1. The repository's pinned Rust nightly builds the upstream AnTT command and core checker with the release profile's overflow checks on.
2. Native AnTT evaluates Anthropic's [reference frontend](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/reference/README.md) on source bytes. Two small hooks in `Program/Linking.antt` and `Program/Crates.antt` pass a target into layout checking. Existing callers keep x86-64 as their default.
3. `arm64/frontend/src/Lib.antt` defines a little-endian 64-bit target for 4 KiB pages, supplies an empty core crate and exports a limited set of typed MIR operations. No standard library is linked.
4. The Python backend generates AArch64 assembly directly. The native GNU assembler and linker create the ELF executable. Startup uses Linux exit. The driver checks the AnTT binary and output ELF architecture. It refuses to overwrite files.

Supported examples use `fn main() -> u8`, unit, Boolean values, unsigned 8/16/32-bit integers, locals, direct calls with up to eight scalar arguments, branches and loops. Only plain ASCII source up to 16 KiB is accepted. The backend checks scalar arithmetic and traps at run time on invalid shifts, division by zero, overflow, invalid narrowing and uninitialized reads. These guards do not establish program safety. Unsupported MIR is rejected. Treat the frontend as a research tool for trusted inputs. It does not check borrow rules, ownership or every form of invalid source. No general pointer support, heap, threads, IO library, SIMD, self-hosting or optimizing Arm backend is implemented.

## What the layout proofs cover

The original layout proofs show equality of integer layouts, Boolean layouts and scalar type resolution between the declared Arm profile and the upstream x86-64 profile. This matters because upstream still refers to x86-64 when resolving some constants and tags. The proofs concern definitions in the model. They establish neither the correctness of the profile against hardware nor the correctness of the Python backend, assembly, executable or source program.

The checks use a fresh cache and both upstream kernels with the native natural-number, character and string extensions. Anthropic only vouches for its checker on [x86-64 Linux with overflow checks](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/antt/docs/overview.md). The original [backend theorem](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/refinement/README.md) does not transfer to Arm.

## Recheck the scalar driver

Run `arm64/verify.sh` from `.work/src` after the native build. This runs the upstream stress tests, layout checks, reference frontend check and native scalar tests. See [the certificate checks](VERIFICATION.md#reproduce-the-results) for the separate per-image proof suite.

The original tests ran on a DGX Spark with Ubuntu 24.04.5, Linux 7.0.0-1027-nvidia and 4 KiB pages.

## Test results on December 18, 2026

- Both AnTT kernels rechecked 224 modules comprising 11,514 items. Changing the integer alignment from 16 to 8 caused the compatibility proof to fail as expected. Both kernels accepted the valid composition proof and rejected the incorrect one.
- An uncached check of the full reference frontend admitted 1,274 declarations in 91 modules. The three upstream tests covering nesting depth and concurrent reads during appends passed.
- 23 native executable cases passed, including 8 expected traps. Seven invalid or unsupported sources were rejected.
- The compiled maximum and greatest-common-divisor functions agreed with independent C reference implementations for all 65,536 unsigned byte pairs each. Each harness first confirmed that rebuilding the assembly gave the same ELF bytes before adapting the entry symbol for C.
