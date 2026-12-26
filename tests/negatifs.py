#!/usr/bin/env python3
"""Contrôles négatifs : une netlist, un placement ou un brochage faux doit être refusé.

Usage : negatifs.py <arguments de bitcheck>
"""
import copy
import os
import re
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


def params(kind, label, wanted="", **values):
    """Contrôle : la première cellule du type reçoit ces paramètres dans la netlist."""
    def change(ck):
        if not any(c["type"] == kind for c in ck.net["cells"].values()):
            return None
        first(ck.net, kind)[1]["parameters"].update(values)
        return label, wanted
    return change


def wide_mux(kind, sel, low, high):
    """Contrôles sur la netlist : sélection d'un multiplexeur large changée, entrées échangées."""
    def select(ck):
        muxes = [c["connections"] for c in ck.net["cells"].values() if c["type"] == kind]
        if len({m[sel][0] for m in muxes}) < 2:
            return None
        other = next(m[sel] for m in muxes if m[sel] != muxes[0][sel])
        muxes[0][sel] = other
        return "sélection d'un %s changée" % kind, "le multiplexeur du flux"

    def swap(ck):
        if not any(c["type"] == kind for c in ck.net["cells"].values()):
            return None
        conn = first(ck.net, kind)[1]["connections"]
        conn[low], conn[high] = conn[high], conn[low]
        return "entrées d'un %s échangées" % kind
    return select, swap


WIDE = wide_mux("PFUMX", "C0", "BLUT", "ALUT") + wide_mux("L6MUX21", "SD", "D0", "D1")


def ff_lsr(ck):
    c = first(ck.net, "TRELLIS_FF")[1]
    c["connections"]["LSR"] = ["1" if c["connections"].get("LSR", ["0"])[0] != "1" else "0"]
    return "remise à zéro forcée à 1 dans la netlist (LSR)", "remise à zéro"


def pin_standard(ck):
    ck.iotypes[min(p for p in ck.pins if p.startswith("led["))] = "LVCMOS25"
    return "standard d'une broche changé (tension de banque)", "BANK.VCCIO"


def pin_direction(ck):
    port = ck.net["ports"]["led"]
    assert port["direction"] == "output"
    port["direction"] = "input"
    return "sens des broches LED changé dans la netlist", "en INPUT_"


def set_arc(ck, t, sink, src):
    """Ajoute au flux l'arc sink <- src de la tuile t."""
    group = dict(ck.fab.dev.tile_type(t.type).muxes[sink])[src]
    for f, b, inv in group:
        frame, bit = t.start_frame + f, t.start_bit + b
        if (ck.fab.frames[frame] >> bit & 1) == inv:
            ck.fab.frames[frame] ^= 1 << bit
    ck.fab.redecode(t)


def short_circuit(ck):
    """Deux arcs de deux tuiles vers le même fil. Dans la base, seules les horloges de référence
    SERDES sont multiplexées depuis deux tuiles : le test les emploie."""
    seen = {}
    for t in ck.fab.dev.tiles:
        for sink, options in ck.fab.dev.tile_type(t.type).muxes.items():
            wire = ck.fab.wire(t.x, t.y, sink)
            for src, group in options:
                source = ck.fab.wire(t.x, t.y, src)
                if wire is None or source is None or not any(not inv for _f, _b, inv in group):
                    continue
                first_arc = seen.setdefault(wire, (t, sink, src, source))
                if first_arc[0] != t and first_arc[3] != source:
                    set_arc(ck, *first_arc[:3])
                    set_arc(ck, t, sink, src)
                    return "court-circuit entre deux tuiles"
    raise AssertionError("aucun fil multiplexé depuis deux tuiles")


def double_source(ck, count=10):
    """Une seconde source allumée sur un multiplexeur déjà employé, `count` fois."""
    accepted = tried = 0
    for t, d in list(ck.fab.decoded.items()):
        if tried == count:
            break
        for sink, srcs, ones in d.arcs:
            options = ck.fab.dev.tile_type(t.type).muxes[sink]
            other = next((src for src, group in options
                          if src not in srcs and {(f, b) for f, b, inv in group if not inv} - ones), None)
            if ones and other:
                frames = list(ck.fab.frames)
                set_arc(ck, t, sink, other)
                accepted += not C.verify(ck)
                ck.fab.frames[:] = frames
                ck.fab.redecode(t)
                tried += 1
                break
    assert tried == count, tried
    return accepted


