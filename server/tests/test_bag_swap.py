"""Standalone test for bag slot swapping (C->S 0x321 CMSG_ITEM_SWAP_BY_SLOT).

Run from the repo root:  python3 server/tests/test_bag_swap.py
No game files needed: tables/characters/common are stubbed before importing items.
Targets the pure swap logic (items.swap_slots) plus the thin wire wrappers
(swap_by_slot / on_item_swap); the 0x321 payload layout itself is an assumption
documented in items.py and still needs live-client verification.
"""
import os
import struct
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.dirname(HERE)
sys.path.insert(0, SERVER)

# --- stub the modules items.py imports at load time -------------------------
UPDATES = []


def _make_row(entry, name_text=0, quality=0, stack=1):
    r = [0] * 30
    r[0] = entry          # C: entry id
    r[3] = name_text      # C_NAME
    r[5] = quality        # C_QUALITY
    r[25] = stack         # C_STACK
    return r


# items.py at import: tables.load("items"), ("String_Item_en"), ("itemdisplayinfo")
TABLES = {
    "items": ([], [_make_row(100, name_text=1, stack=1),
                    _make_row(200, name_text=2, stack=20),
                    _make_row(300, name_text=3, stack=1)]),
    "String_Item_en": ([], [[1, "Sword"], [2, "Potion"], [3, "Shield"]]),
    "itemdisplayinfo": ([], []),
}

tables = types.ModuleType("tables")
tables.load = lambda name: TABLES.get(name, ([], []))
sys.modules["tables"] = tables

characters = types.ModuleType("characters")
characters.update = lambda cid, **kw: UPDATES.append((cid, kw))
sys.modules["characters"] = characters

common = types.ModuleType("common")
common.log = lambda *a, **k: None
sys.modules["common"] = common

import items  # noqa: E402

BAG0 = items.BAG_FIRST          # 0x15 == 21, first bag cell


class FakeSession:
    def __init__(self, hero):
        self.hero = hero
        self.sent = []           # list of (op, payload)

    def send(self, op, payload=b""):
        self.sent.append((op, payload))


def hero_with(*entries_at):
    """entries_at: (slot, entry, id). Build a hero dict with those bag items."""
    bag = [{"id": iid, "entry": e, "count": 1, "slot": slot} for slot, e, iid in entries_at]
    return {"id": 77, "bag": bag, "next_item": 100}


def slot_of(c, iid):
    return next(it["slot"] for it in c["bag"] if it["id"] == iid)


def check(name, cond):
    if not cond:
        raise AssertionError(name)
    print(f"  ok: {name}")


def main():
    # 1. swap two filled cells
    c = hero_with((BAG0, 100, 1), (BAG0 + 1, 200, 2))
    check("two filled: returns True", items.swap_slots(c, BAG0, BAG0 + 1) is True)
    check("two filled: item 1 moved to dst", slot_of(c, 1) == BAG0 + 1)
    check("two filled: item 2 moved to src", slot_of(c, 2) == BAG0)

    # 2. move into an empty cell
    c = hero_with((BAG0, 100, 1))
    check("into empty: returns True", items.swap_slots(c, BAG0, BAG0 + 3) is True)
    check("into empty: item moved", slot_of(c, 1) == BAG0 + 3)
    check("into empty: source now empty", items.item_at(c, BAG0) is None)

    # 3. same-slot is a no-op
    c = hero_with((BAG0, 100, 1))
    check("same slot: returns False", items.swap_slots(c, BAG0, BAG0) is False)
    check("same slot: unchanged", slot_of(c, 1) == BAG0)

    # 4. empty source is a no-op
    c = hero_with((BAG0, 100, 1))
    check("empty source: returns False", items.swap_slots(c, BAG0 + 5, BAG0 + 6) is False)

    # 5. out-of-range guards (slots outside the bag window)
    c = hero_with((BAG0, 100, 1))
    check("dst out of range: False", items.swap_slots(c, BAG0, 9999) is False)
    check("src out of range: False", items.swap_slots(c, 9999, BAG0) is False)
    check("src below bag (equipment): False", items.swap_slots(c, 0, BAG0) is False)

    # 6. wrapper persists and confirms with the verified 0x312 move packet
    c = hero_with((BAG0, 100, 1), (BAG0 + 1, 200, 2))
    UPDATES.clear()
    s = FakeSession(c)
    check("swap_by_slot: returns True", items.swap_by_slot(s, BAG0, BAG0 + 1) is True)
    check("swap_by_slot: saved via characters.update", len(UPDATES) == 1 and UPDATES[0][0] == 77)
    check("swap_by_slot: sent exactly one packet", len(s.sent) == 1)
    op, payload = s.sent[0]
    check("swap_by_slot: op is 0x312", op == 0x312)
    g, psrc, pdst = struct.unpack("<QII", payload)
    check("swap_by_slot: 0x312 carries dragged guid", g == items.guid({"id": 1}))
    check("swap_by_slot: 0x312 carries src,dst", (psrc, pdst) == (BAG0, BAG0 + 1))

    # 7. wrapper no-op sends nothing
    c = hero_with((BAG0, 100, 1))
    s = FakeSession(c)
    check("swap_by_slot no-op: returns False", items.swap_by_slot(s, BAG0, BAG0) is False)
    check("swap_by_slot no-op: no packet", s.sent == [])

    # 8. on_item_swap parses the assumed <II src,dst> payload and performs the swap
    c = hero_with((BAG0, 100, 1), (BAG0 + 2, 300, 9))
    s = FakeSession(c)
    items.on_item_swap(s, struct.pack("<II", BAG0, BAG0 + 2))
    check("on_item_swap: item 1 -> dst", slot_of(c, 1) == BAG0 + 2)
    check("on_item_swap: item 9 -> src", slot_of(c, 9) == BAG0)
    check("on_item_swap: emitted 0x312", s.sent and s.sent[0][0] == 0x312)

    # 9. on_item_swap tolerates a short packet
    c = hero_with((BAG0, 100, 1))
    s = FakeSession(c)
    items.on_item_swap(s, b"\x01\x02")       # too short, must not raise
    check("on_item_swap short packet: no crash, no packet", s.sent == [])

    print("\nALL BAG-SWAP TESTS PASSED")


if __name__ == "__main__":
    main()
