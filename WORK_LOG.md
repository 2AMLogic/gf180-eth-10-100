# Work Log

Chronological record of merged PRs and closed issues, maintained by the Guide role.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

## Archives

_None yet._

## Entries

### 2026-12-26

- **PR #97**: Re-run the RX front end campaign on the fleet and grade only trees that ran the staged decks (issue #55)
- **PR #100**: perf(sim): load each bias-generator testbench once per stage (issue #99)
- **PR #101**: refactor(sim): run the squelch campaign's debug unit through harness.batch.run_local
- **PR #96**: refactor(verification): share one scratch request builder across the four RTL fault regressions (issue #87)
- **PR #94**: refactor(sim): use the harness PVT grid in five analog campaigns
- **PR #92**: feat(rtl): RMII Rev 1.2 MAC interface with golden model, bench and CI job (issue #46)
- **PR #93**: sim(rx-squelch): launch the fleet job without blocking, name refused launches, sweep the data check (issue #66)
- **PR #90**: refactor(sim): share the campaigns' run_local and fleet_summary through harness.batch
- **PR #91**: Equalizer tail mirror at 41/40 um restores the nominal 100 m decode; RX campaign record (issue #55)
- **PR #89**: test(sim): characterize signal detect at the hot slow corner
- **PR #82**: sim(rx-front-end): record on the mirrored-tail netlist; the 100 m sequence check fails
- **PR #84**: fix(sim): batch submit hands klt the harness's PDK install; VCO bench checks the staircase rises (issue #50)
- **PR #85**: feat: recover 100BASE-TX data with an eight-phase digital CDR
- **PR #86**: fix: drive the squelch bench in receiver Manchester order
- **PR #83**: fix(rtl): 10BASE-T Manchester in IEEE 802.3 order, a 1 low then high (issue #45)
- **Issue #74** (closed): Remove the unused *_spread_pct check kinds and allow_unswept_axes from the sim harness
- **Issue #73** (closed): Remove the unfilled layout/toolchain.json starter pin, which no layout runner reads
- **Issue #99** (closed): Load each bias-generator testbench once per stage instead of 496 times
- **Issue #95** (closed): Reuse the harness single-unit runner for 10BASE-T squelch debug runs
- **Issue #87** (closed): Share the scratch request builder for four cocotb RTL fault regressions
- **Issue #88** (closed): Use the harness PVT grid in five analog campaigns
- **Issue #46** (closed): Add the RMII interface with TX and RX elasticity buffers, and run the cocotb benches in CI
- **Issue #81** (closed): Share the copied run_local and fleet_summary helpers across the sim campaigns
- **Issue #47** (closed): Design the 100BASE-TX phase-picking CDR: decision record, RTL and lock and jitter bench
- **Issue #45** (closed): 10BASE-T Manchester polarity is reversed relative to IEEE 802.3 (transmit, receive and golden model)

### 2026-12-25

- **PR #78**: 10BASE-T receive comparator with squelch and bench (tt only; M45 grid pending)
- **PR #80**: feat(sim): MDI return-loss bench for spec row 16 (M45 record pending)
- **PR #76**: Add 100BASE-TX signal detect circuit, filter and bench (first point only; grid pending)
- **PR #75**: feat(design): RX slicer threshold at 450 mV; 100 m sequence record is on the ideal-tail netlist (issue #55, partial)
- **PR #77**: feat(analog): bias generator from the pinned bandgap (M81 campaign pending)
- **PR #72**: docs(sim): index all 27 spec rows in sim/spec-coverage.md, with a test
- **Issue #68** (closed): Add an MDI return-loss bench for the TX and RX pairs over 1 to 31.25 MHz (spec row 16)
- **Issue #65** (closed): Design the bias generator from the pinned gf180-bandgap reference and replace the ideal current sources
- **Issue #69** (closed): Add sim/spec-coverage.md indexing all 27 spec rows, with a test that keeps it complete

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
