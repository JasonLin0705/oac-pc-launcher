"""Armi ed equipaggiamento: indossare/togliere oggetti e statistiche che danno all'eroe.

Gli oggetti indossati stanno nella stessa lista dello zaino (hero["bag"]) con posizione 0..16.

Pacchetti (ricavati da OrderAndChaos.exe):
  C->S 0x327 CMSG_ITEM_EQUIP   u32 posizione nello zaino, u64 oggetto, u8 1, u32 posizione di
                               equipaggiamento (finestra Character -> clic su uno spazio -> "Select
                               Equipment" -> doppio clic sull'oggetto) (0x140102e50); posizione nuova
                               0xffffffff = togli (doppio clic sull'oggetto già indossato)
  S->C 0x323                   aspetto dell'eroe (vedi visible_packet): ricostruisce il modello
  S->C 0x320 ITEM_SET_SLOT     u64 oggetto, u32 vecchia posizione, u32 nuova (0x140103ef0): il client
                               sposta l'oggetto e, se la nuova posizione era occupata, mette l'altro
                               nella vecchia (0x140093590); poi aggiorna l'eroe

items.tbl: 1 classe (2 arma, 4 armatura), 11 tipo di posizione, 13 classi ammesse
(bit 1 << classe, 0 = tutte), 16 livello richiesto, 27 numero statistiche + coppie (tipo, valore) da 28,
48/49 danno min/max, 54 armatura, 55 velocità d'attacco (ms).
"""
import struct
import time

import loot
from common import log

EQUIP_SLOTS = range(0, 17)
MAIN_HAND, OFF_HAND, RANGED = 13, 14, 15
ANY_BAG_SLOT = 0xffffffff      # 0x327 con questa destinazione = togli e metti in un posto libero dello zaino

# posizioni del client (verificate nella finestra Character): 0 testa, 1 collo, 2 spalle, 3 maglia,
# 4 petto, 5 gambe, 6 piedi, 7 mani, 8/9 anelli, 10/11 ninnoli, 12 mantello, 13 mano principale,
# 14 mano secondaria, 15 distanza
# tipo di posizione (items col 11) -> posizioni ammesse
TYPE_SLOTS = {
    1: (0,), 2: (1,), 3: (2,), 4: (3,), 5: (4,), 6: (5,), 7: (6,), 8: (7,),
    9: (8, 9), 10: (10, 11), 11: (MAIN_HAND, OFF_HAND), 13: (RANGED,), 14: (12,),
    15: (MAIN_HAND,), 18: (MAIN_HAND,), 19: (OFF_HAND,),
}
TWO_HAND = 15

# tipi di statistica (coppie da col 28): 11 forza, 12 agilità, 13 resistenza, 14 saggezza
STR, AGI, STA, WIS = 11, 12, 13, 14


# campo dell'eroe con l'aspetto dell'oggetto indossato in ogni posizione: il valore è la voce dell'oggetto
# (itemdisplayinfo ha la stessa chiave di items.tbl).
# Il client costruisce il modello (0x1400a5010 -> 0x140014300) dai campi 37..44 (armature), 45 mano
# principale, 47 mano secondaria, 49 distanza (0x140013b80 attacca l'arma alla mano 0/1/2).
# (verificati in gioco: 37 testa, 41 gambe, 42 piedi, 45/47 armi; 39 e 40 sono maglia e petto ma il 40
# si disegna sopra, quindi il petto va nel 40; le spalle (38) il client le disegna solo con un'opzione
# che per l'eroe non attiva, 0x1400a51e4)
VISIBLE_FIELDS = {0: 37, 2: 38, 3: 39, 4: 40, 5: 41, 6: 42, 7: 43, 12: 44,
                  MAIN_HAND: 45, OFF_HAND: 47, RANGED: 49}


def visible_fields(c):
    """{campo: aspetto dell'oggetto} per il modello dell'eroe (0 = niente)."""
    f = {k: 0 for k in VISIBLE_FIELDS.values()}
    for it in equipped(c):
        if it["slot"] in VISIBLE_FIELDS:
            f[VISIBLE_FIELDS[it["slot"]]] = it["entry"]
    return f


