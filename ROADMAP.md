# Roadmap

`gf180-eth-10-100` is an open-source canary block: a 10/100BASE-TX Ethernet PHY
on the gf180mcu open PDK (`gf180mcuD`, 3.3 V devices), designed and verified by
AI agents, that bridges an RMII MAC to external 1:1 isolation transformers for
10BASE-T Manchester and 100BASE-TX MLT-3 links. It is driving toward T1
(sim-validated): all 11 items of the checklist tracked in #4, with every one of
the 27 rows of [`spec/target-spec.md`](spec/target-spec.md) scored on a
DRC-clean, LVS-matched, extracted top level and the spec ratified through
[DR-0001](spec/decision-records/DR-0001-target-spec.md). Along the way its
second job is the friction protocol: every klayout-tools gap it hits is filed
against the tool ([`CLAUDE.md`](CLAUDE.md)).

Status as of 2026-12-21, `main` @ `ff03353`. This file orders the work. It is
not evidence and claims no spec row: the evidence of record is
[`signoff/block-manifest.json`](signoff/block-manifest.json), the append-only
results under [`sim/`](sim/README.md) and
[`verification/`](verification/README.md), and the decision records under
[`spec/`](spec/README.md). `WORK_PLAN.md` is a generated tracker snapshot, not
direction.

## Where it stands

The [README](README.md) status block reads `Design stage: spec` and
`Area (measured, post-layout): not yet measured`. That is still accurate: no
schematic, layout or measurement exists.

Done on `main`:

