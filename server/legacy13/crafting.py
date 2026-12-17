"""Sintesi (mestieri: Garment, Leather, Foundry).

Come funziona nel gioco:
  - Mestiere: "Handbook: Primary Garment" (e Leather, Foundry; venduti dai mercanti, items col 58 =
    "Learn ..."): insegna l'abilità del mestiere (skillset 24 sarto, 25 conciatore, 23 fabbro; gradi
    Primary -> Intermediate -> Advanced -> Professional -> Master, ognuno richiede il precedente,
    items col 19) e la prima ricetta. Le altre ricette: "Handbook: <oggetto>" (col 19 = mestiere).
  - Finestra Spells, scheda del mestiere: elenco delle ricette, "You need" con i materiali (il
    client li conta da solo), pulsante Produce.

spell_creation.tbl (id = abilità della ricetta, spell_new col 16 = tempo di lancio):
  col 1..22   11 coppie (materiale, quantità)
  col 23..25  oggetto prodotto, quantità, probabilità su 10000 (+ col 26..34: altri prodotti)
  col 41      mestiere (1 sarto, 2 conciatore, 3 fabbro), col 42 ?, col 43 manuale che la insegna

Pacchetti:
  C->S 0x243 u32 ricetta, u64 0        Produce: il client apre da solo la barra "Producing..."
  S->C 0x246 SPELL_START               fa avanzare la barra per il tempo di lancio
  S->C 0x247 SPELL_GO                  fine: la barra si chiude
  S->C 0x24d CAST_FAILED               annullata (X della barra -> C->S 0x244, o l'eroe si muove)
"""
import asyncio
import random
import struct

import loot
import tables
from common import log

SPELLS = {r[0]: r for r in tables.load("spell_new")[1]}
RECIPES = {}
CREATION = {}
for _r in tables.load("spell_creation")[1]:
    CREATION[_r[0]] = _r
    reag = [(_r[i], _r[i + 1]) for i in range(1, 23, 2) if _r[i] and _r[i + 1]]
    prod = [(_r[i], _r[i + 1], _r[i + 2]) for i in range(23, 35, 3) if _r[i] in loot.ITEMS]
    if prod:
        RECIPES[_r[0]] = (reag, prod)


# gradi dei mestieri (abilità insegnate dai manuali), nell'ordine Primary..Master
TIERS = {1: [1392, 1420, 1452, 1453, 1454],   # sarto (Garment)
         2: [1393, 1448, 1449, 1450, 1451],   # conciatore (Leather)
         3: [1394, 1429, 1455, 1456, 1457]}   # fabbro (Foundry)
PROF_OF = {sp: p for p, l in TIERS.items() for sp in l}
# campi dell'eroe letti dalla scheda del mestiere ("Rank: <grado> / <punti>"): il client mostra
# una sola scheda (il primo mestiere conosciuto)
F_POINTS = 63   # punti x10 (il client divide per 10)
F_RANK = 64     # 0 Primary, 1 Intermediate, 2 Advanced, 3 Professional, 4 Master


def profession(known):
    """(mestiere, grado) del mestiere mostrato, o (None, 0)."""
    for sp in known:
        if sp in PROF_OF:
            p = PROF_OF[sp]
            return p, max(i for i, x in enumerate(TIERS[p]) if x in known)
    return None, 0


def fields(c, known):
    p, rank = profession(known)
    if p is None:
        return {}
    return {F_POINTS: c.get("craft_points", {}).get(str(p), 0), F_RANK: rank}


class Crafting:
    def __init__(self, s):
        self.s = s
        self.task = None
        self.spell = None
        self.pos = None

    def bag_count(self, entry):
        c = self.s.hero
        return sum(it["count"] for it in c.get("bag", [])
                   if it["entry"] == entry and it["slot"] in loot.bag_range(c))

    def on_cast(self, spell):
        """True se l'abilità è una ricetta (gestita qui)."""
        if spell not in RECIPES:
            return False
        name = SPELLS[spell][3]
        if spell not in self.s.known_spells():
            log(f"sintesi {name}: ricetta non conosciuta")
            return True
        if self.task and not self.task.done():
            return True
        reag, prod = RECIPES[spell]
        missing = [(e, n) for e, n in reag if self.bag_count(e) < n]
        if missing:
            log(f"sintesi {name}: mancano " + ", ".join(f"{loot.name(e)} x{n}" for e, n in missing))
            self.fail(spell)
            return True
        ms = SPELLS[spell][16] or 1000
        self.s.send(0x246, struct.pack("<QIII", self.s.hero_guid, spell, ms, 0) + self.target())
        x, _, z = self.s.hero.get("pos", [0, 0, 0])
        self.pos, self.spell = (x, z), spell
        self.task = asyncio.ensure_future(self.finish(spell, ms / 1000))
        log(f"sintesi {name}: {ms / 1000:.0f} s")
        return True

    def target(self):
        return struct.pack("<IQfff", 0, self.s.hero_guid, *self.s.hero.get("pos", [0, 0, 0]))

    def fail(self, spell):
        self.s.send(0x24d, struct.pack("<QII", self.s.hero_guid, spell, 0))

    async def finish(self, spell, secs):
        try:
            await asyncio.sleep(secs)
        except asyncio.CancelledError:
            return
        reag, prod = RECIPES[spell]
        if any(self.bag_count(e) < n for e, n in reag):
            self.fail(spell)
            return
        for e, n in reag:
            self.s.take_item(e, n)
        self.s.send(0x247, struct.pack("<QIIf", self.s.hero_guid, spell, 0, 0.0) + self.target() + bytes(1))
        made = []
        for e, n, chance in prod:
            if random.randint(1, 10000) <= (chance or 10000):
                if self.s.give_item(e, n or 1):
                    made.append(f"{loot.name(e)} x{n or 1}")
                else:
                    log("sintesi: zaino pieno")
        log(f"sintesi {SPELLS[spell][3]}: prodotto " + (", ".join(made) or "niente"))
        self.gain(spell)
        self.s.save()

    def gain(self, spell):
        """Punti del mestiere: spell_creation col 42 (in decimi; 10..16 secondo la ricetta)."""
        row = CREATION[spell]
        prof, pts = row[41], row[42]
        if not prof or not pts:
            return
        cp = self.s.hero.setdefault("craft_points", {})
        cp[str(prof)] = cp.get(str(prof), 0) + pts
        log(f"punti mestiere {prof}: {cp[str(prof)] / 10:.1f}")
        self.send_fields()

    def send_fields(self):
        import combat
        f = fields(self.s.hero, self.s.known_spells())
        if f:
            self.s.send(0x10e, combat.value_update(self.s.hero_guid, f))

    def interrupt(self, why):
        if self.task and not self.task.done():
            self.task.cancel()
            self.fail(self.spell)
            log(f"sintesi interrotta ({why})")

    def on_move(self):
        if self.task and not self.task.done() and self.pos:
            x, _, z = self.s.hero.get("pos", [0, 0, 0])
            if (x - self.pos[0]) ** 2 + (z - self.pos[1]) ** 2 > 1.0:
                self.interrupt("l'eroe si è mosso")
