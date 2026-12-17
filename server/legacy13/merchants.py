"""Mercanti: lista degli oggetti in vendita, comprare e vendere.

Tabelle del client:
  creature_proto col 55             programmi di vendita dell'NPC, es. "121,118,119,120," (uno per scheda, max 4)
  creature_machant_sell_program     id, nome, tipo
  creature_machant_sell_program_item  id, programma, oggetto, quantità, ...
  items col 8 / col 9               prezzo d'acquisto / di vendita in rame

Pacchetti (ricavati da OrderAndChaos.exe):
  C->S 0x310 u64 npc                clic su un mercante (0x140103130)
  S->C 0x315 (0x140105280)          u32 schede; per scheda: u32 titolo (0 = icona normale, altrimenti id
                                    di testo, finestra +0x330), u32 n, u32 modo = valuta della scheda
                                    (0x1401c1fb0, vedi currency.py), n x (u64 oggetto, dati oggetto come loot.item_data)
  C->S 0x311 u64 npc, u32 0, u32 posizione nella scheda, u32 voce, u32 quantità   compra (0x1401031f0)
                                    (la scheda non c'è: con più schede la posizione da sola non basta); il client
                                    mostra prezzo = items col 8 x quantità della riga del programma
  C->S 0x313 u64 npc, u32 posizione nello zaino, u64 oggetto   vendi tutta la pila (0x140103350):
                                    scheda Sell -> tocco sull'oggetto -> popup dlgGoodsDesc (modo 2) ->
                                    pulsante Sell (0x1401f6ff0); dlgsell vende anche una lista (0x140284350)
  S->C 0x314 u32 esito             esito dell'acquisto (0x140104910): 0x6000 = riuscito (suono di conferma),
                                    altro = suono d'errore; se riuscito il client chiede di nuovo la lista
  C->S 0x316 u64 npc                (0x140103440) clic sulla scheda Buy Back e dopo un acquisto: chiede
                                    la lista 0x317 (rispondere con 0x315 riporta la finestra sulla scheda Buy)
  C->S 0x318 u64 npc, u64 oggetto  ricompra (0x140103500, pulsante del popup dlgGoodsDesc 0x1401f7b38)
  S->C 0x317 (0x1401056a0)          lista della scheda Buy Back: u32 n, n x (u32 prezzo?, u64 oggetto,
                                    u64 ?, dati oggetto come loot.item_data) -> dlgBuy 0x1401c6050
  S->C 0x312 (0x1401045c0)          u32 esito, u8: 0x6000 = riuscito, altro = suono d'errore + testo
"""
import struct

import currency
import loot
import tables
from common import log

PROGRAM_ITEMS = {}
for _r in tables.load("creature_machant_sell_program_item")[1]:
    PROGRAM_ITEMS.setdefault(_r[1], []).append(_r)
PROTO = {r[0]: r for r in tables.load("creature_proto")[1]}
PROGRAM_TYPE = {r[0]: r[2] for r in tables.load("creature_machant_sell_program")[1]}
PRICE_OTHER = 103           # items: prezzo nella valuta della scheda (col 8 = prezzo in rame)
BUY_OK, BUY_FAIL = 0x6000, 0x6001
VENDOR_ID = 0x40000000      # id degli oggetti in vendita: VENDOR_ID + riga del programma
BUYBACK_MAX = 12            # oggetti venduti che si possono ricomprare (solo per questa sessione)


def programs(entry):
    p = PROTO.get(entry)
    if not p or not isinstance(p[55], str):
        return []
    return [int(x) for x in p[55].split(",") if x.strip().isdigit()][:4]


def stock(entry):
    """[[riga programma, ...] per scheda] degli oggetti che l'NPC vende (solo oggetti noti al client)."""
    return [[r for r in PROGRAM_ITEMS.get(pr, []) if r[2] in loot.ITEMS] for pr in programs(entry)]


def tab_currency(program):
    """Valuta di una scheda = tipo del programma (vedi currency.py); i tipi senza campo (5, 7) restano
    in rame come prima."""
    t = PROGRAM_TYPE.get(program, 0)
    return t if t in currency.FIELDS else currency.COPPER


def tabs(entry):
    """[(valuta, [riga programma, ...])] delle schede non vuote, nell'ordine mandato al client."""
    return [(tab_currency(pr), rows) for pr, rows in zip(programs(entry), stock(entry)) if rows]


def unit_price(r, cur):
    it = loot.ITEMS[r[2]]
    return it[8] if cur == currency.COPPER else it[PRICE_OTHER]


