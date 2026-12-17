"""Lettore delle tabelle del client (tables.bin = zip di file .tbl in formato FTABLE).

Formato FTABLE (ricavato dai file):
  0x00 "FTABLE\0\0", u32 0x100000, u32 righe, u32 colonne, u32 offset elenco id (0x2c),
  u32 offset tipi colonne, u32 offset dati, u32 dimensione riga, u32 dimensione file;
  elenco id (u32 per riga); stringa dei tipi (una lettera per colonna); righe a dimensione fissa.
  Tipi: u = u32, i = s32, k = 4 byte (u32), f = float, c = u8, h = u16,
  s = stringa: u32 offset assoluto nel file + u16 lunghezza (UTF-8, nell'area dopo le righe).
"""
import os
import struct
import zipfile

TABLES_BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tables.bin")
FMT = {"u": "I", "i": "i", "k": "I", "f": "f", "c": "B", "h": "H", "s": "IH"}

_zip = None


def raw(name):
    global _zip
    if _zip is None:
        _zip = zipfile.ZipFile(TABLES_BIN)
    return _zip.read(f"tables/{name}.tbl")


def parse(data):
    assert data[:6] == b"FTABLE", "non e' una tabella FTABLE"
    rows, cols, ids_off, types_off, data_off, row_size = struct.unpack_from("<6I", data, 12)
    types = data[types_off:types_off + cols].decode("ascii")
    fmt = "<" + "".join(FMT[t] for t in types)
    if struct.calcsize(fmt) != row_size:
        raise ValueError(f"tipi {types!r}: {struct.calcsize(fmt)} byte invece di {row_size}")
    out = []
    for r in range(rows):
        vals = iter(struct.unpack_from(fmt, data, data_off + r * row_size))
        row = []
        for t in types:
            v = next(vals)
            if t == "s":
                n = next(vals)
                v = data[v:v + n].decode("utf-8", "replace")
            row.append(v)
        out.append(row)
    return types, out, data_off + rows * row_size


def load(name):
    """Restituisce (tipi, righe) della tabella."""
    types, rows, _ = parse(raw(name))
    return types, rows
