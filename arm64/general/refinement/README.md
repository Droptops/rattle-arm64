# From local MIR steps to a Linux execution certificate

`RattleRefinement.Rule.compiled` proves
`RattleArmProof.Backend.IsCompiledFrom p cfg prog main file` given
`Rule.Obligations p cfg prog main file`. The rule is parameterized by
the entire upstream MIR program, target platform, runtime configuration,
entry and file. It imposes no syntactic restriction on the number of
threads, operations, descriptors or memory accesses.

The rule is a sufficient proof method. Each backend still has to prove
that its machine implements the generated code, and supply the local
simulation and platform obligations below. An application for one family
does not establish correctness of a general compiler or of the Linux
kernel and ARM hardware.

## What a backend supplies

1. Show the target and Linux table agree, identify an actual parameterless
   entry returning `u8`, prove that every valid launch can load the file,
   prove code permissions, and account for locals.
2. For **every** host, launch, hanging-call predicate, start and allocator
   covered by the backend's safety, host and start premises, supply a
   `Rule.Simulation`. Prove defined execution, subset, rights, waits for
   newly opened memory, and descriptor-table consistency. Prove that each
   reachable state occurs at some finite time on some execution.
3. For every target run, even one killed or unfair, supply a
   `Local.Diagram`. At window `t`, a finite width `w` gives slots
   `0..w`. Each slot has a MIR state and an accrued resource budget.
   Supply an upstream `Step` to the next slot, including the edge from
   the last slot to the next window. A pause counts as a step. One pause
   can therefore model a target transition that does no MIR work.
   The first state must satisfy `StartsIn`, including the launched
   statics. Start the budget at zero and update exactly by
   `usage_after` on the step's actual mover.
4. At slot zero match the target snapshot. Supply upstream `Shows` for
   status and trace, `MayAsk` with the local budget, and the two
   inequalities on refused mappings and spawns. All resource classes,
   map-size predicates and spawn thresholds are retained.
5. For each fair target run that was never killed, show
   `Local.Progress`. For every thread ID and target time, exhibit a
   slot in that or a later window where the thread moves if runnable.
   Runnability accounts for the selected hanging calls. For every
   natural access cutoff, give a target time after which no edge
   passes over an older write. Requiring every cutoff is sufficient
   and can be stronger than requiring only counts already reached.

A diagram may depend on the entire target run. The simulation is an
existential explanation per trace. It need not be an online scheduler.

## What the proof constructs

`Clock.stamp` adds the width plus one per window. `Clock.hit` proves
every in-range slot has a corresponding MIR instant, `Clock.monotone`
preserves target order and `Clock.cofinal` rules out a bounded clock.
`Local.run` flattens the edges into a genuine `RattleMachine.Fairness.Run`.
`Local.paid` proves the accrued resource budget equals the upstream
`usage` function, so `Local.at_time` gives upstream `Explains`.

`Local.prefix` constructs `Backend.MayShow` without fairness.
`Local.fair` converts the two progress conditions into upstream
`IsFair`, including visibility of missed writes at arbitrary MIR times.
`Local.explain` and `Local.allows` then give `Explanation` and `Allows`.
`Rule.runs_as` and `Rule.compiled` discharge the quantifiers of the
ARM64 backend contract.

Two helper constructions are available.

* `Invariant.Model` supplies a seed, a frame with MIR state and usage,
  a local invariant, a deterministic frame update for a chosen target
  run, preservation and a local transition proof. At each slot the
  transition proof connects selected target service and visibility
  events to the actual MIR mover and missed writes. `Invariant.diagram`
  builds all frames by induction. `Invariant.progress` consumes
  `Invariant.Recurs`, a recurrence proof on the target events. This
  path does not ask for a preconstructed MIR run or termination.
* `Windows.Cuts` works from a sequence of checked MIR edges and
  nondecreasing observation indices starting at zero. It expands each
  finite difference into real edges plus a joining pause. The original
  indices may eventually stop increasing. `Windows.progress` gives a
  sufficient condition for the case where all threads eventually become
  nonrunnable and no later step misses a write.

## Concrete ARM64 application

`Example.compiled` covers the counted-worker ARM64 image for every
positive 32-bit count. `Workers` uses the upstream MIR step witnesses
from `RattleManyFair.witness`. It aligns initial, running and terminal
snapshots to three positions on the selected path. Multiple target
observations may use one MIR position because `MayAsk` permits the
pending request in addition to earlier charges. The target scheduler's
termination theorem supplies the quiet suffix only on fair surviving
runs. The proof reuses the image loader, instruction dispatch, machine
invariants and target scheduling lemmas. It reconstructs the behavior
obligations from the MIR edges through this general rule.

`Example.realize` exercises the resulting compiler theorem with a
valid host, launch, concrete round-robin schedule, and policies for
success, map refusal, and every possible first refused clone index.
It derives prefix and whole-run guarantees and proves the stable final
snapshot. The program, scheduler, page model, observation boundaries
and coherence assumptions are those of `arm64/many`.

## Replay

From `.work/src` after the [native build](../../README.md#build-the-native-tools), run `python3 -Bu arm64/general/refinement/check.py`.
The script uses the sibling `target/release` binaries or the `ANTT` and
`ANTT_CORE` overrides. It checks a fresh cache with three jobs and both
kernels, verifies 24 named results have no transitive axioms, and rejects
14 mutations at their expected mathematical obligations. It checks
the dependency listing for references to the previous counted-worker
compilation and behavior theorems named in `BYPASSES`.

Replay enables native naturals, characters and strings. Unrelated
upstream dependencies mention `Prim.Axiom.ac` and `Prim.Axiom.lem`,
so both are allowed for the library replay. Every selected theorem
must independently report `axioms: none`.
