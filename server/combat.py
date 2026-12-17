"""Combattimento (client 4.2.5), prima versione: attacco automatico e abilità sul bersaglio.

Pacchetti (libGame 4.2.5; tra parentesi il numero 1.3):
  C->S 0x138 ATTACK_START       u64 bersaglio: il tocco su un mostro avvia l'attacco automatico (0x200)
  C->S 0x247 SPELL_CAST         u32 abilità, u64 bersaglio (0x243)
  S->C 0x13a..0x143 gestore unico 0x55534c: u64 attaccante, poi per tipo:
       0x13a MELEE_ATTACK_START u64 bersaglio (0x202)
       0x13d ATTACK_STOP        niente altro (0x204)
       0x13e ATTACK_MELEE_HIT   u64 attaccante, u64 colpito, u64 colpito, u32 tipo, u32 danno,
                                u32, u32 (0x206; tipo 7 normale, 5 critico, 0 mancato)
  S->C 0x24a SPELL_START        u64 lanciatore, u32 abilità, u32 ms, u32, bersaglio (0x246)
  S->C 0x24b SPELL_GO           u64 lanciatore, u32 abilità, u32, f32, bersaglio, u8 (0x247)
       bersaglio (0x33afc0): u32 0, u64 guid, 3f posizione
"""
import asyncio
import random
import struct

from common import log

SWING_S = 2.0       # cadenza dell'attacco automatico
MELEE_RANGE = 4.0
HIT_NORMAL, HIT_CRIT = 7, 5


def melee_hit(attacker, victim, dmg, crit=False):
    return struct.pack("<QQQQIIII", attacker, attacker, victim, victim, HIT_CRIT if crit else HIT_NORMAL, dmg, 0, 1)


def target_struct(guid, pos):
    return struct.pack("<IQ3f", 0, guid, *pos)


class Combat:
    def __init__(self, s):
        self.s = s
        self.target = 0
        self.task = None

    @property
    def hero(self):
        return self.s.hero

    def hero_guid(self):
        return self.s.hero_guid

    def creature(self, guid):
        return getattr(self.s, "creatures", {}).get(guid)

    def in_range(self, cr, rng=MELEE_RANGE):
        x, _, z = self.hero["pos"]
        cx, _, cz = cr.pos
        return (x - cx) ** 2 + (z - cz) ** 2 <= rng * rng

    def damage(self):
        lvl = self.hero.get("level", 1)
        return random.randint(4 + 2 * lvl, 7 + 3 * lvl)

    # ------------------------------------------------------------------ attacco automatico
    def start_auto(self, guid):
        cr = self.creature(guid)
        if cr is None or cr.hp <= 0:
            return
        self.target = guid
        self.s.send(0x13a, struct.pack("<QQ", self.hero_guid(), guid))
        if self.task is None or self.task.done():
            self.task = asyncio.ensure_future(self.auto_loop())

    def stop_auto(self):
        if self.task and not self.task.done():
            self.task.cancel()
        self.task = None
        self.s.send(0x13d, struct.pack("<Q", self.hero_guid()))

    async def auto_loop(self):
        try:
            while True:
                cr = self.creature(self.target)
                if cr is None or cr.hp <= 0:
                    break
                if self.in_range(cr):
                    self.hit(cr, self.damage())
                await asyncio.sleep(SWING_S)
        except asyncio.CancelledError:
            return
        self.task = None

    def hit(self, cr, dmg, crit=False):
        dmg = min(dmg, cr.hp)
        cr.hp -= dmg
        self.s.send(0x13e, melee_hit(self.hero_guid(), cr.guid, dmg, crit))
        log(f"GS colpo a {cr.guid:#x}: {dmg} (vita {cr.hp}/{cr.max_hp})")
        if cr.hp <= 0:
            self.kill(cr)

    def kill(self, cr):
        log(f"GS creatura {cr.guid:#x} morta")
        if self.target == cr.guid:
            self.stop_auto()

    # ------------------------------------------------------------------ abilità
    def cast(self, spell, guid):
        cr = self.creature(guid or self.target)
        tgt = target_struct(cr.guid, cr.pos) if cr else target_struct(self.hero_guid(), tuple(self.hero["pos"]))
        self.s.send(0x24b, struct.pack("<QIIf", self.hero_guid(), spell, 0, 0.0) + tgt + b"\0")
        if cr is not None and cr.hp > 0:
            self.target = cr.guid
            if self.in_range(cr, 6.0):
                self.hit(cr, int(self.damage() * 1.5), crit=True)
            self.start_auto(cr.guid)
