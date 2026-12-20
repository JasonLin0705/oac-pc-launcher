"""Talents that trigger a spell by chance ("Normal attacks have a 25% chance to ...").

A passive talent spell (talents.spells) with an 'Aura' effect 'Trigger Spell' (spell_effect col 7 = 15):
  col 9  chance in %          col 11  the spell it triggers
  col 20 when (bit mask, as seen in the talent texts):
         1 | 4    the hero's normal (melee) attack        2        a melee attack on the hero
         16384    any damage taken by the hero            1 << 28  the hero casts a spell
         1 << 15, 1 << 17, 1 << 19   a spell of the hero hits
  col 12..19 extra conditions (an aura that must be active...): those procs are left out for now.
Conditions of the triggered spell (spell_new): col 71/72 = 1 target life below col 72 %, 3 the hero's
life below col 72 % (e.g. Indomitability: under 31%), other kinds (2, 4 aura states) are not done:
the spell does not trigger; col 17 = its cooldown in ms (Indomitability: once every 2 minutes).
An 'Immediately' 'Trigger Spell' effect of the triggered spell (col 9 chance, col 11 spell) chains
to the next one (Impenetrable Atmosphere -> its Trigger -> its Heal). The 100% procs on damage taken
with no condition and no cooldown along the chain (the threshold is somewhere we do not read) are
left out: they would trigger on every hit.
For the spell ones the talent spell's family mask (spell_new col 44..60, as for the spell modifiers)
says which spells count; an empty mask means any spell.

What the server does with the triggered spell: 'Damage' to the target (col 9), weapon damage
('DamageByMainhandWeapon', col 9 = % of a normal hit), 'Health by PCT' (col 9 / 100 = % of max life),
then its auras (auras.Auras.apply: damage over time, stun, buffs, shields...).
"""
import random
import time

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
            if e[20] & (MELEE_TAKEN | DAMAGE_TAKEN) and e[9] >= 100 and not guarded(e[11]):
                continue    # "when your life is under 25%": the threshold is not in the data we read
            out.append((e[20], e[9], e[11], r[talents.MASK]))
    return out


def chained(spell):
    """[(chance, spell)] the spell triggers right away."""
    r = talents.SPELLS.get(spell)
    out = []
    for e in (r[33:38] if r else []):
        e = talents.EFFECTS.get(e)
        if e is not None and e[21] == "Immediately" and e[7] == 9 and e[11] in talents.SPELLS:
            out.append((e[9], e[11]))
    return out


def guarded(spell, depth=0):
    """A life condition or a cooldown somewhere along the chain."""
    r = talents.SPELLS.get(spell)
    if r is None or depth > 3:
        return False
    if r[71] or r[17] >= 1000:
        return True
    return any(guarded(sp, depth + 1) for _, sp in chained(spell))


def pct(unit_hp, unit_max):
    return 100 * unit_hp / max(1, unit_max)


def allowed(fight, spell, cr):
    """The triggered spell's own condition (col 71/72) and cooldown (col 17)."""
    r = talents.SPELLS[spell]
    kind, value = r[71], r[72]
    if kind == 1 and (cr is None or pct(cr.hp, cr.max_hp) >= value):
        return False
    if kind == 3 and pct(fight.hp, fight.max_hp) >= value:
        return False
    if kind not in (0, 1, 3):
        return False
    ready = getattr(fight, "proc_ready", None)
    if ready is None:
        ready = fight.proc_ready = {}
    now = time.monotonic()
    if ready.get(spell, 0) > now:
        return False
    if r[17]:
        ready[spell] = now + r[17] / 1000
    return True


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


def cast(fight, spell, cr, depth=0):
    r = talents.SPELLS[spell]
    if depth > 3 or not allowed(fight, spell, cr):
        return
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
        elif e[7] == 9 and e[11] in talents.SPELLS and roll(e[9]):
            cast(fight, e[11], cr if alive else None, depth + 1)
        alive = cr is not None and not cr.dead and cr.hp > 0
    fight.auras.apply(spell, cr if alive else None, fight.hero.get("level", 1))
