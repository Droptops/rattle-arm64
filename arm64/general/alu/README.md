# Unsigned 64-bit binary operators

`ArmALU.checked` relates the exact list emitted by
`ArmTranslation.Lower.binary link op 64` to the upstream
`RattleLanguage.Operators.binary_value`. The proof is universal in both
unsigned 64-bit operands, the binary operator, the linker map and the
block's position, return label and exit labels. The required word check
is `ArmTranslation.Binding.fits` on this block's emitted list.

| MIR operations | A64 sequences checked |
| --- | --- |
| Strict add and subtract | ADDS with B.CS, SUBS with B.CC |
| Strict multiply | UMULH, CBNZ, MUL |
| Strict divide and remainder | CBZ, UDIV, MOV or MSUB |
| Strict left and right shifts | CMP with 64, B.CS, LSLV or LSRV |
| Bitwise AND, OR, XOR | AND, ORR, EOR |
| Unsigned EQ, NE, LT, LE, GT, GE | CMP and the corresponding CSET |

The independent block semantics in `Execute.antt` takes the initial
values in X9 and X10. It recognizes the exact instruction encodings and
register forms used here. On fallthrough it observes X9, including a
zero or one for comparisons. On a taken fault branch it observes the
destination PC. Other instruction sequences are rejected. The arithmetic
uses mathematical naturals with explicit width, carry and truncation.

`Branch.decoded` proves that the signed 19-bit branch displacement is
decoded relative to the branch instruction itself, in aligned words.
`Branch.legal` derives the displacement bounds from exclusion of the
emitter's invalid marker. `ArmALU.supported` consequently rules out
unsupported operators and out-of-range branches whenever the emitted
words pass the validator's range check. `ArmALU.correct` proves result
agreement on that domain.

Upstream `none` means the operation is undefined. In this case the
emitted sequence branches to the configured trap address. This is a
fact about the target code, and does not give a defined MIR meaning to
overflow, division by zero or a shift amount of 64 or more.

The proof boundary is the operator block after both operands have been
loaded. The A64 instruction forms and their behavior are modeled here.
This result does not check the hardware model, placement of a trap
handler, effects on unrelated registers, executable permissions, slot
loads and stores, or correctness of the containing function. Smaller
integer widths and signed inputs are outside its scope.

## Replay

Run `python3 -Bu arm64/general/alu/check.py` from `.work/src` after the [native build](../../README.md#build-the-native-tools).
Set `ANTT` and `ANTT_CORE` to override the sibling `target/release`
binaries. The check copies the emitter and proof into a temporary
project, uses a fresh cache and replays 24 named results with both
kernels. It enables native naturals, characters and strings and allows
no axioms. It then changes each of the 16 operator emissions separately
and requires a type mismatch in the corresponding correctness lemma.
