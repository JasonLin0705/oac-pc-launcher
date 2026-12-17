"""Teletrasporto: NPC "Teleporter" (mappa delle destinazioni), passaggi tra mappe, dungeon.

Tabelle: teleport_spot (id, nome, mappa, x, y, z, orientamento, nascosto), t_bus_route (id, da, a,
prezzo in rame, ?): i collegamenti che la mappa del Teleporter disegna.

Passaggi a piedi e dungeon: zone invisibili (oggetti tipo 102), il server controlla la posizione
dell'eroe (vedi TRIGGERS).

Pacchetti (ricavati da OrderAndChaos.exe):
  flag NPC 0x2000000 (creature_proto col 11, campo +0x6fc della creatura): al clic il client apre
                     la mappa dei teletrasporti (0x1401a03a0)
  C->S 0x15d         u32 punto di partenza, u32 destinazione (clic su una destinazione della mappa)
  S->C 0x15e         u32, u32 destinazione, u32 prezzo (0x1401108e0 -> 0x14019c600): conferma
  C->S 0x15f         u32 partenza, u32 destinazione (Yes nella conferma, 0x1401109e0)
  dialogo NPC         C->S 0x60c u64 npc -> S->C 0x60d u64 npc, u32 menu (String_Menu, creature_proto
                     col 56); opzione con script=N: C->S 0x60e u64 npc, u32 N, u32 2; se il menu ha
                     <teleport=N,topzone,x,y,z,o,moneytype,moneycount> il server teletrasporta
  S->C 0x02d         u64 eroe, u16 mappa, 3 float: sposta l'eroe. Altra mappa: il client la carica
                     e risponde 0x02e. Stessa mappa (0x1400e2b30 -> 0x1400e1380): risponde subito
                     0x02e. In tutti e due i casi il server rimanda eroe (con la nuova posizione),
                     creature e oggetti. (0x159 u64 + 3 float sposta gli altri oggetti, non l'eroe.)
"""
import re
import struct

import objects
import tables
from common import log

SPOTS = {r[0]: r for r in tables.load("teleport_spot")[1]}
MENUS = {r[0]: r[1] for r in tables.load("String_Menu_en")[1]}
ZONE_MAP = {r[0]: r[3] for r in tables.load("zones")[1]}     # zona -> mappa (zones col 3)
_TAG = re.compile(r"teleport=([^]*)")


def menu_teleports(menu):
    """Tag <teleport=N,topzone=Z,x=..,y=..,z=..,o=..,moneytype=..,moneycount=..> del testo di un menu
    NPC (String_Menu): {N: {chiave: valore}}. L'opzione <link_menu=-1,...,script=N> li usa."""
    out = {}
    for m in _TAG.finditer(MENUS.get(menu, "")):
        kv = dict(part.split("=", 1) for part in ("teleport=" + m.group(1)).split(",") if "=" in part)
        try:
            out[int(kv["teleport"])] = {k: float(v) for k, v in kv.items()}
        except (KeyError, ValueError):
            pass
    return out
ROUTES = {}      # punto -> {punto vicino: prezzo} (t_bus_route: solo i collegamenti fra tappe vicine)
for _r in tables.load("t_bus_route")[1]:
    ROUTES.setdefault(_r[1], {})[_r[2]] = _r[3]
    ROUTES.setdefault(_r[2], {})[_r[1]] = _r[3]


def route_price(src, dst):
    """Prezzo del viaggio: la mappa del Teleporter lascia scegliere qualsiasi destinazione, anche
    lontana; si paga la somma delle tappe lungo il percorso più economico (None se non collegati)."""
    import heapq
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


# Passaggi a piedi (oggetti di tipo 102 di staticobject_proto: zone invisibili). Il client non manda
# niente quando l'eroe ci entra: le destinazioni le decideva il server originale e non sono nelle
# tabelle. Ricavate dai nomi: proto dell'oggetto -> punto d'arrivo (teleport_spot).
TRIGGERS = {
    181: 35, 180: 36,            # High Forest "to main city" <-> città "to highforest"
    206: 43, 205: 44,            # Swamp Eye: ingresso dungeon / uscita
    209: 46, 208: 45,            # Knahswahs
    220: 48, 219: 49,            # Eristar Temple (219 anche dal trono)
    284: 53, 285: 54,            # Sailen: The Lower City
    307: 60, 306: 61,            # Sailen: The Palace
    308: 62, 309: 63,            # Sailen Palace: pozzo <-> sentiero
    332: 65, 331: 64,            # Caligula Skygarden: verso il re / via dal re
    350: 77,                     # Eidolon's Horizon -> mappa
    338: 75, 336: 74, 337: 72,   # Eidolon's Horizon: scena 2 -> boss / scena 1
    364: 71, 365: 73,            # Eidolon's Horizon: ritorno alla scena 2
}
TRIGGER_RADIUS = 6.0       # metri (piano x/z); l'eroe si ferma contro il portale a ~4,5 m dal centro
TRIGGER_HEIGHT = 8.0
_TRIGGER_SPAWNS = [(r[2], (r[3], r[4], r[5]), r[1]) for r in objects._SPAWNS if r[1] in TRIGGERS]


