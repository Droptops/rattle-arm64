# Arm application memory model replay

The GX10 ran release [herdtools7 7.59](https://github.com/herd/herdtools7/releases/tag/7.59) built from [source commit 6a13e03](https://github.com/herd/herdtools7/tree/6a13e0317dd86e475fbda7ace20e49509e2060c3). Its [Arm model](https://github.com/herd/herdtools7/blob/6a13e0317dd86e475fbda7ace20e49509e2060c3/herd/libdir/aarch64.cat) and fourteen accompanying CAT files match both its archived N.a snapshot and the [ArmARM-N.a-concurrency release](https://github.com/herd/herdtools7/releases/tag/ArmARM-N.a-concurrency) at commit d23efd27bbd1cd0220e7502036875ba262fee3e9. The source archive SHA-256 is 871aba56371f157d7b067cbdd104fda0c65ea2f70dea823e5f383d42db27b4da. The unversioned archive build prints "Rev: exported". Full source hashes are recorded separately.

## What was checked

The harness sets the absolute path to aarch64.cat and uses the pinned herd library directory. It repeats each input with upstream sc.cat as a sequential consistency control. All tests use AArch64 assembly in the default herd instruction semantics. The suite includes fifteen unchanged [Reader’s Guide inputs](https://github.com/herd/herdtools7/tree/6a13e0317dd86e475fbda7ace20e49509e2060c3/readers-guide/litmus-tests) and 39 local tests. The guide cases are read from the verified source tree. The local MP tests explicitly use W registers throughout to match 32-bit words. The upstream untyped 64-bit MP+rel+acq file is excluded because the packaged default rejects its mixed initial width.

| Model | Sometimes | Never | Always |
|---|---:|---:|---:|
| Arm N.a | 25 | 24 | 5 |
| Sequential consistency | 7 | 42 | 5 |

Eighteen predicates have an Arm witness and none under sequential consistency. These include store buffering, load buffering, message passing, independent reads of independent writes, write-read causality and competing writes. Twelve further distinctions come from weakening either or both ends of release/acquire message passing. With STLR, LDADDAL, SWPAL or successful CASAL followed by a matching LDAR in the reader, flag=1 with stale payload=0 is forbidden in these tests. Other controls cover DMB, dependencies, coherence, competing read-modify-write operations, unsigned addition wrap, nonzero initial values and CAS mismatch.

Sometimes means both a satisfying and a nonsatisfying execution exist. Never means no satisfying execution. Always means all satisfy the predicate. Counts of abstract witnesses need not equal distinct final states. The harness rejects errors, warnings, skipped tests, empty state sets, changed model files and classifications disagreeing with expect.json. Raw states, witnesses, input hashes, candidate counts and tool details are under evidence.

These are finite model queries. They neither measure hardware outcome frequencies nor prove implementation conformance. The suite does not prove a Rattle refinement, connect CAT semantics to AnTT, establish scheduling or propagation liveness, model Linux system calls, or exercise full-system features such as translation and device memory. It uses standard herd AArch64 semantics without optional ASL pseudocode.

## Reproduce

Use Ubuntu 24.04 arm64 with Bash, GCC, binutils, dpkg-deb, curl, tar, coreutils and Python 3. From the [prepared checkout](../../README.md#build-the-native-tools) in `.work/src`, choose two unused paths on a filesystem that allows execution. The optional memory and interleaving experiments also use this herd build.

```sh
work="$PWD/../herd-build"
results="$(mktemp -d)/herd-results"
bash arm64/many/herd/build.sh "$work"
python3 -B arm64/many/herd/check.py "$work" "$results"
```

The build downloads a [fixed source archive](https://codeload.github.com/herd/herdtools7/tar.gz/6a13e0317dd86e475fbda7ace20e49509e2060c3) and compares CAT files against the tagged Arm release. It extracts SHA-256 pinned packages from the [Ubuntu ports archive](https://ports.ubuntu.com/ubuntu-ports/) under the build directory. Digests came from Ubuntu package metadata on the GX10. No package installation or system configuration is required. Dune builds only the herd executable and dependencies. The replay needs no network. Model digests are in models.sha256. The test manifest lists expected Arm and SC classifications in that order.
