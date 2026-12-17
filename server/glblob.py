"""Codifica 'String2Blob' dei servizi web Gameloft XPlayer (ricavata da 0x14071aae0).

Flusso di bit little-endian in gruppi da 6 bit, alfabeto a-z A-Z 0-9 - _ .
Quando la lunghezza e' multipla di 3 il client aggiunge una 'a' finale.
"""
ALPHA = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
REV = {c: i for i, c in enumerate(ALPHA)}


def encode(data: bytes) -> str:
    if isinstance(data, str):
        data = data.encode("latin1")
    n = len(data)
    v = int.from_bytes(data, "little")
    nchars = (8 * n + 5) // 6
    out = "".join(ALPHA[(v >> (6 * k)) & 0x3F] for k in range(nchars))
    if n % 3 == 0:
        out += "a"
    return out


def decode(s: str) -> bytes:
    s = s.strip()
    nbytes = len(s) * 6 // 8
    v = 0
    for k, c in enumerate(s):
        v |= REV.get(c, 0) << (6 * k)
    return v.to_bytes(nbytes + 1, "little")[:nbytes]


if __name__ == "__main__":
    import sys
    for a in sys.argv[1:]:
        print(decode(a))
