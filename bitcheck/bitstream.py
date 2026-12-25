"""Lecteur d'un flux de configuration ECP5 (.bit), sans libtrellis ni ecpunpack.

Format des commandes d'après la description publique du projet Trellis (ISC) ;
code réécrit. Tout ce qui n'est pas reconnu provoque un refus.

VERIFY_ID est exigé avant toute écriture, et chaque écriture (dictionnaire, trames,
mémoires EBR) doit être couverte par un CRC contrôlé avant RESET_CRC et avant DONE.
"""

PREAMBLE = bytes((0xFF, 0xFF, 0xBD, 0xB3))


class BitstreamError(Exception):
    pass


def _crc_table():
    table = []
    for top in range(256):
        c = top << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x8005 if c & 0x8000 else c << 1) & 0xFFFF
        table.append(c)
    return table


_CRC = _crc_table()


class _Reader:
    def __init__(self, data, pos):
        self.data, self.pos, self.crc = data, pos, 0
        self.pending = False              # une écriture attend encore son CRC

    def take(self, n):
        if self.pos + n > len(self.data):
            raise BitstreamError("flux tronqué")
        out = self.data[self.pos:self.pos + n]
        self.pos += n
        crc = self.crc
        for b in out:
            crc = (((crc << 8) | b) & 0xFFFF) ^ _CRC[crc >> 8]
        self.crc = crc
        return out

    def command(self):
        """Octet de commande ; les commandes DUMMY (0xFF) n'entrent pas dans le CRC."""
        if self.pos < len(self.data) and self.data[self.pos] == 0xFF:
            self.pos += 1
            return 0xFF
        return self.byte()

    def byte(self):
        return self.take(1)[0]

    def u32(self):
        return int.from_bytes(self.take(4), "big")

    def reset_crc(self):
        self.crc = 0

    def check_crc(self):
        crc = self.crc
        for _ in range(2):
            crc = ((crc << 8) & 0xFFFF) ^ _CRC[crc >> 8]
        got = int.from_bytes(self.take(2), "big")
        if got != crc:
            raise BitstreamError("CRC faux à l'octet %d" % (self.pos - 2))
        self.reset_crc()
        self.pending = False


class _BitReader:
    def __init__(self, rd):
        self.rd, self.buf, self.n = rd, 0, 0

    def bits(self, k):
        while self.n < k:
            self.buf = (self.buf << 8) | self.rd.byte()
            self.n += 8
        self.n -= k
        v = self.buf >> self.n
        self.buf &= (1 << self.n) - 1
        return v


def _decompress(rd, size, dico):
    br = _BitReader(rd)
    out = bytearray(size)
    for i in range(size):
        if br.bits(1) == 0:
            continue
        if br.bits(1) == 0:
            if br.bits(1) == 0:
                out[i] = 1 << br.bits(3)
            else:
                out[i] = dico[br.bits(3)]
        else:
            out[i] = br.bits(8)
    return bytes(out)


class Bitstream:
    """frames[f] est un entier : le bit b vaut la cellule (trame f, bit b)."""

    def __init__(self, path, num_frames, bits_per_frame, idcode):
        with open(path, "rb") as f:
            data = f.read()
        start = data.find(PREAMBLE)
        if start < 0:
            raise BitstreamError("préambule absent")
        self.comment = data[:start]
        self.frames = [None] * num_frames
        self.ebr = {}
        self.idcode = self.ctrl0 = self.usercode = None
        self.done = False
        rd = _Reader(data, start + len(PREAMBLE))
        nbytes = bits_per_frame // 8
        dico = None
        ebr_addr = None
        next_frame = 0

        def writes():
            if self.idcode is None:
                raise BitstreamError("écriture avant VERIFY_ID")
            rd.pending = True

        def covered():
            if rd.pending:
                raise BitstreamError("écriture non couverte par un CRC")

        while rd.pos < len(data):
            cmd = rd.command()
            if cmd == 0xFF:
                continue
            if self.done:
                raise BitstreamError("commande 0x%02x après DONE" % cmd)
            if cmd == 0x3B:                                   # RESET_CRC
                rd.take(3)
                covered()
                rd.reset_crc()
            elif cmd == 0xE2:                                 # VERIFY_ID
                rd.take(3)
                self.idcode = rd.u32()
                if self.idcode != idcode:
                    raise BitstreamError("IDCODE 0x%08x inattendu" % self.idcode)
            elif cmd == 0x22:                                 # PROG_CNTRL0
                rd.take(3)
                self.ctrl0 = rd.u32()
            elif cmd == 0x46:                                 # INIT_ADDRESS
                rd.take(3)
                next_frame = 0
            elif cmd == 0x02:                                 # WRITE_COMP_DIC
                flags = rd.byte()
                rd.take(2)
                raw = rd.take(8)
                writes()
                dico = raw[::-1]
                if flags & 0x80:
                    rd.check_crc()
            elif cmd in (0x82, 0xB8):                         # PROG_INCR_RTI / CMP
                flags = rd.byte()
                count = int.from_bytes(rd.take(2), "big")
                if next_frame + count > num_frames:
                    raise BitstreamError("trop de trames")
                crc_each, dummy = flags & 0x80, flags & 0x0F
                crc_end = crc_each and flags & 0x40
                for _ in range(count):
                    if cmd == 0x82:
                        raw = rd.take(nbytes)
                    else:
                        if dico is None:
                            raise BitstreamError("trames compressées sans dictionnaire")
                        raw = _decompress(rd, (nbytes + 7) // 8 * 8, dico)
                        if any(raw[:-nbytes]):
                            raise BitstreamError("bourrage de trame non nul")
                        raw = raw[-nbytes:]
                    # les trames arrivent de la dernière à la première, octets inversés
                    writes()
                    self.frames[num_frames - 1 - next_frame] = int.from_bytes(raw, "big")
                    next_frame += 1
                    if crc_each and not crc_end:
                        rd.check_crc()
                    rd.take(dummy)
                if crc_end:
                    rd.check_crc()
            elif cmd == 0xF6:                                 # EBR_ADDRESS
                rd.take(3)
                word = rd.u32()
                ebr_addr = [(word >> 11) & 0x3FF, word & 0x7FF]
            elif cmd == 0xB2:                                 # EBR_WRITE
                flags = rd.byte()
                count = int.from_bytes(rd.take(2), "big")
                if ebr_addr is None:
                    raise BitstreamError("écriture EBR sans adresse")
                wid, addr = ebr_addr
                mem = self.ebr.setdefault(wid, {})
                for _ in range(count):
                    group = int.from_bytes(rd.take(9), "big")
                    writes()
                    for k in range(8):
                        if addr >= 2048 or addr in mem:
                            raise BitstreamError("adresse EBR hors bornes ou réécrite")
                        mem[addr] = (group >> (63 - 9 * k)) & 0x1FF
                        addr += 1
                ebr_addr = [wid, addr]
                if flags & 0x80:
                    rd.check_crc()
            elif cmd == 0xC2:                                 # USERCODE
                flags = rd.byte()
                rd.take(2)
                self.usercode = rd.u32()
                if flags & 0x80:
                    rd.check_crc()
            elif cmd == 0x5E:                                 # DONE
                rd.take(3)
                covered()
                self.done = True
            else:
                raise BitstreamError("commande inconnue 0x%02x à l'octet %d" % (cmd, rd.pos - 1))
        if not self.done:
            raise BitstreamError("pas de commande DONE")
        if any(f is None for f in self.frames):
            raise BitstreamError("trames manquantes")
