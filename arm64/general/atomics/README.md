# Linked atomic instruction checks

The [checker](check.py) connects atomic payloads extracted from native Rattle application binaries to the [GeneralMemory](../memory/README.md) serial-order theorem. It accepts one or more unstripped little-endian AArch64 PIEs built with the same runtime layout. Without inputs it rebuilds [compete](../samples/compete.rt) and [dynamic](../samples/dynamic.rt) in a private directory. It never launches an input application.

[Build the native tools](../../README.md#build-the-native-tools) and run the checker from `.work/src`. To use existing binaries, append their paths as positional arguments.

```sh
python3 -Bu arm64/general/atomics/check.py
```

Optional `--save DIR` retains each generated proof under the SHA-256 of its ELF. The replay needs GNU nm and objdump with AArch64 support, the native AnTT binaries and local library mounts. The no-argument form also needs the Rattle Linux build toolchain. The [original replay](evidence/atomics.log) and [fresh builds](evidence/atomics-rebuild.log) have matching binary and proof-source hashes. Both kernels checked seven axiom-free roots in total. Separate AnTT elaboration checks rejected all 28 instruction mutations in private source copies.

## What the checker establishes

1. The host extracts entire function bodies from the file-backed RX segment. It checks disassembly addresses and BL or direct-access words against those bytes. Each supported linked wrapper must contain all four widths, 1, 2, 4 and 8 bytes.
2. [GeneralAtomics](src/Lib.antt) fetches the selected instruction from those body lists. The decoder recognizes the exact LDAR, STLR, LDADDAL and CASAL encodings including the linked register assignments. For outline helpers the proof also checks the argument-register moves, forward BL target, BTI, ADRP and LDRB addressing the LSE feature flag, CBZ fallback branch and RET. This specializes to the linked forward-reference layout.
3. `LinkedAtomics.checked` identifies each operation and width and checks the relevant acquire and release bits. `LinkedAtomics.serial` takes any finite trace whose noninitial sites belong to this bundle. It obtains the access kinds from the fetched words and derives the strong-ordering policy from their tags. Given an Arm graph for this projection it produces one total instruction order, latest-write reads, value transmission and immediate RMW predecessors. The number and placement of threads and unrelated addresses are unrestricted.
4. In **dynamic**, `LinkedAtomics.old` and `LinkedAtomics.total` concern a chain of consecutive coherence ranks at one address, starting with zero and followed by any number n below 2⁶⁴ of 64-bit unit additions. The proof derives each reads-from choice from atomicity. Addition i, indexed from zero, reads i. The last write contains n. A later load must read that write to conclude it returns n. The proof does not derive this from pthread_join.
5. In **compete**, `LinkedAtomics.winner` takes a nonempty set of 64-bit CAS(0,42) attempts at a zero-initialized address. Every write there must be the seed or such an attempt. Exactly one attempt reads zero and every other attempt reads 42. Other locations are unrestricted.

| Binary | Linked sites | Selected 64-bit payload |
|---|---|---|
| [compete](evidence/compete.antt) | 12 across load, store and CAS | CASAL at 0x2dc0, word 0xc8e0fc41 |
| [dynamic](evidence/dynamic.antt) | 8 across load and fetch-add | LDADDAL at 0x2f50, word 0xf8e00020 |

## Boundary

ELF extraction, symbols and disassembly are host-side inputs. The AnTT statement starts at the extracted bodies. It assumes execution reaches the selected aligned, matching-width, non-overlapping payload sites with the stated addresses, operands and initial writes. It assumes LSE support and a nonzero libgcc feature flag on the outline paths. The LL/SC alternative, runtime width dispatch and bounds checks, function prologues and epilogues, helper return-value handling, mutexes, glibc, allocation and actual thread histories are outside this theorem. Register fields are checked against fixed encodings. The supplied old values and operands describe the memory events, without an end-to-end derivation from a register trace. CAS mismatch is a read-only event in this projection. The same event-extraction and Arm graph assumptions as GeneralMemory apply. A matching image hash is evidence of the bytes checked, with no claim that every site executes.
