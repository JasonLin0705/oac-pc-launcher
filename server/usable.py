"""Using items from the bag (potions) for the 4.2.5 client.

The item tip's Use button (0x40f788 -> 0x4103d4) sends
  C->S 0x31b (0x592b68): u32 bag position, u64 item, then the target (0x33b090).
items col 58 = spell cast by the item, col 59 = when (1 = on use). spell_new col 33..37 effects,
spell_effect col 9 base value, col 10 random extra, col 22 kind (same columns as 1.3):
  "Health"          heals base + rand(0..extra)        (healing potions)
  "Health by PCT"   heals base % of the max life
  "Power Recover"   mana (the hero has no mana bar to update yet: the potion is only used up)
Other kinds are not handled yet and leave the item in the bag.
"""
import random
import struct

import items
import tables
from common import log

SPELLS = {r[0]: r for r in tables.load("spell_new")[1]}
EFFECTS = {r[0]: r for r in tables.load("spell_effect")[1]}
ON_USE = 1
HANDLED = ("Health", "Health by PCT", "Power Recover")
CAPTURE = "Capture mount"      # traps: base = % chance, on the targeted wild mount (mounts.capture)


def effects(spell):
    r = SPELLS.get(spell)
    return [EFFECTS[e] for e in (r[33:38] if r else []) if e in EFFECTS]


def item_effects(entry):
    r = items.ITEMS.get(entry)
    if r is None or r[59] != ON_USE:
        return []
    return effects(r[58])


def use(s, fight, pos, item_id, target=0):
    """fight: the session's combat.Combat (the hero's life)."""
    c = s.hero
    it = next((x for x in items.bag(c) if items.guid(x) == item_id), None)
    if it is None or it["slot"] != pos:
        log(f"GS use: item {item_id:#x} not at {pos}")
        return
    import mounts
    teach = mounts.learn_spells_of(it["entry"]) if items.ITEMS.get(it["entry"], [0] * 60)[59] == ON_USE else None
    if teach:
        if mounts.learn(s, teach, it["entry"]):
            items.take(s, it, 1)
        return
    trap = [e for e in item_effects(it["entry"]) if e[22] == CAPTURE]
    if trap:
        if mounts.capture(s, target, trap[0][9]):
            items.take(s, it, 1)
        return
    effs = [e for e in item_effects(it["entry"]) if e[22] in HANDLED]
    if not effs or fight.dead:
        log(f"GS use {items.name(it['entry'])}: not handled")
        return
    for e in effs:
        if e[22] == "Health":
            got = fight.heal(e[9] + random.randint(0, max(e[10], 0)))
        elif e[22] == "Health by PCT":
            got = fight.heal(fight.max_hp * e[9] // 100)
        else:
            got = 0
        log(f"GS use {items.name(it['entry'])}: {e[22]} +{got}")
    items.take(s, it, 1)


def parse(p):
    """u32 position, u64 item, target (0x33b090: u32, u64 guid, ...)"""
    pos, item = struct.unpack_from("<IQ", p)
    target = struct.unpack_from("<Q", p, 16)[0] if len(p) >= 24 else 0
    return pos, item, target
