"""Cavalcature selvatiche da catturare (trappole: mounts.capture).

Dati del client (creature_spawns):
  col 1 creatura, col 26 percorso (id del server originale: i punti non sono nel client), col 28..33
  tre varianti (creatura, probabilità %): es. 35/35/30 oppure 45/45/10. Le righe senza varianti sono
  le cavalcature speciali (Glimmermoor Rangers' Stag, Buskin Howler Lion, ...).
  Le righe con col 26 = 0 sono le cavalcature ferme delle stalle (Aryurumoka, tutorial): restano
  creature normali.

Regole:
  - per ogni mappa c'è una sola cavalcatura selvatica alla volta, in uno dei suoi punti di spawn;
  - la variante si sceglie con le probabilità della tabella; i punti speciali escono di rado (SPECIAL);
  - rare sono le varianti con probabilità <= RARE_WEIGHT % e i punti speciali: la loro apparizione si
    annuncia in chat a tutti (leggendaria se l'oggetto Legame è arancione, qualità 5);
  - cammina sempre, anche senza nessuno vicino, lungo un giro fisso attorno al suo punto di spawn
    (i percorsi originali non ci sono: PATH_POINTS punti a PATH_RADIUS, sempre gli stessi per punto);
  - se viene catturata (o uccisa) ne compare un'altra dopo RESPAWN secondi; se nessuno la prende,
    dopo LIFETIME secondi se ne va e ne compare un'altra.
"""
import asyncio
import math
import random
import struct
import time

import combat
import loot
import mounts
import tables
import world
from common import log

SPECIAL = 0.05          # probabilità di scegliere un punto speciale (senza varianti)
RARE_WEIGHT = 10        # varianti al 10% (e punti speciali): rare, annunciate in chat
WALK_SPEED = 2.2        # m/s
PAUSE = (3, 10)         # secondi di sosta a ogni punto del giro
PATH_POINTS = 8
PATH_RADIUS = (12.0, 30.0)
LIFETIME = 30 * 60
CLAIM = 5 * 60          # dopo la cattura resta lì da raccogliere per 5 minuti
RESPAWN = 5 * 60
TICK = 1.0
VIEW_RADIUS = 60.0

MAP_NAMES = {r[0]: next((x for x in r if isinstance(x, str)), "") for r in tables.load("map_info")[1]}

# mappa -> righe di creature_spawns delle cavalcature selvatiche
SPAWNS = {}
for _r in world._spawns:
    if _r[1] in mounts.PROTO_SPELL and _r[26]:
        SPAWNS.setdefault(_r[2], []).append(_r)
WILD_IDS = {r[0] for rows in SPAWNS.values() for r in rows}
world.SKIP_SPAWNS |= WILD_IDS      # i punti di spawn non creano più creature ferme: le gestisce questo modulo


def variants(row):
    v = [(row[i], row[i + 1]) for i in (28, 30, 32) if row[i] and row[i + 1]]
    return v or [(row[1], 100)]


def quality(entry):
    spell = mounts.PROTO_SPELL.get(entry)
    item = mounts.BOND_ITEM.get(spell)
    r = loot.ITEMS.get(item)
    return r[5] if r else 0


def name(entry):
    spell = mounts.PROTO_SPELL.get(entry)
    return mounts.SPELLS[spell][3] if spell in mounts.SPELLS else str(entry)


def path(row):
    """Giro chiuso attorno al punto di spawn, sempre uguale per lo stesso punto."""
    rnd = random.Random(row[0])
    x0, y0, z0 = row[3], row[4], row[5]
    start = rnd.uniform(0, 2 * math.pi)
    pts = []
    for i in range(PATH_POINTS):
        a = start + 2 * math.pi * i / PATH_POINTS + rnd.uniform(-0.25, 0.25)
        d = rnd.uniform(*PATH_RADIUS)
        pts.append((x0 + d * math.cos(a), y0, z0 + d * math.sin(a)))
    return [(x0, y0, z0)] + pts


class Wild:
    """La cavalcatura selvatica attiva di una mappa."""

    def __init__(self, row, entry):
        r = list(row)
        r[1] = entry
        self.cr = world.Creature(r)
        self.cr.temp = True             # morta non ricompare da sola (combat.corpse)
        self.cr.wild = True
        self.row = row
        self.path = path(row)
        self.i = 0                       # punto verso cui cammina
        self.src = self.cr.pos
        self.t0 = time.time()
        self.t1 = self.t0 + random.uniform(*PAUSE)   # parte dopo una sosta
        self.seg = 0                     # numero del tratto (per mandarlo una volta a sessione)
        self.sent = {}
        self.born = time.time()

    def dest(self):
        return self.path[self.i]

    def update(self, now):
        """Posizione interpolata; al punto d'arrivo sosta e poi passa al successivo."""
        cr = self.cr
        if cr.hp < cr.max_hp or self.captured:
            return                       # ferita (la gestisce il combattimento) o catturata
        if self.moving:
            dx, dy, dz = (self.dest()[k] - self.src[k] for k in range(3))
            dist = math.sqrt(dx * dx + dz * dz) or 0.001
            f = min(1.0, (now - self.t0) * WALK_SPEED / dist)
            cr.pos = (self.src[0] + dx * f, self.src[1] + dy * f, self.src[2] + dz * f)
            cr.facing = math.atan2(dx, -dz)
            if f >= 1.0:
                self.moving = False
                self.src = cr.pos
                self.t1 = now + random.uniform(*PAUSE)
        elif now >= self.t1:
            self.i = (self.i + 1) % len(self.path)
            self.src, self.t0, self.moving = cr.pos, now, True
            self.seg += 1

    moving = False
    captured = 0


