"""Items and bag (4.2.5 client), from the client's items table.

Item data (libGame 0x5db514, called for each item of the bag list 0x2ddd60 in the hero data):
  u32 slot (0..16 equipped, 17.. bag), u32 name text id, u32 suffix, 5 u32 (+0x34 entry, ...,
  +0x44 quality), fields 3..7 (field 3 = count), u32, u32 n + n x (u32, u32) enchantments,
  7 u32, field 11, 10 u32, u32 expiry (0 = none).
Unlike 1.3 the item prototype is not sent: the client reads it from its own table.
items.tbl: 1 class (2 weapon, 4 armour), 3 name text, 5 quality, 11 slot type, 16 required level.
"""
import struct

import tables

ITEM_TYPE = 4
BAG_FIRST = 0x15   # 0..20 equipment, bag from 21 (libGame 0x2d84b8; container starts at 0x115f668)
BAG_START = 12

ITEMS = {r[0]: r for r in tables.load("items")[1]}
STARTER_WEAPON = 1103   # level 1 one-handed weapon


def guid(it):
    return (ITEM_TYPE << 32) | it["id"]


def data(it):
    r = ITEMS[it["entry"]]
    d = struct.pack("<III", it.get("slot", BAG_FIRST), r[3], 0)
    d += struct.pack("<5I", it["entry"], 0, 0, 0, r[5])
    d += struct.pack("<5I", it.get("count", 1), 0, 0, 0, 0)
    d += struct.pack("<II", 0, 0)                 # u32, no enchantments
    d += bytes(7 * 4) + struct.pack("<I", 0)      # 7 u32, field 11
    d += bytes(10 * 4) + struct.pack("<I", 0)     # 10 u32, expiry
    return d


def bag(c):
    """Items the hero owns; a new hero gets the starter weapon."""
    if "bag" not in c:
        c["bag"] = [{"id": 1, "entry": STARTER_WEAPON, "count": 1, "slot": BAG_FIRST}]
    return [it for it in c["bag"] if it["entry"] in ITEMS]


def bag_block(c):
    """Bag part of the hero data (0x2c9e04): 8 u32 (sizes), u32 n, n x (u64 guid, item data)."""
    its = bag(c)
    size = c.get("bag_slots", BAG_START)
    # 8 u32 at hero+0x21e8.. (container sizes, +0x21e8 = bag), then the list (0x2ddd60)
    d = struct.pack("<8I", size, 0, size, 0, 0, 0, 0, 0) + struct.pack("<I", len(its))
    return d + b"".join(struct.pack("<Q", guid(it)) + data(it) for it in its)
