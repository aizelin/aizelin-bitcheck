#!/usr/bin/env python3
"""Flux fautifs : IDCODE absent ou faux, écriture sans CRC, CRC faux doivent être refusés.
Lecture d'un mot de réglage réparti sur deux tuiles.

Flux miniatures écrits ici (2 trames de 16 bits), sans base Trellis ni outil FPGA.
"""
import collections
import os
import sys
import tempfile
import types as types_

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bitcheck.bitstream import PREAMBLE, Bitstream, BitstreamError  # noqa: E402
from bitcheck.check import Checker, Reject, port_labels, read_lpf  # noqa: E402
from bitcheck.trellis import Decoded  # noqa: E402

ID = 0x81113043


def crc16(data):
    """CRC-16 polynôme 0x8005, initialisé à 0 (écrit indépendamment du lecteur)."""
    c = 0
    for byte in data:
        c ^= byte << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x8005 if c & 0x8000 else c << 1) & 0xFFFF
    return c


class Flux:
    def __init__(self):
        self.out, self.since = bytearray(PREAMBLE), bytearray()

    def raw(self, *values):
        self.out += bytes(values)
        self.since += bytes(values)
        return self

    def crc(self):
        self.out += crc16(self.since).to_bytes(2, "big")
        self.since.clear()
        return self

    def reset_crc(self):
        self.raw(0x3B, 0, 0, 0)
        self.since.clear()
        return self

    def verify_id(self, idcode=ID):
        return self.raw(0xE2, 0, 0, 0, *idcode.to_bytes(4, "big"))

    def dictionary(self):
        return self.raw(0x02, 0, 0, 0, *range(8))

    def frames(self, crc=True):
        self.raw(0x82, 0x91 if crc else 0x11, 0, 2)
        for data in (b"\x12\x34", b"\x56\x78"):
            self.raw(*data)
            if crc:
                self.crc()
            self.raw(0xFF)
        return self

    def usercode(self, crc=True):
        self.raw(0xC2, 0x80 if crc else 0, 0, 0, 0, 0, 0, 0)
        return self.crc() if crc else self

    def ebr(self, crc=True):
        self.raw(0xF6, 0, 0, 0, 0, 0, 0, 0)
        self.raw(0xB2, 0xD0 if crc else 0x50, 0, 1, *range(9))
        return self.crc() if crc else self

    def done(self):
        return self.raw(0x5E, 0, 0, 0)


def start():
    return Flux().reset_crc().verify_id()


def corrupted():
    f = start().frames().usercode().done()
    f.out[f.out.index(b"\x12\x34")] ^= 0x01
    return f


# (nom, flux, fragment attendu dans le motif du refus ; None : accepté)
CASES = (
    ("flux nominal", start().dictionary().frames().usercode().ebr().done(), None),
    ("trames sans CRC couvertes par le CRC suivant", start().frames(False).usercode().done(), None),
    ("sans VERIFY_ID", Flux().reset_crc().frames().usercode().done(), "avant VERIFY_ID"),
    ("VERIFY_ID après les trames", Flux().reset_crc().frames().verify_id().done(), "avant VERIFY_ID"),
    ("IDCODE faux", Flux().reset_crc().verify_id(ID ^ 1).frames().done(), "IDCODE"),
    ("trames jamais couvertes", start().frames(False).usercode(False).done(), "non couverte"),
    ("dictionnaire après le dernier CRC", start().frames().dictionary().done(), "non couverte"),
    ("mémoire EBR sans CRC", start().frames().ebr(False).done(), "non couverte"),
    ("RESET_CRC sur des trames non couvertes",
     start().frames(False).reset_crc().usercode().done(), "non couverte"),
    ("octet de trame altéré", corrupted(), "CRC faux"),
)


