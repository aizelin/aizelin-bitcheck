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


def mults(ck):
    return [(n, c) for n, c in ck.net["cells"].items() if c["type"] == "MULT18X18D"]


def mult_operand(ck):
    if not mults(ck):
        return None
    conn = mults(ck)[0][1]["connections"]
    j = next(j for j in range(1, 18) if conn["A%d" % j] != conn["A0"])
    conn["A0"], conn["A%d" % j] = conn["A%d" % j], conn["A0"]
    return "deux bits d'un opérande de multiplieur échangés"


def mult_product(ck):
    if not mults(ck):
        return None
    conn = mults(ck)[0][1]["connections"]
    conn["P0"], conn["P1"] = conn["P1"], conn["P0"]
    return "deux bits d'un produit échangés"


def mult_signed(ck):
    if not mults(ck):
        return None
    conn = mults(ck)[0][1]["connections"]
    conn["SIGNEDA"] = ["1" if conn["SIGNEDA"][0] == "0" else "0"]
    return "signe d'un opérande de multiplieur"


def mult_placement(ck):
    if len(mults(ck)) < 2:
        return None
    (a, _), (b, _) = mults(ck)[:2]
    ck.place[a], ck.place[b] = ck.place[b], ck.place[a]
    return "deux multiplieurs échangés"


def mult_params(ck):
    if not mults(ck):
        return None
    mults(ck)[0][1]["parameters"]["REG_INPUTA_CLK"] = "CLK0"
    return "multiplieur à entrée registrée dans la netlist"


def dsp_bit(ck, setting, option, value):
    """Force à value un bit de l'option d'un réglage du premier multiplieur, dans le flux."""
    name, cell = mults(ck)[0]
    x, y, z = ck.place[name].split("/")
    x, y, z = int(x[1:]), int(y[1:]), int(z[-1])
    for t in ck.mult_image(x, y, z):
        enums = ck.fab.dev.tile_type(t.type).enums
        for opt, group in enums.get("MULT18_%d.%s" % (z, setting), (None, []))[1]:
            for f, b, inv in group if opt == option else ():
                if inv:
                    continue
                frame, bit = t.start_frame + f, t.start_bit + b
                if (ck.fab.frames[frame] >> bit & 1) != value:
                    ck.fab.frames[frame] ^= 1 << bit
                    ck.fab.redecode(t)
                    return lambda: (ck.fab.frames.__setitem__(frame, ck.fab.frames[frame] ^ (1 << bit)),
                                    ck.fab.redecode(t))
    raise AssertionError("aucun bit à forcer : %s %s" % (setting, option))


FLUX = (("registre d'entrée de multiplieur activé (bit retiré)", "REG_INPUTA_CLK", "NONE", 0),
        ("registre de sortie de multiplieur activé (bit ajouté)", "REG_OUTPUT_CLK", "CLK0", 1),
        ("source d'opérande B changée", "SOURCEB_MODE", "C_SHIFT", 1),
        ("multiplieur retiré du bloc (bit retiré)", "MODE", "MULT18X18D", 0),
        ("sortie du multiplieur non routée (bit retiré)", "CIBOUT_BYP", "ON", 0))


def main():
    args = C.parser().parse_args()
    ck, _ = C.load(args)
    if C.verify(ck):
        sys.exit("le flux d'origine est refusé")
    saved = copy.deepcopy((ck.net, ck.place, ck.pins))
    failures = 0
    def report(label):
        nonlocal failures
        refused = bool(C.verify(ck))
        failures += not refused
        print("%-55s %s" % (label, "refusé" if refused else "ACCEPTÉ (ÉCHEC)"))

    for change in (lut_table, ff_reset, ff_data, pins, placement, ram_init, dram_init,
                   mult_operand, mult_product, mult_signed, mult_placement, mult_params):
        ck.net, ck.place, ck.pins = copy.deepcopy(saved)
        label = change(ck)
        if label is not None:
            report(label)
    ck.net, ck.place, ck.pins = copy.deepcopy(saved)
    for label, setting, option, value in FLUX if mults(ck) else ():
        undo = dsp_bit(ck, setting, option, value)
        report(label)
        undo()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
