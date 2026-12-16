#!/usr/bin/env python3
# usage: callers.py <lib.so> <hexaddr>...  -> BL/B sites targeting the addresses
import sys, struct
data = open(sys.argv[1], 'rb').read()
tg = {int(a, 16) for a in sys.argv[2:]}
for pc in range(0x230000, 0x1150000, 4):
    ins, = struct.unpack_from('<I', data, pc)
    if (ins & 0x7c000000) == 0x14000000:
        imm = ins & 0x3ffffff
        if imm & (1 << 25): imm -= 1 << 26
        t = pc + imm * 4
        if t in tg: print(f'{pc:x}: {"bl" if ins >> 31 else "b"} {t:x}')
