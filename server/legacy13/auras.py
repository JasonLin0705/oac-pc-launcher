"""Effetti nel tempo delle abilità dell'eroe (spell_effect col 6 = 1: aura).

Durata = spell_new col 31 (ms), intervallo dei tick = col 32 (ms, 2000 se manca). Effetti gestiti
(per descrizione, col 22; la col 7 è un codice di tipo ma lo stesso codice copre effetti diversi):
  sulla creatura bersaglio
    "Periodic Damage"            danno base x (1 + 5% x livello) a ogni tick
    Stun / Sleep / Fear          la creatura non attacca e non si muove per la durata
    Slow / Chill                 la creatura insegue più piano (base = % di rallentamento)
  sull'eroe
    "Periodic Health"            cura base x (1 + 10% x livello) a ogni tick
    "Energy Field"               scudo: assorbe base x (1 + 10% x livello) danni
    Modify/Modifier Attribute    statistiche (usable.add_buff: forza, agilità, resistenza, saggezza,
                                 armatura; gli altri attributi si vedono ma non fanno niente)
    Speedup                      velocità (campo 20, base = %; negativo = più lento)
    Stealth                      i mostri non lo vedono: niente aggressione a distanza; attaccare o
                                 lanciare un'abilità lo fa tornare visibile
L'icona sotto il ritratto (eroe) o sopra il bersaglio (creatura): S->C 0x291 AURA_ADD u64 unità,
u64 lanciatore, u32 abilità, u32 0, u32 ms, u32 0, u8 0, u32 1; 0x293 AURA_REMOVE u64 lanciatore,
u64 unità, u32 abilità, u32 0.
"""
import asyncio
import struct
import time

import tables
from common import log

SPELLS = {r[0]: r for r in tables.load("spell_new")[1]}
EFFECTS = {r[0]: r for r in tables.load("spell_effect")[1]}
SPEED_FIELD = 20


def aura_effects(spell):
    r = SPELLS.get(spell)
    return [EFFECTS[e] for e in (r[33:38] if r else []) if e in EFFECTS and EFFECTS[e][6] == 1]


def kind(desc):
    d = desc.lower()
    if d.startswith("periodic damage"):
        return "dot"
    if d.startswith("periodic health"):
        return "hot"
    if d.startswith("energy field"):
        return "shield"
    if d.startswith(("stun", "sleep", "fear")):
        return "disable"
    if d.startswith(("slow", "chill")):
        return "slow"
    if d.startswith(("modify attribute", "modifier attribute")):
        return "attr"
    if d.startswith("speedup"):
        return "speed"
    if d.startswith("stealth"):
        return "stealth"
    return None


def has_aura(spell):
    return any(kind(e[22]) for e in aura_effects(spell))


