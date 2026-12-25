"""Vérifie qu'un flux ECP5 réalise la netlist Yosys.

Entrées de confiance : netlist, contraintes de broches, base de données Trellis.
Entrée non fiable : le placement de nextpnr (nom de cellule -> site). Un site faux
fait échouer la vérification, il ne peut pas la faire réussir.

Principe (points de coupure) : chaque sortie de cellule logique est une variable ;
chaque entrée d'un site utilisé doit, à travers le routage et la logique auxiliaire
reconstruits du flux, réaliser la même fonction booléenne que dans la netlist.
Puis rien ne doit rester : tout réglage du flux doit avoir servi.
"""
import argparse
import itertools
import json
import os
import re
import sys

from .bitstream import Bitstream, BitstreamError
from .trellis import DEFAULT_DB, Decoded, Device

SLICES = "ABCD"
PIO_ATTRS = {"CLAMP": {"ON"}, "DRIVE": {"8"}, "OPENDRAIN": {"OFF"}, "HYSTERESIS": {"ON"},
             "PULLMODE": {"NONE"}, "SLEWRATE": {"SLOW"}}
# tension de banque qu'impose le standard d'une sortie ; tout autre standard de sortie est refusé.
# Dans la base, 1V2 et 1V5 ont le codage « aucune tension », tout à zéro (hors banque 8 : NONE diffère)
BANK_VCCIO = {"LVCMOS33": "3V3", "LVTTL33": "3V3", "LVCMOS25": "2V5", "LVCMOS18": "1V8",
              "LVCMOS15": "1V5", "LVCMOS12": "1V2"}
# bit d'adresse écrit p -> bit d'index de la LUT (câblage du bloc RAMW : D, B, C, A)
HW_WAD = (3, 1, 2, 0)
UNDRIVEN_INPUT = re.compile(r"^([A-DM][0-7](_SLICE)?|CE[0-3](_SLICE)?|J([A-D]|CE|CLK|LSR)[0-7]|PADD[OT][A-D]_PIO)$")
FCI = ("FCI_SLICE", "FCIB_SLICE", "FCIC_SLICE", "FCID_SLICE")
FCO = ("FCOA_SLICE", "FCOB_SLICE", "FCOC_SLICE", "FCO_SLICE")
RAMW_OUT = {"WADO0C": "D4", "WADO1C": "B4", "WADO2C": "C4", "WADO3C": "A4",
            "WDO0C": "C5", "WDO1C": "A5", "WDO2C": "D5", "WDO3C": "B5"}


# MULT18X18D combinatoire : les tuiles DSP d'un bloc utilisé doivent porter exactement les
# bits de ces réglages pour chaque multiplieur placé, et aucun autre (hors routage lu).
MULT_CONFIG = {
    "MODE": "MULT18X18D",
    # registres internes contournés ; sans ces bits les entrées seraient registrées sur CLK3
    "REG_INPUTA_CLK": "NONE", "REG_INPUTB_CLK": "NONE", "REG_INPUTC_CLK": "NONE",
    "REG_PIPELINE_CLK": "NONE", "REG_OUTPUT_CLK": "NONE",
    "SOURCEB_MODE": "B_SHIFT",                # SOURCEB à 0 choisit le port B
    "CIBOUT_BYP": "ON",                       # produit sorti vers la logique
    # choix de CE et RST de registres contournés : sans effet, mais admis seulement tels
    # que les écrit le paqueteur
    "REG_INPUTA_CE": "CE0", "REG_INPUTB_CE": "CE0", "REG_PIPELINE_CE": "CE0",
    "REG_INPUTA_RST": "RST0", "REG_INPUTB_RST": "RST0", "REG_PIPELINE_RST": "RST0",
    "REG_OUTPUT_RST": "RST0",
    "CE0MUX": "CE0", "CE1MUX": "CE1", "CE2MUX": "CE2", "CE3MUX": "CE3",
    "RST0MUX": "RST0", "RST1MUX": "RST1", "RST2MUX": "RST2", "RST3MUX": "RST3",
}
DSP_TILE = re.compile(r"^MIB2?_DSP\d$")
# Sorties d'un bloc DSP : la base décrit sur les mêmes fils le produit d'un multiplieur 18x18,
# celui d'un 9x9 et la sortie de l'ALU54. Seul le premier est câblé ici (CIBOUT_BYP).
DSP_OTHER_SOURCE = re.compile(r"(_MULT9|_ALU(24|54)|(^|_)J[PR]\d+)$")


def _ports(*groups):
    """("A", 2) donne A0 et A1 ; "Z" reste Z."""
    return {n for g in groups for n in ([g] if isinstance(g, str) else [g[0] + str(i) for i in range(g[1])])}


# broches d'un DP16KD que précède un multiplexeur (paramètre <broche>MUX de la netlist)
DP_MUXED = ("CLKA", "CLKB", "CEA", "CEB", "OCEA", "OCEB", "WEA", "WEB", "RSTA", "RSTB",
            "CSA0", "CSA1", "CSA2", "CSB0", "CSB1", "CSB2")
DP_COMPARED = ("DATA_WIDTH_A", "DATA_WIDTH_B", "WRITEMODE_A", "WRITEMODE_B", "REGMODE_A",
               "REGMODE_B", "RESETMODE", "ASYNC_RESET_RELEASE", "GSR", "CSDECODE_A", "CSDECODE_B")
# Paramètres (avec les valeurs admises, None : comparée au flux) et ports que la vérification
# traite, par type de cellule ; tout autre est refusé. MULT18X18D : voir bind_MULT18X18D.
CELLS = {
    "LUT4": ({"INIT": None}, _ports("A", "B", "C", "D", "Z")),
    "PFUMX": ({}, _ports("ALUT", "BLUT", "C0", "Z")),
    "L6MUX21": ({}, _ports("D0", "D1", "SD", "Z")),
    "CCU2C": ({"INIT0": None, "INIT1": None, "INJECT1_0": {"YES", "NO"}, "INJECT1_1": {"YES", "NO"}},
              _ports(("S", 2), "CIN", "COUT", *(p + h for p in "ABCD" for h in "01"))),
    # M n'est lu qu'en LSRMODE=PRLD, refusé ; en LSRMODE=LSR il est sans effet
    "TRELLIS_FF": ({"GSR": None, "REGSET": None, "SRMODE": None, "LSRMODE": {"LSR"},
                    "CLKMUX": {"CLK", "INV"}, "LSRMUX": {"LSR", "INV"}, "CEMUX": {"CE", "INV", "0", "1"}},
                   _ports("CLK", "DI", "LSR", "CE", "M", "Q")),
    "TRELLIS_DPR16X4": ({"INITVAL": None, "WCKMUX": {"WCK", "INV"}, "WREMUX": {"WRE", "INV"}},
                        _ports("DI", "WAD", "WRE", "WCK", "RAD", "DO")),
    "DP16KD": (dict({k: None for k in DP_COMPARED}, INIT_DATA={"STATIC"},
                    **{"INITVAL_%02X" % i: None for i in range(64)},
                    **{p + "MUX": {p, "INV", "0", "1"} for p in DP_MUXED}),
               _ports(*DP_MUXED, ("ADA", 14), ("ADB", 14), ("DIA", 18), ("DIB", 18),
                      ("DOA", 18), ("DOB", 18))),
}


class Reject(Exception):
    pass


def closed(name, cell):
    """Refuse tout paramètre ou port que la vérification de ce type de cellule ne traite pas."""
    params, ports = CELLS[cell["type"]]
    for key, val in cell.get("parameters", {}).items():
        if key not in params or params[key] is not None and val.strip() not in params[key]:
            raise Reject("%s : paramètre %s = %s non pris en charge" % (name, key, val.strip()))
    for port in cell["connections"]:
        if port not in ports:
            raise Reject("%s : port %s non pris en charge" % (name, port))


# ---------------------------------------------------------------- expressions
ZERO, ONE = ("c", 0), ("c", 1)


def lut(table, args):
    return ("l", table, tuple(args))


def neg(a):
    return lut(0b01, (a,))


def xor(a, b):
    return lut(0b0110, (a, b))