# S->C 0x323 (0x1401040f0 -> vfunc +0x338 = 0x1400a0100): u64 eroe, poi 19 u32 scritti in questi campi,
# in quest'ordine; dopo il client ricostruisce il modello (vfunc +0x348), anche quello della finestra
# Character. I campi 24..29, 50, 51 (accanto alle armi) qui restano 0.
VISIBLE_PACKET_ORDER = (37, 38, 39, 40, 41, 42, 43, 44, 45, 24, 25, 47, 26, 27, 49, 28, 29, 51, 50)


def visible_packet(guid, c):
    f = visible_fields(c)
    return struct.pack("<Q", guid) + b"".join(struct.pack("<I", f.get(k, 0)) for k in VISIBLE_PACKET_ORDER)


def row(it):
    return loot.ITEMS.get(it["entry"])


def equipped(c):
    return [it for it in c.get("bag", []) if it["slot"] in EQUIP_SLOTS]


def at(c, slot):
    return next((it for it in c.get("bag", []) if it["slot"] == slot), None)


def why_not(c, it, slot):
    """Motivo per cui l'oggetto non si può indossare in quella posizione (None = si può)."""
    r = row(it)
    if r is None or r[1] not in (2, 4):
        return "non è equipaggiamento"
    if slot not in TYPE_SLOTS.get(r[11], ()):
        return f"posizione {slot} sbagliata per il tipo {r[11]}"
    if r[13] and not r[13] & (1 << c.get("kind", 1)):
        return "non adatto alla classe"
    if r[16] > c.get("level", 1):
        return f"serve il livello {r[16]}"
    return None


def ranged(c):
    """(danno min, max, ms) dell'arma a distanza indossata, None se non c'è."""
    it = at(c, RANGED)
    r = row(it) if it else None
    if r is None or r[1] != 2:
        return None
    return int(r[48]), int(r[49]), int(r[55])


def stats(c):
    """Somma delle statistiche dell'equipaggiamento indossato."""
    out = {"min": 0, "max": 0, "speed": 0, "armor": 0}
    out.update(base_stats(c))
    for it in equipped(c):
        r = row(it)
        if r is None:
            continue
        if it["slot"] == MAIN_HAND and r[1] == 2:
            out["min"], out["max"], out["speed"] = int(r[48]), int(r[49]), r[55]
        out["armor"] += r[54]
        for i in range(min(r[27], 10)):
            t, v = r[28 + 2 * i], r[29 + 2 * i]
            if t in out and isinstance(t, int) and t > 10:
                out[t] += v
    add_buffs(c, out)
    return out


BUFF_ATTR = {25: STR, 26: AGI, 27: STA, 28: WIS, 0: "armor"}


def base_stats(c):
    """Attributi propri dell'eroe, per classe (1 guerriero, 2 mago, 3 ranger, 4 monaco) e livello.
    Resistenza e forza+agilità sono uguali per tutte le classi: combat.hero_max_hp e weapon_roll ne
    tolgono la parte base, quindi vita e danno restano quelli di prima."""
    g = c.get("level", 1) - 1
    kind = c.get("kind", 1)
    total = 10 + 2 * g                      # forza + agilità
    second = 4 + g // 2
    if kind == 1:
        st, ag = total - second, second
    elif kind in (3, 4):
        st, ag = second, total - second
    else:
        st = total // 2
        ag = total - st
    wis = {2: 8 + 3 * g, 4: 6 + 2 * g}.get(kind, 3 + g)
    return {STR: st, AGI: ag, STA: 5 + 2 * g, WIS: wis}


