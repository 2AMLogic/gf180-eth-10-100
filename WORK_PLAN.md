# Work Plan

Backlog snapshot from current GitHub label state, maintained by the Guide role.

The body below is a snapshot of GitHub label state as of the last merged docs-maintenance PR — it may lag live labels until the next one merges. The `_Generated:` stamp at the top of the generated region dates the snapshot; `git log -1 -- WORK_PLAN.md` finds the merge that wrote it.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

<!-- guide:plan-body:start -->
_Generated: 2026-12-31T08:15:01Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#149**: TX driver: give the trim sweep headroom under D10 at ff / 3.63 V on the real bias (10BASE-TX codes 60-63) *(held)*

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

_None._

## Proposed

Issues carrying `loom:curated`.

- **#149**: TX driver: give the trim sweep headroom under D10 at ff / 3.63 V on the real bias (10BASE-TX codes 60-63) *(curated)* *(held)*
- **#155**: TX row 10: stabilize the TX current reference so the pointwise trim screen passes with the real bias generator *(curated)*

## Proposed (Architect / Hermit)

- **#168**: Reuse the bias bench generator’s module loader in its tests *(hermit)*
- **#171**: Reuse the fleet runner for bias-generator and RX-front-end submissions *(hermit)*
- **#176**: Remove the unused PDK map and unit ID helper from the clock campaign *(hermit)*
- **#179**: Share JSON file loading across the four TX waveform limit classes *(hermit)*
- **#180**: Share the ideal current source emitter between the squelch and signal-detect sheet generators *(hermit)*
- **#184**: Remove the unused jitter report setup and recursive read_submit patch from the clock abort test *(hermit)*
- **#186**: Grade MLT-3 units through the existing grade_waveform helper in tx_grade *(hermit)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 0 |
| Important | 1 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 1 |
| Held, no other bucket | 3 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 0 |
| Curated | 2 |
| Architect / Hermit proposals | 7 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
