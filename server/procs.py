"""Talents that trigger a spell by chance ("Normal attacks have a 25% chance to ...").

A passive talent spell (talents.spells) with an 'Aura' effect 'Trigger Spell' (spell_effect col 7 = 15):
  col 9  chance in %          col 11  the spell it triggers
  col 20 when (bit mask, as seen in the talent texts):
         1 | 4    the hero's normal (melee) attack        2        a melee attack on the hero
         16384    any damage taken by the hero            1 << 28  the hero casts a spell
         1 << 15, 1 << 17, 1 << 19   a spell of the hero hits
  col 12..19 extra conditions (an aura that must be active, a life threshold...): those procs are left
  out for now, as they would trigger too often without the condition; so are the 100% ones on damage
  taken ("when your HP is under 30%...", a threshold we do not find in the data).
For the spell ones the talent spell's family mask (spell_new col 44..60, as for the spell modifiers)
says which spells count; an empty mask means any spell.

What the server does with the triggered spell: 'Damage' to the target (col 9), weapon damage
('DamageByMainhandWeapon', col 9 = % of a normal hit), 'Health by PCT' (col 9 / 100 = % of max life),
then its auras (auras.Auras.apply: damage over time, stun, buffs, shields...).
"""
import random

import talents
from common import log

MELEE_DONE = 1 | 4
MELEE_TAKEN = 2
DAMAGE_TAKEN = 1 << 14
SPELL_CAST = 1 << 28
SPELL_HIT = (1 << 15) | (1 << 17) | (1 << 19)
TEST_CHANCE = None      # tests: a fixed chance in % for every proc


def procs(c):
    """[(when, chance, spell, mask)] of the hero's talents."""
    out = []
    for sp in talents.spells(c):
        if not talents.passive(sp):
            continue
        r = talents.SPELLS[sp]
        for e in r[33:38]:
            e = talents.EFFECTS.get(e)
            if e is None or e[21] != "Aura" or e[7] != 15 or e[11] not in talents.SPELLS:
                continue
            if any(e[12:20]) or not e[20] or e[9] <= 0:
                continue
            if e[20] & (MELEE_TAKEN | DAMAGE_TAKEN) and e[9] >= 100:
                continue    # "when your life is under 30%": the threshold is not in the data we read
            out.append((e[20], e[9], e[11], r[talents.MASK]))
    return out


def roll(chance):
    return random.random() * 100 < (TEST_CHANCE if TEST_CHANCE is not None else chance)


def fire(fight, when, cr=None, spell=None):
    """Something happened (when = MELEE_DONE...): the talents that trigger on it."""
    c = fight.hero
    target = talents.SPELLS.get(spell) if spell else None
    for flags, chance, trig, mask in procs(c):
        if not flags & when:
            continue
        if spell is not None and any(mask) and (target is None
                                                 or not any(a & b for a, b in zip(mask, target[talents.MASK]))):
            continue
        if trig == spell or not roll(chance):
            continue
        cast(fight, trig, cr)


def cast(fight, spell, cr):
    r = talents.SPELLS[spell]
    log(f"GS proc: {r[3]} ({spell})")
    alive = cr is not None and not cr.dead and cr.hp > 0
    for e in r[33:38]:
        e = talents.EFFECTS.get(e)
        if e is None or e[21] != "Immediately" or not isinstance(e[9], int):
            continue
        what = str(e[22])
        if alive and what == "Damage" and e[9] > 0:
            fight.hit(cr, e[9])
        elif alive and what.startswith("DamageBy") and "Weapon" in what and e[9] > 0:
            fight.hit(cr, fight.damage() * e[9] // 100)
        elif what.startswith("Health by PCT") and e[9] > 0:
            fight.heal(fight.max_hp * e[9] // 10000)
        alive = cr is not None and not cr.dead and cr.hp > 0
    fight.auras.apply(spell, cr if alive else None, fight.hero.get("level", 1))