def stray_arc(ck):
    """Un arc de routage dans une tuile logique vide : aucun consommateur ne le justifie."""
    for t in ck.fab.dev.tiles:
        if t.type != "PLC2" or t in ck.fab.decoded:
            continue
        for sink, options in ck.fab.dev.tile_type(t.type).muxes.items():
            for src, group in options:
                if (sink.startswith("A") and ck.fab.wire(t.x, t.y, sink) and ck.fab.wire(t.x, t.y, src)
                        and any(not inv for _f, _b, inv in group)):
                    set_arc(ck, t, sink, src)
                    return "réglage ajouté dans une tuile vide"
    raise AssertionError("aucune tuile vide")


# flux modifiés hors multiplieurs : (contrôle, fragment exigé dans un motif du refus)
ADDED = ((short_circuit, "court-circuit"), (stray_arc, "réglage non justifié"))


# paramètres de la netlist que la vérification doit lire, ou refuser
PARAMS = (
    params("LUT4", "paramètre inconnu sur une LUT", INCONNU="1"),
    params("TRELLIS_FF", "bascule à chargement asynchrone (LSRMODE)", LSRMODE="PRLD"),
    params("TRELLIS_FF", "remise à zéro inversée (LSRMUX)", LSRMUX="INV"),
    params("TRELLIS_FF", "validation inconnue (CEMUX)", CEMUX="AUTRE"),
    params("TRELLIS_FF", "horloge de bascule inversée (CLKMUX)", "mauvaise horloge", CLKMUX="INV"),
    params("TRELLIS_FF", "validation de bascule forcée à 0 (CEMUX)", "mauvaise validation", CEMUX="0"),
    params("TRELLIS_FF", "paramètre inconnu sur une bascule", INCONNU="1"),
    params("TRELLIS_DPR16X4", "RAM distribuée écrite sur front descendant (WCKMUX)", WCKMUX="INV"),
    params("TRELLIS_DPR16X4", "validation d'écriture inversée (WREMUX)", WREMUX="INV"),
    params("DP16KD", "horloge de BRAM inversée (CLKAMUX)", CLKAMUX="INV"),
    params("DP16KD", "écriture de BRAM inversée (WEAMUX)", WEAMUX="INV"),
    params("DP16KD", "validation de BRAM forcée à 0 (CEAMUX)", CEAMUX="0"),
    params("DP16KD", "remise à zéro de BRAM inversée (RSTAMUX)", RSTAMUX="INV"),
    params("DP16KD", "sélection de BRAM inversée (CSA0MUX)", CSA0MUX="INV"),
    params("DP16KD", "paramètre inconnu sur une BRAM", INCONNU="1"),
)


def ram_partial(ck):
    """Contenu nul des deux côtés, un mot non écrit : seul le compte des mots peut refuser."""
    if not ck.ebr_data:
        return None
    for c in ck.net["cells"].values():
        if c["type"] == "DP16KD":
            c["parameters"].update({k: "0" * 320 for k in c["parameters"] if k.startswith("INITVAL_")})
    for data in ck.ebr_data.values():
        data.update(dict.fromkeys(data, 0))
    del ck.ebr_data[min(ck.ebr_data)][2047]
    return "bloc BRAM écrit en partie"


def force_enum(ck, x, y, name, option, columns=(0,)):
    """Force dans le flux l'option d'un réglage à la position (x, y)."""
    for t in [t for dx in columns for t in ck.tiles(x + dx, y)]:
        enums = ck.fab.dev.tile_type(t.type).enums
        if name not in enums:
            continue
        options = dict(enums[name][1])
        wanted = {(f, b) for f, b, inv in options[option] if not inv}
        for f, b in {(f, b) for group in options.values() for f, b, _inv in group}:
            frame, bit = t.start_frame + f, t.start_bit + b
            if (ck.fab.frames[frame] >> bit & 1) != ((f, b) in wanted):
                ck.fab.frames[frame] ^= 1 << bit
        ck.fab.redecode(t)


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


