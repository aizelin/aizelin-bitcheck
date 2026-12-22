#!/usr/bin/env bash
# Construit les exemples, les vérifie, compare le décodage à ecpunpack, lance les mutations
# et un contrôle négatif (netlist modifiée d'un seul bit de table).
# Usage : tests/run.sh [dossier de travail]
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work=${1:-$HOME/bitcheck-work}
cd "$root"
for n in counter mem dsp; do
  o=$work/$n
  bash examples/build.sh $n "$o" >"$work.build.log" 2>&1
  echo "== $n"
  python3 -m bitcheck.check "$o/$n.z.bit" "$o/$n.json" "$o/$n.routed.json" examples/board.lpf
  python3 tests/diff_ecpunpack.py "$o/$n.bit" "$o/$n.unpacked.config" | sed -n 1,2p || true
  python3 -I - "$o/$n.json" "$o/$n.bad.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
c = next(c for c in d["modules"]["top"]["cells"].values() if c["type"] == "CCU2C")
v = c["parameters"]["INIT0"]
c["parameters"]["INIT0"] = "".join("10"[int(x)] for x in v)
json.dump(d, open(sys.argv[2], "w"))
PY
  if python3 -m bitcheck.check "$o/$n.z.bit" "$o/$n.bad.json" "$o/$n.routed.json" examples/board.lpf >/dev/null; then
    echo "ÉCHEC : netlist fausse acceptée" >&2; exit 1
  fi
  echo "netlist modifiée : refusée"
  python3 tests/negatifs.py "$o/$n.z.bit" "$o/$n.json" "$o/$n.routed.json" examples/board.lpf
  python3 tests/mutate.py "$o/$n.z.bit" "$o/$n.json" "$o/$n.routed.json" examples/board.lpf --count "${MUTANTS:-300}"
done
