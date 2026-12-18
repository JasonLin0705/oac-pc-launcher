"""Mounts (as in the 1.3 server): riding permit of the race, bond items, summoning.

How it works in the game:
  1. Permit: "<race>'s Riding Permission" items (class 14/1, e.g. 7518 humans) teach the passive
     "<race>'s Riding Permission" (skillset 102: 6995 humans, 6996 elves, 6997 orcs, 6998 undead,
     7393 Mendel). Only the permit of the hero's own race can be learned.
  2. Bond: "Bond: X" items (class 14/0) cast "Learn X": effect "Learn Spell", misc = the mount's spell
     (skillset 101, Spells -> Mount tab).
  3. Summon: casting the mount spell (needs the permit of the hero's race; horses for humans, deer
     for elves, lions for orcs, dogs for undead, chinchillas for Mendel; the rest for everybody).
     Effect "MOUNT: <base..., misc: model" misc = mountprototype, "MOUNT: Speedup" base = % speed.
  Casting it again, attacking or dying gets the hero off.

Packets (4.2.5):
  S->C 0x900 (0x54f054 -> 0x306824)  u64 unit, u32 mountprototype, 4 x u32 0   on the mount
                                    (1.3 0x750; the model comes from the mountprototype table cache)
  S->C 0x901 (0x54f9a8)              u64 unit: off the mount (unit vtable +0xc0)  (1.3 0x751)
  hero field 20 (S->C 0x9e) = extra speed (float; speed = 6 x (1 + field))
  learned spells: the whole spell list again (0x246)
"""
import struct

import characters
import tables
from common import log

SPELLS = {r[0]: r for r in tables.load("spell_new")[1]}
EFFECTS = {r[0]: r for r in tables.load("spell_effect")[1]}
ITEMS = {r[0]: r for r in tables.load("items")[1]}
SKILLSET_MOUNT, SKILLSET_RIDING = 101, 102
SPEED_FIELD = 20
MOUNT, DISMOUNT = 0x900, 0x901

# race (character_race) -> (permit spell, word in the names)
PERMITS = {0: (6995, "Human"), 1: (6996, "Elf"), 2: (6997, "Orc"), 3: (6998, "Undead"), 7: (7393, "Mendel")}
PERMIT_SPELLS = {v[0]: k for k, v in PERMITS.items()}
# kind of mount -> race, from the spell name
FAMILY = [(("horse", "destrier"), 0), (("deer", "stag", "buck", "reindeer", "mother tree"), 1),
          (("lion",), 2), (("dog",), 3), (("chinchilla", "eothenomy", "snow ball"), 7)]


def _effects(spell):
    r = SPELLS.get(spell)
    return [EFFECTS[e] for e in (r[33:38] if r else []) if e in EFFECTS]


def _mounts():
    """spell -> (mountprototype, % speed)"""
    out = {}
    for sid, r in SPELLS.items():
        if r[1] != SKILLSET_MOUNT:
            continue
        proto = speed = None
        for e in _effects(sid):
            if str(e[22]).startswith("MOUNT: <base"):
                proto = e[11]
            elif str(e[22]).startswith("MOUNT: Speedup"):
                speed = e[9]
        if proto:
            out[sid] = (proto, speed or 0)
    return out


MOUNT_SPELLS = _mounts()


def learn_spell_of(entry):
    """Spell taught by an item ("Learn Spell" effect), or None."""
    r = ITEMS.get(entry)
    if r is None:
        return None
    for e in _effects(r[58]):
        if str(e[22]).startswith("Learn Spell") and e[11] in SPELLS:
            return e[11]
    return None


def family(spell):
    """Race that can ride this mount (None = all)."""
    n = SPELLS[spell][3].lower()
    return next((race for words, race in FAMILY if any(w in n for w in words)), None)


def f2u(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def learned(c):
    return [x for x in c.get("learned", []) if x in SPELLS]


def can_learn(c, spell):
    r = SPELLS.get(spell)
    race = c.get("race", 0)
    if r is None or spell in learned(c):
        return False
    if spell in PERMIT_SPELLS and PERMIT_SPELLS[spell] != race:
        log(f"GS {r[3]}: not the riding permit of the hero's race")
        return False
    if r[1] == SKILLSET_RIDING and "Riding Skill" in r[3]:
        if not r[3].startswith(PERMITS.get(race, (0, "?"))[1]):
            log(f"GS {r[3]}: not the riding skill of the hero's race")
            return False
    return r[1] in (SKILLSET_MOUNT, SKILLSET_RIDING)


def learn(s, spell):
    """An item taught a spell: saved, and the spell list sent again."""
    import skills
    c = s.hero
    if not can_learn(c, spell):
        return False
    c["learned"] = learned(c) + [spell]
    characters.update(c["id"], learned=c["learned"])
    s.send(0x246, skills.spell_init(c))
    log(f"GS learned {SPELLS[spell][3]} ({spell})")
    return True


class Mounts:
    def __init__(self, s):
        self.s = s
        self.mounted = None

    def on_cast(self, spell):
        """True if the spell is a mount (handled here)."""
        if spell not in MOUNT_SPELLS:
            return False
        if self.mounted:
            self.dismount("cast again")
            return True
        c = self.s.hero
        race, known = c.get("race", 0), learned(c)
        if spell not in known:
            log(f"GS mount {spell} not known")
        elif PERMITS.get(race, (None,))[0] not in known:
            log(f"GS {SPELLS[spell][3]}: the riding permit of the race is needed")
        elif family(spell) not in (None, race):
            log(f"GS {SPELLS[spell][3]}: a mount of another race")
        else:
            self.mount(spell)
        return True

    def mount(self, spell):
        import combat
        proto, speed = MOUNT_SPELLS[spell]
        g = self.s.hero_guid
        self.mounted = spell
        self.s.send(MOUNT, struct.pack("<QIIIII", g, proto, 0, 0, 0, 0))
        self.s.send(0x9e, combat.value_update(g, {SPEED_FIELD: f2u(speed / 100)}))
        log(f"GS on {SPELLS[spell][3]} (model {proto}, +{speed}% speed)")

    def dismount(self, why=""):
        import combat
        if not self.mounted:
            return
        g = self.s.hero_guid
        spell, self.mounted = self.mounted, None
        self.s.send(DISMOUNT, struct.pack("<Q", g))
        self.s.send(0x9e, combat.value_update(g, {SPEED_FIELD: f2u(0.0)}))
        log(f"GS off {SPELLS[spell][3]}" + (f" ({why})" if why else ""))


def of(s):
    if getattr(s, "mounts", None) is None:
        s.mounts = Mounts(s)
    return s.mounts
