"""Décodage des tuiles d'un flux ECP5 à partir de la base de données Trellis.

Seuls les fichiers de données sont utilisés (tilegrid.json, globals.json,
devices.json, tiledata/*/bits.db) ; aucune bibliothèque ni outil Trellis.
"""
import json
import os
import re

DEFAULT_DB = "/usr/share/trellis/database"


def _bit(tok):
    inv = tok[0] == "!"
    if inv:
        tok = tok[1:]
    f, b = tok[1:].split("B")
    return (int(f), int(b), inv)


def _group(toks):
    return tuple(_bit(t) for t in toks if t != "-")


class TileType:
    def __init__(self, path):
        self.muxes, self.words, self.enums, self.fixed = {}, {}, {}, []
        cur = None
        with open(path) as f:
            for line in f:
                t = line.split("#")[0].split()
                if not t:
                    cur = None
                    continue
                if t[0] == ".mux":
                    cur = ("mux", self.muxes.setdefault(t[1], []))
                elif t[0] == ".config":
                    cur = ("word", self.words.setdefault(t[1], (t[2] if len(t) > 2 else "", []))[1])
                elif t[0] == ".config_enum":
                    cur = ("enum", self.enums.setdefault(t[1], (t[2] if len(t) > 2 else None, []))[1])
                elif t[0] == ".fixed_conn":
                    self.fixed.append((t[1], t[2]))
                    cur = None
                elif t[0].startswith("."):
                    cur = None
                elif cur is None:
                    continue
                elif cur[0] == "word":
                    cur[1].append(_group(t))
                else:
                    cur[1].append((t[0], _group(t[1:])))


def _match(group, bits):
    return all(((f, b) in bits) != inv for f, b, inv in group)


def _best(opts, bits):
    """Options qui correspondent avec le plus de bits : (noms, groupe) ou (None, ())."""
    names, size, grp0 = [], -1, ()
    for name, grp in opts:
        if _match(grp, bits):
            if len(grp) > size:
                names, size, grp0 = [name], len(grp), grp
            elif len(grp) == size:
                names.append(name)
    return (names, grp0)


class Decoded:
    """Réglages d'une tuile : arcs, mots, énumérations, bits inexpliqués.

    Plusieurs sources ou options peuvent avoir le même codage : toutes sont rendues.
    """

    def __init__(self, tt, bits):
        self.arcs = []          # (puits, sources, bits à 1)
        self.words = {}         # nom -> (chaîne bit0..bitN, bits à 1)
        self.enums = {}         # nom -> (options, bits à 1)
        claimed = set()
        for sink, opts in tt.muxes.items():
            names, grp = _best(opts, bits)
            if names:
                ones = frozenset((f, b) for f, b, inv in grp if not inv)
                claimed |= ones
                self.arcs.append((sink, tuple(names), ones))
        for name, (_, groups) in tt.words.items():
            val, ones = [], set()
            for grp in groups:
                val.append("1" if grp and _match(grp, bits) else "0")
                ones |= {(f, b) for f, b, _inv in grp if (f, b) in bits}
            claimed |= ones
            self.words[name] = ("".join(val), frozenset(ones))
        for name, (_, opts) in tt.enums.items():
            names, grp = _best(opts, bits)
            ones = frozenset((f, b) for f, b, inv in grp if not inv)
            claimed |= ones
            self.enums[name] = (frozenset(names), ones)
        self.unknown = bits - claimed


class Tile:
    def __init__(self, name, info):
        self.name = name
        self.type = info["type"]
        m = re.search(r"R(\d+)C(\d+)", name)
        self.y, self.x = int(m.group(1)), int(m.group(2))
        self.start_frame, self.start_bit = info["start_frame"], info["start_bit"]
        self.frames, self.rows = info["cols"], info["rows"]


class Device:
    def __init__(self, db=DEFAULT_DB, device="LFE5UM5G-85F", family="ECP5"):
        self.root = os.path.join(db, family)
        with open(os.path.join(db, "devices.json")) as f:
            dev = json.load(f)["families"][family]["devices"][device]
        self.idcode = int(dev["idcode"], 16)
        self.num_frames, self.bits_per_frame = dev["frames"], dev["bits_per_frame"]
        self.max_row, self.max_col = dev["max_row"], dev["max_col"]
        with open(os.path.join(self.root, device, "tilegrid.json")) as f:
            self.tiles = [Tile(n, i) for n, i in json.load(f).items()]
        with open(os.path.join(self.root, device, "globals.json")) as f:
            self.globals = json.load(f)
        self.types = {}

    def tile_type(self, t):
        if t not in self.types:
            self.types[t] = TileType(os.path.join(self.root, "tiledata", t, "bits.db"))
        return self.types[t]

    def tile_bits(self, tile, frames):
        out = set()
        mask = (1 << tile.rows) - 1
        for f in range(tile.frames):
            v = (frames[tile.start_frame + f] >> tile.start_bit) & mask
            while v:
                low = v & -v
                out.add((f, low.bit_length() - 1))
                v ^= low
        return out
