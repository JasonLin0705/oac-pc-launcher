#!/usr/bin/env python3
# usage: xref.py <lib.so> <string-or-hexaddr>...  -> functions referencing them (ADRP+ADD/LDR)
import sys, struct
lib = sys.argv[1]; data = open(lib, 'rb').read()
targets = {}
for t in sys.argv[2:]:
    if t.startswith('0x'): targets[int(t, 16)] = t
    else:
        i = data.find(t.encode() + b'\0')
        while i != -1:
            if i == 0 or data[i-1] == 0: targets[i] = t
            i = data.find(t.encode() + b'\0', i + 1)
print({hex(k): v for k, v in targets.items()})
# text range from section headers
shoff, = struct.unpack_from('<Q', data, 0x28); shnum, = struct.unpack_from('<H', data, 0x3c); shstrndx, = struct.unpack_from('<H', data, 0x3e)
secs = []
for i in range(shnum):
    o = shoff + i * 64
    name, typ, flags, addr, off, size = struct.unpack_from('<IIQQQQ', data, o)
    secs.append((name, addr, off, size))
stro = secs[shstrndx][2]
def sname(n): e = data.index(b'\0', stro + n); return data[stro + n:e].decode()
text = [s for s in secs if sname(s[0]) == '.text'][0]
_, addr, off, size = text
regs = {}
for pc in range(addr, addr + size, 4):
    ins, = struct.unpack_from('<I', data, off + (pc - addr))
    if (ins & 0x9f000000) == 0x90000000:  # ADRP
        rd = ins & 31; immlo = (ins >> 29) & 3; immhi = (ins >> 5) & 0x7ffff
        imm = ((immhi << 2) | immlo) << 12
        if imm & (1 << 32): imm -= 1 << 33
        regs[rd] = ((pc & ~0xfff) + imm, pc)
    elif (ins & 0xffc00000) == 0x91000000:  # ADD imm (64-bit)
        rn = (ins >> 5) & 31; rd = ins & 31; imm = (ins >> 10) & 0xfff
        if rn in regs and pc - regs[rn][1] < 64:
            v = regs[rn][0] + imm
            if v in targets: print(f'{pc:x}: ref {targets[v]}')