def falling_edge(ck, report):
    """RAM distribuée sur front descendant : refusée si la netlist écrit au front montant,
    acceptée si elle le dit (WCKMUX, et CLKMUX des bascules de la même tuile)."""
    rams = [n for n, c in ck.net["cells"].items() if c["type"] == "TRELLIS_DPR16X4"]
    if not rams:
        return 0
    x, y = (int(v[1:]) for v in ck.place[rams[0] + "$RAMW_SLICE"].split("/")[:2])
    frames, net = list(ck.fab.frames), ck.net
    force_enum(ck, x, y, "CLK1.CLKMUX", "INV")
    report("flux seul écrivant sur front descendant")
    ck.net = copy.deepcopy(net)
    for n in rams:
        ck.net["cells"][n]["parameters"]["WCKMUX"] = "INV"
    errors = C.verify(ck)
    for e in errors:
        if e.endswith("mauvaise horloge"):      # bascules qui partagent l'horloge inversée
            ck.net["cells"][e.split(" (")[0]]["parameters"]["CLKMUX"] = "INV"
    errors = C.verify(ck)
    print("%-55s %s" % ("flux et netlist sur front descendant",
                        "refusé (ÉCHEC) : %s" % errors[0] if errors else "accepté"))
    ck.fab.frames[:] = frames
    for t in ck.tiles(x, y):
        ck.fab.redecode(t)
    ck.net = net
    return bool(errors)


def idle_settings(ck, report):
    """Réglages admis comme inertes sur un site vide : le même réglage doit être refusé sur un
    site occupé. Rend le nombre d'échecs ; chaque essai est annulé avant le suivant."""
    frames, tiles = list(ck.fab.frames), ck.fab.dev.tiles
    flops = sorted(bel.split("/") for bel in ck.taken if ".FF" in bel)
    empty = next(t for t in tiles if t.type == "PLC2" and t not in ck.fab.decoded)
    read = set(ck.used)
    bad = 0

    def restore():
        changed = [t for t in tiles if any(ck.fab.frames[f] != frames[f]
                                           for f in range(t.start_frame, t.start_frame + t.frames))]
        ck.fab.frames[:] = frames
        for t in changed:
            ck.fab.redecode(t)

    def flip_bits(t, bits):
        for f, b in bits:
            ck.fab.frames[t.start_frame + f] ^= 1 << (t.start_bit + b)
        ck.fab.redecode(t)

    def change(x, y, name):
        """Donne au réglage une valeur qu'il n'a pas."""
        t = next(t for t in ck.tiles(x, y) if name in ck.fab.dev.tile_type(t.type).enums)
        now = (ck.fab.decoded.get(t) or ck.fab.empty[t.type]).enums[name][0]
        force_enum(ck, x, y, name, next(o for o, _g in ck.fab.dev.tile_type(t.type).enums[name][1] if o not in now))

    def admitted(label):
        errors = C.verify(ck)
        print("%-55s %s" % (label + ", site vide", "REFUSÉ (ÉCHEC) : %s" % errors[0] if errors else "admis"))
        restore()
        return bool(errors)

    # réglages de tranche et de bascule
    x, y, z = flops[0]
    for name in ("GSR", "CEMUX", "REG%s.SD", "REG%s.LSRMODE", "REG%s.REGSET"):
        full = "SLICE%s.%s" % (z[5], name.replace("%s", z[-1]))
        change(int(x[1:]), int(y[1:]), full)
        report("%s changé, bascule occupée" % full[7:])
        restore()
        change(empty.x, empty.y, full)
        bad += admitted("%s changé" % full[7:])
    # table de LUT (site occupé : voir lut_table)
    group = ck.fab.dev.tile_type("PLC2").words["SLICEA.K0.INIT"][1][0]
    flip_bits(empty, [(f, b) for f, b, _inv in group])
    bad += admitted("K0.INIT changé")
    # choix de la sortie F
    found = next(((t, sink, ones) for t in sorted(ck.fab.decoded, key=lambda t: t.name) if t.type == "PLC2"
                  for sink, _s, ones in ck.fab.decoded[t].arcs
                  if ones and re.match(r"^F[0-7]$", sink) and (t.name, "arc", sink) in read), None)
    if found:
        t, sink, ones = found
        flip_bits(t, ones)
        report("choix de la sortie F changé, sortie lue")
        restore()
    # attache à 0 d'une entrée de bloc
    for kind, suffix in (("DP16KD", "EBR"), ("MULT18X18D", "MULT18")):
        for name, c in ck.net["cells"].items():
            if c["type"] != kind:
                continue
            bx, by = (int(v[1:]) for v in ck.place[name].split("/")[:2])
            port = next(p for p, bits in sorted(c["connections"].items())
                        if isinstance(bits[0], int) and re.match(r"^(A|B|AD[AB]|DI[AB])\d+$", p))
            wire = ck.fab.wire(bx, by, "J%s_%s" % (port, suffix))
            while wire not in ck.drivers:             # câblage fixe jusqu'au fil routé
                wire = ck.fab.static[wire]
            # seulement ajouter les bits de l'attache : d'autres options les partagent avec le routage
            key = "CIB.%sMUX" % wire[3]
            t = next(t for t in ck.tiles(wire[1], wire[2]) if key in ck.fab.dev.tile_type(t.type).enums)
            tie = dict(ck.fab.dev.tile_type(t.type).enums[key][1])["0"]
            flip_bits(t, [(f, b) for f, b, _inv in tie if not ck.fab.frames[t.start_frame + f] >> (t.start_bit + b) & 1])
            assert ck.fab.frames != frames, "attache sans effet sur le flux"
            report("attache à 0 sur une entrée lue de %s" % kind, "routé et attaché")
            restore()
            break
    return bad


