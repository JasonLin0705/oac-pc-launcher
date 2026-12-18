"""Currencies other than money (client 4.2.5).

Hero Emblems: hero field 80 (seen in the "You are dead!" window with OAC_TEST_FIELDS; 1.3: 72).
Runes (the diamond) come from the web service's credit, not from a hero field.

How emblems are earned (the game sold them: our rule for playing alone, as in the 1.3 server):
  EMBLEMS_PER_QUEST for each quest done, EMBLEM_DROP_CHANCE of finding 1 on each monster killed.
They pay for reviving where the hero died (death window) and the last bag steps (storage.py).
"""
import random

import characters
import combat
from common import log

COPPER, EMBLEMS = 0, 8
FIELDS = {EMBLEMS: 80}
NAMES = {0: "copper", 8: "Hero Emblems"}
EMBLEMS_PER_QUEST = 2
EMBLEM_DROP_CHANCE = 0.05


def name(cur):
    return NAMES.get(cur, f"currency {cur}")


def get(c, cur):
    if cur == COPPER:
        return c.get("money", 0)
    return c.get("currency", {}).get(str(cur), 0)


def hero_fields(c):
    return {f: get(c, cur) for cur, f in FIELDS.items()}


def give(s, cur, amount, why=""):
    """Adds (or takes, if negative) a currency and updates the client."""
    if cur == COPPER:
        import loot
        loot.give_money(s, amount)
        return
    if cur not in FIELDS:
        log(f"GS {name(cur)}: the client has no field for it")
        return
    c = s.hero
    bal = c.setdefault("currency", {})
    bal[str(cur)] = bal.get(str(cur), 0) + amount
    s.send(0x9e, combat.value_update(s.hero_guid, {FIELDS[cur]: bal[str(cur)]}))
    characters.update(c["id"], currency=bal)
    log(f"GS {name(cur)} {amount:+d}{' (' + why + ')' if why else ''}: now {bal[str(cur)]}")


def on_quest_done(s):
    if EMBLEMS_PER_QUEST:
        give(s, EMBLEMS, EMBLEMS_PER_QUEST, "quest done")


def on_kill(s):
    if random.random() < EMBLEM_DROP_CHANCE:
        give(s, EMBLEMS, 1, "found on the monster")
