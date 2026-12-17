"""Bottino delle creature e oggetti nello zaino.

Pacchetti (ricavati da OrderAndChaos.exe):
  S->C 0x305 LOOT_STATE      u64 oggetto, u32 stato (1 = cadavere con bottino: luccica)   (0x140103da0)
  C->S 0x300 LOOT            clic sul cadavere
  S->C 0x301 LOOT_RESPONSE   u64 cadavere, u32 denaro, u8 quanti (<= 6),
                             quanti x (u64 id oggetto, dati oggetto, u32)                 (0x140103850)
  C->S 0x303 LOOT_ITEM       raccolta di un oggetto
  S->C 0x304 LOOT_REMOVED    u64 cadavere, u32 posizione, u64                             (0x140103a30)
  S->C 0x102 CREATE_OBJECT   con id di tipo 4: oggetto nello zaino (posizione <= 500)     (0x140093850)
  S->C 0x320 ITEM_SET_SLOT   u64 oggetto, u32 vecchia posizione, u32 nuova

Dati oggetto (0x140091760): u32 posizione, u32, u32 (nome casuale), u32 voce, 4 x u32, 5 campi u32,
u32 incantesimi (n <= 9) + n x 2 u32, poi la riga completa di items.tbl serializzata colonna per
colonna (u/i/k/f = 4 byte, s = u16 lunghezza + testo).
"""
import os
import random
import struct

import tables

ITEM_TYPE = 4
# capienza dello zaino (hero["bag_slots"]): un gradino di storage_upgrade (12, 18, 24, ... 72), si
# ingrandisce comprando caselle (storage.py). I personaggi nuovi partono da 12; quelli salvati prima
# che esistesse l'acquisto avevano 36 caselle e le tengono.
BAG_START = 12
BAG_OLD_DEFAULT = 36
BAG_FIRST = 0x11   # le posizioni 0..16 sono l'equipaggiamento; lo zaino va da 17 (0x140092d50)


def bag_slots(c):
    return c.get("bag_slots", BAG_OLD_DEFAULT)


def bag_range(c):
    return range(BAG_FIRST, BAG_FIRST + bag_slots(c))


# banca (Storage Box): posizioni da 0x103 (tabella del client 0x140afff20: inizio per contenitore
# 0 zaino 0x11, 1 banca 0x103; fine 0x140afff10: 0x89, 0x17b), capienza al secondo u32 del blocco
# contenitore (+0x104c). storage_upgrade: la banca parte da 24 caselle.
BANK_FIRST = 0x103
BANK_START = 24


def bank_slots(c):
    return c.get("bank_slots", BANK_START)


def store_cells(c):
    """Caselle della griglia della banca: il client le prende da +0x1050 (griglie di tipo 1,
    0x140077c40), che è anche il numero di caselle della griglia Sell del mercante (lo zaino). Un solo
    valore per tutte e due: il più grande, così la banca ha almeno tante caselle quante lo zaino."""
    return max(bag_slots(c), bank_slots(c))


def free_count(c):
    used = {it["slot"] for it in c.get("bag", [])}
    return sum(1 for i in bag_range(c) if i not in used)


def bank_range(c):
    """Caselle della banca. La finestra dello Storage Box mette gli oggetti da 0x8a (seconda tabella
    del client 0x140afff28: 0x8a..0x102), non da 0x103."""
    return range(STORE_FIRST, STORE_FIRST + store_cells(c))


STORE_FIRST = 0x8a

_types, _rows = tables.load("items")
ITEMS = {r[0]: r for r in _rows}
_names = {r[0]: r[-1] for r in tables.load("String_Item_en")[1]}

# colonne di items.tbl: 1 classe (0 consumabile, 2 arma, 4 armatura, 6 materiale), 3 id nome,
# 5 qualità, 8/9 prezzo acquisto/vendita, 16 livello richiesto, 25 quantità massima per pila
POTIONS = [(1, 1168), (3, 3711)]                 # (livello minimo, voce): pozioni di cura
MATERIALS = [r[0] for r in _rows if r[1] == 6 and r[9] > 0]
# livello dei materiali di sintesi = livello minimo dell'oggetto che servono a fare (spell_creation:
# col 1..22 materiali, col 23 prodotto; items col 16 livello richiesto)
MAT_LEVEL = {}
for _c in tables.load("spell_creation")[1]:
    _p = ITEMS.get(_c[23])
    if _p is None:
        continue
    for _i in range(1, 23, 2):
        if _c[_i] in ITEMS and _c[_i + 1] and ITEMS[_c[_i]][1] == 6:
            MAT_LEVEL[_c[_i]] = min(MAT_LEVEL.get(_c[_i], 999), _p[16])
RARE_PRICE = 1000   # simboli ed essenze (prezzo di vendita alto): rari


def material_for(level):
    """Materiale di sintesi adatto al livello del mostro (fascia: livello -12 .. +2, minimo 8)."""
    lv = max(level, 8)
    pool = [m for m, ml in MAT_LEVEL.items() if lv - 12 <= ml <= lv + 2]
    common = [m for m in pool if ITEMS[m][9] < RARE_PRICE]
    rare = [m for m in pool if ITEMS[m][9] >= RARE_PRICE]
    if rare and random.random() < 0.08:
        return random.choice(rare)
    return random.choice(common or pool or MATERIALS)