def split_writemode(ck, report):
    """WRITEMODE_A d'un bloc dont les deux bits sont dans deux tuiles (EBR1 à EBR3)."""
    for name, c in ck.net["cells"].items():
        if c["type"] != "DP16KD" or c["parameters"]["WRITEMODE_A"] != "NORMAL" or ck.place[name].endswith("EBR0"):
            continue
        x, y, z = ck.place[name].split("/")
        x, y, frames = int(x[1:]), int(y[1:]), list(ck.fab.frames)
        for option in ("WRITETHROUGH", "READBEFOREWRITE"):
            force_enum(ck, x, y, z + ".DP16KD.WRITEMODE_A", option, (0, 1, 2))
            assert ck.fab.frames != frames
            report("flux en WRITEMODE_A %s, netlist NORMAL" % option, "WRITEMODE_A vaut ['%s']" % option)
            ck.fab.frames[:] = frames
            for t in [t for dx in (0, 1, 2) for t in ck.tiles(x + dx, y)]:
                ck.fab.redecode(t)
            c["parameters"]["WRITEMODE_A"] = option
            report("netlist en WRITEMODE_A %s, flux NORMAL" % option, "WRITEMODE_A vaut ['NORMAL']")
            c["parameters"]["WRITEMODE_A"] = "NORMAL"
        return


def mux_select(ck, report):
    """Sélection d'un PFUMX forcée à 1 dans le flux."""
    for c in ck.net["cells"].values():
        if c["type"] != "PFUMX" or not isinstance(c["connections"]["C0"][0], int):
            continue
        low = [n for n, l in ck.net["cells"].items()
               if l["type"] == "LUT4" and l["connections"]["Z"] == c["connections"]["BLUT"]]
        if not low:
            continue
        x, y, z = ck.place[low[0]].split("/")
        x, y, frames = int(x[1:]), int(y[1:]), list(ck.fab.frames)
        force_enum(ck, x, y, z[:6] + ".M0MUX", "1")
        assert ck.fab.frames != frames
        report("sélection d'un PFUMX forcée à 1 dans le flux", "le multiplexeur du flux")
        ck.fab.frames[:] = frames
        for t in ck.tiles(x, y):
            ck.fab.redecode(t)
        return


def pdpw_select(ck, report):
    """Bit de sélection du mode PDPW16KD ajouté à un bloc utilisé en DP16KD."""
    for name, c in ck.net["cells"].items():
        if c["type"] != "DP16KD":
            continue
        x, y, z = ck.place[name].split("/")
        x, y, frames = int(x[1:]), int(y[1:]), list(ck.fab.frames)
        key, width = z + ".PDPW16KD.DATA_WIDTH_R", z + ".DP16KD.DATA_WIDTH_B"
        for t in [t for dx in (0, 1, 2) for t in ck.tiles(x + dx, y)]:
            enums = ck.fab.dev.tile_type(t.type).enums
            if key not in enums:
                continue
            shared = {(f, b) for _o, group in enums.get(width, (None, ()))[1] for f, b, _i in group}
            extra = [(f, b) for f, b, inv in dict(enums[key][1])["36"] if not inv and (f, b) not in shared]
            if not extra:
                continue
            for f, b in extra:
                ck.fab.frames[t.start_frame + f] |= 1 << (t.start_bit + b)
            assert ck.fab.frames != frames
            ck.fab.redecode(t)
            report("bit de sélection PDPW16KD ajouté à un bloc DP16KD", "réglage non justifié")
            ck.fab.frames[:] = frames
            ck.fab.redecode(t)
            return


