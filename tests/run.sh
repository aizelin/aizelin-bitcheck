#!/usr/bin/env bash
# Construit les exemples, les vérifie, compare le décodage à ecpunpack, lance les mutations
# et un contrôle négatif (netlist modifiée d'un seul bit de table).
# Usage : tests/run.sh [dossier de travail]
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work=${1:-$HOME/bitcheck-work}
cd "$root"
python3 tests/flux.py
for n in counter mem dsp wide widths; do
  o=$work/$n
  lpf=examples/$n.lpf; [ -f "$lpf" ] || lpf=examples/board.lpf
  bash examples/build.sh $n "$o" >"$work.build.log" 2>&1
  echo "== $n"
  python3 -m bitcheck.check "$o/$n.z.bit" "$o/$n.json" "$o/$n.routed.json" "$lpf"
  python3 tests/diff_ecpunpack.py "$o/$n.bit" "$o/$n.unpacked.config" | sed -n 1,2p
  python3 -I - "$o/$n.json" "$o/$n.bad.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
cells = d["modules"]["top"]["cells"].values()
c, key = next((c, k) for t, k in (("CCU2C", "INIT0"), ("LUT4", "INIT")) for c in cells if c["type"] == t)
c["parameters"][key] = "".join("10"[int(x)] for x in c["parameters"][key])
json.dump(d, open(sys.argv[2], "w"))
PY
  if python3 -m bitcheck.check "$o/$n.z.bit" "$o/$n.bad.json" "$o/$n.routed.json" "$lpf" >"$work.bad.log" 2>&1; then
    echo "ÉCHEC : netlist fausse acceptée" >&2; exit 1
  fi
  grep -q "^REFUSÉ" "$work.bad.log" || { tail -n 5 "$work.bad.log"; echo "ÉCHEC : le contrôleur s'est arrêté sans verdict" >&2; exit 1; }
  echo "netlist modifiée : refusée"
  python3 tests/negatifs.py "$o/$n.z.bit" "$o/$n.json" "$o/$n.routed.json" "$lpf" | tee "$work.neg.log"
  if [ $n = wide ]; then   # contre-épreuves que ce design doit exercer
    for t in "sélection d'un PFUMX changée" "sélection d'un L6MUX21 changée" "sélection d'un PFUMX forcée" "flux en WRITEMODE_A" \
             "netlist en WRITEMODE_A" "bit de sélection PDPW16KD" "attache à 0 sur une entrée lue de DP16KD"; do
      grep -q "^$t.* refusé" "$work.neg.log" || { echo "ÉCHEC : contre-épreuve absente : $t" >&2; exit 1; }
    done
  fi
  if [ $n = widths ]; then
    for t in "flux en DATA_WIDTH_B" "netlist en DATA_WIDTH_B" "type de broche incomplet" "bit de type de broche sur une tuile sans broche"; do
      grep -q "^$t.* refusé" "$work.neg.log" || { echo "ÉCHEC : contre-épreuve absente : $t" >&2; exit 1; }
    done
  fi
  # contre-épreuves de broche que chaque design doit exercer (F1B8 en entrée : mem, dsp, wide)
  broches=("type de broche effacé d'une tuile, sortie" "type de broche effacé d'une tuile, entrée"
           "tuile de broche entière vidée, sortie" "tuile de broche entière vidée, entrée")
  if [ $n = widths ]; then broches+=("F3B3 seul effacé, sortie" "F3B3 seul effacé, entrée" "F1B8 seul effacé, sortie"); fi
  if [ $n = wide ]; then broches+=("F1B8 seul effacé, entrée"); fi
  broches+=("tension de banque effacée" "tension de banque en 2V5" "tension de banque en 1V8")
  for t in "${broches[@]}"; do
    grep -q "^$t.* refusé" "$work.neg.log" || { echo "ÉCHEC : contre-épreuve absente : $t" >&2; exit 1; }
  done
  python3 tests/mutate.py "$o/$n.z.bit" "$o/$n.json" "$o/$n.routed.json" "$lpf" --count "${MUTANTS:-300}"
done