EQUIP = [r for r in _rows if r[1] in (2, 4) and r[9] > 0 and 1 <= r[5] <= 3
         and "test" not in _names.get(r[3], "test").lower()]


def name(entry):
    r = ITEMS.get(entry)
    return _names.get(r[3], f"oggetto {entry}") if r else f"oggetto {entry}"


def proto_bytes(entry):
    out = b""
    for t, v in zip(_types, ITEMS[entry]):
        if t == "s":
            b = v.encode("utf-8")
            out += struct.pack("<H", len(b)) + b
        elif t == "f":
            out += struct.pack("<f", v)
        elif t == "i":
            out += struct.pack("<i", v)
        else:
            out += struct.pack("<I", v)
    return out


def item_data(it, slot=None):
    """it: {"id": n, "entry": voce, "count": quantità}"""
    s = it.get("slot", 0) if slot is None else slot
    d = struct.pack("<III", s, ITEMS[it["entry"]][3], 0)    # posizione, id testo del nome, suffisso
    d += struct.pack("<I", it["entry"])
    # +0x28, +0x2c, +0x30, +0x34 (qualità: colore del nome, 0x14022f6d0)
    d += struct.pack("<4I", 0, 0, 0, ITEMS[it["entry"]][5])
    # campi 3..7: il campo 3 è la quantità (con 0 la finestra del bottino non mostra l'oggetto)
    d += struct.pack("<5I", it.get("count", 1), 0, 0, 0, 0)
    d += struct.pack("<I", 0)                                # nessun incantesimo
    return d + proto_bytes(it["entry"])


def item_guid(it):
    return (ITEM_TYPE << 32) | it["id"]


TEST = os.environ.get("OAC_LOOT_TEST") == "1"   # prove: ogni creatura lascia tutti i tipi di bottino


def roll(level):
    """Bottino di una creatura del livello dato: (denaro in rame, [(voce, quantità)])."""
    if TEST:
        pool = [r for r in EQUIP if abs(r[16] - level) <= 2] or EQUIP
        return 20 * level, [(POTIONS[0][1], 2), (material_for(level), 1), (random.choice(pool)[0], 1)]
    money = random.randint(3 * level, 9 * level) + random.randint(0, 5)
    items = []
    if random.random() < 0.35:
        entry = max((e for lv, e in POTIONS if lv <= level), default=POTIONS[0][1])
        items.append((entry, random.randint(1, 2)))
    if MATERIALS and random.random() < 0.25:
        items.append((material_for(level), random.randint(1, 2)))
    if random.random() < 0.12:
        pool = [r for r in EQUIP if abs(r[16] - level) <= 2] or EQUIP
        items.append((random.choice(pool)[0], 1))
    return money, items


# --- riordino (pulsante con i quadratini in alto a sinistra di zaino e Storage Box) --------------
# C->S 0x332 u8 dove (1 = zaino, 0 = Storage Box). Il server unisce le pile incomplete e ordina con
# S->C 0x320 (il client scambia da solo i due oggetti, 0x140103ef0), poi S->C 0x333 u8 1, u8 1
# (0x140104c10) fa ridisegnare zaino, banca e mercante.
def sort_key(it):
    r = ITEMS.get(it["entry"])
    cls = r[1] if r else 99
    group = {2: 0, 4: 1, 0: 2}.get(cls, 3 + cls)     # armi, armature, consumabili, poi il resto
    quality = r[5] if r else 0
    return (group, r[2] if r else 0, -quality, it["entry"], -it.get("count", 1))


def sort_items(s, slots):
    import struct
    c = s.hero
    slots = list(slots)
    items = [it for it in c.get("bag", []) if it["slot"] in slots]
    # 1. unisce le pile incomplete dello stesso oggetto
    for it in sorted(items, key=sort_key):
        stack = ITEMS[it["entry"]][25] or 1
        if stack <= 1 or it.get("count", 1) >= stack or it.get("_gone"):
            continue
        for other in items:
            if other is it or other.get("_gone") or other["entry"] != it["entry"] or other.get("count", 1) >= stack:
                continue
            move = min(stack - it["count"], other["count"])
            it["count"] += move
            other["count"] -= move
            if other["count"] <= 0:
                other["_gone"] = True
            if it["count"] >= stack:
                break
    for it in items:
        if it.get("_gone"):
            c["bag"].remove(it)
            s.send(0x10c, struct.pack("<Q", item_guid(it)))
        else:     # quantità cambiata: ricrea l'oggetto
            s.send(0x10c, struct.pack("<Q", item_guid(it)))
            s.send(0x102, struct.pack("<Q", item_guid(it)) + item_data(it))
    items = sorted([it for it in items if not it.get("_gone")], key=sort_key)
    # 2. mette ogni oggetto nella sua casella, scambiandolo con chi la occupa
    where = {it["slot"]: it for it in items}
    moved = 0
    for target, it in zip(slots, items):
        src = it["slot"]
        if src == target:
            continue
        other = where.get(target)
        s.send(0x320, struct.pack("<QII", item_guid(it), src, target))
        it["slot"] = target
        where[target] = it
        if other is not None:
            other["slot"] = src
            where[src] = other
        else:
            where.pop(src, None)
        moved += 1
    s.send(0x333, bytes([1, 1]))
    return moved