def add_buffs(c, out):
    """Buff attivi (benedizioni, pergamene: vedi usable.py): [attributo, valore, percentuale?].
    Le percentuali valgono su attributi base + equipaggiamento."""
    now = time.time()
    for b in c.get("buffs", []):
        if b["until"] <= now:
            continue
        for attr, val, pct in b["mods"]:
            k = BUFF_ATTR.get(attr)
            if k is None:
                continue
            if pct:
                out[k] += out[k] * val // 100
            else:
                out[k] += val


class Equipment:
    def __init__(self, s, send_item, free_slot, on_change):
        self.s, self.send_item, self.free_slot, self.on_change = s, send_item, free_slot, on_change

    @property
    def hero(self):
        return self.s.hero

    def send_worn(self, items=None):
        """S->C 0x32e (0x140104aa0 -> 0x140093ba0): u32 -> +0x1050 (caselle della griglia della banca e
        della scheda Sell, vedi loot.store_cells), u32 -> +0x1054, u8 n, n x (u64 oggetto, dati oggetto);
        il client mette gli oggetti nelle loro posizioni e poi aggiorna l'eroe e le griglie (vfunc +0x380,
        +0x378)."""
        worn = equipped(self.hero) if items is None else items
        d = struct.pack("<IIB", loot.store_cells(self.hero), 0, len(worn))
        d += b"".join(struct.pack("<Q", loot.item_guid(it)) + loot.item_data(it) for it in worn)
        self.s.send(0x32e, d)

    def move(self, it, slot):
        old = it["slot"]
        self.s.send(0x320, struct.pack("<QII", loot.item_guid(it), old, slot))
        it["slot"] = slot

    def unequip_to_bag(self, it):
        slot = self.free_slot(self.hero)
        if slot is None:
            return False
        self.move(it, slot)
        return True

    def on_equip(self, src, item_id, dst):
        c = self.hero
        it = next((x for x in c.get("bag", []) if x["id"] == item_id), None)
        if it is None or it["slot"] != src:
            log(f"equipaggia: oggetto {item_id} non trovato in posizione {src}")
            return
        if dst == ANY_BAG_SLOT:
            # togliere: nella finestra Character, doppio clic sull'oggetto indossato (primo della lista)
            if src not in EQUIP_SLOTS or not self.unequip_to_bag(it):
                log(f"togli {loot.name(it['entry'])}: zaino pieno")
                return
            log(f"tolto {loot.name(it['entry'])} (posizione {src} -> {it['slot']})")
            self.on_change()
            return
        if dst not in EQUIP_SLOTS:
            # da equipaggiamento a zaino (o tra posizioni dello zaino e della banca)
            if dst not in loot.bag_range(c) and dst not in loot.bank_range(c):
                log(f"sposta {loot.name(it['entry'])}: posizione {dst} non valida")
                return
            other = at(c, dst)
            if other and src in EQUIP_SLOTS and why_not(c, other, src):
                return
            self.s.send(0x320, struct.pack("<QII", loot.item_guid(it), src, dst))
            it["slot"] = dst
            if other:
                other["slot"] = src
            log(f"tolto {loot.name(it['entry'])} (posizione {src} -> {dst})")
            self.on_change()
            return
        err = why_not(c, it, dst)
        if err:
            log(f"equipaggia {loot.name(it['entry'])}: {err}")
            return
        r = row(it)
        # due mani: libera la mano secondaria; mano secondaria con un'arma a due mani: toglie quella
        if dst == MAIN_HAND and r[11] == TWO_HAND:
            off = at(c, OFF_HAND)
            if off and not self.unequip_to_bag(off):
                return
        if dst == OFF_HAND:
            main = at(c, MAIN_HAND)
            if main and row(main)[11] == TWO_HAND and not self.unequip_to_bag(main):
                return
        other = at(c, dst)
        self.s.send(0x320, struct.pack("<QII", loot.item_guid(it), src, dst))
        it["slot"] = dst
        if other:
            other["slot"] = src            # il client fa lo stesso scambio da solo
        log(f"indossato {loot.name(it['entry'])} (posizione {dst})"
            + (f", {loot.name(other['entry'])} torna nello zaino" if other else ""))
        self.on_change()
