#!/usr/bin/env python3
"""Test par mutation : inverse un bit de la mémoire de configuration et relance la vérification.

Les bits sont inversés après lecture du flux (équivalent à un flux au CRC recalculé).
Usage : mutate.py <arguments de bitcheck> [--count N] [--seed S]
"""
import collections
import os
import random
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bitcheck import check as C  # noqa: E402


def main():
    ap = C.parser()
    ap.add_argument("--count", type=int, default=300)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    ck, bs = C.load(args)
    if C.verify(ck):
        sys.exit("le flux d'origine est refusé")
    fab, dev = ck.fab, ck.fab.dev
    owners = collections.defaultdict(list)          # trame -> tuiles
    for t in dev.tiles:
        for f in range(t.start_frame, t.start_frame + t.frames):
            owners[f].append(t)

    def tiles_of(f, b):
        return [t for t in owners[f] if t.start_bit <= b < t.start_bit + t.rows]

    used = set(ck.used)                              # réglages lus par la vérification de référence
    holders = collections.defaultdict(list)          # bit -> réglages qui le portent
    for t, d in fab.decoded.items():
        items = [("arc", sink, ones) for sink, _src, ones in d.arcs]
        items += [(k, n, v[1]) for k, tab in (("enum", d.enums), ("word", d.words)) for n, v in tab.items()]
        for kind, name, ones in items:
            for f, b in ones:
                holders[t.start_frame + f, t.start_bit + b].append((t, kind, name))

    def reason(f, b):
        """Pourquoi un bit à 1 peut être effacé sans refus."""
        held = holders.get((f, b))
        if not held:
            return "bit fixe du gabarit (non décrit par la base)"
        live = [h for h in held if (h[0].name, h[1], h[2]) in used]
        if not live:
            return "réglage jamais lu : logique morte, attache ou broche inutilisée"
        t, kind, name = live[0]
        if name.endswith(".INIT"):
            return "case de table de LUT inatteignable (entrée constante)"
        return "réglage lu, variante sans effet : %s %s %s" % (t.type, kind, name)

    def added(f, b):
        """Quel réglage un bit mis à 1 crée-t-il (pour les mutants acceptés) ?"""
        fab.frames[f] ^= 1 << b
        out = []
        for t in tiles_of(f, b):
            fab.redecode(t)
            d, pos = fab.decoded[t], (f - t.start_frame, b - t.start_bit)
            out += ["arc " + sink for sink, _s, ones in d.arcs if pos in ones]
            out += [n for tab in (d.enums, d.words) for n, v in tab.items() if pos in v[1]]
        fab.frames[f] ^= 1 << b
        for t in tiles_of(f, b):
            fab.redecode(t)
        kind = re.sub(r"\d+", "#", re.sub(r"SLICE[A-D]", "SLICEx", out[0])) if out else "bit sans réglage"
        return "réglage créé mais sans consommateur : " + kind

    def trial(flips):
        for f, b in flips:
            fab.frames[f] ^= 1 << b
        for f, b in flips:
            for t in tiles_of(f, b):
                fab.redecode(t)
        try:
            return C.verify(ck)
        except (C.Reject, RecursionError, KeyError, ValueError) as e:
            return [str(e) or type(e).__name__]
        finally:
            for f, b in flips:
                fab.frames[f] ^= 1 << b
            for f, b in flips:
                for t in tiles_of(f, b):
                    fab.redecode(t)

    rng = random.Random(args.seed)
    ones = [(f, b) for f, v in enumerate(fab.frames) for b in range(v.bit_length()) if v >> b & 1]
    # tuiles touchées par le design : les zéros y sont tirés au sort
    used_tiles = sorted(fab.decoded, key=lambda t: t.name)
    inside = []
    while len(inside) < args.count:
        t = rng.choice(used_tiles)
        f, b = t.start_frame + rng.randrange(t.frames), t.start_bit + rng.randrange(t.rows)
        if not fab.frames[f] >> b & 1:
            inside.append((f, b))
    anywhere = [(rng.randrange(dev.num_frames), rng.randrange(dev.bits_per_frame)) for _ in range(args.count)]
    campaigns = (("bit à 1 mis à 0", [rng.choice(ones) for _ in range(args.count)]),
                 ("bit à 0 mis à 1, tuile occupée", inside),
                 ("bit quelconque de la puce", anywhere))
    if ck.dsp:                                      # tuiles des blocs de multiplieurs utilisés
        dsp = sorted(ck.dsp, key=lambda t: t.name)
        set_bits = [(t.start_frame + f, t.start_bit + b) for t in dsp
                    for f, b in sorted(dev.tile_bits(t, fab.frames))]
        clear = []
        while len(clear) < args.count:
            t = rng.choice(dsp)
            f, b = t.start_frame + rng.randrange(t.frames), t.start_bit + rng.randrange(t.rows)
            if not fab.frames[f] >> b & 1:
                clear.append((f, b))
        campaigns += (("tuile DSP, bit à 1 mis à 0", rng.sample(set_bits, min(args.count, len(set_bits)))),
                      ("tuile DSP, bit à 0 mis à 1", clear))
    for label, bits in campaigns:
        missed, why = collections.Counter(), collections.Counter()
        for f, b in bits:
            if not trial([(f, b)]):
                if fab.frames[f] >> b & 1:
                    why[reason(f, b)] += 1
                else:
                    why[added(f, b)] += 1
                for t in tiles_of(f, b)[:1]:
                    missed[t.type] += 1
                if not tiles_of(f, b):
                    missed["hors tuile"] += 1
        n = sum(missed.values())
        print("%-32s : %4d/%4d détectés (%.1f %%) ; acceptés par type de tuile : %s"
              % (label, len(bits) - n, len(bits), 100.0 * (len(bits) - n) / len(bits),
                 dict(missed.most_common(5))))
        for text, count in why.most_common(8):
            print("      %4d  %s" % (count, text))
    # contenu des mémoires
    if ck.ebr_data:
        total = hit = 0
        for _ in range(args.count):
            wid = rng.choice(sorted(ck.ebr_data))
            addr, bit = rng.randrange(2048), rng.randrange(9)
            old = ck.ebr_data[wid].get(addr, 0)
            ck.ebr_data[wid][addr] = old ^ (1 << bit)
            total += 1
            hit += bool(C.verify(ck))
            ck.ebr_data[wid][addr] = old
        print("%-32s : %4d/%4d détectés" % ("bit de contenu EBR", hit, total))


if __name__ == "__main__":
    main()
