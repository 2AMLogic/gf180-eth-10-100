# Work Log

Chronological record of merged PRs and closed issues, maintained by the Guide role.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

## Archives

_None yet._

## Entries

### 2026-12-24

- **PR #63**: feat(sim): RX front end through the channel: the whole campaign on the batch fleet, every grid graded (issue #55)
- **PR #62**: refactor(sim): stage the campaigns' decks through harness.batch.relocate
- **Issue #61** (closed): Replace the two copied transport_deck() functions in the sim campaigns with harness.batch.relocate()
- **PR #59**: feat(sim): RX front end through the 100 m channel: line/replay transient benches, terminal bench, AC grid and grader (issue #55)
- **PR #57**: fix(sim): TX line driver -- score the NLP, fix the 10BASE-TX bench bias, re-size the pre-driver and trim ladder (#54)
- **PR #56**: feat(design): 100BASE-TX receive front end with a 2-bit equalizer and MLT-3 slicers, single-corner record
- **PR #53**: Clock multiplier: DR-0002, multiphase oscillator and open-loop bench (M45 record blocked on fleet capacity)
- **PR #52**: feat(design): current-mode TX line driver with 6-bit trim, benches and schematic evidence
- **Issue #54** (closed): Close the open TX line driver work from #48: rows 10/12/14 failures, 45-point grid, negative controls
- **Issue #49** (closed): Draw the 100BASE-TX receive equalizer and MLT-3 slicers with a single-corner DC and AC record
- **Issue #48** (closed): Draw the current-mode TX line driver with 6-bit amplitude trim and simulate it into the reference network

### 2026-12-22

- **PR #42**: docs: source Clause 28 arbitration defaults
- **Issue #41** (closed): Source the provisional Clause 28 arbitration timers and acknowledge burst count
- **PR #40**: feat(rtl): add Clause 28 auto-negotiation with FLP bursts, arbitration and parallel detection
- **Issue #36** (closed): Add Clause 28 auto-negotiation: FLP bursts, arbitration and parallel detection
- **PR #38**: feat(rtl): add the 10BASE-T digital line side with Manchester coding, link integrity and jabber
- **Issue #35** (closed): Add 10BASE-T digital line side: Manchester coding, link integrity and jabber

### 2026-12-21

- **PR #33**: docs: write the roadmap

### 2026-12-20

- **PR #32**: feat: add the Clause 22 management slave, model and cocotb bench
- **Issue #31** (closed): Add the Clause 22 MDC/MDIO management interface (registers 0-6) with a golden model and cocotb bench
- **PR #29**: feat: add the 100BASE-TX line-coding chain with its golden model and bench
- **Issue #18** (closed): 100BASE-TX line coding chain: golden model, RTL and cocotb bench for scrambler, NRZI and MLT-3 (spec row 22, section 6.4)

### 2026-12-19

- **PR #27**: fix: reject unsupported suffixes in the SPICE value helper
- **Issue #26** (closed): spice_value silently reads an unsupported SPICE suffix as no suffix
- **PR #24**: fix: correct tera and giga multipliers in SPICE value helper
- **Issue #23** (closed): Fix giga and tera multipliers in external-model SPICE value tests
- **PR #22**: feat: add the spec section 4 external models under sim/models
- **Issue #17** (closed): Commit the spec section 4 external models under sim/models/ (reference network, center-tapped transformer, Cat 5 channel with loss fit, Thevenin launch)
- **PR #20**: fix: grade the TX waveform on peak levels, symmetry and edge mismatch
- **Issue #16** (closed): Re-source the TX waveform limits and grader from proposed spec rows 9, 11 and 12 (peak amplitude, symmetry, edge mismatch)

### 2026-12-18

- **PR #7**: docs: propose the 10/100BASE-TX target spec and DR-0001
- **Issue #1** (closed): Draft and ratify the target spec

### 2026-12-17

- **PR #13**: Bump Repo Skills 0.29.15 -> 0.29.20

### 2026-12-16

- **PR #11**: fix: run all pytest suites in CI and fail on an empty test suite
- **Issue #6** (closed): CI unit-test discovery never descends into sim/, verification/ or views/
- **PR #8**: feat: add analog channel and digital verification harness layers
- **Issue #3** (closed): Bootstrap block-specific simulation and verification harness extensions
- **PR #5**: chore: add signoff manifest, repo hygiene checks and CI workflow
- **Issue #2** (closed): Bootstrap T1 item 10 signoff manifest and CI workflow