def mux(sel, a0, a1):
    return ("m", sel, a0, a1)


def support(e, out):
    if e[0] == "v":
        out.add(e[1])
    elif e[0] == "l":
        for a in e[2]:
            support(a, out)
    elif e[0] == "m":
        for a in e[1:]:
            support(a, out)
    return out


def value(e, env):
    if e[0] == "c":
        return e[1]
    if e[0] == "v":
        return env[e[1]]
    if e[0] == "m":
        return value(e[3] if value(e[1], env) else e[2], env)
    idx = 0
    for i, a in enumerate(e[2]):
        idx |= value(a, env) << i
    return (e[1] >> idx) & 1


def same(a, b, care=None):
    """a et b égales pour toute valeur des variables (restreinte aux index de care)."""
    names = sorted(support(a, support(b, set())), key=repr)
    if len(names) > 16:
        raise Reject("fonction à %d variables : trop large" % len(names))
    for vals in itertools.product((0, 1), repeat=len(names)):
        env = dict(zip(names, vals))
        if value(a, env) != value(b, env):
            return False
    return True


# ---------------------------------------------------------------- circuit
class Fabric:
    """Le circuit reconstruit : réglages par tuile et graphe des fils."""

    def __init__(self, dev, frames):
        self.dev, self.frames = dev, frames
        self.at = {}                      # (x, y) -> tuiles
        for t in dev.tiles:
            self.at.setdefault((t.x, t.y), []).append(t)
        self.tap = {}
        for name, v in dev.globals["taps"].items():
            col = int(name[1:])
            for side in "lr":
                for x in range(v[side + "x0"], v[side + "x1"] + 1):
                    self.tap[x] = (col, side.upper())
        self.spine = {(v["x"], v["y"]): (n[:2], int(n[2:])) for n, v in dev.globals["spines"].items()}
        self.norm_cache = {}
        self.static = {}                  # puits -> source (câblage fixe et défauts)
        self.decoded = {}                 # tuile -> Decoded (tuiles à bits non nuls)
        empty = {}
        for t in dev.tiles:
            tt = dev.tile_type(t.type)
            if t.type not in empty:
                empty[t.type] = Decoded(tt, set())
            dsp = DSP_TILE.match(t.type)
            for sink, src in tt.fixed:
                # *_CIBTEST : chemins de test des tuiles d'interface, jamais une source
                if not (src.endswith("_CIBTEST") or dsp and DSP_OTHER_SOURCE.search(src)):
                    self._static(t, sink, src)
            for sink, srcs, _ in empty[t.type].arcs:
                if len(srcs) == 1:
                    self._static(t, sink, srcs[0])
        self.empty = empty
        self.covered = [0] * dev.num_frames     # bits de chaque trame appartenant à une tuile
        for t in dev.tiles:
            for f in range(t.start_frame, t.start_frame + t.frames):
                self.covered[f] |= ((1 << t.rows) - 1) << t.start_bit
        for k in list(self.static):          # les tampons d'horloge DCC sont transparents
            if k[0] == "G" and k[1].startswith("G_CLKI_") and "DCC" in k[1]:
                self.static[("G", k[1].replace("G_CLKI_", "G_CLKO_"))] = k
        for t in dev.tiles:
            self.redecode(t)

    def redecode(self, t):
        bits = self.dev.tile_bits(t, self.frames)
        if bits:
            self.decoded[t] = Decoded(self.dev.tile_type(t.type), bits)
        else:
            self.decoded.pop(t, None)

    def _static(self, t, sink, src):
        a, b = self.wire(t.x, t.y, sink, t), self.wire(t.x, t.y, src, t)
        if a and b and a != b:
            self.static[a] = b

    def wire(self, x, y, name, tile=None):
        """Nom local d'une tuile -> identifiant global du fil (None si hors puce)."""
        key = (x, y, name)
        hit = self.norm_cache.get(key)
        if hit is None:
            hit = self.norm_cache[key] = self._wire(x, y, name) or False
        return hit or None

    def _wire(self, x, y, name):
        if name[:4] in ("25K_", "45K_", "85K_"):
            if name[:4] != "85K_":
                return None
            name = name[4:]
        m = re.match(r"^(?:([NS])(\d+))?(?:([EW])(\d+))?_(.*)$", name)
        if m:
            if m[1]:
                y += int(m[2]) if m[1] == "S" else -int(m[2])
            if m[3]:
                x += int(m[4]) if m[3] == "E" else -int(m[4])
            name = m[5]
            if not (0 <= x <= self.dev.max_col and 0 <= y <= self.dev.max_row):
                return None
        quad = None
        for q, r in self.dev.globals["quadrants"].items():
            if r["x0"] <= x <= r["x1"] and r["y0"] <= y <= r["y1"]:
                quad = q
        g = re.match(r"^([LR])_HPBX(\d\d)00$", name)
        if g:
            return ("HPBX", int(g[2]), x, g[1], y)
        if name.startswith("G_"):
            g = re.match(r"^G_HPBX(\d\d)00$", name)
            if g:
                col, side = self.tap[x]
                return ("HPBX", int(g[1]), col, side, y)
            g = re.match(r"^G_VPTX(\d\d)00$", name)
            if g:
                if (x, y) in self.spine:
                    q, col = self.spine[(x, y)]
                    return ("VPTX", int(g[1]), q, col)
                return ("VPTX", int(g[1]), quad, x)
            g = re.match(r"^G_HPRX(\d\d)00$", name)
            if g:
                return ("PCLK", quad, int(g[1]))
            g = re.match(r"^G_(UL|UR|LL|LR)PCLK(\d+)$", name)
            if g:
                return ("PCLK", g[1], int(g[2]))
            return ("G", name)
        return ("W", x, y, name)