class Auras:
    def __init__(self, s):
        self.s = s
        self.shield = 0
        self.shield_spell = None
        self.stealth_until = 0.0
        self.speed_task = None
        self.tasks = []

    # --- pacchetti ---------------------------------------------------------------------------
    def show(self, unit, spell, ms):
        g = self.s.hero_guid
        self.s.send(0x291, struct.pack("<QQIIIIBI", unit, g, spell, 0, int(ms), 0, 0, 1))

    def hide(self, unit, spell):
        self.s.send(0x293, struct.pack("<QQII", self.s.hero_guid, unit, spell, 0))

    # --- applicazione ------------------------------------------------------------------------
    def apply(self, spell, cr, level):
        """Effetti nel tempo dell'abilità appena andata a segno (cr = bersaglio, se c'è)."""
        r = SPELLS[spell]
        dur = r[31]
        if dur <= 0:
            return
        interval = (r[32] or 2000) / 1000
        g = self.s.hero_guid
        mods, on_hero, on_cr = [], False, False
        for e in aura_effects(spell):
            k, base, misc = kind(e[22]), e[9], e[11]
            if k == "dot" and cr is not None and base > 0:
                self.spawn(self.dot(cr, spell, int(base * (1 + 0.05 * level)), interval, dur / 1000))
                on_cr = True
            elif k == "disable" and cr is not None:
                cr.disabled_until = time.monotonic() + dur / 1000
                on_cr = True
                log(f"  {r[3]}: creatura {cr.guid & 0xffffffff} bloccata per {dur / 1000:.0f} s")
            elif k == "slow" and cr is not None and base > 0:
                cr.slow_until, cr.slow_pct = time.monotonic() + dur / 1000, min(base, 90)
                on_cr = True
            elif k == "hot" and base > 0:
                self.spawn(self.hot(spell, int(base * (1 + 0.1 * level)), interval, dur / 1000))
                on_hero = True
            elif k == "shield" and base > 0:
                self.shield, self.shield_spell = int(base * (1 + 0.1 * level)), spell
                self.spawn(self.expire_shield(spell, dur / 1000))
                on_hero = True
                log(f"  {r[3]}: scudo di {self.shield}")
            elif k == "attr" and base:
                mods.append((misc, base, "PCT" in e[22] or "Percent" in e[22]))
            elif k == "speed" and base:
                self.spawn(self.speed(base / 100, dur / 1000))
                on_hero = True
            elif k == "stealth":
                self.stealth_until = time.monotonic() + dur / 1000
                self.stealth_spell = spell
                on_hero = True
                log(f"  {r[3]}: invisibile per {dur / 1000:.0f} s")
        if mods:
            self.s.usable.add_buff(spell, dur, mods)     # mostra anche l'icona
        elif on_hero:
            self.show(g, spell, dur)
        if on_cr:
            self.show(cr.guid, spell, dur)
            self.spawn(self.hide_later(cr, spell, dur / 1000))

    def spawn(self, coro):
        self.tasks = [t for t in self.tasks if not t.done()]
        self.tasks.append(asyncio.ensure_future(coro))

    async def hide_later(self, cr, spell, secs):
        await asyncio.sleep(secs)
        if not cr.dead:
            self.hide(cr.guid, spell)

    async def dot(self, cr, spell, per_tick, interval, secs):
        try:
            for _ in range(max(1, int(secs / interval))):
                await asyncio.sleep(interval)
                if cr.dead or cr.guid not in self.s.creatures:
                    return
                self.s.combat.hit(cr, dmg=per_tick, what=f"{SPELLS[spell][3]} (nel tempo)", crit_ok=False)
        except asyncio.CancelledError:
            pass

    async def hot(self, spell, per_tick, interval, secs):
        cb = self.s.combat
        try:
            for _ in range(max(1, int(secs / interval))):
                await asyncio.sleep(interval)
                if cb.dead:
                    return
                cb.set_hero_hp(self.s.hero.get("hp", cb.hero_max()) + per_tick)
            self.hide(self.s.hero_guid, spell)
        except asyncio.CancelledError:
            pass

    async def expire_shield(self, spell, secs):
        await asyncio.sleep(secs)
        if self.shield_spell == spell:
            self.drop_shield()

    def drop_shield(self):
        if self.shield_spell:
            self.hide(self.s.hero_guid, self.shield_spell)
        self.shield, self.shield_spell = 0, None

    def absorb(self, dmg):
        """Danno all'eroe dopo lo scudo."""
        if self.shield <= 0:
            return dmg
        taken = min(self.shield, dmg)
        self.shield -= taken
        if self.shield <= 0:
            log("  scudo esaurito")
            self.drop_shield()
        return dmg - taken

    async def speed(self, bonus, secs):
        import combat
        if self.speed_task and not self.speed_task.done() and self.speed_task is not asyncio.current_task():
            self.speed_task.cancel()
        self.speed_task = asyncio.current_task()
        send = lambda v: self.s.send(0x10e, combat.value_update(
            self.s.hero_guid, {SPEED_FIELD: struct.unpack("<I", struct.pack("<f", v))[0]}))
        try:
            send(bonus)
            await asyncio.sleep(secs)
        except asyncio.CancelledError:
            return
        if not getattr(self.s.mounts, "mounted", None):
            send(0.0)

    @property
    def stealthed(self):
        return time.monotonic() < self.stealth_until

    def break_stealth(self):
        if self.stealthed:
            self.stealth_until = 0.0
            self.hide(self.s.hero_guid, self.stealth_spell)
            log("  di nuovo visibile")

    def stop(self):
        for t in self.tasks:
            t.cancel()
