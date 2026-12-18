"""Merchants for the 4.2.5 client: the goods list, buying and selling (copper only for now).

Client tables:
  creature_proto col 55             the NPC's sell programs, e.g. "121,118," (one per tab, max 4)
  creature_machant_sell_program_item  id, program, item, count, ...
  items col 8 / col 9               buy / sell price in copper

Packets (the 1.3 ones + 0x15, from the item tip dlgGoodsDesc 0x3e3xxx and dlgSell 0x47xxxx):
  S->C 0x32a (1.3 0x315)  u32 tabs; per tab: u32 title (0 = normal), u32 n, u32 mode (currency),
                          n x (u64 item, item data)
  C->S 0x326 (1.3 0x311)  u64 npc, u32 0, u32 position in the tab, u32 entry, u32 quantity: buy
  S->C 0x329 (1.3 0x314)  u32 result (0x6000 = done; libGame 0x55d71c: text 0x2c / 0x2d)
  C->S 0x328 (1.3 0x313)  u64 npc, u32 bag position, u64 item: sell the whole stack
  S->C 0x327 (1.3 0x312)  u32 result, u8
Tapping the merchant sends C->S 0x138 like any NPC: the server answers with the list.
"""
import struct

import items
import loot
import tables
from common import log

PROGRAM_ITEMS = {}
for _r in tables.load("creature_machant_sell_program_item")[1]:
    PROGRAM_ITEMS.setdefault(_r[1], []).append(_r)
PROTO = {r[0]: r for r in tables.load("creature_proto")[1]}
LIST, BUY_RESULT, SELL_RESULT = 0x32a, 0x329, 0x327
OK, FAIL = 0x6000, 0x6001
COPPER = 0
VENDOR_ID = 0x40000000      # ids of the goods: VENDOR_ID + program row


def programs(entry):
    p = PROTO.get(entry)
    if not p or not isinstance(p[55], str):
        return []
    return [int(x) for x in p[55].split(",") if x.strip().isdigit()][:4]


def tabs(entry):
    """[[program row, ...] per tab] of what the NPC sells (only items with an icon in this client)."""
    out = []
    for pr in programs(entry):
        rows = [r for r in PROGRAM_ITEMS.get(pr, []) if r[2] in items.ITEMS and items.has_icon(r[2])]
        if rows:
            out.append(rows)
    return out


def is_merchant(entry):
    return bool(tabs(entry))


def list_packet(entry):
    ts = tabs(entry)
    d = struct.pack("<I", len(ts))
    for tab in ts:
        d += struct.pack("<III", 0, len(tab), COPPER)
        for i, r in enumerate(tab):
            it = {"id": VENDOR_ID + r[0], "entry": r[2], "count": max(r[3], 1), "slot": i}
            d += struct.pack("<Q", items.guid(it)) + items.data(it)
    return d


class Merchant:
    def __init__(self, s):
        self.s = s

    def open(self, cr):
        ts = tabs(cr.entry)
        log(f"GS merchant {cr.entry}: programs {programs(cr.entry)}, {sum(map(len, ts))} goods")
        self.s.send(LIST, list_packet(cr.entry))

    def on_buy(self, npc, pos, entry, n):
        cr = getattr(self.s, "creatures", {}).get(npc)
        found = [(i, r) for t in (tabs(cr.entry) if cr else []) for i, r in enumerate(t) if r[2] == entry]
        r = next((r for i, r in found if i == pos), found[0][1] if found else None)
        if r is None:
            log(f"GS buy: {entry} not sold here")
            self.s.send(BUY_RESULT, struct.pack("<I", FAIL))
            return
        count = max(r[3], 1) * max(n, 1)
        price = items.ITEMS[entry][items.C_BUY] * count
        if loot.money(self.s.hero) < price:
            log(f"GS buy {items.name(entry)}: needs {price} copper")
            self.s.send(BUY_RESULT, struct.pack("<I", FAIL))
            return
        if not items.give(self.s, entry, count):
            log(f"GS buy {items.name(entry)}: bag full")
            self.s.send(BUY_RESULT, struct.pack("<I", FAIL))
            return
        loot.give_money(self.s, -price)
        self.s.send(BUY_RESULT, struct.pack("<I", OK))
        log(f"GS bought {items.name(entry)} x{count} for {price} copper")

    def on_sell(self, npc, pos, item_id):
        c = self.s.hero
        it = next((x for x in items.bag(c) if items.guid(x) == item_id), None)
        if it is None or it["slot"] not in items.bag_range(c):
            log(f"GS sell: item {item_id:#x} (position {pos}) not in the bag")
            self.s.send(SELL_RESULT, struct.pack("<IB", FAIL, 0))
            return
        n = it.get("count", 1)
        price = items.ITEMS[it["entry"]][items.C_SELL] * n
        items.take(self.s, it)
        loot.give_money(self.s, price)
        self.s.send(SELL_RESULT, struct.pack("<IB", OK, 0))
        items.refresh(self.s)
        log(f"GS sold {items.name(it['entry'])} x{n} for {price} copper")


def of(s):
    if getattr(s, "merchant", None) is None:
        s.merchant = Merchant(s)
    return s.merchant