class Checker:
    def __init__(self, fabric, netlist, placement, pins, iotypes, iodb, package):
        self.fab = fabric
        self.net = netlist
        self.place = placement
        self.pins, self.iotypes = pins, iotypes
        self.iodb = iodb["packages"][package]
        self.banks = {(p["row"], p["col"], p["pio"]): p["bank"] for p in iodb.get("pio_metadata", ())}

    # -------- réglages
    def tiles(self, x, y):
        return self.fab.at.get((x, y), ())

    def setting(self, x, y, kind, name, inside=None):
        """Valeur effective d'un réglage à la position (x, y) ; le marque comme utilisé."""
        if name.startswith("SLICE"):
            self.live.add((x, y, name[5]))
        if kind == "word":
            return self._word(x, y, name, inside)
        eff, defaults, idle = None, set(), None
        for t in inside or self.tiles(x, y):
            tt = self.fab.dev.tile_type(t.type)
            if name not in tt.enums:
                continue
            defaults.add(tt.enums[name][0])
            d = self.fab.decoded.get(t)
            names = (d or self.fab.empty[t.type]).enums[name][0]
            idle = names if idle is None else idle & names
            if d is None:
                continue
            val, ones = d.enums[name]
            if not ones:
                continue
            self.used.add((t.name, kind, name))
            eff = set(val) if eff is None else eff & set(val)
        if not defaults:
            return None
        if eff is not None:
            return self._whole(x, y, name, eff, inside)
        if len(defaults) == 1:
            return defaults
        # Aucun bit à 1, et des tuiles dont les défauts diffèrent : le défaut d'une tuile n'est
        # que l'option de même codage nul dans cette tuile (EBR1.DP16KD.WRITEMODE_A). Seule
        # compte l'option compatible avec toutes les tuiles.
        if not idle:
            raise Reject("réglage %s incohérent entre ses tuiles (X%d Y%d)" % (name, x, y))
        return set(idle)

    def _word(self, x, y, name, inside):
        """Mot réparti sur plusieurs tuiles : chacune en décrit une partie des bits. Deux tuiles
        qui décrivent le même bit doivent lui donner la même valeur."""
        bits, width = {}, None
        for t in inside or self.tiles(x, y):
            tt = self.fab.dev.tile_type(t.type)
            if name not in tt.words:
                continue
            d = self.fab.decoded.get(t)
            val, ones = (d or self.fab.empty[t.type]).words[name]
            width = max(width or 0, len(val))
            if ones:
                self.used.add((t.name, "word", name))
            for i, group in enumerate(tt.words[name][1]):
                if group and bits.setdefault(i, val[i]) != val[i]:
                    raise Reject("réglage %s incohérent entre ses tuiles (X%d Y%d)" % (name, x, y))
        if width is None:
            return None
        return {"".join(bits.get(i, "0") for i in range(width))}

    def _whole(self, x, y, name, values, inside):
        """Réglage réparti sur plusieurs tuiles : ne garde que les valeurs dont tous les bits
        à 1 sont présents dans chaque tuile qui les décrit. Les bits attendus à 0 ne sont pas
        exigés : la base en partage avec d'autres réglages (EBR2.MODE et EBR2.WEAMUX)."""
        parts = []
        for t in inside or self.tiles(x, y):
            table = self.fab.dev.tile_type(t.type).enums
            if name in table:
                parts.append((self.fab.dev.tile_bits(t, self.fab.frames), table[name][1]))
        if len(parts) < 2:
            return values
        keep = {v for v in values
                if all((f, b) in bits for bits, opts in parts
                       for n, g in opts if n == v for f, b, inv in g if not inv)}
        if not keep:
            raise Reject("réglage %s incohérent entre ses tuiles (X%d Y%d)" % (name, x, y))
        return keep

    def expect(self, x, y, name, wanted, what, inside=None):
        eff = self.setting(x, y, "enum", name, inside)
        if eff is None or wanted not in eff:
            raise Reject("%s : %s vaut %s, attendu %s (X%d Y%d)" %
                         (what, name, sorted(map(str, eff or [])), wanted, x, y))

    # -------- fils
    def driver(self, wire):
        """Source immédiate d'un fil : (source, clé de l'arc) ou (None, None)."""
        return self.drivers.get(wire) or ((self.fab.static[wire], None) if wire in self.fab.static else (None, None))

    def trace(self, wire):
        seen = set()
        while True:
            src, arc = self.driver(wire)
            if src is None or wire in self.outputs:
                return wire
            if wire in seen:
                raise Reject("boucle de routage sur %s" % (wire,))
            seen.add(wire)
            if arc:
                self.used.add(arc)
                self.untied(wire)
            wire = src

    def untied(self, wire):
        """Un fil d'entrée de bloc routé ne doit pas porter aussi une attache constante : la
        base ne dit pas laquelle des deux sources l'emporte."""
        if wire[0] == "W" and wire[3].startswith("J"):
            eff = self.setting(wire[1], wire[2], "enum", "CIB.%sMUX" % wire[3])
            if eff is not None and wire[3] not in eff:
                raise Reject("fil %s routé et attaché à %s (X%d Y%d)" %
                             (wire[3], "|".join(sorted(map(str, eff))), wire[1], wire[2]))

    def phys(self, x, y, name):
        wire = self.fab.wire(x, y, name)
        root = self.trace(wire)
        if root in self.memo:
            e = self.memo[root]
            if e is None:
                raise Reject("boucle combinatoire auxiliaire sur %s" % (root,))
            return e
        self.memo[root] = None
        e = self.memo[root] = self._source(root)
        return e

    def _source(self, root):
        if root in self.outputs:
            return self.outputs[root]
        if root[0] == "W":
            _, x, y, name = root
            m = re.match(r"^F([0-7])_SLICE$", name)
            if m:
                return self.helper_f(x, y, int(m[1]))
            m = re.match(r"^F(5|X)([A-D])_SLICE$", name)
            if m:
                return self.wide_mux(x, y, m[1], m[2])
            if name in FCO:
                return self.helper_carry(x, y, FCO.index(name))
            m = re.match(r"^(WADO\dC|WDO\dC)_SLICE$", name)
            if m:
                return self.lut_pin(x, y, 2, RAMW_OUT[m[1]])
            if name.startswith("J"):
                eff = self.setting(x, y, "enum", "CIB.%sMUX" % name)
                if eff and "0" in eff:
                    # attache « 0 » : sur les fils de contrôle CLK et LSR la valeur vue est 1
                    # (hypothèse matérielle déduite du flux, voir README)
                    return ONE if name.startswith(("JCLK", "JLSR")) else ZERO
        if root[0] == "W" and UNDRIVEN_INPUT.match(root[3]):
            return ONE                       # entrée non routée (hypothèse matérielle)
        return ("v", ("indéfini",) + root)   # sortie d'un bloc non revendiqué, etc.

    # -------- logique d'une tranche
    def wide_mux(self, x, y, kind, letter):
        """Sortie F5 (PFUMX) ou FX (L6MUX21) d'une tranche ; somme S0 ou S1 en mode retenue."""
        i = 2 * SLICES.index(letter) + (kind == "X")
        if self.mode(x, y, i // 2) == "CCU2":
            return self.helper_sum(x, y, i)
        a0, a1 = ("F%d" % i, "F%d" % (i + 1)) if kind == "5" else ("FXA" + letter, "FXB" + letter)
        return mux(self.m_pin(x, y, i), self.phys(x, y, a0 + "_SLICE"), self.phys(x, y, a1 + "_SLICE"))

    def lut_pin(self, x, y, s, pin):
        """Entrée de LUT (ex. A4) avec son multiplexeur de constante."""
        eff = self.setting(x, y, "enum", "SLICE%s.%sMUX" % (SLICES[s], pin[0] + str(int(pin[1]) % 2)))
        if eff == {"1"}:
            return ONE
        return self.phys(x, y, pin + "_SLICE")

    def m_pin(self, x, y, i):
        """Entrée M d'une tranche (sélection ou donnée directe) avec son multiplexeur."""
        eff = self.setting(x, y, "enum", "SLICE%s.M%dMUX" % (SLICES[i // 2], i % 2))
        return ONE if eff == {"1"} else self.phys(x, y, "M%d_SLICE" % i)

    def mode(self, x, y, s):
        eff = self.setting(x, y, "enum", "SLICE%s.MODE" % SLICES[s])
        for m in ("CCU2", "DPRAM", "LOGIC"):
            if eff and m in eff:
                return m
        raise Reject("tranche sans mode reconnu (X%d Y%d)" % (x, y))

    def init(self, x, y, i):
        eff = self.setting(x, y, "word", "SLICE%s.K%d.INIT" % (SLICES[i // 2], i % 2))
        if not eff or len(eff) != 1:
            raise Reject("table de LUT illisible (X%d Y%d)" % (x, y))
        return int(next(iter(eff))[::-1], 2)

    def raw_lut(self, x, y, i):
        return lut(self.init(x, y, i), [self.lut_pin(x, y, i // 2, p + str(i)) for p in "ABCD"])

    def inject(self, x, y, i):
        eff = self.setting(x, y, "enum", "SLICE%s.CCU2.INJECT1_%d" % (SLICES[i // 2], i % 2))
        return "YES" in eff

    def half_carry(self, x, y, i, cin):
        """(somme, retenue) de la moitié i d'une tranche en mode retenue."""
        table = self.init(x, y, i)
        pins = [self.lut_pin(x, y, i // 2, p + str(i)) for p in "ABCD"]
        l4 = lut(table, pins)
        inj = self.inject(x, y, i)
        l2 = ZERO if inj else lut(table & 0xF, pins[:2])
        total = l4 if inj else xor(l4, cin)
        return total, mux(l4, l2, cin)

    def helper_f(self, x, y, i):
        mode = self.mode(x, y, i // 2)
        if mode == "LOGIC":
            return self.raw_lut(x, y, i)
        if mode == "CCU2":                       # sortie F d'une tranche à retenue : jamais supposée
            return ("v", ("indéfini", x, y, "F", i))
        raise Reject("RAM distribuée non revendiquée utilisée (X%d Y%d)" % (x, y))

    def helper_sum(self, x, y, i):
        cin = self.phys(x, y, FCI[i // 2])
        if i % 2:
            cin = self.half_carry(x, y, i - 1, cin)[1]
        return self.half_carry(x, y, i, cin)[0]

    def helper_carry(self, x, y, s):
        if self.mode(x, y, s) != "CCU2":        # valeur inconnue : acceptée seulement si sans effet
            return ("v", ("indéfini", x, y, "FCO", s))
        c = self.phys(x, y, FCI[s])
        c = self.half_carry(x, y, 2 * s, c)[1]
        return self.half_carry(x, y, 2 * s + 1, c)[1]

    # -------- netlist
    def logical(self, bit):
        if bit == "0":
            return ZERO
        if bit == "1":
            return ONE
        e = self.defs.get(bit)
        return e if e is not None else ("v", bit)

    def need(self, got, bit, what):
        if bit == "x":
            return
        if not same(got, self.logical(bit)):
            raise Reject("%s : le flux ne réalise pas le signal attendu" % what)

    def site(self, cell, pattern):
        bel = self.place.get(cell)
        m = bel and re.match(r"^X(\d+)/Y(\d+)/" + pattern + "$", bel)
        if not m:
            raise Reject("%s : placement absent ou invalide (%s)" % (cell, bel))
        if bel in self.taken:
            raise Reject("%s : site %s déjà occupé" % (cell, bel))
        self.taken.add(bel)
        return [int(m[1]), int(m[2])] + list(m.groups()[2:])

    def output(self, x, y, name, bit):
        wire = self.fab.wire(x, y, name)
        if wire in self.outputs:
            raise Reject("deux sorties logiques sur le même fil %s" % (wire,))
        self.outputs[wire] = ("v", bit) if isinstance(bit, int) else ONE

    # -------- vérification
    def run(self, strict=True):
        self.used, self.memo, self.outputs, self.taken, self.defs = set(), {}, {}, set(), {}
        self.drivers, errors = {}, []
        self.live, self.dead = set(), 0
        self.dsp = {}                             # tuile DSP -> bits exigés
        self.pio = {}                             # tuile -> [(cellule de broche, type vérifié)]
        for t, d in self.fab.decoded.items():
            for sink, srcs, ones in d.arcs:
                if not ones:
                    continue
                key = (t.name, "arc", sink)
                wire = self.fab.wire(t.x, t.y, sink)
                src = [self.fab.wire(t.x, t.y, s) for s in srcs]
                if wire is None or len(set(src)) != 1 or src[0] is None:
                    errors.append("arc ambigu ou hors puce %s %s <- %s" % (t.name, sink, "|".join(srcs)))
                    continue
                if wire in self.drivers and self.drivers[wire][0] != src[0]:
                    errors.append("court-circuit : deux sources pour %s" % (wire,))
                self.drivers[wire] = (src[0], key)
        cells = self.net["cells"]
        checks = []
        for name, c in cells.items():
            kind, conn = c["type"], c["connections"]
            try:
                if kind in CELLS:
                    closed(name, c)
                if kind == "PFUMX":
                    self.defs[conn["Z"][0]] = ("lazy", "C0", "BLUT", "ALUT", conn)
                elif kind == "L6MUX21":
                    self.defs[conn["Z"][0]] = ("lazy", "SD", "D0", "D1", conn)
                elif kind in ("LUT4", "TRELLIS_FF", "CCU2C", "DP16KD", "TRELLIS_DPR16X4", "MULT18X18D"):
                    checks.append(getattr(self, "bind_" + kind)(name, c))
                elif kind != "$scopeinfo":
                    raise Reject("%s : type de cellule non pris en charge %s" % (name, kind))
            except Reject as e:
                errors.append(str(e))
        try:
            checks += self.bind_wide_muxes(cells)
        except Reject as e:
            errors.append(str(e))
        for bit in list(self.defs):
            self.expand(bit)
        checks += list(self.bind_ports(errors))
        for check in checks:
            try:
                check()
            except Reject as e:
                errors.append(str(e))
            if len(errors) > 20 and not self.keep_going:
                return errors
        if strict and not errors:
            for item in self.unexplained():
                errors.append("réglage non justifié : %s" % " ".join(item))
        return errors

    keep_going = False

    def expand(self, bit):
        e = self.defs.get(bit)
        if e is None or e[0] != "lazy":
            return
        _, s, a, b, conn = e
        self.defs[bit] = ONE                      # coupe d'éventuelles boucles
        args = []
        for port in (s, a, b):
            src = conn[port][0]
            self.expand(src)
            args.append(self.logical(src))
        self.defs[bit] = mux(*args)

    def bind_wide_muxes(self, cells):
        """Points de coupure sur les PFUMX et L6MUX21, sans quoi une cascade de multiplexeurs
        donne des fonctions de centaines de variables. Le site se déduit de celui des cellules
        qui alimentent le multiplexeur (tables de la même tranche, puis chemin de FXA et FXB dans le flux).
        Il n'est pas cru : la vérification rendue compare le multiplexeur du flux à la cellule.
        Un multiplexeur sans site déduit reste développé dans la fonction de ses lecteurs."""
        luts = {}                                 # sortie de LUT4 -> (x, y, tranche, moitié)
        for name, c in cells.items():
            m = c["type"] == "LUT4" and re.match(r"^X(\d+)/Y(\d+)/SLICE([A-D])\.K([01])$", self.place.get(name) or "")
            if m:
                luts[c["connections"]["Z"][0]] = (int(m[1]), int(m[2]), m[3], m[4])
        checks, claimed = [], {}

        def claim(name, conn, ports, x, y, kind, letter):
            sel, low, high = ports
            bit = conn["Z"][0]
            self.output(x, y, "F%s%s_SLICE" % (kind, letter), bit)
            claimed[bit] = (x, y)
            del self.defs[bit]

            def check():
                want = mux(*(self.logical(conn[p][0]) for p in (sel, low, high)))
                if not same(self.wide_mux(x, y, kind, letter), want):
                    raise Reject("%s : le multiplexeur du flux (X%d Y%d F%s%s) ne calcule pas la fonction attendue"
                                 % (name, x, y, kind, letter))
            checks.append(check)

        for name, c in cells.items():
            conn = c["connections"]
            if c["type"] == "PFUMX" and conn["Z"][0] in self.defs:
                low, high = luts.get(conn["BLUT"][0]), luts.get(conn["ALUT"][0])
                if low and high and low[:3] == high[:3] and (low[3], high[3]) == ("0", "1"):
                    claim(name, conn, ("C0", "BLUT", "ALUT"), low[0], low[1], "5", low[2])
        # paire de fils portée par (FXA, FXB) -> tranche
        where = {}
        for x, y in [(t.x, t.y) for t in self.fab.dev.tiles if t.type == "PLC2"]:
            for letter in SLICES:
                pair = []
                for side in "AB":
                    wire = self.fab.wire(x, y, "FX%s%s_SLICE" % (side, letter))
                    for _ in range(8):            # sans marquer les arcs : phys() le fera
                        src = self.driver(wire)[0]
                        if src is None or wire in self.outputs:
                            break
                        wire = src
                    pair.append(wire)
                where[tuple(pair)] = (x, y, letter)
        wires = {e[1]: w for w, e in self.outputs.items() if e[0] == "v"}
        todo = [(n, c["connections"]) for n, c in cells.items()
                if c["type"] == "L6MUX21" and c["connections"]["Z"][0] in self.defs]
        while todo:
            left = []
            for name, conn in todo:
                d0, d1 = conn["D0"][0], conn["D1"][0]
                spot = d0 in claimed and d1 in claimed and where.get((wires[d0], wires[d1]))
                if not spot:
                    left.append((name, conn))
                    continue
                x, y, letter = spot
                claim(name, conn, ("SD", "D0", "D1"), x, y, "X", letter)
                wires[conn["Z"][0]] = self.fab.wire(x, y, "FX%s_SLICE" % letter)
            if len(left) == len(todo):
                break
            todo = left
        return checks

    def bind_LUT4(self, name, c):
        x, y, s, k = self.site(name, r"SLICE([A-D])\.K([01])")
        i = 2 * SLICES.index(s) + int(k)
        conn, table = c["connections"], int(c["parameters"]["INIT"], 2)
        out = conn["Z"][0]
        self.output(x, y, "F%d_SLICE" % i, out)

        def check():
            if self.mode(x, y, i // 2) != "LOGIC":
                raise Reject("%s : tranche hors mode logique" % name)
            want = lut(table, [self.logical(conn[p][0]) for p in "ABCD"])
            if not same(self.raw_lut(x, y, i), want):
                raise Reject("%s : la LUT du flux (X%d Y%d %s.K%s) ne calcule pas la fonction attendue" % (name, x, y, s, k))
        return check

    def bind_CCU2C(self, name, c):
        x, y, s, k = self.site(name + "$CCU2_COMB0", r"SLICE([A-D])\.K([01])")
        s = SLICES.index(s)
        if k != "0" or self.place.get(name + "$CCU2_COMB1") != "X%d/Y%d/SLICE%s.K1" % (x, y, SLICES[s]):
            raise Reject("%s : les deux moitiés ne forment pas une tranche" % name)
        self.taken.add(self.place[name + "$CCU2_COMB1"])
        conn, par = c["connections"], c["parameters"]
        for h in (0, 1):
            if "S%d" % h in conn:
                self.output(x, y, ("F5%s_SLICE", "FX%s_SLICE")[h] % SLICES[s], conn["S%d" % h][0])
        if "COUT" in conn:
            self.output(x, y, FCO[s], conn["COUT"][0])

        def check():
            if self.mode(x, y, s) != "CCU2":
                raise Reject("%s : tranche hors mode retenue" % name)
            want_c = self.logical(conn["CIN"][0]) if "CIN" in conn else ONE
            got_c = self.phys(x, y, FCI[s])
            if conn.get("CIN", ["x"])[0] != "x" and not same(got_c, want_c):
                raise Reject("%s : retenue d'entrée fausse" % name)
            cin = want_c
            for h in (0, 1):
                table = int(par["INIT%d" % h], 2)
                args = [self.logical(conn["%s%d" % (p, h)][0]) for p in "ABCD"]
                l4 = lut(table, args)
                inj = par["INJECT1_%d" % h] == "YES"
                l2 = ZERO if inj else lut(table & 0xF, args[:2])
                total, carry = self.half_carry(x, y, 2 * s + h, cin)
                if "S%d" % h in conn and not same(total, l4 if inj else xor(l4, cin)):
                    raise Reject("%s : somme S%d fausse" % (name, h))
                want_carry = mux(l4, l2, cin)
                if (h == 0 or "COUT" in conn) and not same(carry, want_carry):
                    raise Reject("%s : retenue interne ou de sortie fausse (moitié %d)" % (name, h))
                cin = want_carry
        return check

    def control(self, x, y, mux_name, tile_wire):
        """(fil de tuile 0/1 choisi ou None) pour MUXCLKs / MUXLSRs."""
        sink = self.fab.wire(x, y, mux_name)
        src, arc = self.driver(sink)
        if src is None:
            return None
        if arc:
            self.used.add(arc)
        for n in (0, 1):
            if src == self.fab.wire(x, y, "%s%d" % (tile_wire, n)):
                return n
        raise Reject("sélection %s inattendue (X%d Y%d)" % (mux_name, x, y))

    def bind_TRELLIS_FF(self, name, c):
        x, y, s, k = self.site(name, r"SLICE([A-D])\.FF([01])")
        s, k = SLICES.index(s), int(k)
        i, sl = 2 * s + k, "SLICE" + SLICES[s]
        conn, par = c["connections"], {a: b.strip() for a, b in c["parameters"].items()}
        self.output(x, y, "Q%d_SLICE" % i, conn["Q"][0])

        def check():
            what = "%s (X%d Y%d %s.FF%d)" % (name, x, y, SLICES[s], k)
            sd = self.setting(x, y, "enum", "%s.REG%d.SD" % (sl, k))
            got = self.phys(x, y, "DI%d_SLICE" % i) if "1" in sd else self.m_pin(x, y, i)
            self.need(got, conn["DI"][0], what + " donnée")
            self.expect(x, y, "%s.REG%d.REGSET" % (sl, k), par["REGSET"], what)
            self.expect(x, y, "%s.REG%d.LSRMODE" % (sl, k), "LSR", what)
            self.expect(x, y, sl + ".GSR", par["GSR"], what)
            # horloge
            n = self.control(x, y, "MUXCLK%d" % s, "CLK")
            if n is None:
                raise Reject(what + " : pas d'horloge")
            got = self.phys(x, y, "CLK%d" % n)
            if "INV" in self.setting(x, y, "enum", "CLK%d.CLKMUX" % n):
                got = neg(got)
            want = self.logical(conn["CLK"][0])
            if not same(got, neg(want) if par.get("CLKMUX") == "INV" else want):
                raise Reject(what + " : mauvaise horloge")
            # validation
            cem = self.setting(x, y, "enum", sl + ".CEMUX")
            if "1" in cem:
                got = ONE
            elif "0" in cem:
                got = ZERO
            else:
                got = self.phys(x, y, "CE%d_SLICE" % s)
                got = neg(got) if "INV" in cem else got
            mode = par.get("CEMUX", "1")         # défaut du modèle Yosys
            if mode in ("0", "1"):
                want = ONE if mode == "1" else ZERO
            else:
                want = self.logical(conn["CE"][0]) if "CE" in conn else ONE
                want = neg(want) if mode == "INV" else want
            if conn.get("CE", [0])[0] != "x" and not same(got, want):
                raise Reject(what + " : mauvaise validation (CE)")
            # remise à zéro
            n = self.control(x, y, "MUXLSR%d" % s, "LSR")
            lsr = conn.get("LSR", ["0"])[0]
            want = self.logical(lsr)
            if par.get("LSRMUX") == "INV":
                want = neg(want)
            if n is None:
                if lsr != "x" and not same(want, ZERO):
                    raise Reject(what + " : remise à zéro absente")
                return
            got = self.phys(x, y, "LSR%d" % n)
            if "INV" in self.setting(x, y, "enum", "LSR%d.LSRMUX" % n):
                got = neg(got)
            if lsr != "x" and not same(got, want):
                raise Reject(what + " : mauvaise remise à zéro")
            # défaut du modèle Yosys, qui omet le paramètre sur une bascule sans remise à zéro
            self.expect(x, y, "LSR%d.SRMODE" % n, par.get("SRMODE", "LSR_OVER_CE"), what)
        return check

    def bind_TRELLIS_DPR16X4(self, name, c):
        x, y = self.site(name + "$RAMW_SLICE", r"SLICEC\.RAMW")
        conn, par = c["connections"], c["parameters"]
        for j in range(4):
            bel = "X%d/Y%d/SLICE%s.K%d" % (x, y, SLICES[j // 2], j % 2)
            if self.place.get("%s$DPRAM_COMB%d" % (name, j)) != bel:
                raise Reject("%s : LUT %d de la RAM mal placée" % (name, j))
            self.taken.add(bel)
            self.output(x, y, "F%d_SLICE" % j, conn["DO"][j])

        def check():
            self.expect(x, y, "SLICEC.MODE", "RAMW", name)
            init = par["INITVAL"][::-1]
            # Le routeur peut permuter les bits d'adresse : la permutation lue sur les
            # entrées de lecture s'impose alors à l'adresse d'écriture et au contenu initial.
            perm = None
            for j in range(4):
                if self.mode(x, y, j // 2) != "DPRAM":
                    raise Reject("%s : tranche hors mode RAM" % name)
                got = []
                for pin in "ABCD":
                    e = self.lut_pin(x, y, j // 2, pin + str(j))
                    hits = [p for p in range(4) if e == self.logical(conn["RAD"][p])]
                    if not hits:
                        raise Reject("%s : entrée de lecture %s hors des bits d'adresse" % (name, pin))
                    got.append(next((p for p in hits if p not in got), hits[0]))
                if sorted(got) != [0, 1, 2, 3] or perm not in (None, got):
                    raise Reject("%s : adresse de lecture incomplète ou différente entre LUT" % name)
                perm = got
                table = self.init(x, y, j)
                for phys in range(16):
                    a = sum(((phys >> i) & 1) << perm[i] for i in range(4))
                    if init[4 * a + j] in "01" and (table >> phys) & 1 != int(init[4 * a + j]):
                        raise Reject("%s : contenu initial faux (mot %d bit %d)" % (name, a, j))
            for sl in (0, 1):
                side = "AB"[sl]
                for p in range(4):
                    self.need(self.phys(x, y, "WAD%d%s_SLICE" % (p, side)), conn["WAD"][perm[HW_WAD[p]]], "%s WAD[%d]" % (name, p))
                for b in range(2):
                    self.need(self.phys(x, y, "WD%d%s_SLICE" % (b, side)), conn["DI"][2 * sl + b], "%s DI[%d]" % (name, 2 * sl + b))
                got = self.phys(x, y, "WCK%d_SLICE" % sl)
                if "INV" in self.setting(x, y, "enum", "CLK1.CLKMUX"):
                    got = neg(got)
                want = self.logical(conn["WCK"][0])
                if not same(got, neg(want) if par.get("WCKMUX", "").strip() == "INV" else want):
                    raise Reject(name + " : horloge d'écriture fausse")
                got = self.phys(x, y, "WRE%d_SLICE" % sl)
                if "INV" in self.setting(x, y, "enum", "LSR1.LSRMUX"):
                    got = neg(got)
                if par.get("WREMUX", "").strip() == "INV":
                    got = neg(got)
                self.need(got, conn["WRE"][0], name + " WRE")
                if self.setting(x, y, "enum", "SLICE%s.WREMUX" % side) not in (None, {"WRE"}):
                    raise Reject(name + " : WREMUX inattendu")
        return check

    def bind_DP16KD(self, name, c):
        x, y, z = self.site(name, r"EBR([0-3])")
        z = int(z)
        conn, par = c["connections"], c["parameters"]
        ebr = "EBR%d." % z
        inside = [t for dx in (0, 1, 2) for t in self.tiles(x + dx, y)]
        for port, bits in conn.items():
            if re.match(r"^DO[AB]\d+$", port):
                self.output(x, y, "J%s_EBR" % port, bits[0])

        def pinmux(pin):
            eff = self.setting(x, y, "enum", ebr + pin + "MUX", inside)
            if eff in ({"0"}, {"1"}):
                return ONE if eff == {"1"} else ZERO
            got = self.phys(x, y, "J%s_EBR" % pin)
            return neg(got) if eff and "INV" in eff else got

        def wanted(pin, unconnected="x"):
            """Signal attendu après le multiplexeur, celui de la netlist compris (None : libre)."""
            sel = par.get(pin + "MUX", pin).strip()
            if sel in ("0", "1"):
                return ONE if sel == "1" else ZERO
            bit = conn.get(pin, [unconnected])[0]
            if bit == "x":
                return None
            return neg(self.logical(bit)) if sel == "INV" else self.logical(bit)

        def check():
            self.expect(x, y, ebr + "MODE", "DP16KD", name, inside)
            for key in ("DATA_WIDTH_A", "DATA_WIDTH_B"):
                self.expect(x, y, ebr + "DP16KD." + key, str(int(par[key], 2)), name, inside)
            for key in ("WRITEMODE_A", "WRITEMODE_B"):
                self.expect(x, y, ebr + "DP16KD." + key, par[key], name, inside)
            for key in ("REGMODE_A", "REGMODE_B"):
                self.expect(x, y, ebr + key, par[key], name, inside)
            for key in ("RESETMODE", "ASYNC_RESET_RELEASE", "GSR"):
                self.expect(x, y, ebr + key, par[key], name, inside)
            # sélection du bloc : la fonction « bloc sélectionné » doit être la même (le flux
            # peut replier l'inversion des broches CS dans CSDECODE)
            for side in "AB":
                eff = self.setting(x, y, "word", ebr + "CSDECODE_" + side, inside)
                if not eff or len(eff) != 1:
                    raise Reject("%s : CSDECODE_%s illisible" % (name, side))
                word = next(iter(eff))
                want = par["CSDECODE_" + side][2:][::-1]
                got_sel, want_sel = [], []
                for i in range(3):
                    pin = "CS%s%d" % (side, i)
                    got = pinmux(pin)
                    got_sel.append(got if word[i] == "1" else neg(got))
                    ref = wanted(pin, "0")
                    if ref is None:
                        ref = self.logical("x")       # indifférent : refusé par prudence
                    want_sel.append(ref if want[i] == "1" else neg(ref))
                if not same(lut(0x80, got_sel), lut(0x80, want_sel)):
                    raise Reject("%s : sélection du bloc (CSDECODE_%s) fausse" % (name, side))
            # broches connectées, et celles que la netlist fixe par leur seul multiplexeur
            used = set(conn) | {p for p in DP_MUXED if p + "MUX" in par}
            for port in sorted(used):
                if re.match(r"^(DO[AB]|CS[AB])\d+$", port):
                    continue
                want = wanted(port)
                if want is None:
                    continue
                if port.startswith("CLK") and not support(want, set()):
                    if support(pinmux(port), set()):          # horloge inutilisée : toute constante
                        raise Reject("%s : horloge %s non constante" % (name, port))
                elif not same(pinmux(port), want):
                    raise Reject("%s broche %s : le flux ne réalise pas le signal attendu" % (name, port))
            eff = self.setting(x, y, "word", ebr + "WID", inside)
            wid = int(next(iter(eff)), 2)
            if wid in self.wids:
                raise Reject("%s : identifiant de bloc %d partagé" % (name, wid))
            self.wids.add(wid)
            data = self.ebr_data.get(wid)
            if data is None:
                raise Reject("%s : aucun contenu initial écrit pour le bloc %d" % (name, wid))
            if len(data) != 2048:
                raise Reject("%s : bloc %d écrit en partie (%d mots sur 2048)" % (name, wid, len(data)))
            for i in range(64):
                word = par.get("INITVAL_%02X" % i, "0" * 320)[::-1]
                for j in range(16):
                    for b in range(18):
                        ch = word[20 * j + b] if 20 * j + b < len(word) else "0"
                        got = (data.get(32 * i + 2 * j + b // 9, 0) >> (b % 9)) & 1
                        if ch in "01" and got != int(ch):
                            raise Reject("%s : contenu initial faux (INITVAL_%02X)" % (name, i))
        return check

    def mult_image(self, x, y, z):
        """Bits que doivent porter les tuiles DSP pour le multiplieur z placé en (x, y)."""
        if not any(t.type == "MIB_DSP%d" % z for t in self.tiles(x, y)):
            raise Reject("pas de multiplieur %d en X%d Y%d" % (z, x, y))
        wanted = {"MULT18_%d.%s" % (z, k): v for k, v in MULT_CONFIG.items()}
        wanted["DSP_%s.CIBOUT" % ("LEFT" if z < 4 else "RIGHT")] = "ON"
        image = {}
        for dx in range(-z, 9 - z):
            for t in self.tiles(x + dx, y):
                if not DSP_TILE.match(t.type):
                    continue
                enums = self.fab.dev.tile_type(t.type).enums
                image[t] = {(f, b) for name, value in wanted.items() if name in enums
                            for option, group in enums[name][1] if option == value
                            for f, b, inv in group if not inv}
        return image

    def bind_MULT18X18D(self, name, c):
        x, y, z = self.site(name, r"MULT18_([0145])")
        conn = c["connections"]
        for key, val in c["parameters"].items():
            if MULT_CONFIG.get(key) != val.strip():
                raise Reject("%s : paramètre %s = %s non pris en charge" % (name, key, val.strip()))
        image = self.mult_image(x, y, int(z))
        for t, bits in image.items():
            self.dsp.setdefault(t, set()).update(bits)
        inputs = []
        for port, bits in conn.items():
            m = re.match(r"^P(\d+)$", port)
            if m:
                self.output(x, y, "JP%s_MULT18" % m[1], bits[0])
            elif re.match(r"^([ABC]\d+|SIGNED[AB])$", port):
                inputs.append((port, bits[0]))
            elif port in ("SOURCEA", "SOURCEB") and bits[0] == "0":
                inputs.append((port, bits[0]))
            elif not re.match(r"^(CLK|CE|RST)[0-3]$", port):        # lus par les seuls registres
                raise Reject("%s : port %s = %s non pris en charge" % (name, port, bits[0]))

        def check():
            for t, bits in image.items():
                if bits - self.fab.dev.tile_bits(t, self.fab.frames):
                    raise Reject("%s : réglage du multiplieur absent de %s" % (name, t.name))
            for port, bit in inputs:
                self.need(self.phys(x, y, "J%s_MULT18" % port), bit, "%s broche %s" % (name, port))
        return check

    def bind_ports(self, errors):
        for port, p in self.net["ports"].items():
            for label, bit in zip(port_labels(port, p), p["bits"]):
                pin = self.pins.get(label)
                if pin is None:
                    errors.append("port %s sans broche dans les contraintes" % label)
                    continue
                s = self.iodb[pin]
                x, y, io = s["col"], s["row"], s["pio"]
                direction = p["direction"]
                if direction == "input":
                    self.output(x, y, "JPADDI%s_PIO" % io, bit)
                elif direction != "output":
                    errors.append("port bidirectionnel non pris en charge : %s" % label)
                    continue
                yield self.pio_check(label, x, y, io, bit, direction)

    def pio_tiles(self, x, y, io):
        """Tuiles de configuration d'une broche (bords haut/bas : deux colonnes, côtés : trois lignes)."""
        if y in (0, self.fab.dev.max_row):
            col = x + (io == "B")
            spots = [(col, y), (col, 1 if y == 0 else y - 1)]
        else:
            spots = [(x, y + d) for d in range(3)]
        return [t for s in spots for t in self.tiles(*s)]

    def pio_check(self, label, x, y, io, bit, direction):
        def check():
            inside = self.pio_tiles(x, y, io)
            std = self.iotypes.get(label, "LVCMOS33")
            want = "%s_%s" % (direction.upper(), std)
            key = "PIO%s.BASE_TYPE" % io
            found = [(t, self.setting(x, y, "enum", key, [t])) for t in inside]
            found = [(t, e) for t, e in found if e is not None and e != {"NONE"}]
            if not any(want in e for _t, e in found):
                raise Reject("%s : aucune tuile ne configure la broche en %s" % (label, want))
            for t, eff in found:
                if want not in eff and eff != {self.fab.dev.tile_type(t.type).enums[key][0]}:
                    raise Reject("%s : type de broche %s, attendu %s" % (label, sorted(map(str, eff))[:3], want))
            # ecppack écrit le type dans deux tuiles (configuration et multiplexage) : chacune doit
            # porter tous ses bits, un décodage juste dans l'autre ne suffit pas
            for t in inside:
                ones, pull = self.pin_group(t, io, want)
                lost = ones - self.fab.dev.tile_bits(t, self.fab.frames) - pull
                if lost:
                    raise Reject("%s : type de broche incomplet en %s, %s absent(s) de %s" %
                                 (label, want, " ".join("F%dB%d" % p for p in sorted(lost)), t.name))
            for t in inside:
                self.pio.setdefault(t, []).append((io, want))
            # attributs électriques non décrits par les contraintes : seules ces valeurs sont admises
            for attr, admitted in PIO_ATTRS.items():
                for t in inside:
                    eff = self.setting(x, y, "enum", "PIO%s.%s" % (io, attr), [t])
                    default = self.fab.dev.tile_type(t.type).enums.get("PIO%s.%s" % (io, attr), (None,))[0]
                    if eff is not None and eff != {default} and not eff & admitted:
                        raise Reject("%s : %s vaut %s" % (label, attr, sorted(map(str, eff))))
            if direction == "output":
                self.bank_voltage(label, x, y, io, std)
                self.need(self.phys(x, y, "PADDO%s_PIO" % io), bit, label)
                src, _ = self.driver(self.fab.wire(x, y, "PADDT%s_PIO" % io))
                if src is not None and self.phys(x, y, "PADDT%s_PIO" % io) != ZERO:
                    raise Reject("%s : broche de sortie avec commande de haute impédance" % label)
        return check

    def bank_voltage(self, label, x, y, io, std):
        """Banque d'une sortie : chaque tuile BANKREF de la banque doit porter la tension du standard
        (le type de la broche ne distingue pas les normes). Pour une banque sans sortie, ecppack
        n'écrit aucune tension : rien n'y est exigé."""
        want = BANK_VCCIO.get(std)
        if want is None:
            raise Reject("%s : sortie en %s, tension de banque (BANK.VCCIO) non prise en charge" % (label, std))
        bank = self.banks[y, x, io]
        tiles = [t for t in self.fab.dev.tiles if re.match(r"BANKREF%dA?$" % bank, t.type)]
        if not tiles:
            raise Reject("%s : aucune tuile ne règle BANK.VCCIO de la banque %d" % (label, bank))
        for t in tiles:
            eff = (self.fab.decoded.get(t) or self.fab.empty[t.type]).enums["BANK.VCCIO"][0]
            if want not in eff:
                raise Reject("%s : banque %d, BANK.VCCIO vaut %s dans %s, attendu %s" %
                             (label, bank, sorted(eff), t.name, want))

    # -------- clôture
    def inert(self, t, kind, name, val):
        """Réglage sans effet sur les points observés (logique morte, antenne)."""
        if t.type == "PLC2":
            if kind != "arc" and name.startswith("SLICE"):
                if re.match(r"^SLICE[A-D]\.(K[01]\.INIT|[A-D][01]MUX|CCU2\.INJECT1_[01])$", name):
                    return True              # table, entrée ou moitié jamais évaluée : sans consommateur
                # toute lecture d'une sortie LUT ou retenue lit le mode : mode retenue non lu =
                # tranche dont seules les bascules servent
                if name.endswith(".MODE") and val == "CCU2":
                    return True
                return (t.x, t.y, name[5]) not in self.live
            # choix de la sortie F/OFX d'une tranche dont le fil F n'est lu par personne
            return kind == "arc" and re.match(r"^F[0-7]$", name) is not None
        if kind == "enum" and name == "BANK.VCCIO":
            # tension de banque : seule celle qu'exigent les contraintes (tout en 3,3 V) est admise
            return val == "3V3" and all(BANK_VCCIO.get(v) == "3V3" for v in self.iotypes.values())
        if kind == "enum" and name.startswith("CIB.J") and val == "0":
            return True                      # attache d'une entrée de bloc que rien ne lit
        # diffusion d'une horloge globale vers un quadrant sans consommateur
        return kind == "arc" and re.match(r"^G_(UL|UR|LL|LR)PCLK\d+$", name) is not None and val.startswith("G_VPF")

    def second_name(self, t, d, name, ones):
        """PDPW16KD.DATA_WIDTH_R décrit les mêmes bits que DP16KD.DATA_WIDTH_B : il est expliqué
        si ses bits à 1 sont tous parmi ceux de ce réglage, lu et comparé à la netlist. Le bit qui
        sélectionne le mode PDPW16KD n'en fait pas partie."""
        m = re.match(r"^(EBR[0-3]\.)PDPW16KD\.DATA_WIDTH_R$", name)
        if not m:
            return False
        other = m[1] + "DP16KD.DATA_WIDTH_B"
        return (t.name, "enum", other) in self.used and ones <= d.enums[other][1]

    def pin_group(self, t, io, want):
        """Bits à 1 du type want de la broche dans cette tuile, et ceux d'entre eux que l'option
        PULLMODE lue dans la tuile veut à 0 (bit partagé par BASE_TYPE et PULLMODE dans la base)."""
        enums = self.fab.dev.tile_type(t.type).enums
        group = dict(enums.get("PIO%s.BASE_TYPE" % io, (None, ()))[1]).get(want, ())
        ones = {(f, b) for f, b, inv in group if not inv}
        read = self.fab.decoded[t].enums.get("PIO%s.PULLMODE" % io, ((), ()))[0] if t in self.fab.decoded else ()
        pull = {(f, b) for option, g in enums.get("PIO%s.PULLMODE" % io, (None, ()))[1]
                if option in read for f, b, inv in g if inv}
        return ones, ones & pull

    def pin_bit(self, t, bit):
        """Bit du type d'une broche vérifiée que le décodeur ne rattache plus à BASE_TYPE : la base
        partage un bit entre BASE_TYPE et PULLMODE, et ecppack l'écrit selon PULLMODE. Le bit n'est
        expliqué que si tous les autres bits à 1 du type attendu sont là, hors ceux que PULLMODE
        veut à 0."""
        bits = self.fab.dev.tile_bits(t, self.fab.frames)
        for io, want in self.pio.get(t, ()):
            ones, pull = self.pin_group(t, io, want)
            if bit in ones and ones - bits <= pull:
                return True
        return False

    def unexplained(self):
        """Réglages du flux qui n'ont servi à rien, ni inertes, ni du gabarit de base."""
        for t, d in self.fab.decoded.items():
            if t in self.dsp:            # tuiles DSP d'un bloc utilisé : comparaison bit à bit
                read = {p for sink, _s, ones in d.arcs if (t.name, "arc", sink) in self.used for p in ones}
                for f, b in sorted(self.fab.dev.tile_bits(t, self.fab.frames) - self.dsp[t] - read):
                    yield from self.allowed((t.name, "dsp", "F%dB%d" % (f, b), "1"))
                continue
            items = []
            for sink, srcs, ones in d.arcs:
                if ones and (t.name, "arc", sink) not in self.used:
                    items.append(("arc", sink, "|".join(srcs)))
            for kind, table in (("enum", d.enums), ("word", d.words)):
                for name, (val, ones) in table.items():
                    if not ones or (t.name, kind, name) in self.used:
                        continue
                    default = self.fab.dev.tile_type(t.type)
                    default = (default.enums if kind == "enum" else default.words)[name][0]
                    if kind == "enum":
                        if default in val or self.second_name(t, d, name, ones):
                            continue
                        val = "|".join(sorted(val))
                    items.append((kind, name, val))
            for kind, name, val in items:
                if self.inert(t, kind, name, val):
                    self.dead += 1
                else:
                    yield from self.allowed((t.name, kind, name, val))
            for f, b in sorted(d.unknown):
                if self.pin_bit(t, (f, b)):
                    continue
                yield from self.allowed((t.name, "unknown", "F%dB%d" % (f, b), "1"))
        for f, v in enumerate(self.fab.frames):
            stray = v & ~self.fab.covered[f]
            if stray:
                yield ("hors-tuile", "trame", str(f), hex(stray))

    base = frozenset()

    def allowed(self, item):
        if " ".join(item) not in self.base:
            yield item


# ---------------------------------------------------------------- entrées
BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "base_um5g85f.txt")


def port_labels(name, port):
    """Noms des bits d'un port comme nextpnr 0.6 (frontend_base.h, get_bit_name) : indices du
    Verilog, donc `offset` et `upto` de la netlist."""
    n, offset = len(port["bits"]), port.get("offset", 0)
    if n == 1 and offset == 0:
        return [name]
    return ["%s[%d]" % (name, offset + (n - 1 - i if port.get("upto") else i)) for i in range(n)]


def read_lpf(path, ports, cells=()):
    """Broches et types de broche du .lpf, découpé comme le fait nextpnr 0.6 (ecp5/lpf.cc) :
    commentaires retirés ligne par ligne, lignes recollées, instructions closes par « ; ».
    `ports` : noms des bits de port du design ; comme nextpnr, un port absent est ignoré et
    LOCATE « x[0] » vaut « x » quand « x[0] » n'est ni un port ni une cellule.
    Ce qui n'est pas reconnu est refusé : une contrainte lue de travers ne serait pas contrôlée."""
    pins, types = {}, {}
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
        text = "".join(line.split("#")[0].split("//")[0] for line in f.read().split("\n"))
    *commands, rest = text.split(";")
    if rest.strip(" \t\r\v\f"):
        raise Reject("contraintes : fin de fichier sans « ; » : %s" % rest.strip()[:60])
    for command in commands:
        words = re.findall(r"[^ \t\r\v\f]+", command)
        bad = Reject("contraintes : instruction non reconnue : %s" % " ".join(words)[:80])

        def unquote(word):
            m = re.fullmatch(r'"([^"]+)"|([^"]+)', word)
            if not m:
                raise bad
            return m[1] or m[2]

        if not words or words[0] in ("FREQUENCY", "BLOCK", "SYSCONFIG"):
            continue                        # sans effet sur les broches
        if words[0] == "LOCATE" and len(words) == 5 and (words[1], words[3]) == ("COMP", "SITE"):
            name = unquote(words[2])
            if name not in ports and name not in cells and name.endswith("[0]"):
                name = name[:-3]
            pins[name] = unquote(words[4])
        elif words[0] == "IOBUF" and len(words) >= 3 and words[1] == "PORT":
            port = unquote(words[2])
            for setting in words[3:] if port in ports else ():
                key, eq, value = setting.partition("=")
                if key == "IO_TYPE" and value:
                    types[port] = value
                elif not eq or value not in PIO_ATTRS.get(key, ()):
                    raise bad               # autre attribut : seule la valeur admise du flux
        else:
            raise bad
    return pins, types


def load(args):
    dev = Device(args.db)
    bs = Bitstream(args.bitstream, dev.num_frames, dev.bits_per_frame, dev.idcode)
    with open(args.netlist) as f:
        mods = json.load(f)["modules"]
    top = mods[args.top]
    with open(args.placement) as f:
        placed = json.load(f)["modules"]
    placed = placed.get(args.top) or placed["top"]
    placement = {n: c.get("attributes", {}).get("NEXTPNR_BEL") for n, c in placed["cells"].items()}
    ports = {label for name, p in top["ports"].items() for label in port_labels(name, p)}
    pins, types = read_lpf(args.lpf, ports, top["cells"])
    with open("%s/LFE5UM5G-85F/iodb.json" % dev.root) as f:
        iodb = json.load(f)
    fabric = Fabric(dev, bs.frames)
    checker = Checker(fabric, top, placement, pins, types, iodb, args.package)
    checker.ebr_data = bs.ebr
    if args.base:
        with open(args.base) as f:
            checker.base = frozenset(line.strip() for line in f if line.strip() and not line.startswith("#"))
    return checker, bs


def verify(checker, strict=True):
    checker.wids = set()
    errors = checker.run(strict)
    if not errors:
        extra = set(checker.ebr_data) - checker.wids
        if extra:
            errors.append("contenu écrit dans des blocs mémoire sans cellule : %s" % sorted(extra))
    return errors


def parser():
    ap = argparse.ArgumentParser(prog="bitcheck", description=__doc__.split("\n")[0])
    ap.add_argument("bitstream")
    ap.add_argument("netlist", help="JSON de yosys (synth_ecp5)")
    ap.add_argument("placement", help="JSON de nextpnr --write (seul le placement est lu)")
    ap.add_argument("lpf", help="contraintes de broches")
    ap.add_argument("--top", default="top")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--package", default="CABGA381")
    ap.add_argument("--base", default=BASE, help="bits fixes admis (un par ligne)")
    ap.add_argument("--dump-unexplained", action="store_true", help="liste les réglages non justifiés")
    return ap


def main():
    args = parser().parse_args()
    try:
        checker, _bs = load(args)
        errors = verify(checker)
    except (BitstreamError, Reject) as e:
        errors = [str(e)]
    if args.dump_unexplained:
        for e in errors:
            print(e.replace("réglage non justifié : ", ""))
        return 1 if errors else 0
    for e in errors[:15]:
        print("REFUS", e)
    kinds = {}
    for c in (checker.net["cells"].values() if not errors else ()):
        kinds[c["type"]] = kinds.get(c["type"], 0) + 1
    if errors:
        print("REFUSÉ (%d motif(s))" % len(errors))
    else:
        print("ACCEPTÉ : %s ; %d ports ; %d réglages inertes" %
              (", ".join("%d %s" % (v, k) for k, v in sorted(kinds.items()) if k != "$scopeinfo"),
               len(checker.net["ports"]), checker.dead))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
