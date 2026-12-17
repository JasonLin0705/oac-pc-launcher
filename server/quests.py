"""Quest e NPC (client 4.2.5), tabelle quests, creature_quest_starter, creature_quest_finisher.

Pacchetti (libGame 4.2.5; tra parentesi il numero 1.3):
  C->S 0x443 QUEST_STATUS   u64 creatura: il client chiede l'icona sopra la testa (0x500)
  C->S 0x138 (attacco) su un NPC amico: il server apre il dialogo
  S->C 0x455 QUEST_GET_QUEST  finestra di dialogo (0x555ddc -> 0x2f63a4), come 0x50b della 1.3: u64 npc,
        u32 quest, u32, u32, u32 tipo; tipi 4..8: u32 x 3 id testo (il 4 aggiunge un u32 testo);
        poi 24 u32, u32 denaro, 4 liste di oggetti (u32 n + n x (u64, dati oggetto))
  S->C 0x454 QUEST_STATUS   u8 n, n x (u64 creatura, u32 stato) (0x555cdc -> vtable+0x318 = 0x2fef5c,
        stato a +0x12c; icone 0x2fe82c): 1/2 livello troppo basso, 4 in corso, 5 disponibile speciale,
        6 verde, 7 normale, 8 rossa; 9 da consegnare speciale, 10 verde, 11 normale, 12 rossa (0x50a)
Le colonne di quests.tbl sono quelle della 1.3 (4 livello minimo, 8 classi, 16 seguente, 122 precedente).
"""
import struct

import tables

STATUS_NONE, STATUS_LOW_LEVEL, STATUS_INCOMPLETE, STATUS_AVAILABLE, STATUS_FINISHED = 0, 1, 4, 7, 11

C_MIN_LEVEL, C_LEVEL, C_CLASSES, C_NEXT, C_PREV = 4, 5, 8, 16, 122
C_TITLE, C_OFFER, C_OBJECTIVE, C_LOG = 24, 25, 26, 27
C_MONEY = 108
DIALOG_OFFER = 7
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


def objectives(q):
    r = QUESTS[q]
    out = [("kill", r[C_KILLS + i], r[C_KILL_COUNTS + i]) for i in range(4) if r[C_KILLS + i] and r[C_KILL_COUNTS + i]]
    out += [("item", r[C_ITEMS + i], r[C_ITEM_COUNTS + i]) for i in range(4) if r[C_ITEMS + i] and r[C_ITEM_COUNTS + i]]
    return out[:4]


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
        for q in STARTERS.get(cr.entry, []):
            if self.available(q):
                r = QUESTS[q]
                d = struct.pack("<QIIII", cr.guid, q, r[C_LEVEL], 0, DIALOG_OFFER)
                d += struct.pack("<III", r[C_TITLE], r[C_OBJECTIVE], r[C_OFFER])
                self.s.send(0x455, d + self.rewards(q))
                log(f"GS dialogo: offerta quest {q}")
                return
        log(f"GS dialogo: nessuna quest per l'NPC {cr.entry}")
