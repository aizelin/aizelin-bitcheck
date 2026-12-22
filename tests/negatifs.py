#!/usr/bin/env python3
"""Contrôles négatifs : une netlist, un placement ou un brochage faux doit être refusé.

Usage : negatifs.py <arguments de bitcheck>
"""
import copy
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bitcheck import check as C  # noqa: E402


def first(net, kind, key=None):
    return next((n, c) for n, c in net["cells"].items() if c["type"] == kind and (key is None or key(c)))


def flip(text):
    return text.translate(str.maketrans("01", "10"))


def lut_table(ck):
    for kind, par in (("LUT4", "INIT"), ("CCU2C", "INIT0")):
        if any(c["type"] == kind for c in ck.net["cells"].values()):
            c = first(ck.net, kind)[1]
            c["parameters"][par] = flip(c["parameters"][par])
            return "table %s" % kind


def ff_reset(ck):
    c = first(ck.net, "TRELLIS_FF")[1]
    c["parameters"]["REGSET"] = "SET" if c["parameters"]["REGSET"] == "RESET" else "RESET"
    return "valeur de remise à zéro d'une bascule"


def ff_data(ck):
    (_, a), (_, b) = [(n, c) for n, c in ck.net["cells"].items() if c["type"] == "TRELLIS_FF"][:2]
    a["connections"]["DI"], b["connections"]["DI"] = b["connections"]["DI"], a["connections"]["DI"]
    return "deux données de bascules échangées"


def pins(ck):
    a, b = sorted(p for p in ck.pins if p.startswith("led["))[:2]
    ck.pins[a], ck.pins[b] = ck.pins[b], ck.pins[a]
    return "deux LED échangées dans le brochage"


def placement(ck):
    names = [n for n, c in ck.net["cells"].items() if c["type"] == "TRELLIS_FF"][:2]
    ck.place[names[0]], ck.place[names[1]] = ck.place[names[1]], ck.place[names[0]]
    return "deux placements échangés"


def ram_init(ck):
    if not any(c["type"] == "DP16KD" for c in ck.net["cells"].values()):
        return None
    c = first(ck.net, "DP16KD")[1]
    word = c["parameters"]["INITVAL_00"]
    c["parameters"]["INITVAL_00"] = word[:-1] + flip(word[-1])
    return "un bit du contenu initial de la BRAM"


def dram_init(ck):
    if not any(c["type"] == "TRELLIS_DPR16X4" for c in ck.net["cells"].values()):
        return None
    c = first(ck.net, "TRELLIS_DPR16X4")[1]
    c["parameters"]["INITVAL"] = "1" * len(c["parameters"]["INITVAL"])
    return "contenu initial de la RAM distribuée"


def main():
    args = C.parser().parse_args()
    ck, _ = C.load(args)
    if C.verify(ck):
        sys.exit("le flux d'origine est refusé")
    saved = copy.deepcopy((ck.net, ck.place, ck.pins))
    failures = 0
    for change in (lut_table, ff_reset, ff_data, pins, placement, ram_init, dram_init):
        ck.net, ck.place, ck.pins = copy.deepcopy(saved)
        label = change(ck)
        if label is None:
            continue
        refused = bool(C.verify(ck))
        failures += not refused
        print("%-45s %s" % (label, "refusé" if refused else "ACCEPTÉ (ÉCHEC)"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
