"""Valute diverse dal denaro.

Il client conosce 9 valute (0x140080be0 legge, 0x140080c90 controlla): ognuna è un campo dell'eroe.
  0 denaro (rame)  -> campo 54      4 -> campo 69 (punti PvP?)    8 emblemi -> campo 72
  1, 2, 3 -> campi 55, 56, 57       6 -> campo 58 (gemme blu)     5, 7 -> nessun campo
La finestra Bag mostra in basso gemme blu (58) ed emblemi (72) accanto a oro/argento/rame.

Dove si usano:
  - mercanti: il tipo del programma di vendita (creature_machant_sell_program col 2) è la valuta della
    scheda; il server la manda come "modo" della scheda in 0x315. Con modo 1..6 o 8 il client mostra
    come prezzo items col 103 (0x14018afbd legge +0x1d4 della riga) x quantità, invece di col 8.
    Es. i "Add_value_item" (tipo 8): One-Month Teleport Pass 29 emblemi, Riding Permit 60.
  - storage_upgrade: gli ultimi gradini dello zaino (66, 72) costano 40 / 80 emblemi.

Come si guadagnano gli emblemi (il gioco li vendeva: qui una regola nostra per chi gioca da solo):
  EMBLEMS_PER_QUEST per ogni quest completata, EMBLEM_DROP_CHANCE di trovarne 1 su ogni mostro ucciso.
"""
import random
import struct

import combat
from common import log

COPPER, EMBLEMS = 0, 8
FIELDS = {0: 54, 1: 55, 2: 56, 3: 57, 4: 69, 6: 58, 8: 72}
NAMES = {0: "rame", 6: "gemme blu", 8: "emblemi"}

EMBLEMS_PER_QUEST = 2
EMBLEM_DROP_CHANCE = 0.05


def name(cur):
    return NAMES.get(cur, f"valuta {cur}")


def get(c, cur):
    if cur == COPPER:
        return c.get("money", 0)
    return c.get("currency", {}).get(str(cur), 0)


def hero_fields(c):
    """{campo: valore} delle valute diverse dal denaro, per hero_fields."""
    return {f: get(c, cur) for cur, f in FIELDS.items() if cur != COPPER}


def give(s, cur, amount, why=""):
    """Aggiunge (o toglie, se negativo) una valuta e aggiorna il client."""
    if cur == COPPER:
        s.give_money(amount)
        return
    if cur not in FIELDS:
        log(f"valuta {cur}: il client non ha un campo per mostrarla")
        return
    c = s.hero
    bal = c.setdefault("currency", {})
    bal[str(cur)] = bal.get(str(cur), 0) + amount
    s.send(0x10e, combat.value_update(s.hero_guid, {FIELDS[cur]: bal[str(cur)]}))
    log(f"{name(cur)} {amount:+d}{' (' + why + ')' if why else ''}: ora {bal[str(cur)]}")


def on_quest_done(s):
    if EMBLEMS_PER_QUEST:
        give(s, EMBLEMS, EMBLEMS_PER_QUEST, "quest completata")


def on_kill(s):
    if random.random() < EMBLEM_DROP_CHANCE:
        give(s, EMBLEMS, 1, "trovato sul mostro")
