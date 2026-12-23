#!/usr/bin/env python3
"""Standalone regression test for the wild-mount CAPTURE experience.

Covers mounts.capture() (feedback, pity bonus, guards, escape/catch dispatch) and
wildmounts.Wild.startle()/update() (a missed trap makes the mount bolt away, then calm down).

mounts.py and wildmounts.py load tables from the OBB at import, so every heavy dependency is
stubbed via sys.modules BEFORE import; the mount/spell/item fixtures are injected afterwards.
Run: python3 tests/test_capture.py   (from server/)
"""
import os
import random
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))   # server/ on the path

# ---- stub the heavy deps the modules pull in at import time --------------------------------------
def _stub(name, **attrs):
    m = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(m, k, v)
    sys.modules[name] = m
    return m

_stub("tables", load=lambda _name: ([], []))          # every table empty; fixtures injected later
_stub("characters", update=lambda *a, **k: None)
_stub("common", log=lambda *a, **k: None)


class _Creature:                                       # minimal stand-in for world.Creature
    def __init__(self, r):
        self.entry, self.map = r[1], r[2]
        self.pos = (float(r[3]), float(r[4]), float(r[5]))
        self.facing = 0.0
        self.hp = self.max_hp = 100
        self.dead = False
        self.guid = (0x40a << 32) | r[0]


_stub("world", _spawns=[], SKIP_SPAWNS=set(), EXTRA=[], Creature=_Creature)
_stub("chat", ONLINE={}, system=lambda s, msg: s.sent_chat.append(msg))

import mounts  # noqa: E402

# mount/spell/item fixtures: entry 1001 is a "Wild Stag", bond item 7001 teaches spell 500
STAG, SPELL, BOND = 1001, 500, 7001
mounts.PROTO_SPELL = {STAG: SPELL}
mounts.SPELLS = {SPELL: [SPELL, 101, 0, "Wild Stag"] + [0] * 40}
mounts.BOND_ITEM = {SPELL: BOND}
mounts.ITEMS = {BOND: [BOND] + [0] * 60}


# ---- test harness --------------------------------------------------------------------------------
PASS = FAIL = 0


def ok(cond, label):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}")


class Sess:
    def __init__(self, bag_full=False):
        self.hero = {"id": 1, "pos": [100.0, 0.0, 100.0]}
        self.creatures = {}
        self.sent = []
        self.sent_chat = []
        self.bag_full = bag_full
        self._slot = 21


class Cr:
    def __init__(self, entry=STAG, pos=(100.0, 0.0, 100.0), dead=False, mp=1):
        self.entry, self.pos, self.dead, self.map, self.captured = entry, pos, dead, mp, False


def fresh(bag_full=False, cr=None):
    """A session with one wild mount nearby, plus spy fakes for items/wildmounts."""
    s = Sess(bag_full)
    cr = cr or Cr()
    guid = 0x12345
    s.creatures[guid] = cr
    gave, escapes, captured = [], [], []

    items = _stub("items",
                  free_slot=lambda hero: (None if s.bag_full else 21),
                  give=lambda sess, entry, count=1: (gave.append((entry, count)), True)[1])
    wild = _stub("wildmounts",
                 on_escape=lambda c, hero_pos: escapes.append((c, tuple(hero_pos))),
                 on_captured=lambda c: captured.append(c))
    return s, cr, guid, gave, escapes, captured


# ---- capture() tests -----------------------------------------------------------------------------
def test_caught_on_success():
    s, cr, guid, gave, escapes, captured = fresh()
    os.environ["OAC_TEST_CAPTURE"] = "100"          # forced certainty, pity disabled
    out = mounts.capture(s, guid, 0)
    ok(out is True, "success: returns True")
    ok(gave == [(BOND, 1)], "success: bond item given to the bag")
    ok(captured == [cr], "success: wildmounts.on_captured(cr) called")
    ok(any("caught" in m.lower() for m in s.sent_chat), "success: 'you caught' feedback sent")


def test_escape_gives_feedback_and_flees():
    s, cr, guid, gave, escapes, captured = fresh()
    os.environ["OAC_TEST_CAPTURE"] = "0"            # forced miss
    out = mounts.capture(s, guid, 0)
    ok(out is True, "miss: returns True (trap consumed)")
    ok(gave == [], "miss: no bond given")
    ok(len(escapes) == 1 and escapes[0][0] is cr, "miss: wildmounts.on_escape(cr) called -> bolts")
    ok(escapes[0][1] == (100.0, 0.0, 100.0), "miss: on_escape gets the hero position")
    ok(getattr(cr, "trap_tries", 0) == 1, "miss: trap_tries incremented")
    ok(bool(s.sent_chat), "miss: the player is told the mount broke free")


