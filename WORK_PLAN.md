# Work Plan

Backlog snapshot from current GitHub label state, maintained by the Guide role.

The body below is a snapshot of GitHub label state as of the last merged docs-maintenance PR — it may lag live labels until the next one merges. The `_Generated:` stamp at the top of the generated region dates the snapshot; `git log -1 -- WORK_PLAN.md` finds the merge that wrote it.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

<!-- guide:plan-body:start -->
_Generated: 2026-12-26T16:56:36Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#50**: Start the 125 MHz clock multiplier: architecture record, multiphase oscillator and tuning range over corners *(held)*
- **#51**: Build the digital top level and synthesize it at the 3.3 V corners in place of the smoke stub
- **#55**: Verify the 100BASE-TX receive front end through the 100 m channel: eye, sequence, grid and terminal voltages

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

- **#66**: Design the 10BASE-T receive comparator with squelch and bench it against the row 19 thresholds
- **#67**: Run the 100BASE-TX signal-detect bench over M45 with mismatch Monte Carlo (row 18)

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#55**: Verify the 100BASE-TX receive front end through the 100 m channel: eye, sequence, grid and terminal voltages
- **#98**: Share RMII far-end MLT-3 stimulus generation for frames and malformed symbols

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

- **#103**: refactor(verification): share RMII far-end MLT-3 stimulus generation — closes #98

## Proposed

Issues carrying `loom:curated`.

- **#50**: Start the 125 MHz clock multiplier: architecture record, multiphase oscillator and tuning range over corners *(curated)* *(held)*
- **#51**: Build the digital top level and synthesize it at the 3.3 V corners in place of the smoke stub *(curated)*
- **#55**: Verify the 100BASE-TX receive front end through the 100 m channel: eye, sequence, grid and terminal voltages *(curated)*
- **#66**: Design the 10BASE-T receive comparator with squelch and bench it against the row 19 thresholds *(curated)*
- **#67**: Run the 100BASE-TX signal-detect bench over M45 with mismatch Monte Carlo (row 18) *(curated)*

## Proposed (Architect / Hermit)

- **#71**: Remove the unused extra_subckts injection hook from the sim harness *(hermit)*
- **#79**: Remove the single-point rx-fe-dc-ac bench, which duplicates rx-fe-ac-grid *(hermit)*
- **#102**: Import shared TX grading without loading the line-driver campaign *(hermit)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 0 |
| Important | 3 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 2 |
| In Progress (`loom:building`) | 2 |
| Held, no other bucket | 3 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 1 |
| Curated | 5 |
| Architect / Hermit proposals | 3 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
