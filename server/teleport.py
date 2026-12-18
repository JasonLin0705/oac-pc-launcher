"""Moving the hero to another place (client 4.2.5).

  S->C 0x4d  u64 hero, u16 map, 3 float position (libGame 0x54d818). On the hero's own map the
             client moves it at once (0x54b230) and answers C->S 0x4e (map loaded) as after a real
             map load; on another map it loads that map first.
Graveyards: map_graveyard.tbl (id, x, height, z, facing, ?, map, ?), same columns as 1.3.

Teleporter NPCs (creature flag 0x2000000 at +0x658: the client opens the travel map itself,
libGame 0x2d39f8). Same flow as 1.3 0x15d..0x15f:
  C->S 0x22f (0x59846c)  u32 start, u32 destination: tap on a destination of the map
  S->C 0x230 (0x554f60)  u32 start, u32 destination, u32 price: the confirmation
  C->S 0x231 (0x598618)  u32 start, u32 destination: Yes
Tables teleport_spot (id, name, map, x, y, z, facing, hidden) and t_bus_route (id, from, to, copper
price, ...): the price is the cheapest sum of hops.
"""
import heapq
import re
import struct

import characters
import tables
from common import log

GRAVEYARDS = tables.load("map_graveyard")[1]
SPOTS = {r[0]: r for r in tables.load("teleport_spot")[1]}
ROUTES = {}
for _r in tables.load("t_bus_route")[1]:
    ROUTES.setdefault(_r[1], {})[_r[2]] = _r[3]
    ROUTES.setdefault(_r[2], {})[_r[1]] = _r[3]


def route_price(src, dst):
    best, todo = {src: 0}, [(0, src)]
    while todo:
        cost, here = heapq.heappop(todo)
        if here == dst:
            return cost
        if cost > best[here]:
            continue
        for nxt, p in ROUTES.get(here, {}).items():
            if cost + p < best.get(nxt, float("inf")):
                best[nxt] = cost + p
                heapq.heappush(todo, (cost + p, nxt))
    return None


def on_ask(s, src, dst):
    price = route_price(src, dst)
    log(f"GS travel {src} -> {dst}: price {price}")
    if price is not None and dst in SPOTS:
        s.send(0x230, struct.pack("<III", src, dst, price))


def on_confirm(s, src, dst):
    import loot
    price, spot = route_price(src, dst), SPOTS.get(dst)
    if price is None or spot is None:
        log(f"GS travel {src} -> {dst}: no route")
        return
    if loot.money(s.hero) < price:
        log(f"GS travel {src} -> {dst}: needs {price} copper")
        return
    loot.give_money(s, -price)
    log(f"GS travel to {spot[1]} (map {spot[2]}) for {price} copper")
    go(s, spot[2], spot[3:6])


def nearest_graveyard(map_id, pos):
    rows = [r for r in GRAVEYARDS if r[6] == map_id]
    if not rows:
        return None
    return min(rows, key=lambda r: (r[1] - pos[0]) ** 2 + (r[3] - pos[2]) ** 2)


def go(s, map_id, pos, then=None):
    """Sends the hero to map_id/pos; then() runs when the client reports the place is loaded."""
    import dungeon
    map_id, pos = dungeon.entry(s.hero, map_id, pos)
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


# --- NPC dialog menus (String_Menu): teleports offered as menu options --------------------------
# C->S 0x516 u64 npc (the speech-bubble button next to the target) -> S->C 0x517 u64 npc, u32 menu
# (creature_proto col 56; handler 0x55eca8 opens UImgr+0x338). An option <link_menu=-1,...,script=N>
# sends C->S 0x518 u64 npc, u32 N, u32; a <teleport=N,topzone,x,y,z,o,moneytype,moneycount> tag of
# the same menu says where it goes (1.3 0x60c / 0x60d / 0x60e).
PROTO = {r[0]: r for r in tables.load("creature_proto")[1]}
MENUS = {r[0]: r[1] for r in tables.load("String_Menu_en")[1]}
CHAT_MENU = {r[0]: r[1] for r in tables.load("chat_menu")[1]}   # 4.2.5: proto menu -> String_Menu id
_GO_TO = re.compile(r"take you (?:to|back to) (?:the )?(?:town of |village of |city of )?([A-Z][\w']+)")
ZONE_MAP = {r[0]: r[3] for r in tables.load("zones")[1]}
_TAG = re.compile("\x12teleport=([^\x13]*)")


def menu_of(entry):
    p = PROTO.get(entry)
    return p[56] if p and isinstance(p[56], int) else 0


def menu_text(menu):
    """In 4.2.5 the proto's menu id goes through chat_menu (col 1) to String_Menu."""
    return MENUS.get(CHAT_MENU.get(menu, menu), "")


def spot_named_in(text, map_id):
    """Dialog teleporters of 4.2.5 have no <teleport> tag: "I can take you to the town of Silence"
    -> the teleport_spot whose name has the same root ("HF-Silent town")."""
    m = _GO_TO.search(text)
    if not m:
        return None
    root = m.group(1).lower()[:5]
    found = [r for r in SPOTS.values() if root in r[1].lower() and not r[7]]
    found.sort(key=lambda r: r[2] != map_id)
    return found[0] if found else None


def menu_teleports(menu):
    out = {}
    for m in _TAG.finditer(menu_text(menu)):
        kv = dict(part.split("=", 1) for part in ("teleport=" + m.group(1)).split(",") if "=" in part)
        try:
            out[int(kv["teleport"])] = {k: float(v) for k, v in kv.items()}
        except (KeyError, ValueError):
            pass
    return out


def on_talk(s, cr):
    menu = menu_of(cr.entry)
    log(f"GS NPC {cr.entry} talk: menu {menu}: {menu_text(menu)[:60]!r}")
    # the client looks the id up in String_Menu directly (0x4619d4 -> 0x81ce24)
    s.send(0x517, struct.pack("<QI", cr.guid, CHAT_MENU.get(menu, menu)))


def on_menu_script(s, cr, script):
    import loot
    menu = menu_of(cr.entry)
    t = menu_teleports(menu).get(script)
    if t is None:
        spot = spot_named_in(menu_text(menu), s.hero.get("map", 1)) if script == 1 else None
        if spot is None:
            log(f"GS NPC {cr.entry}: action {script} not handled")
            return
        log(f"GS NPC {cr.entry}: travel to {spot[1]}")
        go(s, spot[2], spot[3:6])
        return
    price = int(t.get("moneycount", 0))
    if loot.money(s.hero) < price:
        log(f"GS teleport from dialog: needs {price} copper")
        return
    if price:
        loot.give_money(s, -price)
    map_id = ZONE_MAP.get(int(t.get("topzone", 0)), s.hero.get("map", 1))
    go(s, map_id, (t.get("x", 0.0), t.get("y", 0.0), t.get("z", 0.0)))
