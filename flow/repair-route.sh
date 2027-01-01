#!/usr/bin/env bash
# Replay the instance-specific, sizing-only ECOs on the freshly routed DEF.
# Keep the original route and each intermediate result for comparison.
set -euo pipefail
cd "$(dirname "$0")"
export PDK=gf180mcuD
mkdir -p .klt/reports
pnr=.klt/place-and-route
top=eth_10_100_top

repair() {
    local pass=$1 digest=$2
    # Instance names and placement are revision-specific. Stop before
    # applying any edits to a different design or a different route.
    printf '%s  %s\n' "$digest" "$pnr/$top.def" | sha256sum -c -
    if [[ -e .klt/pre-eco-$pass ]]; then
        echo "Already have .klt/pre-eco-$pass. Replay in a fresh flow directory." >&2
        exit 1
    fi
    klt extract request-openrcx.json --format json > ".klt/reports/pre-eco-$pass-rc.json"
    mv "$pnr" ".klt/pre-eco-$pass"
    klt place-and-route request-par.json --threads 4 --eco "eco-$pass.json" \
        --format json > ".klt/reports/eco-$pass.json"
    jq -e '.status == "ok" and .eco.routing.design_is_routed and
           .eco.routing.unrouted_net_count == 0 and .eco.routing.route_drc_violation_count == 0' \
        ".klt/reports/eco-$pass.json" > /dev/null
    cp "$pnr/${top}_eco.def" "$pnr/$top.def"
    cp "$pnr/${top}_eco.v" "$pnr/$top.v"
    cp "$pnr/${top}_eco.guide" "$pnr/${top}_route.guide"
}

repair 1 666e3266529ff87c0b20b5b9a80df31a884054eb623526c14c95a098f59282ad
repair 2 96d615ce93bbd4d9ba904218cfe91413267d31d692f513104da77b1141d98197
# Change the Metal1 contact access at u_cdr/receiver/_1408_ (GF180 CO.6a).
repair 3 1648d39cc1fe95aa244c624880c32db4aa8dd4776eb9a3e340778b8ad7e6ef96

# Rebuild the layout and measure the PDN on the final DEF and GDS.
klt place-and-route request-par.json --from-def "$pnr/$top.def" \
    --format json > .klt/reports/merge.json
cp "$pnr/${top}_from_def.gds" "$pnr/$top.gds"
klt place-and-route request-par.json --from-def "$pnr/$top.def" --gds "$pnr/$top.gds" \
    --erc-spec erc-supply-spec.json --format json > .klt/reports/power.json
jq -e '.from_def.gds.matches_def and .power.pdn and .power.tapcell_master != null' \
    .klt/reports/power.json > /dev/null
klt extract request-openrcx.json --format json > .klt/reports/openrcx.json