def second_width(ck, report):
    """Largeur du port B : le flux porte une autre valeur que la netlist, puis l'inverse. C'est cette
    comparaison qui justifie l'acceptation du second nom PDPW16KD.DATA_WIDTH_R."""
    seen = set()
    for name, c in ck.net["cells"].items():
        width = c["type"] == "DP16KD" and str(int(c["parameters"]["DATA_WIDTH_B"], 2))
        if not width or width in seen:
            continue
        seen.add(width)
        x, y, z = ck.place[name].split("/")
        x, y, frames, kept = int(x[1:]), int(y[1:]), list(ck.fab.frames), c["parameters"]["DATA_WIDTH_B"]
        spots = [t for dx in (0, 1, 2) for t in ck.tiles(x + dx, y)]
        for other in ("1", "2", "4", "9", "18"):
            if other == width:
                continue
            force_enum(ck, x, y, z + ".DP16KD.DATA_WIDTH_B", other, (0, 1, 2))
            assert ck.fab.frames != frames
            report("flux en DATA_WIDTH_B %s, netlist %s" % (other, width), "DATA_WIDTH_B vaut ['%s']" % other)
            ck.fab.frames[:] = frames
            for t in spots:
                ck.fab.redecode(t)
            c["parameters"]["DATA_WIDTH_B"] = format(int(other), "032b")
            report("netlist en DATA_WIDTH_B %s, flux %s" % (other, width), "DATA_WIDTH_B vaut ['%s']" % width)
            c["parameters"]["DATA_WIDTH_B"] = kept


def pin_type_bits(ck, report):
    """Bit de type d'une sortie que la base partage avec PULLMODE (Checker.pin_bit) : il n'est admis que
    sur la cellule d'une broche vérifiée, et avec le reste des bits de ce type."""
    done = False
    for t, d in list(ck.fab.decoded.items()):
        pins = [(io, want) for io, want in ck.pio.get(t, ()) if want.startswith("OUTPUT_")]
        for f, b in sorted(d.unknown):
            if not pins or not ck.pin_bit(t, (f, b)):
                continue
            frames = list(ck.fab.frames)
            key = "PIO%s.BASE_TYPE"
            groups = {io: {(g, h) for g, h, inv in dict(ck.fab.dev.tile_type(t.type).enums[key % io][1])[want] if not inv}
                      for io, want in pins if key % io in ck.fab.dev.tile_type(t.type).enums}
            own = next((g for g in groups.values() if (f, b) in g), None)
            if own is None:
                continue
            for g, h in sorted((own & ck.fab.dev.tile_bits(t, ck.fab.frames)) - {(f, b)}):
                ck.fab.frames[t.start_frame + g] &= ~(1 << (t.start_bit + h))
                ck.fab.redecode(t)
                report("type de broche incomplet (%s, F%dB%d retiré)" % (t.type, g, h))
                ck.fab.frames[:] = frames
                ck.fab.redecode(t)
            for other in ck.fab.dev.tiles:       # même bit, tuile sans broche de la netlist
                if other.type == t.type and other not in ck.pio:
                    ck.fab.frames[other.start_frame + f] |= 1 << (other.start_bit + b)
                    ck.fab.redecode(other)
                    report("bit de type de broche sur une tuile sans broche", "unknown F%dB%d" % (f, b))
                    ck.fab.frames[:] = frames
                    ck.fab.redecode(other)
                    done = True
                    break
            if done:
                return