- **Target spec proposed, not ratified.** `spec/target-spec.md` and DR-0001
  carry `Status: proposed — DUT-backed evidence pending` (#1, PR #7); the
  README table is still headed DRAFT. DR-0001 fixes 14 decisions (D1 to D14),
  including the topology and the sibling adopt-or-keep table (D12).
- **T1 item 10 (repo hygiene)** is the only item with recorded evidence:
  [`signoff/item-10.attest.json`](signoff/item-10.attest.json), 5 of 5 checks
  (#2).
- **Analog harness and external models, no DUT.** The gf180mcuD corner runner
  (#3), the spec section 4 models under `sim/models/` (#17), and the TX
  waveform grader with limits restating proposed rows 9, 11 and 12 (#16). The
  limits are marked `proposed` and no row is claimed met, "since no line
  driver exists yet" ([`sim/README.md`](sim/README.md)).
- **Three digital pieces with golden models and cocotb benches**, each
  claiming no spec row and each with provisional ports
  ([`rtl/README.md`](rtl/README.md)): the 100BASE-TX line-coding chain (#18),
  the Clause 22 MDC/MDIO slave for registers 0 to 6 (#31), and the PCS
  loopback smoke stub (#3).

Not done: `design/` is empty ("Empty until there is something to draw");
`flow/request-par.json` is a starter request, with synthesis not yet wired up
([`flow/README.md`](flow/README.md)); there is no top level, no
`sim/spec-coverage.md` index (required by spec section 6.5) and no
`reuse.lock.json` ledger (DR-0001, Consequences). T1 items 1 to 9 and 11 have
no evidence in the manifest.

The tracker is empty of buildable work: the only open issues are the tracker
#4 and the automated digest #14, both held. The checklist table in #4 still
shows its initial state (items "blocked on #1", #2 and #3 "in intake") although
#1, #2 and #3 are closed.

## Now

Nothing is in progress and no implementation issue is open. What the
repository itself names as first:

- **The binding rows.** DR-0001 (Consequences): "TX jitter (row 13) and the
  100 m BER (row 17) constrain the clock multiplier's phase noise and the
  slicer's offset and noise. They are addressed first." No issue exists yet for
  the clock multiplier or the slicers.
- **Design and bench work proceeds against the proposed spec.** The
  sequencing recorded in DR-0001 keeps the targets proposed while section 6.5
  evidence is collected against pinned DUT commits.

## Next

Each item is named by the spec or DR-0001; none has an issue yet.

- **Analog blocks designed here** (DR-0001 D7 to D9, D12): the 125 MHz clock
  multiplier, the current-mode line driver with its two 6-bit amplitude trims,
  the receive front end (continuous-time equalizer, two-threshold slicers,
  signal detect and squelch), and bias generation. Every bench models the
  off-chip magnetics and channel rather than an ideal load (`CLAUDE.md`).
- **Adopt the sibling bandgap by pinned reference** as the voltage reference
  (D12), which opens `reuse.lock.json`.
- **Remaining digital rows** (spec section 6.4; rows 5, 7, 21, 22): Manchester
  coding with link integrity and jabber, Clause 28 auto-negotiation (a target,
  D5), the RMII interface with its elasticity buffers, and the phase-picking
  digital CDR loop (D7), then integration into one top level in place of the
  smoke stub, and RMII/MDIO setup and hold STA at both supply endpoints.
- **Open `sim/spec-coverage.md`** so each row's result is indexed as it lands
  (spec section 6.5).

## Later

- Synthesis and place-and-route of the digital half through the three power
  gates in [`flow/README.md`](flow/README.md) (T1 item 11).
- Layout, DRC and LVS clean, then RC-extracted re-verification of every row
  over its full matrix, mismatch Monte Carlo, `klt economy` for rows 24 and 25
  and `klt power` for row 27 (T1 items 2 to 8; spec section 6.5).
- Ratifying commit: `Status: RATIFIED`, the README DRAFT marker dropped, on
  the reviewed head (`CLAUDE.md`, DR-0001).
- Stretch targets in the spec table (MII pin-mux, 25 MHz reference input,
  120 m channel, tighter TX and area bounds) are stretches, not commitments.

## Blocked and waiting

- **#4 (T1 tracker)** rests on `loom:blocked` until all 11 items pass.
- **Ratification** waits on DUT-backed section 6.5 evidence, then fresh EE and
  market reviews from two distinct non-authors on the ratifying head, operator
  approval and a green `2am/ratification` check (DR-0001, Consequences).
- **Row 16 (return loss)** stays a 12 dB screening limit; binding the full
  mask or tightening to 16 dB "is a decision for the operator after the first
  extracted Sdd11" (DR-0001).
- **Row 24 (area)**: the planning budget is 1.24 mm² against the 1.20 mm²
  bound, an accepted open gap "until a routed driver floorplan or a
  digital/clock reduction closes it" (DR-0001).
- **Standard citations**: the IEEE 802.3 text was not read for the draft; a
  row marked **confirm** must be checked against the standard before it is
  cited as one, and conformance claims wait on the Clause 14 and TP-PMD
  fixtures and masks, the production magnetics and the resistor mismatch
  envelope (spec header and section 6.5).

## Not planned

Outside the block; each "needs its own decision record to add" (spec section 1):

- 1000BASE-T and any PAM-5, four-pair or echo-cancelling mode.
- On-die magnetics, the RJ45 connector, the pad ring and ESD structures, and
  the board-level surge network.
- Auto-MDIX. The README defers the analog crossover switch until
  unidirectional TX/RX compliance and 100 m eye/BER closure pass first.
- On-chip MDI termination, Energy-Efficient Ethernet and power-down modes,
  100BASE-FX, and a crystal oscillator circuit.

Ruled out by DR-0001:

- Adopting the sibling PLL, comparator (as the slicer) or LDO (D12). The PLL
  decision is revisited only if that sibling shows 125 MHz held over the full
  grid in one static configuration at under 0.15 mm² assembled.
- A reset-strap default for TX amplitude: the chosen path is host-side factory
  calibration, and a qualified default startup path is out of that record's
  scope.
- An external bias resistor in place of the on-chip trim.
- Relaxing a spec row to make a result pass (`CLAUDE.md`).

## Open direction questions

1. DR-0001 says to keep issue #1 open through evidence collection and close it only on the ratifying merge, but #1 closed when PR #7 merged with the spec still `proposed`. Should #1 be reopened, or should ratification be tracked by a new issue?
2. The evidence-first sequencing that DR-0001 links (keep the targets proposed, design against the proposal) was recorded as auto-selected and "not an operator ruling". Does the operator confirm it, or should ratification of the targets be attempted before DUT evidence exists?
3. The merged work so far is digital (line coding, MDIO), while DR-0001 says the binding analog rows 13 and 17 (clock multiplier, slicers) are addressed first. Which should the next issues be: the clock multiplier and slicers, or the remaining digital rows of spec section 6.4?
4. The only goal this repository tracks is T1 (sim-validated, #4). Is T1 the stopping point for this canary, or is work beyond it (a tape-out, which `measurements/` waits on) intended?
