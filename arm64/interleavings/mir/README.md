# Local proofs for arbitrary Rattle interleavings

`RattleInterleave.Compile.compiled` is a sufficient condition for
`RattleArmProof.Backend.IsCompiledFrom p cfg prog main file`. It takes a
platform and a source program as parameters. It derives the full-run MIR
diagrams and fairness obligations of `RattleRefinement.Rule.compiled` from
local simulation and target scheduling laws. The quantifiers include
every host, launch, hanging-call policy, start, allocator and execution
covered by the platform contract.

The result is conditional. A compiler still needs proofs connecting each
generated target transition to Rattle, including memory, thread and host
effects. This directory supplies a general theorem and a reference
scheduler application. It supplies no general ARM64 instruction decoder
or arbitrary-program code generator proof.

## Applying the rule

1. Define `Scheduler.System X`. An edge of `Step x y` contains the actual
   target choice. Distinct edges can have the same endpoints. Agents may
   include dynamically created thread IDs, dispatchers and propagation
   engines. There is no bound on the population or run length. An enabled
   agent is owed a grant unless it becomes disabled or the process is
   killed. This is weak fairness. It gives no latency bound, and a
   repeatedly disabled contender may lose every race.
2. Supply a `Scheduler.Policy` and prove `Scheduler.Law`. Each thread ID
   requires a service event, each natural write cutoff a clearance event.
   For each demand, a live step either discharges it or leaves an enabled
   focus agent. The latter case must decrease a natural rank or retain
   the focus without increasing rank or granting that agent. Focus can
   change on a decrease. Clearance must persist. `Scheduler.eventually`
   proves a response from every time, by induction on the fairness witness
   and rank. `Scheduler.persistent` extends a clearance across all later
   steps. These are sufficient progress criteria and can be stronger than
   the underlying MIR fairness conditions.
3. Define `Local.Map`. Give each edge a finite window with slots 0 through
   `width`, inclusive. Every slot makes a real upstream MIR step, which
   may be `pauses`. Even wholly idle transitions therefore advance the
   proof clock. The first and final places agree with the target endpoints.
   A frame holds MIR state, accumulated resource usage and any auxiliary
   data. The invariant conjoins a shared condition and one predicate for
   every natural thread ID, including absent IDs.
4. Prove `Local.Match`. Its initial frame satisfies upstream `StartsIn`
   with zero charge. `Stable` separates shared preservation, touched
   slots and frame preservation for each untouched slot. `inspect`
   establishes status, calls and the map, thread and resource inequalities
   at a boundary. `emit` gives an upstream step and exact `usage_after`.
   Each service event must move that ID in its designated slot if
   runnable under the hanging-call policy. Each clearance must exclude
   older missed writes in **every** slot. For unreachable-state side
   conditions one can restrict the step witnesses to an inductive
   invariant, and prove coverage for the real machine.
5. Fill `Compile.Proof` and `Compile.Obligations`. An existing execution
   needs a target-only adapter proving start, edge coverage, reachability
   coverage and weak fairness on surviving fair runs. Alternatively,
   `Compile.machine` uses **all** infinite paths of the supplied relation.
   `canonical` and `canonical_schedule` provide its adapters. If finite
   paths are intended to be reachable, the implementation must model their
   continuations, e.g. terminal stutters. Definedness, subset, rights,
   descriptor traces, return waits, Linux, entry, loading, code permissions
   and locals remain platform obligations. The upstream `IsSafe` premise
   is unchanged. No source run, source fairness proof, `MayShow` or
   `Allows` is supplied by these clients.

The rule covers every reachable prefix, including unfair and killed paths.
Only fair, never-killed paths need a full behavioral explanation. There
is no blanket guarantee of termination or even existence of a fair path
for a client-defined platform. Check non-vacuity separately.

## Checked reference scheduler

`Queue` uses actual MIR steps as the scheduling unit. Its thread set and
runnability come from upstream Rattle. A CPU grant can commit a move or
reduce that ID's dispatch delay. Interference cannot increase a runnable
non-mover's delay. Disabled agents can be reset. Publication advances a
monotone watermark. A missed write must have an access number at least
the current watermark. Publication remains enabled, even at termination,
so fairness eventually passes every cutoff. This is an abstract visibility
policy. Comparing it to a hardware memory model needs a separate proof.

A task carries a local `Shows` witness for its status and system calls.
The proof derives the usage and refusal inequalities from actual charges
and trace counts. `Queue.prefix` covers every path and time.
`Queue.allowed` covers every weakly fair path, with arbitrary source,
initial `StartsIn` state, zero initial usage and hanging-call policy.
This scheduler has no asynchronous kill. The generic rule handles kill.

`Replay.replay` embeds any finite upstream execution ending in an
observable halt. It preserves the entire sequence of MIR states and
accumulated charges via `Hit.follows`. Its fair suffix stutters at the
exact halted state and keeps publishing. `Replay.realize` prepends a
dispatch step that clears arbitrary initial countdowns, proves a concrete
fair witness and proves prefix and full behavior for all corresponding
queue interleavings. Finite witnesses demonstrate existence. The universal
result uses local progress and simulation independently of those witnesses.

`Examples` exercises the real counted-worker MIR proofs for arbitrary
positive worker count, map refusal, every valid spawn refusal index,
two competing writers, an early worker before refusal and a retry after a
spurious wake. These are examples of the reference scheduler theorem.
The full ARM64 compilation obligation is a separate application.

## Reproduce

Run `python3 -Bu arm64/interleavings/mir/check.py` from `.work/src` after the [native build](../../README.md#build-the-native-tools).
The defaults are `../target/release/antt` and `../target/release/antt-core`
relative to `.work/src`. Set `ANTT` and `ANTT_CORE` to override.
The script copies sources into a fresh temporary project and runs the
new and proved kernels with the standard native nat, char and string
extensions. The generic rule, Queue and Replay require no axiom allow-list.
Loading the upstream worker modules also loads declarations that mention
choice and excluded middle, so the second replay allows those declarations
while requiring **zero transitive axioms on each selected root**. It rejects
dependencies on earlier worker behavioral certificates. Negative controls
change one local proof or statement at a time in the temporary copy and
require a semantic rejection at the specified declaration.
