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
  - `run_cocotb.py` -- the runner that needs no `klt` and no PDK: it reads
    the same request, checks its optional `iverilog` version with
    `iverilog -V`, builds with Icarus and runs cocotb's first-party
    `Runner` API, and derives the verdict from the run's `results.xml`,
    never from the simulator's exit code. Exit `0` pass, `1` fail or could
    not run, `77` skipped when a prerequisite is missing or the installed
    version differs from the requested version. Both `--check` and the
    simulation report the reason. The standalone runner accepts
    `requires_tools` entries with an `iverilog` name and an optional version.
- `tests/` -- the pytest suite. Hermetic: the golden table, request
  validation, the verdict read from `results.xml` (a passing run, a planted
  failure, an all-skipped and an empty regression) and the skip path.
  Marked `simulator`: the committed request runs clean through
  cocotb + Icarus, a planted failing testbench is reported as a failure,
  and -- where `klt` is installed -- the same request passes through
  `klt functional-verification`. These skip, with the reason, when
  `iverilog`, `cocotb` or `klt` is absent.

The stub's port list is provisional: the nibble interface's width, clocking
and rate (RMII 50 MHz vs MII 25 MHz), 10BASE-T Manchester coding, the
scrambler, MLT-3, the receiver CDR and auto-negotiation belong to the real
design and the ratified spec (issue #1).

## Running it

From the repository root:

```
python3 verification/run_cocotb.py --check
python3 verification/run_cocotb.py
klt functional-verification verification/request-pcs-loopback.json --format json
pytest verification/tests -m "not simulator"
pytest verification/tests
```

`run_cocotb.py` writes its build and test directories under
`verification/_build/` (git-ignored); pass `--build-dir` / `--test-dir` to
put them elsewhere.
