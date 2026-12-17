"""Risorsa delle abilità dell'eroe: rabbia (guerriero), mana (mago, monaco), energia (ranger).

character_class col 1 = tipo di risorsa della classe (1 mana, 2 rabbia, 3 energia); spell_new col 40 =
risorsa che l'abilità consuma, col 41 = quanto. Il client mostra la barra a destra del ritratto con i
campi 10/11 dell'eroe (attuale/massimo) e ne sceglie il colore dalla classe.

Regole nostre (nel client non ci sono tabelle):
  mana     massimo 150 + 35 x livello; si rigenera del 4% al secondo in combattimento, 10% fuori
  rabbia   massimo 100, parte da 0; +8 a ogni colpo dato, +4 a ogni colpo preso; fuori dal
           combattimento cala di 3 al secondo
  energia  massimo 100, +10 al secondo
"""
import asyncio

import tables
from common import log

MANA, RAGE, ENERGY = 1, 2, 3
NAMES = {MANA: "mana", RAGE: "rabbia", ENERGY: "energia"}
FIELD, FIELD_MAX = 10, 11
CLASS_POWER = {r[0]: r[1] for r in tables.load("character_class")[1]}

RAGE_HIT, RAGE_HURT, RAGE_DECAY = 8, 4, 3
ENERGY_REGEN = 10


def kind_of(c):
    return CLASS_POWER.get(c.get("kind", 1), MANA)


def max_of(c):
    return 150 + 35 * c.get("level", 1) if kind_of(c) == MANA else 100


def start_value(c):
    """All'ingresso nel mondo: rabbia vuota, il resto pieno."""
    return 0 if kind_of(c) == RAGE else max_of(c)


class Power:
    def __init__(self, s, in_combat):
        self.s = s
        self.in_combat = in_combat
        c = s.hero
        c["mp"] = min(c.get("mp", start_value(c)), max_of(c))
        self.task = asyncio.ensure_future(self.loop())

    @property
    def kind(self):
        return kind_of(self.s.hero)

    @property
    def cur(self):
        return self.s.hero.get("mp", 0)

    def set(self, v, send_max=False):
        import combat
        c = self.s.hero
        c["mp"] = max(0, min(int(v), max_of(c)))
        fields = {FIELD: c["mp"]}
        if send_max:
            fields[FIELD_MAX] = max_of(c)
        self.s.send(0x10e, combat.value_update(self.s.hero_guid, fields))

    def on_level(self):
        c = self.s.hero
        self.set(max_of(c) if self.kind == MANA else self.cur, send_max=True)

    def can_pay(self, kind, cost):
        return not cost or kind != self.kind or self.cur >= cost

    def pay(self, kind, cost):
        if cost and kind == self.kind:
            self.set(self.cur - cost)

    def on_hit_dealt(self):
        if self.kind == RAGE:
            self.set(self.cur + RAGE_HIT)

    def on_hit_taken(self):
        if self.kind == RAGE:
            self.set(self.cur + RAGE_HURT)

    def full(self):
        self.set(max_of(self.s.hero), send_max=True)

    async def loop(self):
        try:
            while True:
                await asyncio.sleep(1)
                c = self.s.hero
                if not c or c.get("hp", 1) <= 0:
                    continue
                cur, mx, fight = self.cur, max_of(c), self.in_combat()
                if self.kind == MANA and cur < mx:
                    self.set(cur + max(1, mx * (4 if fight else 10) // 100))
                elif self.kind == ENERGY and cur < mx:
                    self.set(cur + ENERGY_REGEN)
                elif self.kind == RAGE and cur > 0 and not fight:
                    self.set(cur - RAGE_DECAY)
        except asyncio.CancelledError:
            pass
        except Exception as e:  # noqa: BLE001
            log(f"errore risorsa: {e!r}")

    def stop(self):
        self.task.cancel()
