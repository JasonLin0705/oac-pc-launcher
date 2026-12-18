"""Talents of the 4.2.5 client (Spells -> Talents; different from the 1.3 talent trees).

The class has two masteries (character_class col 3 and 4, e.g. warrior 126 Bloodseeker, 127 Guard).
Once one is learned, its row of spell_talent_upgrade opens: 7 tiers (col 1) at level 15, 25 ... 75
(col 4), 3 choices each (col 2); id, tier, column, mastery, level, icon, name, text (String_Talent).

Packets:
  talent block in 0x246 (0x59b188): 3 x (u32 tree, u32 points, u32 n + n u32); points != 0 marks
      the learned mastery (hero +0xa370 tree, +0xa374 its index); then u32 (stored / 10000 at
      +0xa378), u32 n + n u32 learned upgrades (set at +0xa328, 0x59dbec)
  C->S 0x29b u32 tree  "Learn" on the Mastery page  -> S->C 0x29c u32 tree (0x5585dc)
  C->S 0x293 u32 n + n u32 upgrades  "Learn" on the Talents page -> S->C 0x294 u32 n + n u32: added
      to the learned set (0x5584f8)
  C->S 0x29d (empty)  "Reset" -> S->C 0x29e the block without upgrades (the mastery stays)
  S->C 0x296 / 0x29a / 0x29e: the whole talent block again; 0x298: u64 + the block
"""
import struct

import characters
import tables
from common import log

CLASSES = {r[0]: r for r in tables.load("character_class")[1]}
UPGRADES = {r[0]: r for r in tables.load("spell_talent_upgrade")[1]}


def trees(c):
    cl = CLASSES.get(c.get("kind", 1))
    return list(cl[3:6]) if cl else [0, 0, 0]


def masteries(c):
    return trees(c)[:2]


def learned(c):
    return [u for u in c.get("talents", []) if isinstance(u, int) and u in UPGRADES]


def block(c):
    """Talent part of 0x246 and of the refresh packets."""
    m = c.get("mastery", 0)
    d = b"".join(struct.pack("<III", t, 1 if t and t == m else 0, 0) for t in trees(c))
    ups = learned(c)
    d += struct.pack("<I", 0)
    d += struct.pack("<I", len(ups)) + b"".join(struct.pack("<I", u) for u in ups)
    return d


def on_learn_mastery(s, tree):
    c = s.hero
    if tree not in masteries(c):
        log(f"GS talents: mastery {tree} is not of this class ({masteries(c)})")
        return
    if c.get("mastery") != tree:
        c["mastery"] = tree
        c["talents"] = [u for u in learned(c) if UPGRADES[u][3] == tree]
        characters.update(c["id"], mastery=tree, talents=c["talents"])
    log(f"GS talents: mastery {tree}")
    s.send(0x29c, struct.pack("<I", tree))


def can_learn(c, up):
    r = UPGRADES.get(up)
    if r is None or r[3] != c.get("mastery") or c.get("level", 1) < r[4]:
        return False
    return all(UPGRADES[u][1] != r[1] for u in learned(c))   # one choice per tier


def on_learn(s, up):
    c = s.hero
    if not can_learn(c, up):
        log(f"GS talents: {up} cannot be learned")
        return
    c["talents"] = learned(c) + [up]
    characters.update(c["id"], talents=c["talents"])
    log(f"GS talents: learned {up} (tier {UPGRADES[up][1]})")
    s.send(0x294, struct.pack("<II", 1, up))


def on_reset(s):
    c = s.hero
    c["talents"] = []
    characters.update(c["id"], talents=[])
    log("GS talents: reset")
    s.send(0x29e, block(c))
