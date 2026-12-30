# Work Plan

Backlog snapshot from current GitHub label state, maintained by the Guide role.

The body below is a snapshot of GitHub label state as of the last merged docs-maintenance PR — it may lag live labels until the next one merges. The `_Generated:` stamp at the top of the generated region dates the snapshot; `git log -1 -- WORK_PLAN.md` finds the merge that wrote it.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

<!-- guide:plan-body:start -->
_Generated: 2026-12-30T05:56:25Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

- **#173**: Trim the TX current reference on chip and provision it per process case (issue #155) *(held: champion merge-risk hold)*

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

_None._

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#155**: TX row 10: stabilize the TX current reference so the pointwise trim screen passes with the real bias generator

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides), and PRs marked `*(draft: not queued)*` are drafts the Champion queue skips.

- **#173**: Trim the TX current reference on chip and provision it per process case (issue #155) *(held: champion merge-risk hold)*

## Proposed

Issues carrying `loom:curated`.

- **#149**: TX driver: give the trim sweep headroom under D10 at ff / 3.63 V on the real bias (10BASE-TX codes 60-63) *(curated)* *(held)*
- **#155**: TX row 10: stabilize the TX current reference so the pointwise trim screen passes with the real bias generator *(curated)*

## Proposed (Architect / Hermit)

- **#115**: Drop the unused testbench manifest allowlist override *(hermit)* *(held)*
- **#124**: Return only the rewritten SPICE deck from batch.relocate *(hermit)* *(held)*
- **#151**: Drop the implicit RMII detector fallback in cocotb CI *(hermit)* *(held)*
- **#168**: Reuse the bias bench generator’s module loader in its tests *(hermit)*
- **#171**: Reuse the fleet runner for bias-generator and RX-front-end submissions *(hermit)*
- **#176**: Remove the unused PDK map and unit ID helper from the clock campaign *(hermit)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 1 |
| Very important | 0 |
| Important | 0 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 1 |
| Held, no other bucket | 2 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 1 |
| Curated | 2 |
| Architect / Hermit proposals | 6 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