def vendor_item(r, i):
    return {"id": VENDOR_ID + r[0], "entry": r[2], "count": max(r[3], 1), "slot": i}


def list_packet(entry):
    ts = tabs(entry)
    d = struct.pack("<I", len(ts))
    for cur, tab in ts:
        d += struct.pack("<III", 0, len(tab), cur)      # modo della scheda = valuta (prezzo col 103)
        for i, r in enumerate(tab):
            it = vendor_item(r, i)
            d += struct.pack("<Q", loot.item_guid(it)) + loot.item_data(it)
    return d


class Merchant:
    def __init__(self, s):
        self.s = s
        self.npc = None
        self.sold = []          # [(oggetto venduto, prezzo pagato)], il più recente per ultimo

    def send_buyback(self):
        d = struct.pack("<I", len(self.sold))
        for it, price in reversed(self.sold):
            d += struct.pack("<IQQ", price, loot.item_guid(it), 0) + loot.item_data(it)
        self.s.send(0x317, d)

    def on_open(self, npc):
        cr = self.s.creatures.get(npc)
        if cr is None:
            return
        tabs = stock(cr.entry)
        log(f"mercante {cr.entry}: programmi {programs(cr.entry)}, {sum(map(len, tabs))} oggetti")
        if not any(tabs):
            return
        self.npc = npc
        self.s.send(0x315, list_packet(cr.entry))
        self.send_buyback()

    def on_buy(self, npc, pos, entry, n):
        """pos = posizione dell'oggetto nella sua scheda (la scheda non arriva: si cerca in tutte)."""
        cr = self.s.creatures.get(npc)
        found = [(i, cur, r) for cur, t in (tabs(cr.entry) if cr else []) for i, r in enumerate(t)
                 if r[2] == entry]
        cur, r = next(((c, r) for i, c, r in found if i == pos),
                      found[0][1:] if found else (None, None))
        if r is None:
            log(f"compra: {entry} non in vendita da questo mercante")
            self.s.send(0x314, struct.pack("<I", BUY_FAIL))
            return
        n = max(n, 1)
        count = max(r[3], 1) * n
        price = unit_price(r, cur) * count
        if currency.get(self.s.hero, cur) < price:
            log(f"compra {loot.name(entry)}: servono {price} {currency.name(cur)}")
            self.s.send(0x314, struct.pack("<I", BUY_FAIL))
            return
        if not self.s.give_item(entry, count):
            log(f"compra {loot.name(entry)}: zaino pieno")
            self.s.send(0x314, struct.pack("<I", BUY_FAIL))
            return
        currency.give(self.s, cur, -price)
        self.s.send(0x314, struct.pack("<I", BUY_OK))
        log(f"comprato {loot.name(entry)} x{count} per {price} {currency.name(cur)}")
        self.s.save()

    def on_sell(self, npc, slot, item_guid):
        bag = self.s.hero.get("bag", [])
        it = next((x for x in bag if loot.item_guid(x) == item_guid), None)
        if it is None or it["slot"] < loot.BAG_FIRST:
            log(f"vendi: oggetto {item_guid:x} (posizione {slot}) non nello zaino")
            return
        n = it["count"]
        price = loot.ITEMS[it["entry"]][9] * n
        self.s.take_item_at(it, n)
        self.s.give_money(price)
        log(f"venduto {loot.name(it['entry'])} x{n} per {price} rame")
        self.sold.append((dict(it, count=n), price))
        del self.sold[:-BUYBACK_MAX]
        self.send_buyback()
        self.s.save()

    def on_buyback(self, npc, item_guid):
        i = next((i for i, (it, _) in enumerate(self.sold) if loot.item_guid(it) == item_guid), None)
        if i is None:
            log(f"ricompra: oggetto {item_guid:x} non tra quelli venduti")
            self.s.send(0x312, struct.pack("<IB", BUY_FAIL, 0))
            return
        it, price = self.sold[i]
        if self.s.hero.get("money", 0) < price:
            log(f"ricompra {loot.name(it['entry'])}: servono {price} rame")
            self.s.send(0x312, struct.pack("<IB", BUY_FAIL, 0))
            return
        if not self.s.give_item(it["entry"], it["count"]):
            log(f"ricompra {loot.name(it['entry'])}: zaino pieno")
            self.s.send(0x312, struct.pack("<IB", BUY_FAIL, 0))
            return
        del self.sold[i]
        self.s.give_money(-price)
        self.s.send(0x312, struct.pack("<IB", BUY_OK, 0))
        self.send_buyback()
        log(f"ricomprato {loot.name(it['entry'])} x{it['count']} per {price} rame")
        self.s.save()