def trigger_at(map_id, pos):
    x, y, z = pos
    for m, (tx, ty, tz), proto in _TRIGGER_SPAWNS:
        if m == map_id and (tx - x) ** 2 + (tz - z) ** 2 <= TRIGGER_RADIUS ** 2 and abs(ty - y) <= TRIGGER_HEIGHT:
            return proto
    return None


class Teleport:
    def __init__(self, s):
        self.s = s
        self.armed = False      # un passaggio scatta solo dopo che l'eroe è uscito da tutti

    def on_move(self):
        """Chiamato a ogni posizione dell'eroe (il client la manda ogni 0,5 s mentre cammina)."""
        c = self.s.hero
        proto = trigger_at(c.get("map", 1), tuple(c["pos"]))
        if proto is None:
            self.armed = True
            return
        if not self.armed:
            return
        spot = SPOTS[TRIGGERS[proto]]
        log(f"passaggio {proto} -> {spot[1]} (mappa {spot[2]})")
        self.go(spot[2], spot[3:6], spot[6])

    def on_ask(self, src, dst):
        price = route_price(src, dst)
        log(f"teletrasporto {src} -> {dst}: prezzo {price}")
        if price is None:
            return
        self.s.send(0x15e, struct.pack("<III", src, dst, price))

    def on_confirm(self, src, dst):
        price = route_price(src, dst)
        spot = SPOTS.get(dst)
        c = self.s.hero
        if price is None or spot is None:
            log(f"teletrasporto {src} -> {dst}: percorso inesistente")
            return
        if c.get("money", 0) < price:
            log(f"teletrasporto {src} -> {dst}: soldi insufficienti")
            return
        self.s.give_money(-price)
        self.go(spot[2], spot[3:6], spot[6])
        log(f"teletrasporto a {spot[1]} (mappa {spot[2]}), pagato {price} rame")

    def on_menu_script(self, npc, script):
        """C->S 0x60e: opzione <link_menu=-1,...,script=N> del dialogo di un NPC."""
        cr = self.s.creatures.get(npc)
        if cr is None:
            return
        t = menu_teleports(cr.menu).get(script)
        if t is None:
            log(f"dialogo NPC {cr.entry}: azione {script} non gestita (menu {cr.menu})")
            return
        price = int(t.get("moneycount", 0))
        if self.s.hero.get("money", 0) < price:
            log(f"teletrasporto dal dialogo: soldi insufficienti ({price} rame)")
            return
        if price:
            self.s.give_money(-price)
        map_id = ZONE_MAP.get(int(t.get("topzone", 0)), self.s.hero.get("map", 1))
        log(f"teletrasporto dal dialogo di {cr.entry}: mappa {map_id} {t.get('x')},{t.get('y')},{t.get('z')}, {price} rame")
        self.go(map_id, (t.get("x", 0.0), t.get("y", 0.0), t.get("z", 0.0)), t.get("o", 0.0))

    def go(self, map_id, pos, facing=0.0):
        """Porta l'eroe in pos sulla mappa map_id."""
        c = self.s.hero
        x, y, z = pos
        import dungeon
        map_id = dungeon.target_map(c, map_id)      # Swamp Eye leggendario: mappa 16
        old_map = c.get("map", 1)
        c["map"], c["pos"], c["facing"] = map_id, [x, y, z], facing
        self.armed = False
        # stessa mappa: il client risponde subito 0x02e (0x1400e1380) e il server rimanda eroe e mondo
        for g in list(self.s.creatures):
            self.s.send(0x10c, struct.pack("<Q", g))
        self.s.creatures = {}
        self.s.map_loading = True       # fino a 0x02e le posizioni del client sono quelle vecchie
        self.s.send(0x02d, struct.pack("<QH3f", self.s.hero_guid, map_id, x, y, z))
        self.s.save()
