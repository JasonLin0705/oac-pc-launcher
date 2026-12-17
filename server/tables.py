"""Tabelle del gioco lette direttamente dall'OBB del client (nessun file del gioco nel repo).

main.*.obb e' uno zip con tables.bin, a sua volta uno zip di file .tbl (LZMA) le cui intestazioni
locali hanno la firma "GBMP" al posto di "PK\\3\\4". Ogni .tbl e' in formato FTABLE:
  0x00 "FTABLE\\0\\0", u32 0x100000, u32 righe, u32 colonne, u32 offset elenco id, u32 offset tipi,
  u32 offset dati, u32 dimensione riga, u32 dimensione file; tipi: una lettera per colonna
  (u = u32, i = s32, k = u32, f = float, c = u8, h = u16, s = stringa: u32 offset + u16 lunghezza).

L'OBB si cerca in $OAC_OBB, poi in ../gamedata/ (pacchetto) e ../build/linux/gamedata/ (sviluppo).
"""
import glob
import io
import os
import struct
import zipfile

from common import HERE

FMT = {"u": "I", "i": "i", "k": "I", "f": "f", "c": "B", "h": "H", "s": "IH"}
_zip = None
_cache = {}


def find_obb():
    if os.environ.get("OAC_OBB"):
        return os.environ["OAC_OBB"]
    for d in ("../gamedata", "../build/linux/gamedata", "../build/windows/gamedata", "../.."):
        for pat in ("main.obb", "main.*.obb", "*.obb"):
            hits = sorted(glob.glob(os.path.join(HERE, d, pat)))
            if hits:
                return hits[0]
    return None


def _tables_zip():
    global _zip
    if _zip is None:
        obb = find_obb()
        if obb is None:
            raise FileNotFoundError("OBB del gioco non trovato (imposta OAC_OBB)")
        with zipfile.ZipFile(obb) as z:
            data = z.read("tables.bin")
        _zip = zipfile.ZipFile(io.BytesIO(data.replace(b"GBMP", b"PK\x03\x04")))
    return _zip


def parse(data):
    assert data[:6] == b"FTABLE", "non e' una tabella FTABLE"
    rows, cols, ids_off, types_off, data_off, row_size = struct.unpack_from("<6I", data, 12)
    types = data[types_off:types_off + cols].decode("ascii")
    out = []
    for r in range(rows):
        o = data_off + r * row_size
        row = []
        for t in types:
            if t == "s":
                off, n = struct.unpack_from("<IH", data, o)
                row.append(data[off:off + n].decode("utf-8", "replace"))
                o += 6
            else:
                v = struct.unpack_from("<" + FMT[t], data, o)[0]
                row.append(v)
                o += struct.calcsize(FMT[t])
        out.append(row)
    return types, out


def load(name):
    """(tipi, righe) della tabella tables/<name>.tbl."""
    if name not in _cache:
        _cache[name] = parse(_tables_zip().read(f"tables/{name}.tbl"))
    return _cache[name]


def available():
    try:
        _tables_zip()
        return True
    except (OSError, KeyError, zipfile.BadZipFile):
        return False