def pin_tiles(ck, report):
    """Type d'une broche effacé d'une seule de ses tuiles : bits du type retirés, tuile entière vidée,
    F3B3 ou F1B8 seul. Toutes les broches, sorties et entrées, par le contrôle de broche seul (le flux
    d'origine vient d'être vérifié en entier). Rend le nombre de catégories en défaut."""
    if C.verify(ck):
        sys.exit("flux d'origine refusé après restauration")
    seen = {}                                     # (défaut, sens) -> [essais, acceptés]
    for port, p in ck.net["ports"].items():
        for n, label in enumerate(C.port_labels(port, p)):
            s = ck.iodb[ck.pins[label]]
            x, y, io, direction = s["col"], s["row"], s["pio"], p["direction"]
            want = "%s_%s" % (direction.upper(), ck.iotypes.get(label, "LVCMOS33"))
            check = ck.pio_check(label, x, y, io, p["bits"][n], direction)
            check()
            for t in ck.pio_tiles(x, y, io):
                ones, _pull = ck.pin_group(t, io, want)
                present = ones & ck.fab.dev.tile_bits(t, ck.fab.frames)
                if not present:
                    continue
                cases = [("type de broche effacé d'une tuile", present),
                         ("tuile de broche entière vidée", ck.fab.dev.tile_bits(t, ck.fab.frames))]
                cases += [("F%dB%d seul effacé" % b, {b}) for b in ((3, 3), (1, 8)) if b in present]
                for what, cleared in cases:
                    frames = list(ck.fab.frames)
                    for f, b in cleared:
                        ck.fab.frames[t.start_frame + f] &= ~(1 << (t.start_bit + b))
                    ck.fab.redecode(t)
                    count = seen.setdefault((what, "sortie" if direction == "output" else "entrée"), [0, 0])
                    count[0] += 1
                    try:
                        check()
                        count[1] += 1
                        print("accepté : %s, %s, %s" % (what, label, t.name))
                    except C.Reject as e:
                        if not str(e).startswith((label + " : type de broche", label + " : aucune tuile")):
                            count[1] += 1
                            print("autre motif : %s" % e)
                    ck.fab.frames[:] = frames
                    ck.fab.redecode(t)
            check()
    for (what, direction), (tried, accepted) in sorted(seen.items()):
        print("%-55s %s" % ("%s, %s (%d essais)" % (what, direction, tried),
                            "%d ACCEPTÉ(S) (ÉCHEC)" % accepted if accepted else "refusé"))
    return sum(1 for _tried, accepted in seen.values() if accepted)


def bank_voltage(ck, report):
    """BANK.VCCIO des banques à sorties : bits effacés ou autre tension écrite, banque par banque puis
    toutes ensemble. Seul le refus du contrôle de tension compte (pas la clôture des réglages non
    justifiés). Rend le nombre de catégories en défaut."""
    banks = sorted({ck.banks[s["row"], s["col"], s["pio"]] for s in
                    (ck.iodb[ck.pins[label]]
                     for port, p in ck.net["ports"].items() if p["direction"] == "output"
                     for label in C.port_labels(port, p))})
    tiles = {b: [t for t in ck.fab.dev.tiles if re.match(r"BANKREF%dA?$" % b, t.type)] for b in banks}
    groups = [[b] for b in banks] + [banks]
    missed = 0
    for what, option in (("effacée", "NONE"), ("en 2V5", "2V5"), ("en 1V8", "1V8")):
        accepted = []
        for group in groups:
            frames = list(ck.fab.frames)
            for t in (t for b in group for t in tiles[b]):
                options = dict(ck.fab.dev.tile_type(t.type).enums["BANK.VCCIO"][1])
                for f, b, _inv in {x for g in options.values() for x in g}:
                    ck.fab.frames[t.start_frame + f] &= ~(1 << (t.start_bit + b))
                if option != "NONE":
                    for f, b, inv in options[option]:
                        if not inv:
                            ck.fab.frames[t.start_frame + f] |= 1 << (t.start_bit + b)
                ck.fab.redecode(t)
            assert ck.fab.frames != frames
            if not any(re.search(r": banque (%s), BANK.VCCIO vaut" % "|".join(map(str, group)), e)
                       for e in C.verify(ck)):
                accepted.append(group)
            ck.fab.frames[:] = frames
            for t in (t for b in group for t in tiles[b]):
                ck.fab.redecode(t)
        print("%-55s %s" % ("tension de banque %s, banques %s (%d essais)" %
                            (what, "".join(map(str, banks)), len(groups)),
                            "ACCEPTÉ(S) %s (ÉCHEC)" % accepted if accepted else "refusé"))
        missed += bool(accepted)
    if C.verify(ck):
        sys.exit("flux d'origine refusé après restauration")
    return missed


