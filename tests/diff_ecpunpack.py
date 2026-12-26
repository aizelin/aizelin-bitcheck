#!/usr/bin/env python3
"""Compare le décodage de bitcheck à celui d'ecpunpack (test différentiel, pas une preuve).

Usage : diff_ecpunpack.py flux.bit sortie_ecpunpack.config
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bitcheck.bitstream import Bitstream  # noqa: E402
from bitcheck.trellis import Decoded, Device  # noqa: E402


def theirs(path):
    items, ebr, tile, block = set(), {}, None, None
    with open(path) as f:
        for line in f:
            t = line.split()
            if not t:
                block = None
                continue
            if t[0] == ".tile":
                tile, block = t[1], None
            elif t[0] == ".bram_init":
                block = ebr.setdefault(int(t[1]), [])
            elif t[0].startswith("."):
                block = None
            elif block is not None:
                block.extend(int(v, 16) for v in t)
            elif t[0] in ("arc:", "word:", "enum:", "unknown:"):
                items.add((tile,) + tuple(t))
    return items, ebr


def ours(dev, bs, other):
    """Réglages vus par bitcheck, et ceux d'ecpunpack qu'il confirme."""
    items, agreed = set(), set()
    for tile in dev.tiles:
        tt = dev.tile_type(tile.type)
        dec = Decoded(tt, dev.tile_bits(tile, bs.frames))
        for sink, srcs, ones in dec.arcs:
            hits = {(tile.name, "arc:", sink, s) for s in srcs} & other
            agreed |= hits
            if ones and not hits:
                items.add((tile.name, "arc:", sink, "|".join(srcs)))
        for name, (val, ones) in dec.words.items():
            default, groups = tt.words[name]
            # mot réparti : pour un bit absent de cette tuile, ecpunpack écrit la valeur par défaut
            full = "".join(v if g else d for v, g, d in zip(val, groups, default[::-1]))
            key = (tile.name, "word:", name, full[::-1])
            if key in other:
                agreed.add(key)
            elif ones:
                items.add(key)
        for name, (opts, ones) in dec.enums.items():
            default = tt.enums[name][0]
            hits = {(tile.name, "enum:", name, o) for o in opts} & other
            agreed |= hits
            if ones and not hits and default not in opts:
                items.add((tile.name, "enum:", name, "|".join(sorted(opts))))
        for f, b in dec.unknown:
            key = (tile.name, "unknown:", "F%dB%d" % (f, b))
            (agreed if key in other else items).add(key)
    return items, agreed


def admitted(item):
    """Écart connu : ecpunpack écrit « EBRn.MODE _NONE_ » (valeur de repli) sur la tuile voisine
    d'une BRAM."""
    return item[1] == "enum:" and re.match(r"EBR\d\.MODE$", item[2]) and item[3] == "_NONE_"


def main():
    dev = Device()
    bs = Bitstream(sys.argv[1], dev.num_frames, dev.bits_per_frame, dev.idcode)
    a, ebr = theirs(sys.argv[2])
    extra, agreed = ours(dev, bs, a)
    only_a, only_b = sorted(x for x in a - agreed if not admitted(x)), sorted(extra)
    print("réglages ecpunpack : %d, confirmés par bitcheck : %d" % (len(a), len(agreed)))
    print("seulement ecpunpack : %d, seulement bitcheck : %d" % (len(only_a), len(only_b)))
    for x in only_a[:12]:
        print("  E", " ".join(x))
    for x in only_b[:12]:
        print("  B", " ".join(x))
    ok_ebr = sorted(ebr) == sorted(bs.ebr) and all(
        [bs.ebr[w].get(i, 0) for i in range(2048)] == ebr[w] for w in ebr)
    print("contenu EBR : %d bloc(s), %s" % (len(bs.ebr), "identique" if ok_ebr else "DIFFÉRENT"))
    return 0 if not only_a and not only_b and ok_ebr else 1


if __name__ == "__main__":
    sys.exit(main())