class Tiles:
    """Deux tuiles fictives en (0, 0) décrivant le mot W de 2 bits ; base Trellis non requise."""

    def __init__(self, groups_a, groups_b, set_a, set_b):
        tile = collections.namedtuple("Tile", "name type")
        self.tiles = (tile("a", "A"), tile("b", "B"))
        types = {n: types_.SimpleNamespace(words={"W": ("00", g)}, enums={}, muxes={})
                 for n, g in (("A", groups_a), ("B", groups_b))}
        self.dev = types_.SimpleNamespace(tile_type=types.__getitem__)
        self.at = {(0, 0): self.tiles}
        self.empty = {n: Decoded(t, set()) for n, t in types.items()}
        self.decoded = {t: Decoded(types[t.type], s) for t, s in zip(self.tiles, (set_a, set_b)) if s}

    def read(self):
        ck = Checker(self, None, None, None, None, {"packages": {"p": None}}, "p")
        ck.used = set()
        try:
            return ck.setting(0, 0, "word", "W")
        except Reject as e:
            return str(e)


LOW, HIGH = ((0, 0, False),), ((0, 1, False),)
# (nom, tuiles, valeur attendue ou fragment du refus)
WORDS = (
    ("mot partagé entre deux tuiles", Tiles((LOW, ()), ((), HIGH), {(0, 0)}, {(0, 1)}), {"11"}),
    ("mot partagé, une moitié nulle", Tiles((LOW, ()), ((), HIGH), {(0, 0)}, set()), {"10"}),
    ("mot en double, identique", Tiles((LOW, HIGH), (LOW, HIGH), {(0, 0)}, {(0, 0)}), {"10"}),
    ("mot en double, bit absent d'une tuile", Tiles((LOW, HIGH), (LOW, HIGH), {(0, 0)}, set()),
     "incohérent"),
)


# (nom, texte du .lpf, types de broche lus ; None : le fichier doit être refusé)
PIN = 'LOCATE COMP "led" SITE "A13";\n'
V18 = 'IOBUF PORT "led" IO_TYPE=LVCMOS18;\n'
V33 = 'IOBUF PORT "led" IO_TYPE=LVCMOS33;\n'
LPF = (
    ("nom sans guillemets", PIN + "IOBUF PORT led IO_TYPE=LVCMOS18;\n", "LVCMOS18"),
    ("ligne commentée par #", PIN + V18 + "# " + V33, "LVCMOS18"),
    ("ligne commentée par //", PIN + V18 + "// " + V33, "LVCMOS18"),
    ("commentaire en fin de ligne", PIN + "IOBUF PORT led # x;\n IO_TYPE=LVCMOS18; // y\n", "LVCMOS18"),
    ("instruction sur deux lignes", PIN + 'IOBUF PORT "led"\n  IO_TYPE=LVCMOS18;\n', "LVCMOS18"),
    ("attribut admis et FREQUENCY", PIN + 'IOBUF PORT "led" PULLMODE=NONE IO_TYPE=LVCMOS18;\n'
     'FREQUENCY PORT "led" 25 MHZ;\n', "LVCMOS18"),
    ("IOBUF ALLPORTS", PIN + "IOBUF ALLPORTS IO_TYPE=LVCMOS18;\n", None),
    ("verbe en minuscules", PIN + 'iobuf PORT "led" IO_TYPE=LVCMOS18;\n', None),
    ("instruction inconnue", PIN + "BANK 1 VCCIO 1.8 V;\n", None),
    ("point-virgule absent", PIN + 'IOBUF PORT "led" IO_TYPE=LVCMOS18\n', None),
    ("attribut non contrôlé", PIN + 'IOBUF PORT "led" PULLMODE=UP;\n', None),
    ("espaces autour de =", PIN + 'IOBUF PORT "led" IO_TYPE = LVCMOS18;\n', None),
    ("guillemet non fermé", PIN + 'IOBUF PORT "led IO_TYPE=LVCMOS18;\n', None),
    ("LOCATE incomplet", 'LOCATE COMP "led" SITE;\n', None),
)


