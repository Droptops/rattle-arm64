# Recorded v8 checks

## Standalone port replay

On December 20, 2026, the [DGX Spark replay](Spark-replay.txt) used
`./prepare.sh` to fetch a fresh upstream tree and apply the frontend patch.
It reused the matching native AnTT binaries from December 18 and regenerated
the mounts. The four examples returned 42, 42, 55 and 21. Both kernels
checked Euclid, and the new executable returned 21. All four interleaving
suites passed, including 52 rejected controls. This run did not rebuild
the Rust tools. The extract records selected lines and a count from the
two local logs.

## Initial two-machine replay

On December 18, 2026, the [DGX Spark](DGX-Spark.txt) and [ASUS GX10](ASUS-GX10.txt)
ran four suites on AArch64 Linux. The Spark used a clean archive of
[Rattle 3237c14](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56)
with the cumulative v8 patch. The GX10 used a mirror. Both used native AnTT
binaries built earlier. The Spark also ran the eight-writer executable, which
returned 42.

| Suite | Reported results without transitive axioms | Rejected changes |
| --- | ---: | ---: |
| [Worker counter](../arm64/interleavings/flow/README.md) | 28 | 12 |
| [Projected Arm graphs](../arm64/interleavings/arm/README.md) | 1,067 | 11 |
| [MIR refinement and replay](../arm64/interleavings/mir/README.md) | 26 | 22 |
| [Pinned glibc paths](../arm64/interleavings/pthread/README.md) | 37 | 7 |

The counts include related claims. The two AnTT kernel modes used native
extensions. The [scope notes](../arm64/interleavings/README.md) identify the
progress, memory, extraction and OS assumptions for each suite.

## Offline check

From the repository root, run `python3 -B scripts/audit.py`. The script
checks the [extract hashes](SHA256SUMS), compares recorded tool and libc
hashes, verifies the reported outcomes and checks the [capture](../arm64/interleavings/arm/evidence/capture.tar.gz)
against both records. It can run without a network connection or ARM hardware.
A fresh proof run requires the [native checks](../arm64/interleavings/verify.sh).

The December 18 extracts retain the original timestamps, selected output, kernel and item
counts, all 52 negative controls per machine and the SHA-256 of each original
log. Machine labels replace hostnames. Paths were reduced to filenames and
duplicate tool hashes, temporary files, verbose proof terms and syscall
traces were omitted. The original logs and historical patches are outside this
repository. Their hashes identify the archived inputs for comparison.
The offline check cannot authenticate the original runs or establish that a
changed checkout passes them.
