# layout

Physical verification (DRC/LVS) and its tooling. Where the artifacts land is decided by the flow this repo adopts.

The digital top's physical verification runs from `flow/`: its first recorded route, the
`klt lvs` / `klt erc` / `klt drc` gates on it and the post-route STA are indexed by
[`flow/records/20270101-143346-e68bc63-route.md`](../flow/records/20270101-143346-e68bc63-route.md).
The routed DEF, GDS and as-built netlist are in the fleet artifact store, named by SHA-256 in
[`flow/records/20270101-143346-e68bc63-route-artifacts.json`](../flow/records/20270101-143346-e68bc63-route-artifacts.json)
(`klt artifact get <manifest> --all -o .`). [`toolchain.json`](toolchain.json) pins the klt commit
they were verified with.
