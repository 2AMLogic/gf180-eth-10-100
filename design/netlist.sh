#!/bin/sh
# Regenerate (or, with --check, verify) the committed SPICE netlist of a
# schematic cell under design/, through `klt netlist --block`.
#
#   ./netlist.sh eth_rx_fe            regenerate design/eth_rx_fe/eth_rx_fe.spice
#   ./netlist.sh eth_rx_fe --check    exit 0 if the netlist matches the schematic
#
# The PDK is the gf180mcuD install klt resolves (first match: on the dispatch
# workers the pinned revision lives under ~/.ciel; GF180_PDK_ROOT overrides the
# root); the stock xschem
# devices library is appended by klt itself. No provenance header is written,
# so the committed netlist carries no host path.
set -eu

cell=${1:?usage: netlist.sh <cell> [--check]}
mode=${2:-}
here=$(cd "$(dirname "$0")" && pwd)
if [ -n "${GF180_PDK_ROOT:-}" ]; then
  root_args="--pdk-root $GF180_PDK_ROOT"
  pdk_root=$GF180_PDK_ROOT
else
  pdk_root=$(klt pdk find --pdk gf180mcuD --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["root"])')
  root_args=""
fi
xschem=$pdk_root/gf180mcuD/libs.tech/xschem

exec klt netlist "$here/$cell/$cell.sch" --block --no-provenance-header \
  --pdk gf180mcuD $root_args \
  --rcfile "$xschem/xschemrc" --symbol-path "$xschem/symbols" \
  -o "$here/$cell/$cell.spice" $mode
