# Work Plan

Backlog snapshot from current GitHub label state, maintained by the Guide role.

The body below is a snapshot of GitHub label state as of the last merged docs-maintenance PR — it may lag live labels until the next one merges. The `_Generated:` stamp at the top of the generated region dates the snapshot; `git log -1 -- WORK_PLAN.md` finds the merge that wrote it.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

<!-- guide:plan-body:start -->
_Generated: 2026-12-25T06:01:01Z (snapshot; compare against live labels)_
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
- **#50**: Start the 125 MHz clock multiplier: architecture record, multiphase oscillator and tuning range over corners

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

- **#45**: 10BASE-T Manchester polarity is reversed relative to IEEE 802.3 (transmit, receive and golden model)
- **#46**: Add the RMII interface with TX and RX elasticity buffers, and run the cocotb benches in CI
- **#47**: Design the 100BASE-TX phase-picking CDR: decision record, RTL and lock and jitter bench
- **#55**: Verify the 100BASE-TX receive front end through the 100 m channel: eye, sequence, grid and terminal voltages
- **#67**: Design the 100BASE-TX signal-detect circuit and bench its row 18 thresholds and timing
- **#69**: Add sim/spec-coverage.md indexing all 27 spec rows, with a test that keeps it complete

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

_None._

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
- **#50**: Start the 125 MHz clock multiplier: architecture record, multiphase oscillator and tuning range over corners *(curated)*
- **#51**: Build the digital top level and synthesize it at the 3.3 V corners in place of the smoke stub *(curated)* *(held)*
- **#55**: Verify the 100BASE-TX receive front end through the 100 m channel: eye, sequence, grid and terminal voltages *(curated)*
- **#65**: Design the bias generator from the pinned gf180-bandgap reference and replace the ideal current sources *(curated)*
- **#67**: Design the 100BASE-TX signal-detect circuit and bench its row 18 thresholds and timing *(curated)*
- **#68**: Add an MDI return-loss bench for the TX and RX pairs over 1 to 31.25 MHz (spec row 16) *(curated)*
- **#69**: Add sim/spec-coverage.md indexing all 27 spec rows, with a test that keeps it complete *(curated)*

## Proposed (Architect / Hermit)

_None._

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 0 |
| Important | 3 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 6 |
| In Progress (`loom:building`) | 0 |
| Held, no other bucket | 3 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 0 |
| Curated | 10 |
| Architect / Hermit proposals | 0 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
