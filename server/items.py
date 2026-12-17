"""Items and bag (4.2.5 client), from the client's items table.

Item data (libGame 0x5db514, read when 0x94 creates an item object, guid type 4):
  u32 slot (0..16 equipped, 17.. bag), u32 name text id, u32 suffix, 5 u32 (+0x34 entry, ...,
  +0x44 quality), fields 3..7 (field 3 = count), u32, u32 n + n x (u32, u32) enchantments,
  7 u32, field 11, 10 u32, u32 expiry (0 = none).
Unlike 1.3 the item prototype is not sent: the client reads it from its own table.
items.tbl: 1 class (2 weapon, 4 armour), 3 name text, 5 quality, 11 slot type, 15 required level.
"""
import struct

import tables

ITEM_TYPE = 4
BAG_FIRST = 0x15   # 0..20 equipment, bag from 21 (libGame 0x2d84b8; container starts at 0x115f668)
BAG_START = 12

ITEMS = {r[0]: r for r in tables.load("items")[1]}
STARTER_WEAPON = 3907   # one-handed weapon, required level (col 15) 1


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
    """Bag part of the hero data (0x2c9e04): 8 u32 (container sizes at hero+0x21e8), u32 n + items.
    The items themselves are sent afterwards with 0x94 (see send_bag), so the list here is empty."""
    size = c.get("bag_slots", BAG_START)
    return struct.pack("<8I", size, 0, size, 0, 0, 0, 0, 0) + struct.pack("<I", 0)


def send_bag(s, c):
    """Each item is its own object: S->C 0x94 with an item guid (type 4) + item data puts it in the
    hero's bag (0x5546d0 -> 0x2ddb78 -> 0x2dd7dc)."""
    for it in bag(c):
        s.send(0x94, struct.pack("<Q", guid(it)) + data(it))
