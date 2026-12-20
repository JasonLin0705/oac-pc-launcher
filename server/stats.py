"""Attributes tab of the Character window (client 4.2.5).

  C->S 0x98 u32 hero, u32       the client asks for the statistics (opening the tab)
  S->C 0x99 72 x u32            0x54e6f8 -> 0x2c8e5c: copied to hero +0x9e50 (+0x6c and +0x98, the
                                damage per second, are computed by the client: not in the packet)

Positions (seen in game with OAC_TEST_STATS=probe, value 100 + position; pages are swiped):
   0 mana restore     1 life restore every 8 s     2 strength  3 agility  4 stamina  5 wisdom  6 armor
   7 8 9  main hand: damage min, max, ms           13 14 15 off hand: min, max, ms
  19 attack power  21 hit  23 critical  25 haste (ratings; melee and ranged pages)
  27 28 29 ranged: min, max, ms                    35 ranged attack power
  37..42 spell power (fire, frost, nature, arcane?, holy, shadow)  43 healing power
  44 spell hit  45 spell critical  46 spell haste  51 dodge  52 parry
Base attributes and item bonuses as in the 1.3 server (items col 27 = pairs at col 28.., type 11..14).
"""
import os
import struct

import combat
import equipment

N = 72
PROBE = os.environ.get("OAC_TEST_STATS") == "probe"   # tests: value 100 + position, to map the UI
STR, AGI, STA, WIS = 11, 12, 13, 14


def base(c):
    """The hero's own attributes, by class (1 warrior, 2 mage, 3 ranger, 4 monk) and level."""
    g = c.get("level", 1) - 1
    kind = c.get("kind", 1)
    total = 10 + 2 * g
    second = 4 + g // 2
    if kind == 1:
        st, ag = total - second, second
    elif kind in (3, 4):
        st, ag = second, total - second
    else:
        st = total // 2
        ag = total - st
    wis = {2: 8 + 3 * g, 4: 6 + 2 * g}.get(kind, 3 + g)
    return {STR: st, AGI: ag, STA: 5 + 2 * g, WIS: wis}


def attributes(c):
    out = base(c)
    for it in equipment.equipped(c):
        r = equipment.row(it)
        if r is None or not isinstance(r[27], int):
            continue
        for i in range(min(r[27], 10)):
            t, v = r[28 + 2 * i], r[29 + 2 * i]
            if t in out and isinstance(v, (int, float)):
                out[t] += int(v)
    return out


def combat_buffs(c):
    """Buff spells on the hero right now (the session's auras), for the attribute numbers."""
    import chat
    s = chat.ONLINE.get(c.get("id"))
    fight = getattr(s, "combat", None) if s is not None else None
    return fight.auras.active_buffs() if fight is not None else []


def values(c):
    if PROBE:
        return [100 + i for i in range(N)]
    v = [0] * N
    a = attributes(c)
    lvl = c.get("level", 1)
    import talents
    m = talents.mods(c, combat_buffs(c))
    for k, stat in ((STR, "str"), (AGI, "agi"), (STA, "sta"), (WIS, "wis")):    # scrolls, blessings
        a[k] = talents.apply(a[k], m, stat)
    v[1] = max(1, talents.apply(c.get("max_hp", 250), m, "max_hp") * 5 // 100)
    v[2], v[3], v[4], v[5] = a[STR], a[AGI], a[STA], a[WIS]
    v[6] = talents.apply(equipment.armor(c), m, "armor")
    lo, hi = 4 + 2 * lvl, 7 + 3 * lvl            # combat.Combat.damage
    w = equipment.weapon(c)
    if w:
        lo, hi = lo + w[0], hi + w[1]
    v[7], v[8], v[9] = lo, hi, int(combat.SWING_S * 1000)
    v[19] = v[35] = talents.apply(a[STR] * 2 if c.get("kind", 1) in (1, 4) else a[AGI] * 2, m, "attack")
    v[23] = m.get("crit", (0, 0))[1]
    v[43] = a[WIS]
    return v


def packet(c):
    return struct.pack(f"<{N}I", *[int(x) & 0xffffffff for x in values(c)])