def test_pity_eventually_lands_it():
    """With a fixed roll of 30 and a base chance of 0, no-pity would NEVER catch; the pity bonus
    (+8%/fail, capped at +PITY_MAX) must push the effective chance past 30 after a few misses.
    The roll is kept under base+PITY_MAX so the pity ceiling can't lock it out."""
    s, cr, guid, gave, escapes, captured = fresh()
    os.environ.pop("OAC_TEST_CAPTURE", None)        # natural chance -> pity active
    saved = random.randint
    random.randint = lambda a, b: 30
    try:
        tries = 0
        while gave == [] and tries < 20:
            mounts.capture(s, guid, 0)
            tries += 1
    finally:
        random.randint = saved
    ok(gave == [(BOND, 1)], "pity: the mount is eventually caught")
    ok(2 < tries <= 8, f"pity: caught after escalating misses (took {tries}, base 0% + 8%/try)")


def test_too_far_keeps_trap():
    far = Cr(pos=(400.0, 0.0, 400.0))
    s, cr, guid, gave, escapes, captured = fresh(cr=far)
    os.environ["OAC_TEST_CAPTURE"] = "100"
    out = mounts.capture(s, guid, 0)
    ok(out is False, "too far: returns False (trap NOT consumed)")
    ok(gave == [] and not escapes, "too far: nothing happens to the mount")
    ok(any("far" in m.lower() for m in s.sent_chat), "too far: 'too far' feedback sent")


def test_bag_full_keeps_trap():
    s, cr, guid, gave, escapes, captured = fresh(bag_full=True)
    os.environ["OAC_TEST_CAPTURE"] = "100"
    out = mounts.capture(s, guid, 0)
    ok(out is False, "bag full: returns False (trap NOT consumed)")
    ok(gave == [], "bag full: no bond given")
    ok(any("bag" in m.lower() for m in s.sent_chat), "bag full: 'bag full' feedback sent")


def test_non_mount_target():
    s, cr, guid, gave, escapes, captured = fresh(cr=Cr(entry=99999))  # not in PROTO_SPELL
    os.environ["OAC_TEST_CAPTURE"] = "100"
    out = mounts.capture(s, guid, 0)
    ok(out is False, "non-mount: returns False")
    ok(bool(s.sent_chat), "non-mount: feedback sent")


# ---- Wild.startle()/update() tests ---------------------------------------------------------------
def test_startle_runs_away_then_calms():
    # import the REAL wildmounts now (deps are stubbed above)
    sys.modules.pop("wildmounts", None)
    import wildmounts  # noqa: E402
    row = [7, STAG, 1, 100.0, 0.0, 100.0] + [0] * 40
    w = wildmounts.Wild(row, STAG)
    w.cr.pos = (100.0, 0.0, 100.0)
    hero = (90.0, 0.0, 100.0)           # hero is to the -x side
    w.startle(hero, now=1000.0)
    ok(w.fleeing(), "startle: the mount is now fleeing")
    dest = w._flee_dest
    ok(dest[0] > w.cr.pos[0], "startle: flee destination points AWAY from the hero (+x)")
    ok(w.speed() == wildmounts.FLEE_SPEED, "startle: runs at FLEE_SPEED while fleeing")
    # once the sprint times out, update() clears the flee and it calms down
    w.update(now=1000.0 + wildmounts.FLEE_TIME + 1.0)
    ok(not w.fleeing(), "update: flee state cleared after FLEE_TIME (calms down)")
    ok(w.speed() == wildmounts.WALK_SPEED, "update: back to its normal walking speed")


def main():
    for fn in (test_caught_on_success, test_escape_gives_feedback_and_flees,
               test_pity_eventually_lands_it, test_too_far_keeps_trap, test_bag_full_keeps_trap,
               test_non_mount_target, test_startle_runs_away_then_calms):
        print(fn.__name__)
        fn()
    os.environ.pop("OAC_TEST_CAPTURE", None)
    print(f"\n{'PASS' if not FAIL else 'FAIL'}  {PASS} assertions, {FAIL} failures")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
