"""Standalone test (python3 server/tests/test_usable_fun.py, exit 0 on pass) for the "fun" item
handling added to usable.py: fireworks, transformation wands, pet companions, kites.

usable.py reads the game tables (tables.load) at import time, which need the OBB we don't have here,
so we inject minimal fake modules into sys.modules BEFORE importing it. We then test fun_kind()
classification and the apply() fallback, plus two regressions: a known effect (Health) and an
unknown-but-not-fun effect must be unaffected (no item destroyed, no false feedback)."""
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# ---- fixtures: spell_new and spell_effect rows -----------------------------------------------
# effect row: [0]=id ... [7]=col7 (4/14 = attribute buff) ... [9]=base [10]=rand [11]=misc ... [22]=desc
def effect(eid, desc, col7=0, base=0):
    r = [0] * 23
    r[0], r[7], r[9], r[10], r[11], r[22] = eid, col7, base, 0, 0, desc
    return r

# spell row: [0]=id [1]=skillset [3]=name ... [16]=cast [17]=cd ... [31]=dur(ms) [32]=tick ... [33:38]=effect ids
def spell(sid, name, dur, eids):
    r = [0] * 38
    r[0], r[3], r[31] = sid, name, dur
    for i, e in enumerate(eids):
        r[33 + i] = e
    return r

EFFECTS = [
    effect(100, "Firework Red"),
    effect(101, "Transform: Dragon"),
    effect(102, "Summon Pet Cub"),
    effect(103, "Fly Kite"),
    effect(104, "Change Model: Sheep"),
    effect(105, "Some Unknown Effect"),
    effect(106, "Health", base=50),
]
SPELLS = [
    spell(1, "Festive Firework", 0, [100]),
    spell(2, "Dragon Wand", 60000, [101]),
    spell(3, "Cub Whistle", 0, [102]),
    spell(4, "Paper Kite", 0, [103]),
    spell(5, "Morph Potion", 30000, [104]),
    spell(6, "Mystery Thing", 0, [105]),
    spell(7, "Minor Heal", 0, [106]),
]

# ---- fake modules usable.py imports ----------------------------------------------------------
tables = types.ModuleType("tables")
tables.load = lambda name: ([], SPELLS if name == "spell_new" else EFFECTS if name == "spell_effect" else [])
sys.modules["tables"] = tables

items = types.ModuleType("items")
items.ITEMS = {}
items.name = lambda e: "FunItem"
items.C_LEVEL = 16
items.C_CLASS = 1
sys.modules["items"] = items

characters = types.ModuleType("characters")
_updates = []
characters.update = lambda cid, **kw: _updates.append((cid, kw))
sys.modules["characters"] = characters

common = types.ModuleType("common")
common.log = lambda *a, **k: None
sys.modules["common"] = common

chat_msgs = []
chat = types.ModuleType("chat")
chat.system = lambda s, msg: chat_msgs.append(msg)
sys.modules["chat"] = chat

import usable  # noqa: E402

# ---- fakes for apply() -----------------------------------------------------------------------
class FakeAuras:
    def __init__(self):
        self.buffs = {}
        self.started = []
    def start_buff(self, sp, secs):
        self.started.append((sp, round(secs, 3)))

class FakeFight:
    def __init__(self):
        self.dead = False
        self.max_hp = 100
        self.auras = FakeAuras()
        self.healed = 0
    def heal(self, amount):
        self.healed += amount
        return amount

class FakeSession:
    def __init__(self):
        self.hero = {"id": 42, "level": 70, "pos": [0, 0, 0], "buffs": []}
        self.hero_guid = 0xABCD
        self.usable = None

# ---- assertions ------------------------------------------------------------------------------
FAILS = []
def ok(cond, label):
    print(("  ok  " if cond else "  FAIL ") + label)
    if not cond:
        FAILS.append(label)

print("test_fun_kind_classification")
ok(usable.fun_kind(1) == "firework", "firework classified")
ok(usable.fun_kind(2) == "transform", "transform (Transform:) classified")
ok(usable.fun_kind(3) == "pet", "pet (Summon Pet) classified")
ok(usable.fun_kind(4) == "kite", "kite (Fly Kite) classified")
ok(usable.fun_kind(5) == "transform", "transform (Change Model) classified")
ok(usable.fun_kind(6) is None, "unknown effect -> None")
ok(usable.fun_kind(7) is None, "a real Health effect is not 'fun'")

def run_apply(spell_id, dur_item=False):
    chat_msgs.clear()
    _updates.clear()
    s = FakeSession()
    u = usable.Usable(s)
    f = FakeFight()
    it = {"entry": spell_id, "slot": 0, "count": 1}
    res = u.apply(f, spell_id, it, 0)
    return res, s, f

print("test_firework")
res, s, f = run_apply(1)
ok(res == "now", "firework: returns 'now' (item will be consumed)")
ok(any("firework" in m.lower() for m in chat_msgs), "firework: player gets a chat line")

print("test_pet")
res, s, f = run_apply(3)
ok(res == "now", "pet: returns 'now'")
ok(any("companion" in m.lower() for m in chat_msgs), "pet: 'companion appears' feedback")

print("test_kite")
res, s, f = run_apply(4)
ok(res == "now", "kite: returns 'now'")
ok(any("kite" in m.lower() for m in chat_msgs), "kite: feedback")

print("test_transform_starts_timed_aura")
res, s, f = run_apply(2)
ok(res == "now", "transform: returns 'now'")
ok(f.auras.started == [(2, 60.0)], "transform: start_buff(spell, 60s) via the saved-aura path")
ok(any("transform" in m.lower() for m in chat_msgs), "transform: feedback")
ok(_updates and _updates[-1][1].get("buffs"), "transform: buff saved via characters.update")
ok(s.hero["buffs"] and s.hero["buffs"][-1]["spell"] == 2, "transform: buff recorded on the hero")

print("test_transform_change_model")
res, s, f = run_apply(5)
ok(f.auras.started == [(5, 30.0)], "Change Model transform: start_buff(spell, 30s)")

print("test_unknown_is_not_consumed")
res, s, f = run_apply(6)
ok(res is None, "unknown non-fun effect: returns None (not handled, item kept)")
ok(chat_msgs == [], "unknown: no misleading feedback")

print("test_real_effect_unaffected")
res, s, f = run_apply(7)
ok(res == "now", "Health potion still handled")
ok(f.healed == 50, "Health potion healed 50")
ok(not any(k in " ".join(chat_msgs).lower() for k in ("firework", "companion", "kite", "transform")),
   "Health potion did not trigger the fun fallback")

print()
if FAILS:
    print(f"FAIL  {len(FAILS)} failing: {FAILS}")
    sys.exit(1)
print("ALL USABLE-FUN TESTS PASSED")
