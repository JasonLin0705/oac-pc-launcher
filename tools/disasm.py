#!/usr/bin/env python3
# usage: dis.py <lib.so> <start_hex> <count>   (addresses are lib offsets)
import sys, subprocess
# needs capstone: pip install capstone  (or put it on PYTHONPATH)
import capstone
lib, start, n = sys.argv[1], int(sys.argv[2], 16), int(sys.argv[3]) if len(sys.argv) > 3 else 40
data = open(lib, 'rb').read()
# symbols
syms = {}
try:
    out = subprocess.run(['nm', '-D', '--defined-only', lib], capture_output=True, text=True).stdout
    for l in out.splitlines():
        p = l.split()
        if len(p) == 3: syms[int(p[0], 16)] = p[2]
except Exception: pass
md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
for i in md.disasm(data[start:start + n * 4], start):
    s = syms.get(i.address)
    if s: print(f'<{s}>:')
    print(f'{i.address:8x}: {i.mnemonic} {i.op_str}')
