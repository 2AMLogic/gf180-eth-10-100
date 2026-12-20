# verification

cocotb testbenches. Recorded results are append-only evidence: a re-run
mints a new record, and a correction cites the record it supersedes rather
than editing it.

## Contents

- `eth_10_100_pcs` loopback smoke -- the minimal PCS stub
  (`rtl/eth_10_100_pcs.v`: 4B/5B encode, loopback mux, decode):
  - `pcs_code_groups.py` -- the golden 4B/5B table (IEEE 802.3 Clause 24),
    written from the standard with no structure shared with the RTL, so
    comparing against it catches the RTL's mistakes rather than a shared one.
    Pure standard library, importable outside the simulator.
  - `test_pcs_loopback.py` -- the cocotb testbench: the encoder emits the
    standard's code groups; 512 random nibbles round-trip through the
    loopback unchanged; the loopback is a mux, not a short; control groups
    decode to neither data nor error and every invalid group raises
    `rx_error` (a planted fault the decoder must flag); reset clears every
    output register. Sampling follows `gf180-usb2-phy`'s testbenches: drive
    on a `FallingEdge`, read registered outputs on the `FallingEdge` after
    the `RisingEdge` that clocked them.
  - `request-pcs-loopback.json` -- the `klt.functional_verification.request/1`
    document for `klt functional-verification` (the sibling canary's runner,
    which yields the evidence envelope).
- `eth_100basetx_line` 100BASE-TX line coding -- the scrambler, NRZI and
  MLT-3 chain (`rtl/eth_100basetx_line.v`), for proposed spec row 22 and
  section 6.4 (no spec row is claimed as met):
  - `pcs_line_model.py` -- the golden model of the transmit and receive
    chain: 4B/5B framing with /J/ /K/, /T/ /R/ and /I/ on top of
    `pcs_code_groups.py`, the 11-bit side-stream scrambler (x^11 + x^9 + 1,
    reset value all ones) and its descrambler with the synchronisation rule,
    NRZI, and MLT-3 encode and decode. Plain functions and two small
    classes over bit lists, written from the coding rules with no structure
    shared with the RTL. Its docstring fixes the conventions a bit-exact
    comparison needs: serial bit order (Clause 24 table order, leftmost bit
    first), scrambler polynomial and seed, NRZI polarity, the initial
    MLT-3 state, the receiver's lock rule (11 bits of history and a 22-bit
    run, inside the 88-bit window row 22 cites), reacquisition when IDLE
    reveals a different phase during the delimiter hunt, and the level
    encoding on the RTL's ports.
  - `test_pcs_line.py` -- the cocotb testbench. The three transmit
    observables (scrambled bit, NRZI level, MLT-3 level) equal the model's
    on every unit interval over 2^14 symbols of scrambled IDLE and over
    framed pseudorandom, all-zero and alternating payloads with legal
    delimiters and interpacket gaps; the receiver's output registers equal
    the model's parse of the same stream on every unit interval, through the
    symbol loopback and from an external line the model drives from
    scrambler phases and line levels of its own (descrambler lock is
    measured against the 88-bit window). Literal wire vectors check transmit
    and external receive bit order and lock recovery after starting in
    payload. A corrupt code group pulses `rx_error` and the receiver
    recovers on the next frame. A data group in the /R/ slot raises
    `rx_error` without asserting `rx_valid`. Reset clears every register
    and the chain restarts from its reset state.
  - `request-pcs-line.json` -- the request for that bench, separate from the
    smoke request so the two simulations stay reproducible apart.
  - `run_cocotb.py` -- the runner that needs no `klt` and no PDK: it reads a
    request, checks its optional `iverilog` version with `iverilog -V`,
    builds with Icarus and runs cocotb's first-party `Runner` API, and
    derives the verdict from the run's `results.xml`, never from the
    simulator's exit code. Exit `0` pass, `1` fail or could not run, `77`
    skipped when a prerequisite is missing or the installed version differs
    from the requested version. Both `--check` and the simulation report the
    reason. The standalone runner accepts `requires_tools` entries with an
    `iverilog` name and an optional version. It defaults to the smoke
    request; pass `--request` for the line bench.
- `tests/` -- the pytest suite. Hermetic: both golden models (`test_pcs_code_groups.py`,
  `test_pcs_line_model.py`: every data and control code group, MLT-3 output
  that never steps straight between +1 and -1, the 2047-bit minimum period of
  the scrambled IDLE bitstream against the 8188-bit period of its MLT-3
  levels, descrambler lock inside the 88-bit window from every scrambler
  phase, frames recovered unchanged), request validation, the verdict read
  from `results.xml` (a passing run, a planted failure, an all-skipped and
  an empty regression) and the skip path. Marked `simulator`: both committed
  requests run clean through cocotb + Icarus, a planted failing testbench is
  reported as a failure, a temporary fault in each line-coding stage
  (scrambler tap, NRZI polarity, MLT-3 state) fails the line bench with the
  transmit comparisons and leaves the external-line tests passing, and --
  where `klt` is installed -- both requests pass through
  `klt functional-verification`. These skip, with the reason, when
  `iverilog`, `cocotb` or `klt` is absent.

The port lists are provisional: the nibble interface's width, clocking and
rate (RMII 50 MHz vs MII 25 MHz), 10BASE-T Manchester coding, the receiver
CDR and auto-negotiation belong to the real design and the ratified spec
(issue #1).

## Running it

From the repository root:

```
python3 verification/run_cocotb.py --check
python3 verification/run_cocotb.py
python3 verification/run_cocotb.py --request verification/request-pcs-line.json --build-dir verification/_build/pcs-line
klt functional-verification verification/request-pcs-loopback.json --format json
klt functional-verification verification/request-pcs-line.json --format json
pytest verification/tests -m "not simulator"
pytest verification/tests
```

`run_cocotb.py` writes its build and test directories under
`verification/_build/` (git-ignored); pass `--build-dir` / `--test-dir` to
put them elsewhere.
