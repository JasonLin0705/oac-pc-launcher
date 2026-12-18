"""Moving the hero to another place (client 4.2.5).

  S->C 0x4d  u64 hero, u16 map, 3 float position (libGame 0x54d818). On the hero's own map the
             client moves it at once (0x54b230) and answers C->S 0x4e (map loaded) as after a real
             map load; on another map it loads that map first.
Graveyards: map_graveyard.tbl (id, x, height, z, facing, ?, map, ?), same columns as 1.3.
"""
import struct

import characters
import tables
from common import log

GRAVEYARDS = tables.load("map_graveyard")[1]


def nearest_graveyard(map_id, pos):
    rows = [r for r in GRAVEYARDS if r[6] == map_id]
    if not rows:
        return None
    return min(rows, key=lambda r: (r[1] - pos[0]) ** 2 + (r[3] - pos[2]) ** 2)


def go(s, map_id, pos, then=None):
    """Sends the hero to map_id/pos; then() runs when the client reports the place is loaded."""
    c = s.hero
    same = map_id == c.get("map", 1)
    c["map"], c["pos"] = map_id, [float(v) for v in pos]
    characters.update(c["id"], map=map_id, pos=c["pos"])
    s.teleport_then = (same, then)
    log(f"GS teleport to map {map_id} ({pos[0]:.1f}, {pos[1]:.1f}, {pos[2]:.1f})")
    s.send(0x4d, struct.pack("<QH3f", s.hero_guid, map_id, *c["pos"]))


def on_loaded(s):
    """C->S 0x4e after a teleport. True if it was a move on the same map (nothing else to send)."""
    pending = getattr(s, "teleport_then", None)
    if pending is None:
        return False
    s.teleport_then = None
    same, then = pending
    if not same:
        return False if then is None else (then() or False)
    if then is not None:
        then()
    return True
