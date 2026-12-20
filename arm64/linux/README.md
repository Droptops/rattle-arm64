# Native Rattle on the DGX Spark

December 18, 2026 · Linux AArch64 · Rattle base [3237c14](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56)

This is a local research port. It can compile and run Rattle programs that allocate memory, start native threads, synchronize and call Linux. **Full verified Linux parity remains open.** The strongest new result connects one exact ARM64 ELF with a fallible mapping to a closed Rattle MIR program. General threaded binaries use a trusted runtime.

## Run the native examples

[Build the native tools](../README.md#build-the-native-tools), check the [runtime prerequisites](#reproduction), then run these commands from `.work/src`.

```bash
arm64/linux/demo.sh
arm64/linux/demo.sh pipe
arm64/linux/demo.sh copy
arm64/linux/demo.sh heap
arm64/cert-demo.sh euclid
```

The default demo allocates and grows a buffer. Two workers each increment the same atomic word 21 times. They report their Linux thread IDs through per-thread storage. The parent joins them, checks their IDs and writes `42` to stdout. The demo wrapper checks both the bytes and the exit code. It exits zero on a passing test.

| Demo | What to expect | Evidence |
| --- | --- | --- |
| `spark` | 42 and exit 42 | Rattle source, reference frontend, native assembly, C runtime |
| `pipe` | Exit 42 | A worker sends one byte through a Linux pipe |
| `futex` | Exit 42 | Atomic store and wake, consumer checks the flag in a loop |
| `pages` | Exit 7 | Remap from one logical byte to two, preserve contents |
| `copy` | Copies the input message | 64 KiB heap buffer, worker, partial writes and interrupted I/O |
| `heap` | Both kernels pass, then exit 7 and exit 1 | Exact closed MIR-to-ELF proof and native tests with a real allocation and an injected refusal |
| `arm64/cert-demo.sh euclid` | Euclid returns 21 | Original v3 scalar certificate path |

## What the heap certificate establishes

The input is the specific Rattle MIR in `arm64/linux/proof/src/Heap.antt`. It checks the return contract with upstream `IsVerified` and establishes `IsSafe`. A successful mapping stores byte 7, reads it back and returns it. Refusal returns 1. The allocation stays live until exit.

The machine code in `heap/map.s` is a hand-written lowering. The certificate checks a 244-byte ELF, including the parsed header and 17 instruction words. `HeapImage.compiled` has type `HeapArm.Certificate.IsCompiledFrom HeapImage.file`. It instantiates the shared platform-independent Linux contract from v3. It does not apply the upstream x86 decoder or establish a theorem for the general code generator.

- The model represents the PC by instruction index, tracks defined register values and permits a single byte access at the returned base. A grant must be page-aligned, nonzero, below the 48-bit address limit, and disjoint from the executable and stack. The returned word's sign bit separates a fresh address from every Linux error in the range −4095 through −1. The instruction model then tracks the successful pointer symbolically.
- The ARM model assumes synchronous anonymous private Linux mapping and valid loader behavior. It admits all modeled grants, refusals, scheduler delays and externally stopped prefixes. It checks instruction support, access rights, use only after mapping, descriptor history, prefix explanations and all surviving fair runs. The ledger accounts for a 4 KiB request and its possible refusal.
- The replay checks both `new` and `proved` kernels from a fresh cache. Native nat, char and string extensions are enabled. The imported library contains choice and excluded middle, so the harness permits their declarations and requires **zero transitive axiom dependencies** for all reported roots. It does not prove that physical hardware or Linux implements the small model.
- The harness changes executable permissions, the syscall number, the branch displacement and the stored byte separately and requires the exact byte equality to fail. It seals the original executable bytes in a memfd. The second execution uses strace to inject ENOMEM into only the test process's first mmap. No system-wide memory pressure is created.

The separate [MIR proofs](proof/README.md) cover 29 named results for mapping, remapping, atomics, concurrency, descriptor I/O and failure cases. They include counterexamples for a lost wake and a data race. These MIR terms are separate from the runtime demos, including the two copy programs.

## Build a Linux application

Run from `.work/src` with a new output path.

```sh
work=$(mktemp -d)
arm64/linux/rattle-linux --list
arm64/linux/rattle-linux --experimental arm64/linux/examples/copy.rt -o "$work/copy"
printf 'Rattle on ARM64\n' | "$work/copy"
arm64/linux/rattle-linux --experimental --emit mir arm64/linux/examples/pipe.rt -o "$work/pipe.mir"
arm64/linux/rattle-linux --experimental --emit asm arm64/linux/examples/pipe.rt -o "$work/pipe.s"
```

The frontend creates a separate declaration crate, checks the names and signatures, and lowers the application with the upstream reference parser. The new backend emits AArch64 assembly, links PIEs with GCC and pthreads, and checks the machine ID. Use trusted code only. These executables have the permissions of their caller. `--experimental` acknowledges the absence of general source contracts, borrow checking, verified linking and an end-to-end runtime theorem.

Supported source is an ASCII scalar subset with `fn main() -> u8`, functions with at most eight scalar arguments, unsigned integers through u64, usize, bool, unit, stack locals, loops and conditionals. Use `worker(arg: u64) -> u64` for key 0 and `worker_N` for keys 0–4095. A missing key at dispatch traps. Maximum input size is 16 KiB and a function may have at most 453 arguments and MIR locals combined. The reference compiler can introduce many temporaries. Unsupported syntax and contracts are rejected conservatively, including some keywords inside comments.

## Runtime interface and trust boundary

See [runtime.h](runtime.h) for the 33 word-based runtime bindings. In the declarations, words are u64 and void results are unit. The C runtime and generated external declarations are trusted. The real compiler's complete standard library, crate loader, type system and verified backend are outside this path.

- Allocation uses fresh anonymous pages with a tracked logical size. Zero or failure returns null. Resize to zero frees a normal allocation. Checked access sizes are 1, 2, 4 and 8 bytes. Bounds, alignment, stale regions and joins are checked at runtime. Numeric addresses cannot establish pointer provenance. Freed numeric ranges are retired, which trades virtual address space for stale-address detection. The registry uses a mutex and does not promise lock-free scaling.
- `rt_spawn` returns a nonzero join handle or zero on failure. Join once. Detached workers, futex waits, timed waits, wake, fences, compare-exchange and sequentially consistent atomics are available. There are 64 TLS word slots per native thread. Source-level thread-local statics remain disabled on the formal target.
- `sys_NAME` exposes the 301 upstream names using native ARM64 numbers and word arguments. The driver checks selected fixed operands. The 270 direct service stubs clear high halves and unused argument registers. AnTT checks the signature list and symbolic register transfers of linked stub words against the generated ARM64 UAPI mapping. It assumes the extracted numbers and disassembly are correct. It does not establish kernel semantics, buffer safety, allowed flags, blocking behavior or correct results for every call.
- The 31 C adapters cover 29 missing legacy calls and two packed xattr calls. All 31 adapters and 41 direct bindings were exercised in local tests. Other direct bindings were checked statically. Some Rattle signatures include additional logical witness arguments that Linux does not read.
- `rt_syscall(number, argc, a0, a1, a2, a3, a4, a5)` is a raw alternative with zero to six arguments. Errors use a negative errno encoded as u64. **Both named and raw calls trust pointers, buffer sizes, structure layouts, descriptor rights and synchronization.** They can bypass the runtime's checks. Never invalidate its mappings, violate thread invariants or pass untrusted arguments. The upstream syscall policies and all predicates in `may_pass` are not enforced here.
- Use native ARM64 layouts and constants. The tests measured `stat` at 128 bytes, `epoll_event` at 16, and `semid_ds` at 88. The x86 rows use 144, 12 and 104. Linux flags can differ too, including `O_DIRECTORY` at 0x4000 on this Spark.

## Reproduction

Use Linux AArch64 with 4096-byte pages, the running kernel's matching ARM64 development headers under `/usr/src/linux-headers-$(uname -r)`, Python 3.10+, GCC, binutils, glibc, sanitizer runtimes, strace, rustup and the upstream toolchain. The Linux driver reads `arch/arm64/include/generated/uapi/asm/unistd_64.h` inside that header tree. For a full replay, run the following command in `.work/src`.

```sh
nice -n 10 arm64/linux/verify.sh
```

To recheck only the allocation theorem, run `python3 -Bu arm64/linux/heap/check.py --negative`. To replay the logical Linux host and example programs independently, run `python3 -Bu arm64/linux/host/check.py` and `python3 -Bu arm64/linux/proof/check.py`. The full verification script uses temporary directories and also runs source rejection, guard, concurrency, I/O, sanitizer and syscall ABI tests. Tests are finite and cannot establish all schedules.

## Remaining work for full parity

The next proof boundary is concurrent native execution. It needs an ARM64 weak-memory and atomic model, thread creation and teardown, stack/TLS layout, futex scheduling, signal behavior, page lifetime and resources for all interleavings. General calls need ARM-native data layouts and proofs of descriptor, argument, reply, fault and blocking semantics. Those models must connect to the complete Rattle compiler, standard library and bootstrapping chain. This build has no general ARM64 `IsCompiledFrom` proof for pthreads, arbitrary allocations, user I/O or arbitrary Rattle programs.
