# Work Plan

Backlog snapshot from current GitHub label state, maintained by the Guide role.

The body below is a snapshot of GitHub label state as of the last merged docs-maintenance PR — it may lag live labels until the next one merges. The `_Generated:` stamp at the top of the generated region dates the snapshot; `git log -1 -- WORK_PLAN.md` finds the merge that wrote it.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

<!-- guide:plan-body:start -->
_Generated: 2026-12-24T14:46:00Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#45**: 10BASE-T Manchester polarity is reversed relative to IEEE 802.3 (transmit, receive and golden model)
- **#46**: Add the RMII interface with TX and RX elasticity buffers, and run the cocotb benches in CI

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

- **#45**: 10BASE-T Manchester polarity is reversed relative to IEEE 802.3 (transmit, receive and golden model)
- **#46**: Add the RMII interface with TX and RX elasticity buffers, and run the cocotb benches in CI
- **#47**: Design the 100BASE-TX phase-picking CDR: decision record, RTL and lock and jitter bench

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#55**: Verify the 100BASE-TX receive front end through the 100 m channel: eye, sequence, grid and terminal voltages

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

_None._

## Proposed

Issues carrying `loom:curated`.

- **#45**: 10BASE-T Manchester polarity is reversed relative to IEEE 802.3 (transmit, receive and golden model) *(curated)*
- **#46**: Add the RMII interface with TX and RX elasticity buffers, and run the cocotb benches in CI *(curated)*
- **#47**: Design the 100BASE-TX phase-picking CDR: decision record, RTL and lock and jitter bench *(curated)*
- **#50**: Start the 125 MHz clock multiplier: architecture record, multiphase oscillator and tuning range over corners *(curated)* *(held)*
- **#51**: Build the digital top level and synthesize it at the 3.3 V corners in place of the smoke stub *(curated)* *(held)*
- **#55**: Verify the 100BASE-TX receive front end through the 100 m channel: eye, sequence, grid and terminal voltages *(curated)*

## Proposed (Architect / Hermit)

_None._

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 0 |
| Important | 2 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 3 |
| In Progress (`loom:building`) | 1 |
| Held, no other bucket | 2 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 0 |
| Curated | 6 |
| Architect / Hermit proposals | 0 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
