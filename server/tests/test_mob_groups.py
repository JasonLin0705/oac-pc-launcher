"""Monster-pack selection (combat.group_mates): pulling one mob should drag its nearby group-mates
(creature_spawns col 34 -> world.group) and nobody else. Pure logic, no client needed.

Run: python3 server/tests/test_mob_groups.py
"""
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))          # server/ on the path

# combat.py does `import X` for several modules that would load the OBB tables at import time, plus
# `from common import log`. We only exercise the pure group_mates(), so pre-seed empty stubs for all
# of them (combat binds the module objects; it touches their attributes only when fighting runs).
for _name in ["characters", "auras", "equipment", "power", "procs", "spells", "stats", "talents"]:
    sys.modules.setdefault(_name, types.ModuleType(_name))
_common = types.ModuleType("common")
_common.log = lambda *a, **k: None
sys.modules["common"] = _common

os.environ["OAC_MOB_GROUP_RANGE"] = "22"           # fix the link range for the test
import combat                                       # noqa: E402

PASS = FAIL = 0


def check(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ok:", msg)
    else:
        FAIL += 1
        print("  FAIL:", msg)


class Mob:
    def __init__(self, guid, group, pos=(0.0, 0.0, 0.0), map=1, dead=False, friendly=False):
        self.guid = guid
        self.group = group
        self.pos = pos
        self.map = map
        self.dead = dead
        self.friendly = friendly


# A pack of three sharing leader id 100, plus unrelated mobs.
leader = Mob(1, group=100, pos=(0.0, 0.0, 0.0))
mate_near = Mob(2, group=100, pos=(10.0, 0.0, 5.0))        # ~11 units away: in
mate_far = Mob(3, group=100, pos=(40.0, 0.0, 0.0))         # 40 units away: out
solo = Mob(4, group=4, pos=(1.0, 0.0, 1.0))               # its own group: never a mate
other_pack = Mob(5, group=200, pos=(2.0, 0.0, 0.0))       # different pack: out
dead_mate = Mob(6, group=100, pos=(3.0, 0.0, 0.0), dead=True)
friendly_mate = Mob(7, group=100, pos=(3.0, 0.0, 0.0), friendly=True)
off_map = Mob(8, group=100, pos=(1.0, 0.0, 1.0), map=2)

world_creatures = [leader, mate_near, mate_far, solo, other_pack, dead_mate, friendly_mate, off_map]

mates = combat.group_mates(world_creatures, leader)
ids = {m.guid for m in mates}

check(2 in ids, "nearby same-pack mate is pulled")
check(3 not in ids, "far same-pack mate is NOT pulled (out of range)")
check(1 not in ids, "the provoked mob itself is not in its own mate list")
check(4 not in ids, "a solo mob (group == own id) is not pulled")
check(5 not in ids, "a different pack is not pulled")
check(6 not in ids, "a dead mate is not pulled")
check(7 not in ids, "a friendly 'mate' is not pulled")
check(8 not in ids, "a same-pack mate on another map is not pulled")
check(ids == {2}, "exactly one mate pulled for this layout")

# A solo monster has no pack at all.
check(combat.group_mates(world_creatures, solo) == [], "solo monster yields no mates")

# Range is honoured: widen it and the far mate joins.
wide = combat.group_mates(world_creatures, leader, rng=50.0)
check({m.guid for m in wide} == {2, 3}, "widening the range pulls the far mate too")

print(f"\n{'PASS' if FAIL == 0 else 'FAIL'}  {PASS} assertions, {FAIL} failures")
sys.exit(1 if FAIL else 0)
