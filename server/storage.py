"""Buying bag cells (from the Bag window: no merchant needed), as in the 1.3 server.

storage_upgrade.tbl: id, kind (0 bag, 1 bank), ?, new size, currency (0 copper, 8 emblems), price,
?, size before. Bag: 12 -> 18 -> ... -> 72 (the last step costs 49 emblems).

The cell after the last usable one shows the next step; tapping it asks for confirmation and sends
  C->S 0x310 u32 kind, u32 col 2, u32 new size       (1.3 0x330)
  S->C 0x311 u32 0, u32 kind, u32 size               (1.3 0x331): "Bag Upgrade Successful"
The 4.2.5 client has no bank window: only the bag.
"""
import struct

import items
import loot
import tables
from common import log

BAG = 0
ROWS = tables.load("storage_upgrade")[1]


def step(kind, start):
    return next((r for r in ROWS if r[1] == kind and r[2] == 0 and r[7] == start), None)


def on_buy(s, kind, col2, new_size):
    """True if it was a bag upgrade (0x310 is also sent by other confirmations)."""
    c = s.hero
    cur = items.bag_slots(c)
    r = step(kind, cur) if kind == BAG else None
    if r is None or r[3] != new_size or col2 != 0:
        return False
    cur_type, price = r[4], r[5]
    if cur_type != 0:
        log(f"GS bag {cur} -> {new_size}: costs {price} of currency {cur_type}, not handled yet")
        return True
    if loot.money(c) < price:
        log(f"GS bag {cur} -> {new_size}: {price} copper needed")
        return True
    loot.give_money(s, -price)
    c["bag_slots"] = new_size
    import characters
    characters.update(c["id"], bag_slots=new_size)
    s.send(0x311, struct.pack("<III", 0, BAG, new_size))
    log(f"GS bag {cur} -> {new_size} cells for {price} copper")
    return True
