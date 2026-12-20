# Rattle on ARM64, interleavings and per-access memory graphs

[Build the native tools](../README.md#build-the-native-tools) on AArch64 Linux with 4 KiB pages. Run `arm64/interleavings/verify.sh` from `.work/src` or `./run.sh interleavings` from the repository root. The script uses the AnTT tools in `.work/target/release`.

The pthread suite requires [the pinned Ubuntu glibc](../general/libc/README.md#which-bytes-are-checked), GCC, strace with fault injection, clone3 and permission to trace child processes. Use trusted inputs. To run the three independent suites without those probes, use these commands from `.work/src`.

```sh
python3 -Bu arm64/interleavings/flow/check.py
python3 -Bu arm64/interleavings/arm/check.py
python3 -Bu arm64/interleavings/mir/check.py
```

| Directory | Proved or tested | Remaining boundary |
|---|---|---|
| [flow](flow/README.md) | Actual IsCompiledFrom instance for the emitted worker-counter ELF for every positive u32 count. Each LDAR and enabled LDADDAL can take an answer from its own admissible memory graph. Includes liveness, prefix safety and explicit witnesses. | One source family, transition boundaries, fair propagation, per-access graph conditions |
| [mir](mir/README.md) | Conditional generic IsCompiledFrom rule, reference interleaving scheduler, realization of finite MIR schedules, checks on the worker program | A backend needs to prove the local obligations for its generated instructions |
| [arm](arm/README.md) | Projected memory proofs for a new pinned herd7 capture, with serializability witnesses and counterexamples | Trusted extraction, selected relations and finite inputs |
| [pthread](pthread/README.md) | Instruction-cut and wait rules for one joiner and one worker, native probes on pinned glibc | OS and helper assumptions, progress, limited routines and thread topology |

The four results are separate. In particular the graph archive and glibc probes are not premises discharging an end-to-end compiler theorem for arbitrary multithreaded software. A full result needs a verified connection from all generated instructions, library calls and all allowed Arm executions to a common simulation, including OS progress and interference. No model server or GPU kernel is covered by these proofs.
