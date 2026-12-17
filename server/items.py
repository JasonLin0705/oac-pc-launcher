"""Items and bag (4.2.5 client), from the client's items table.

Item data (libGame 0x5db514, read when 0x94 creates an item object, guid type 4):
  u32 slot (0..20 equipped, 21.. bag), u32 name text id, u32 suffix, 5 u32 (+0x34 entry, +0x38,
  +0x3c class (the item tip offers Equip for 2..4 but 3), +0x40 subclass (guess), +0x44 quality), fields 3..7 (field 3 = count), u32, u32 n + n x (u32, u32) enchantments,
  7 u32, field 11, 10 u32, u32 expiry (0 = none).
Unlike 1.3 the item prototype is not sent: the client reads it from its own table.
items.tbl: 1 class (2 weapon, 4 armour), 3 name text, 5 quality, 11 slot type, 15 required level.
"""
import struct

import characters
import tables
from common import log

ITEM_TYPE = 4
BAG_FIRST = 0x15   # 0..20 equipment, bag from 21 (libGame 0x2d84b8; container starts at 0x115f668)
BAG_START = 12

ITEMS = {r[0]: r for r in tables.load("items")[1]}
NAMES = {r[0]: r[-1] for r in tables.load("String_Item_en")[1]}
# items.tbl columns (same as 1.3 up to 112): 1 class (0 consumable, 2 weapon, 4 armour, 6 material),
# 3 name text, 5 quality, 8/9 buy/sell price, 11 slot type, 16 required level, 25 max stack
C_CLASS, C_NAME, C_QUALITY, C_BUY, C_SELL, C_SLOT, C_LEVEL, C_STACK = 1, 3, 5, 8, 9, 11, 16, 25
STARTER_WEAPON = 3907   # one-handed weapon, required level (col 15) 1


def guid(it):
    return (ITEM_TYPE << 32) | it["id"]


def data(it):
    r = ITEMS[it["entry"]]
    d = struct.pack("<III", it.get("slot", BAG_FIRST), r[3], 0)
    d += struct.pack("<5I", it["entry"], 0, r[C_CLASS], r[2], r[5])   # +0x3c class: 2..4 can be equipped
    d += struct.pack("<5I", it.get("count", 1), 0, 0, 0, 0)
    d += struct.pack("<II", 0, 0)                 # u32, no enchantments
    d += bytes(7 * 4) + struct.pack("<I", 0)      # 7 u32, field 11
    d += bytes(10 * 4) + struct.pack("<I", 0)     # 10 u32, expiry
    return d


# itemdisplayinfo: entry -> icon file (col 5); some items of the table have no icon in this client
ICONS = {r[0]: r[5] for r in tables.load("itemdisplayinfo")[1] if r[5]}


def has_icon(entry):
    return entry in ICONS


def name(entry):
    r = ITEMS.get(entry)
    return NAMES.get(r[C_NAME], f"item {entry}").rstrip("\x00") if r else f"item {entry}"


def bag_slots(c):
    return c.get("bag_slots", BAG_START)


def bag_range(c):
    return range(BAG_FIRST, BAG_FIRST + bag_slots(c))


def save(c):
    characters.update(c["id"], bag=c.get("bag", []), next_item=c.get("next_item", 2))


def free_slot(c):
    used = {it["slot"] for it in c.get("bag", [])}
    return next((i for i in bag_range(c) if i not in used), None)


def send_item(s, it):
    s.send(0x94, struct.pack("<Q", guid(it)) + data(it))


def send_count(s, it):
    """New stack size: S->C 0x9e value update on the item guid (0x55b014 -> item vfunc +0x28),
    item field 3 = count."""
    s.send(0x9e, struct.pack("<QII", guid(it), 4, 1 << 3) + struct.pack("<I", it.get("count", 1)))


def remove_item(s, it):
    s.send(0x9d, struct.pack("<Q", guid(it)))


def give(s, entry, count=1):
    """Puts count items in the bag (fills stacks first). False if the bag is full."""
    c = s.hero
    bag(c)
    stack = ITEMS[entry][C_STACK] or 1
    for it in c["bag"]:
        if it["entry"] == entry and it.get("count", 1) < stack and it["slot"] in bag_range(c):
            add = min(count, stack - it.get("count", 1))
            it["count"] = it.get("count", 1) + add
            count -= add
            send_count(s, it)
            if not count:
                save(c)
                return True
    while count > 0:
        slot = free_slot(c)
        if slot is None:
            save(c)
            return False
        n = min(count, stack)
        it = {"id": c.get("next_item", 2), "entry": entry, "count": n, "slot": slot}
        c["next_item"] = it["id"] + 1
        c["bag"].append(it)
        send_item(s, it)
        count -= n
    log(f"GS in the bag: {name(entry)} ({entry})")
    save(c)
    return True


def take(s, it, n=None):
    """Removes n pieces (default all) of a given item of the hero."""
    c = s.hero
    n = it.get("count", 1) if n is None else n
    it["count"] = it.get("count", 1) - n
    if it["count"] > 0:
        send_count(s, it)
    else:
        remove_item(s, it)
        c["bag"].remove(it)
    save(c)


def count_of(c, entry):
    return sum(it.get("count", 1) for it in bag(c) if it["entry"] == entry and it["slot"] in bag_range(c))


def bag(c):
    """Items the hero owns; a new hero gets the starter weapon."""
    if "bag" not in c:
        c["bag"] = [{"id": 1, "entry": STARTER_WEAPON, "count": 1, "slot": BAG_FIRST}]
        c["next_item"] = 2
    return [it for it in c["bag"] if it["entry"] in ITEMS]


def bag_block(c):
    """Bag part of the hero data (0x2c9e04): 8 u32 (container sizes at hero+0x21e8), then (0x2ddd60)
    u32 n + n x (u64 item guid, item data). The list stays empty: the items are sent with 0x94 (see
    send_bag). (S->C 0x311 u32 0, u32 container, u32 size also sets a size, with a "Bag Upgrade
    Successful" box: it is for buying more cells.)"""
    size = bag_slots(c)
    return struct.pack("<8I", size, 0, size, 0, 0, 0, 0, 0) + struct.pack("<I", 0)


def send_bag(s, c):
    """Each item is its own object: S->C 0x94 with an item guid (type 4) + item data puts it in the
    hero's bag (0x5546d0 -> 0x2ddb78 -> 0x2dd7dc)."""
    for it in bag(c):
        s.send(0x94, struct.pack("<Q", guid(it)) + data(it))