def srmode_default(ck, report):
    """SRMODE omis par la netlist : LSR_OVER_CE, défaut du modèle Yosys, et rien d'autre. Rend 1 si
    le flux correct est refusé."""
    for name, c in ck.net["cells"].items():
        if (c["type"] != "TRELLIS_FF" or c["parameters"].get("SRMODE") != "LSR_OVER_CE"
                or not isinstance(c["connections"].get("LSR", ["0"])[0], int)):
            continue
        x, y, z = ck.place[name].split("/")
        x, y, frames = int(x[1:]), int(y[1:]), list(ck.fab.frames)
        n = ck.control(x, y, "MUXLSR%d" % "ABCD".index(z[5]), "LSR")
        net = copy.deepcopy(ck.net)
        removed = [d["parameters"].pop("SRMODE") for d in ck.net["cells"].values()
                   if d["type"] == "TRELLIS_FF" and "SRMODE" in d["parameters"]]
        errors = C.verify(ck)
        print("%-55s %s" % ("SRMODE omis (%d bascules), flux LSR_OVER_CE" % len(removed),
                            "REFUSÉ (ÉCHEC) : %s" % errors[0] if errors else "accepté"))
        force_enum(ck, x, y, "LSR%d.SRMODE" % n, "ASYNC")
        assert ck.fab.frames != frames
        report("SRMODE omis, flux ASYNC", "SRMODE vaut ['ASYNC']")
        ck.net = net
        ck.fab.frames[:] = frames
        for t in ck.tiles(x, y):
            ck.fab.redecode(t)
        return bool(errors)
    return 0


def main():
    args = C.parser().parse_args()
    ck, _ = C.load(args)
    if C.verify(ck):
        sys.exit("le flux d'origine est refusé")
    saved = copy.deepcopy((ck.net, ck.place, ck.pins, ck.ebr_data))
    iotypes = dict(ck.iotypes)
    failures = 0
    def report(label, wanted=""):
        nonlocal failures
        errors = C.verify(ck)
        refused = any(wanted in e for e in errors)
        failures += not refused
        print("%-55s %s" % (label, "refusé" if refused else
                            "REFUSÉ POUR UN AUTRE MOTIF (ÉCHEC) : %s" % errors[0] if errors else "ACCEPTÉ (ÉCHEC)"))

    for change in (lut_table, ff_reset, ff_data, pins, placement, ram_init, dram_init,
                   mult_operand, mult_product, mult_signed, mult_placement, mult_params,
                   ram_partial, ff_lsr, pin_standard, pin_direction) + WIDE + PARAMS:
        ck.net, ck.place, ck.pins, ck.ebr_data = copy.deepcopy(saved)
        ck.iotypes.clear()
        ck.iotypes.update(iotypes)
        label = change(ck)
        if label is not None:
            report(*label) if isinstance(label, tuple) else report(label)
    ck.net, ck.place, ck.pins, ck.ebr_data = copy.deepcopy(saved)
    ck.iotypes.clear()
    ck.iotypes.update(iotypes)
    frames = list(ck.fab.frames)
    for change, wanted in ADDED:
        report(change(ck), wanted)
        changed = [t for t in ck.fab.dev.tiles
                   if any(ck.fab.frames[f] != frames[f] for f in range(t.start_frame, t.start_frame + t.frames))]
        ck.fab.frames[:] = frames
        for t in changed:
            ck.fab.redecode(t)
    if C.verify(ck):
        sys.exit("flux d'origine refusé après restauration")
    missed = idle_settings(ck, report)       # report compte aussi : ne pas lire failures avant l'appel
    failures += missed
    accepted = double_source(ck)
    failures += accepted
    print("%-55s %s" % ("seconde source sur un multiplexeur (10 essais)",
                        "%d ACCEPTÉ(S) (ÉCHEC)" % accepted if accepted else "refusé"))
    missed = falling_edge(ck, report)        # report compte aussi : ne pas lire failures avant l'appel
    failures += missed
    split_writemode(ck, report)
    mux_select(ck, report)
    pdpw_select(ck, report)
    second_width(ck, report)
    pin_type_bits(ck, report)
    missed = pin_tiles(ck, report)
    failures += missed
    missed = bank_voltage(ck, report)
    failures += missed
    missed = srmode_default(ck, report)
    failures += missed
    for label, setting, option, value in FLUX if mults(ck) else ():
        undo = dsp_bit(ck, setting, option, value)
        report(label)
        undo()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