ACTIVE = {}          # mappa -> Wild
NEXT = {}            # mappa -> quando far comparire la prossima
_sessions = lambda: []   # noqa: E731


def creatures_on(map_id):
    w = ACTIVE.get(map_id)
    return [w.cr] if w and not w.cr.dead else []


world.EXTRA.append(creatures_on)


def is_wild(cr):
    return getattr(cr, "wild", False)


def pick(map_id):
    rows = SPAWNS[map_id]
    special = [r for r in rows if not r[28]]
    normal = [r for r in rows if r[28]] or rows
    row = random.choice(special if special and random.random() < SPECIAL else normal)
    v = variants(row)
    i = random.choices(range(len(v)), weights=[w for _, w in v])[0]
    rare = not row[28] or v[i][1] <= RARE_WEIGHT
    return row, v[i][0], rare


def spawn(map_id, want=None):
    row, entry, rare = pick(map_id)
    if want:                     # prove: una cavalcatura precisa (dove può comparire)
        for r in SPAWNS[map_id]:
            for e, wgt in variants(r):
                if e == want:
                    row, entry, rare = r, e, not r[28] or wgt <= RARE_WEIGHT
    w = ACTIVE[map_id] = Wild(row, entry)
    q = quality(entry)
    log(f"cavalcature: su {MAP_NAMES.get(map_id)} ({map_id}) è comparsa {name(entry)} (qualità {q}{', rara' if rare else ''}) "
        f"al punto {row[0]} {tuple(round(x) for x in row[3:6])}")
    if rare:
        text = (f"A rare mount has appeared in {MAP_NAMES.get(map_id, 'the world')}: {name(entry)}!" if q < 5
                else f"A legendary mount has appeared in {MAP_NAMES.get(map_id, 'the world')}: {name(entry)}!")
        import mail
        for s in _sessions():
            if getattr(s, "hero", None):
                mail.notify(s, text)
    return w


def remove(map_id, why):
    """Toglie la cavalcatura attiva da tutti i client e programma la prossima."""
    w = ACTIVE.pop(map_id, None)
    NEXT[map_id] = time.time() + RESPAWN
    if w is None:
        return
    w.cr.dead = True
    for s in _sessions():
        lt = getattr(s, "loot", {})
        if lt.get(w.cr.guid, {}).get("capture"):
            lt.pop(w.cr.guid, None)          # bottino della cattura non raccolto: si perde
        crs = getattr(s, "creatures", None)
        if crs is not None and crs.pop(w.cr.guid, None) is not None and w.cr.guid not in lt:
            s.send(0x10c, struct.pack("<Q", w.cr.guid))
    log(f"cavalcature: {name(w.cr.entry)} su {map_id} {why}; la prossima tra {RESPAWN} s")


def on_captured(cr):
    """Catturata: si ferma dov'è e resta lì da raccogliere (solo chi l'ha catturata ha il bottino)
    per CLAIM secondi, poi sparisce."""
    w = ACTIVE.get(cr.map)
    if w is None or w.cr is not cr:
        return
    w.captured = time.time()
    w.moving = False
    for s in _sessions():
        if cr.guid in getattr(s, "creatures", {}):
            s.send(*combat.move_packet(cr.guid, cr.pos, WALK_SPEED))    # si ferma
            s.send(0x106, combat.status(cr.guid, cr.level, 0, cr.max_hp))   # vita 0: si accascia
            s.send(0x204, struct.pack("<Q", cr.guid))


def on_claimed(cr):
    remove(cr.map, "raccolta")


async def run(get_sessions):
    global _sessions
    _sessions = get_sessions
    for m in SPAWNS:
        spawn(m)
    while True:
        try:
            await asyncio.sleep(TICK)
            now = time.time()
            for m in SPAWNS:
                w = ACTIVE.get(m)
                if w is None:
                    if now >= NEXT.get(m, 0):
                        spawn(m)
                    continue
                if w.cr.dead:
                    ACTIVE.pop(m, None)
                    NEXT[m] = now + RESPAWN
                    log(f"cavalcature: {name(w.cr.entry)} su {m} uccisa; la prossima tra {RESPAWN} s")
                    continue
                if w.captured:
                    if now - w.captured > CLAIM:
                        remove(m, "catturata ma non raccolta in tempo")
                    continue
                if now - w.born > LIFETIME and w.cr.hp >= w.cr.max_hp:
                    remove(m, "se n'è andata")
                    continue
                w.update(now)
                for s in _sessions():
                    if w.cr.guid in getattr(s, "creatures", {}) and w.sent.get(id(s)) != w.seg:
                        w.sent[id(s)] = w.seg
                        if w.moving:
                            s.send(*combat.move_packet(w.cr.guid, w.dest(), WALK_SPEED))
        except Exception as e:  # noqa: BLE001
            log(f"errore cavalcature selvatiche: {e!r}")
