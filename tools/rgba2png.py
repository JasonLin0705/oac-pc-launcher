#!/usr/bin/env python3
import sys, struct, zlib
d = open(sys.argv[1], 'rb').read(); w, h = struct.unpack('<ii', d[:8]); px = d[8:]
rows = b''.join(b'\x00' + px[(h - 1 - y) * w * 4:(h - y) * w * 4] for y in range(h))
def chunk(t, b): return struct.pack('>I', len(b)) + t + b + struct.pack('>I', zlib.crc32(t + b) & 0xffffffff)
open(sys.argv[2], 'wb').write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(rows, 6)) + chunk(b'IEND', b''))
