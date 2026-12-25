#!/usr/bin/env bash
# Usage : examples/build.sh <nom> <dossier de sortie>
# Produit <nom>.json (netlist), <nom>.routed.json (placement), <nom>.config et <nom>.bit (compressé ou non).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
n=$1; out=$2; lpf=$here/$n.lpf; [ -f "$lpf" ] || lpf=$here/board.lpf; mkdir -p "$out"; cd "$out"
yosys -q -l "$n.synth.log" -p "read_verilog $here/$n.v; synth_ecp5 -top top -json $n.json" >/dev/null
nextpnr-ecp5 --um5g-85k --package CABGA381 --json "$n.json" --lpf "$lpf" --seed 1 \
  --textcfg "$n.config" --write "$n.routed.json" >"$n.pnr.log" 2>&1
ecppack "$n.config" "$n.bit"
ecppack --compress "$n.config" "$n.z.bit"
ecpunpack "$n.bit" "$n.unpacked.config"
