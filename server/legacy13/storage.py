"""Comprare caselle dello zaino (dall'inventario, non serve un mercante).

storage_upgrade.tbl: id, tipo (0 zaino, 1 banca), ?, nuova capienza, valuta (0 = rame, 8 = emblemi,
vedi currency.py), prezzo, ?, capienza di partenza. Zaino: 12 -> 18 -> ... -> 72.

Il client mostra nella casella dopo l'ultima utilizzabile il gradino successivo (0x140176f10 cerca la
riga con tipo, col 2 = 0 e capienza di partenza = capienza attuale); toccandola chiede conferma e, se
i soldi bastano (0x140080be0), manda:
  C->S 0x330 u32 tipo, u32 col 2, u32 nuova capienza       (0x140102c60, chiamato da 0x1402a6f70)
  S->C 0x331 u32 a, u32 tipo, u32 capienza  (0x140104ad0): a = 0 scrive +0x1048 + tipo*4, a = 1 scrive
         +0x1050 + tipo*4 (le stesse capienze del blocco contenitore dell'eroe); poi il client aggiorna
         le griglie e mostra il messaggio 0x4b5 (a = 0) o 0x4b6 (a = 1)
"""
import struct

import currency
import loot
import tables
from common import log

BAG, BANK = 0, 1
ROWS = tables.load("storage_upgrade")[1]


def step(kind, start):
    """Riga di storage_upgrade per ingrandire il contenitore dalla capienza attuale (None = al massimo)."""
    return next((r for r in ROWS if r[1] == kind and r[2] == 0 and r[7] == start), None)


class Storage:
    def __init__(self, s):
        self.s = s

    def on_buy(self, kind, col2, new_size):
        c = self.s.hero
        if kind not in (BAG, BANK):
            return
        # la griglia della banca mostra loot.store_cells (= max(zaino, banca)): il client calcola il
        # prossimo ingrandimento da quel numero
        cur = loot.bag_slots(c) if kind == BAG else loot.store_cells(c)
        r = step(kind, cur)
        if r is None or r[3] != new_size or col2 != 0:
            log(f"caselle: richiesta {cur} -> {new_size} non valida")
            return
        cur_type, price = r[4], r[5]
        if cur_type not in currency.FIELDS:
            log(f"caselle {cur} -> {new_size}: costa {price} di valuta {cur_type}, che il server non ha")
            return
        if currency.get(c, cur_type) < price:
            log(f"caselle {cur} -> {new_size}: servono {price} {currency.name(cur_type)}")
            return
        currency.give(self.s, cur_type, -price)
        c["bag_slots" if kind == BAG else "bank_slots"] = new_size
        # a = 0 -> +0x1048, messaggio "Bag Upgrade Successful". Con a = 1 (+0x1050, che la scheda Sell
        # del mercante usa come numero di caselle) il client mostra anche "Storage Box Upgrade
        # Successful" (la banca): non lo mandiamo, +0x1050 si aggiorna al prossimo ingresso (hero_data)
        if kind == BAG:
            self.s.send(0x331, struct.pack("<III", 0, BAG, new_size))
        else:
            # a = 1, tipo 0 -> +0x1050: caselle della griglia della banca, messaggio "Storage Box
            # Upgrade Successful" (vedi loot.store_cells)
            self.s.send(0x331, struct.pack("<III", 1, 0, loot.store_cells(c)))
        log(f"{'zaino' if kind == BAG else 'banca'} ingrandit{'o' if kind == BAG else 'a'}: {cur} -> {new_size} caselle per {price} {currency.name(cur_type)}")
        self.s.save()
