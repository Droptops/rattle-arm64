# Worker identities and the counted machine

`ManyIdentities` relates individual workers to `ManyArm.Machine.Pool`.
Each successful clone appends a fresh, zero-based index. Each index
moves through `add → wake → retire → dead`. A dead index stays in the
list, so later clones never reuse an identity.

| Pool field | Meaning in the list |
| --- | --- |
| `made` | Number of slots, including dead workers |
| `word` | Number past the atomic increment |
| `wakes` | Number past the futex wake |
| `retired` | Number of dead workers |
| `seen` | Reader observation supplied separately to `project` |

## Proofs

* `history n result r pos valid` constructs one consistent labelling
  of an entire `ManyArm.Schedule.Run` for a positive worker count
  and an admissible outcome. It starts empty, projects exactly to
  the machine pool at each time and follows each scheduled action.
  This applies to every finite prefix, including interrupted and
  killed executions, with no fairness requirement.
* `cloned` proves that an increase in `made` appends exactly one
  `add` slot. `served` proves that an enabled worker dispatch advances
  an actual index in the history. `unique` fixes the action and
  successor list once the index and input list are known.
* `enabled` and `pick` relate a live worker guard to the existence
  of a slot at the required boundary. `forward` and `backward`
  relate the indexed transition to the full aggregate machine step,
  including unblocking a parked reader on wake.
* `realize` constructs a list for any counts satisfying
  `retired ≤ wakes ≤ word ≤ made`. `swap` preserves the projection
  under an adjacent swap. `same` shows that equal projections and
  the same worker action yield equal projections afterwards.

This result uses the boundaries, coherence model and scheduler in
`ManyArm`. Identities are logical clone indices. The proof makes no
claim about Linux thread IDs, per-thread fairness in Linux or a
hardware memory-model implementation. It is a separate theorem
about the machine used by the compiler certificate.

## Replay

Run `python3 -Bu arm64/many/identities/check.py` from `.work/src` after the [native build](../../README.md#build-the-native-tools). It uses the sibling `target/release` binaries or the `ANTT` and
`ANTT_CORE` overrides. The script creates a fresh cache, checks 21
named results with both kernels and rejects 13 altered proofs or
statements. It enables native naturals, characters and strings and
passes no axiom exceptions.