# nom de chaque bit de port comme nextpnr 0.6 (frontend_base.h) : (description yosys, noms)
NAMES = (
    ({"bits": [2]}, ["led"]),
    ({"bits": [2], "offset": 5}, ["led[5]"]),
    ({"bits": [2, 3]}, ["led[0]", "led[1]"]),
    ({"bits": [2, 3], "offset": 4}, ["led[4]", "led[5]"]),
    ({"bits": [2, 3], "upto": 1}, ["led[1]", "led[0]"]),
    ({"bits": [2, 3], "offset": 4, "upto": 1}, ["led[5]", "led[4]"]),
)
# (nom, texte du .lpf, ports du design, broches et types attendus)
PORTS = (
    ("LOCATE x[0] sur un port simple, dernier gagne",
     PIN + 'LOCATE COMP "led[0]" SITE "B1";\n', {"led"}, ({"led": "B1"}, {})),
    ("LOCATE x[0] seul sur un port simple", 'LOCATE COMP "led[0]" SITE "B1";\n', {"led"}, ({"led": "B1"}, {})),
    ("x[0] d'un bus gardé", 'LOCATE COMP "led[0]" SITE "B1";\n', {"led[0]", "led[1]"}, ({"led[0]": "B1"}, {})),
    ("IOBUF x[0] sur un port simple : ignoré", PIN + 'IOBUF PORT "led[0]" IO_TYPE=LVCMOS18;\n', {"led"},
     ({"led": "A13"}, {})),
    ("IOBUF d'un port absent : ignoré", PIN + 'IOBUF PORT "btn" PULLMODE=UP IO_TYPE=LVCMOS18;\n', {"led"},
     ({"led": "A13"}, {})),
    ("nom non ASCII", 'LOCATE COMP "l\u00e9d" SITE "B1";\n', {"l\u00e9d"}, ({"l\u00e9d": "B1"}, {})),
)


def lpf_cases(tmp):
    failures = 0
    path = os.path.join(tmp, "broches.lpf")
    for port, wanted in NAMES:
        got = port_labels("led", port)
        failures += got != wanted
        print("%-50s %s%s" % (sorted(port.items())[1:], got, "" if got == wanted else "  (ÉCHEC)"))
    for label, text, ports, wanted in PORTS:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        try:
            got = read_lpf(path, ports)
        except Reject as e:
            got = "refusé : %s" % e
        failures += got != wanted
        print("%-50s %s%s" % (label, ascii(got), "" if got == wanted else "  (ÉCHEC)"))
    for label, text, wanted in LPF:
        with open(path, "w", newline="") as f:
            f.write(text)
        try:
            pins, types = read_lpf(path, {"led"})
            got = types.get("led") if pins == {"led": "A13"} else "broches %s" % pins
            ok = wanted is not None and got == wanted
        except Reject as e:
            got, ok = "refusé : %s" % e, wanted is None
        failures += not ok
        print("%-50s %s%s" % (label, got, "" if ok else "  (ÉCHEC)"))
    # « led[0] » est une cellule du design : nextpnr ne retire pas « [0] »
    with open(path, "w", newline="") as f:
        f.write(PIN + 'LOCATE COMP "led[0]" SITE "B1";\n')
    got = read_lpf(path, {"led"}, {"led[0]"})[0]
    ok = got == {"led": "A13", "led[0]": "B1"}
    failures += not ok
    print("%-50s %s%s" % ("LOCATE x[0], cellule du même nom", got, "" if ok else "  (ÉCHEC)"))
    return failures


def main():
    failures = 0
    for label, tiles, wanted in WORDS:
        got = tiles.read()
        ok = got == wanted if isinstance(wanted, set) else isinstance(got, str) and wanted in got
        failures += not ok
        print("%-50s %s%s" % (label, got, "" if ok else "  (ÉCHEC)"))
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "flux.bit")
        for label, flux, wanted in CASES:
            with open(path, "wb") as f:
                f.write(flux.out)
            try:
                Bitstream(path, 2, 16, ID)
                got = None
            except BitstreamError as e:
                got = str(e)
            ok = got is None if wanted is None else got is not None and wanted in got
            failures += not ok
            print("%-50s %s%s" % (label, "accepté" if got is None else "refusé : " + got,
                                  "" if ok else "  (ÉCHEC)"))
        failures += lpf_cases(tmp)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
