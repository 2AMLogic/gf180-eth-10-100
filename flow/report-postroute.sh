#!/usr/bin/env bash
# Run after OpenRCX. Keep the raw STA responses and the endpoint census
# together in .klt/reports. The STA Tcl is overwritten on each invocation.
set -euo pipefail
cd "$(dirname "$0")"
export PDK=gf180mcuD
mkdir -p .klt/reports
request=$(mktemp ./postroute-XXXXXX.json)
trap 'rm -f "$request"' EXIT
coverage=records/20270101-143122-32d7b92-sta-coverage.tcl
for clock in ref-clk line-clk ten-clk mdc; do
    slow="request-sta-postroute-$clock.json"
    out=".klt/reports/$clock"
    klt sta "$slow" --format json > "$out-slow.json"
    cat .klt/sta/sta_eth_10_100_top.tcl "$coverage" > ".klt/$clock-coverage.tcl"
    openroad -no_init -exit ".klt/$clock-coverage.tcl" > ".klt/$clock-coverage.log"
    grep -E '^(UNTIMED|COVERAGE|INPUT) ' ".klt/$clock-coverage.log" > "$out-coverage.txt"

    # Keep every constraint. Change only the Liberty and the extracted
    # RC corner, and ask for all failing endpoints on either side.
    jq '.pdk.corner = "ff_n40C_3v60" | .spef |= sub("max[.]spef$"; "min.spef")
        | .constraints.max_violating_endpoints = 2000' "$slow" > "$request"
    klt sta "$request" --format json > "$out-fast.json"
done

# Also time all domains together with the route's asynchronous groups.
jq --slurpfile par request-par.json '
    .constraints |= (del(.clock_port, .clock_period_ns)
        + ($par[0].constraints | {clocks, clock_groups}))' \
    request-sta-postroute-ref-clk.json > "$request"
klt sta "$request" --format json > .klt/reports/all-slow.json

# klt samples at most 20 unconstrained endpoints in its JSON response.
# Run the same OpenSTA check without truncation on the combined design.
cp .klt/sta/sta_eth_10_100_top.tcl .klt/all-coverage.tcl
cat >> .klt/all-coverage.tcl <<'TCL'
foreach row [sta::check_timing_cmd 0 0 0 0 1 0 0] {
    foreach pin [lrange $row 1 end] {puts "UNCONSTRAINED $pin"}
}
TCL
openroad -no_init -exit .klt/all-coverage.tcl > .klt/all-coverage.log
awk '/^UNCONSTRAINED /' .klt/all-coverage.log > .klt/reports/all-coverage.txt
