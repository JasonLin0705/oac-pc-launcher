"""Quest e NPC (client 4.2.5), tabelle quests, creature_quest_starter, creature_quest_finisher.

Pacchetti (libGame 4.2.5; tra parentesi il numero 1.3):
  C->S 0x443 QUEST_STATUS   u64 creatura: il client chiede l'icona sopra la testa (0x500)
  C->S 0x138 (attacco) su un NPC amico: il server apre il dialogo
  S->C 0x455 QUEST_GET_QUEST  finestra di dialogo (0x555ddc -> 0x2f63a4), come 0x50b della 1.3: u64 npc,
        u32 quest, u32, u32, u32 tipo; tipi 4..8: u32 x 3 id testo (il 4 aggiunge un u32 testo);
        poi 24 u32, u32 denaro, 4 liste di oggetti (u32 n + n x (u64, dati oggetto))
  C->S 0x446 QUEST_ACCEPT     u64 npc, u32 quest (pulsante Accept) (0x502)
  S->C 0x456 QUEST_ACCEPT     (0x2f6f8c) u32 quest, u32 posizione nel registro (0-11), voce del registro
        (0x331640, come la 1.3), u32 n, u64 npc, n x (u32, u32) (0x50c)
  S->C 0x455 tipi 9..12 (ricompensa): u32 titolo, u32 testo, u32, poi la stessa coda dell'offerta
  S->C 0x458 QUEST_COMPLETE   (0x2f72e4) u32 quest, u32 n, u64 npc, n x (u32, u32) (0x50e)
  S->C 0x44c QUEST_UPDATE_KILL u32 quest, u32 obiettivo, u32 conteggio (0x332094 -> voce +0x10 + i*4) (0x512)
  S->C 0x454 QUEST_STATUS   u8 n, n x (u64 creatura, u32 stato) (0x555cdc -> vtable+0x318 = 0x2fef5c,
        stato a +0x12c; icone 0x2fe82c): 1/2 livello troppo basso, 4 in corso, 5 disponibile speciale,
        6 verde, 7 normale, 8 rossa; 9 da consegnare speciale, 10 verde, 11 normale, 12 rossa (0x50a)
Le colonne di quests.tbl sono quelle della 1.3 (4 livello minimo, 8 classi, 16 seguente, 122 precedente).
"""
import struct

import characters
import tables

STATUS_NONE, STATUS_LOW_LEVEL, STATUS_INCOMPLETE, STATUS_AVAILABLE, STATUS_FINISHED = 0, 1, 4, 7, 11

C_MIN_LEVEL, C_LEVEL, C_CLASSES, C_NEXT, C_PREV = 4, 5, 8, 16, 122
C_TITLE, C_OFFER, C_OBJECTIVE, C_LOG = 24, 25, 26, 27
C_MONEY = 108
DIALOG_OFFER, DIALOG_REWARD = 7, 11
C_DONE_TEXT = 28
C_XP = 109
C_ZONE = 19
C_OBJ_NAMES = 31
C_ITEMS, C_ITEM_COUNTS = 35, 39
C_KILLS, C_KILL_COUNTS = 43, 63

QUESTS = {r[0]: r for r in tables.load("quests")[1]}
STARTERS, FINISHERS = {}, {}
for _npc, _q in tables.load("creature_quest_starter")[1]:
    if _q in QUESTS:
        STARTERS.setdefault(_npc, []).append(_q)
for _npc, _q in tables.load("creature_quest_finisher")[1]:
    if _q in QUESTS:
        FINISHERS.setdefault(_npc, []).append(_q)
PREREQ = {}
for _q in QUESTS.values():
    if _q[C_NEXT] in QUESTS:
        PREREQ.setdefault(_q[C_NEXT], _q[0])
for _q in QUESTS.values():
    if len(_q) > C_PREV and _q[C_PREV] in QUESTS:
        PREREQ[_q[0]] = _q[C_PREV]


ZONES = {r[0]: r for r in tables.load("quests_zones")[1]}


