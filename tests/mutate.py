#!/usr/bin/env python3
"""Test par mutation : inverse un bit de la mémoire de configuration et relance la vérification.

Les bits sont inversés après lecture du flux (équivalent à un flux au CRC recalculé).
Usage : mutate.py <arguments de bitcheck> [--count N] [--seed S] [--detail]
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
    ap.add_argument("--detail", action="store_true", help="une ligne par mutant accepté")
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

    def added(f, b, read):
        """Quel réglage un bit mis à 1 crée-t-il ? read : réglages lus en vérifiant ce mutant."""
        fab.frames[f] ^= 1 << b
        out, seen = [], False
        for t in tiles_of(f, b):
            fab.redecode(t)
            d, pos = fab.decoded[t], (f - t.start_frame, b - t.start_bit)
            held = [("arc", sink) for sink, _s, ones in d.arcs if pos in ones]
            held += [(k, n) for k, tab in (("enum", d.enums), ("word", d.words))
                     for n, v in tab.items() if pos in v[1]]
            out += ["arc " + n if k == "arc" else n for k, n in held]
            seen |= any((t.name, k, n) in read for k, n in held)
        fab.frames[f] ^= 1 << b
        for t in tiles_of(f, b):
            fab.redecode(t)
        kind = re.sub(r"\d+", "#", re.sub(r"SLICE[A-D]", "SLICEx", out[0])) if out else "bit sans réglage"
        return ("réglage lu, sans effet sur la fonction : " if seen else "réglage créé mais jamais lu : ") + kind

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
    # attache constante sur un fil routé vers une entrée de bloc : aucun mutant admis
    ties = []
    for t in dev.tiles:
        for name, (_d, options) in dev.tile_type(t.type).enums.items():
            wire = fab.wire(t.x, t.y, name[4:-3]) if name.startswith("CIB.J") else None
            if wire in ck.drivers and ck.drivers[wire][1] in used:
                ties += [(t.start_frame + g[0][0], t.start_bit + g[0][1]) for o, g in options
                         if o in ("0", "1") and len(g) == 1 and not g[0][2]]
    ties = sorted({(f, b) for f, b in ties if not fab.frames[f] >> b & 1})
    if ties:
        campaigns += (("attache d'une entrée routée", rng.sample(ties, min(args.count, len(ties)))),)
    status = 0
    for label, bits in campaigns:
        missed, why = collections.Counter(), collections.Counter()
        for f, b in bits:
            if not trial([(f, b)]):
                text = reason(f, b) if fab.frames[f] >> b & 1 else added(f, b, set(ck.used))
                why[text] += 1
                if args.detail:
                    for t in tiles_of(f, b) or [None]:
                        print("    F%d B%d %s F%dB%d %s" % (f, b, t.name if t else "hors tuile", f - t.start_frame if t else 0,
                                                            b - t.start_bit if t else 0, text))
                for t in tiles_of(f, b)[:1]:
                    missed[t.type] += 1
                if not tiles_of(f, b):
                    missed["hors tuile"] += 1
        n = sum(missed.values())
        if label.startswith(("tuile DSP", "attache")) and n:      # propriétés exactes : aucun mutant admis
            status = 1
        print("%-32s : %4d/%4d détectés (%.1f %%) ; acceptés par type de tuile : %s"
              % (label, len(bits) - n, len(bits), 100.0 * (len(bits) - n) / len(bits),
                 dict(missed.most_common(5))))
        for text, count in why.most_common(8):
            print("      %4d  %s" % (count, text))
    # contenu des mémoires : propriété exacte, tout bit changé doit être refusé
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
        if hit != total:
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