def objectives(q):
    r = QUESTS[q]
    out = [("kill", r[C_KILLS + i], r[C_KILL_COUNTS + i]) for i in range(4) if r[C_KILLS + i] and r[C_KILL_COUNTS + i]]
    out += [("item", r[C_ITEMS + i], r[C_ITEM_COUNTS + i]) for i in range(4) if r[C_ITEMS + i] and r[C_ITEM_COUNTS + i]]
    return out[:4]


def zone_block(zid):
    """u8 presente + riga di quests_zones (id, mappa, 8 float): icona dell'obiettivo sulla mappa."""
    z = ZONES.get(zid)
    if not zid or z is None:
        return b"\x00"
    return b"\x01" + struct.pack("<II8f", z[0], z[1], *z[2:10])


class Quests:
    def __init__(self, s):
        self.s = s

    @property
    def hero(self):
        return self.s.hero

    def active(self):
        return self.hero.setdefault("quests", {})       # "id" -> [conteggi x 4]

    def done(self):
        return self.hero.setdefault("quests_done", [])

    def complete(self, q):
        counts = self.active().get(str(q))
        if counts is None:
            return False
        return all(counts[i] >= n for i, (_, _, n) in enumerate(objectives(q)))

    def available(self, q):
        """None se non disponibile, altrimenti True/False = livello sufficiente."""
        if q in self.done() or str(q) in self.active():
            return None
        mask = QUESTS[q][C_CLASSES]
        if mask and not mask & (1 << self.hero.get("kind", 1)):
            return None
        p = PREREQ.get(q)
        if p and p not in self.done():
            return None
        return self.hero.get("level", 1) >= QUESTS[q][C_MIN_LEVEL]

    def status(self, entry):
        if any(self.complete(q) for q in FINISHERS.get(entry, [])):
            return STATUS_FINISHED
        avail = [self.available(q) for q in STARTERS.get(entry, [])]
        if True in avail:
            return STATUS_AVAILABLE
        if any(str(q) in self.active() for q in FINISHERS.get(entry, [])):
            return STATUS_INCOMPLETE
        if False in avail:
            return STATUS_LOW_LEVEL
        return STATUS_NONE

    def status_packet(self, crs):
        return struct.pack("<B", len(crs)) + b"".join(struct.pack("<QI", cr.guid, self.status(cr.entry)) for cr in crs)

    def on_status(self, guid):
        cr = getattr(self.s, "creatures", {}).get(guid)
        if cr is not None and (cr.entry in STARTERS or cr.entry in FINISHERS):
            self.s.send(0x454, self.status_packet([cr]), quiet=True)

    def refresh(self):
        npcs = [cr for cr in getattr(self.s, "creatures", {}).values()
                if cr.entry in STARTERS or cr.entry in FINISHERS]
        for i in range(0, len(npcs), 200):
            self.s.send(0x454, self.status_packet(npcs[i:i + 200]))

    def rewards(self, q):
        return bytes(24 * 4) + struct.pack("<I", QUESTS[q][C_MONEY]) + bytes(4 * 4)

    def on_talk(self, cr, log):
        self.s.talk_npc = cr
        for q in FINISHERS.get(cr.entry, []):
            if self.complete(q):
                r = QUESTS[q]
                d = struct.pack("<QIIII", cr.guid, q, r[C_LEVEL], 0, DIALOG_REWARD)
                d += struct.pack("<III", r[C_TITLE], r[C_DONE_TEXT], 0)
                self.s.send(0x455, d + self.rewards(q))
                log(f"GS dialogo: ricompensa quest {q}")
                return
        for q in STARTERS.get(cr.entry, []):
            if self.available(q):
                r = QUESTS[q]
                d = struct.pack("<QIIII", cr.guid, q, r[C_LEVEL], 0, DIALOG_OFFER)
                d += struct.pack("<III", r[C_TITLE], r[C_OBJECTIVE], r[C_OFFER])
                self.s.send(0x455, d + self.rewards(q))
                log(f"GS dialogo: offerta quest {q}")
                return
        log(f"GS dialogo: nessuna quest per l'NPC {cr.entry}")

    # --- registro ------------------------------------------------------------------------------
    def entry(self, q):
        r = QUESTS[q]
        counts = self.active().get(str(q), [0, 0, 0, 0])
        d = struct.pack("<IIBIIB", r[C_LEVEL], 0, 0, 0, 0, 0)
        d += struct.pack("<III", r[C_TITLE], r[C_OBJECTIVE], r[C_LOG])
        objs = objectives(q)
        for i in range(4):
            if i >= len(objs):
                d += bytes(13 * 4)
                continue
            k, e, n = objs[i]
            name = r[C_OBJ_NAMES + i]
            if k == "kill":
                d += struct.pack("<6I", counts[i], 0, 0, 0, 0, 0) + struct.pack("<4I", e, 0, 0, 0)
                d += struct.pack("<III", 0, n, name)
            else:
                d += struct.pack("<6I", 0, 0, counts[i], e, n, 0) + bytes(16) + struct.pack("<III", 0, 0, name)
        d += struct.pack("<I", 0) + bytes(4 * 4)
        return d + b"".join(zone_block(r[C_ZONE + i]) for i in range(5))

    def slot(self, q):
        slots = self.hero.setdefault("quest_slots", {})
        for k in [k for k in slots if k not in self.active()]:
            del slots[k]
        if str(q) not in slots:
            free = [i for i in range(12) if i not in set(slots.values())]
            if not free:
                return None
            slots[str(q)] = free[0]
        return slots[str(q)]

    def hero_block(self):
        qs = [(int(q), self.slot(q)) for q in self.active()]
        qs = [(q, i) for q, i in qs if i is not None]
        return struct.pack("<I", len(qs)) + b"".join(struct.pack("<II", q, i) + self.entry(q) for q, i in qs)

    def save(self):
        characters.update(self.hero["id"], quests=self.active(), quests_done=self.done(),
                          quest_slots=self.hero.get("quest_slots", {}))

    def on_accept(self, npc, q, log):
        if q not in QUESTS or not self.available(q):
            log(f"GS quest {q} non accettabile")
            return
        self.active()[str(q)] = [0, 0, 0, 0]
        i = self.slot(q)
        if i is None:
            del self.active()[str(q)]
            log(f"GS quest {q}: registro pieno")
            return
        self.s.send(0x456, struct.pack("<II", q, i) + self.entry(q) + struct.pack("<IQ", 0, npc))
        self.save()
        self.refresh()
        log(f"GS quest {q} accettata")

    def on_finish(self, npc, q, log, give_xp=None):
        if not self.complete(q):
            log(f"GS quest {q} non completa")
            return
        del self.active()[str(q)]
        self.hero.get("quest_slots", {}).pop(str(q), None)
        self.done().append(q)
        self.s.send(0x458, struct.pack("<IIQ", q, 0, npc))
        self.save()
        log(f"GS quest {q} completata")
        import currency
        currency.on_quest_done(self.s)
        if give_xp and QUESTS[q][C_XP]:
            give_xp(QUESTS[q][C_XP])
        self.refresh()


def hero_block(c):
    """Registro delle quest nei dati dell'eroe (0x94): u32 n, n x (u32 quest, u32 posizione, voce)."""
    class _S:
        hero = c
    return Quests(_S()).hero_block()


def on_kill(s, entry, log):
    """Una creatura uccisa conta per gli obiettivi "uccidi" delle quest attive."""
    if getattr(s, "quests", None) is None:
        s.quests = Quests(s)
    qs = s.quests
    changed = False
    for q, counts in qs.active().items():
        if int(q) not in QUESTS:
            continue
        for i, (k, e, n) in enumerate(objectives(int(q))):
            if k == "kill" and e == entry and counts[i] < n:
                counts[i] += 1
                s.send(0x44c, struct.pack("<III", int(q), i, counts[i]))
                log(f"GS quest {q}: obiettivo {i} {counts[i]}/{n}")
                changed = True
    if changed:
        qs.save()
        qs.refresh()
