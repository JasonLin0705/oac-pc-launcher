"""Morte e resurrezione dell'eroe.

Pacchetti (ricavati da OrderAndChaos.exe e provati in gioco):
  S->C 0x106 UPDATE_OBJECT_STATUS con vita 0   l'eroe cade, i pulsanti delle abilità diventano rossi;
                                 dopo ~5 s il client apre la finestra "You are dead! You lost N Copper"
                                 con "Revive here for N Hero Emblem(s)!" e "Revive from cemetery"
  C->S 0x603 (vuoto)             "Revive from cemetery" (0x14010ffe0, chiamato da 0x1402b2ce7)
  C->S 0xa02 (0x1400f9400)       "Revive here": il client lo manda solo se ha abbastanza emblemi
                                 (0x1402b2bef: valuta 8 >= costo, altrimenti messaggio 0x106e). Questa
                                 versione della finestra (stato 4, costo da 0x054) si apre solo se
                                 l'ultimo che ha colpito l'eroe (+0x8850, dai colpi 0x206) è una
                                 creatura (0x14008a410 -> 0x1400723a0 cerca il suo creature_proto).
  C->S 0x04a u32 2               pulsante verde dell'altra versione (morte senza uccisore: costo 0,
                                 0x1402b28f0): la trattiamo come "Revive here"
  S->C 0x054 (0x1400f8d40)       u8, u8, u8, u32, u32, u32 costo in emblemi della resurrezione sul posto
                                 (globale 0x140d1d424, mostrato nella finestra)
  S->C 0x105 OBJECT_REVIVE       u64 unità: l'eroe si rialza
Cimiteri: map_graveyard.tbl (id, x, altezza, z, orientamento, ?, mappa, ?): si va al più vicino sulla
stessa mappa (se la mappa non ne ha, si risorge sul posto).
Regole nostre: niente rame perso (la finestra dice "You lost 0 Copper"); al cimitero si torna con
metà della vita, sul posto con tutta.
"""
import math
import struct

import currency
import tables
from common import log

REVIVE_HERE_EMBLEMS = 2
CEMETERY_HP = 0.5
GRAVEYARDS = tables.load("map_graveyard")[1]


def cost_packet():
    return struct.pack("<BBBIII", 0, 0, 0, 0, 0, REVIVE_HERE_EMBLEMS)


def nearest_graveyard(map_id, pos):
    best = None
    for r in GRAVEYARDS:
        if r[6] != map_id:
            continue
        d = (r[1] - pos[0]) ** 2 + (r[3] - pos[2]) ** 2
        if best is None or d < best[0]:
            best = (d, r)
    return best[1] if best else None


def reopen(s):
    """La finestra si è chiusa senza resurrezione: rialza e rifà cadere l'eroe, così il client la
    riapre."""
    s.send(0x105, struct.pack("<Q", s.hero_guid))
    s.combat.hero_died()


def on_cemetery(s):
    cb = s.combat
    if not cb.dead:
        return
    c = s.hero
    g = nearest_graveyard(c.get("map", 1), c.get("pos", [0, 0, 0]))
    hp = int(cb.hero_max() * CEMETERY_HP)
    if g is None:
        log("resurrezione: nessun cimitero su questa mappa, sul posto")
        cb.revive(hp)
        return
    log(f"resurrezione al cimitero {g[0]} ({math.dist((g[1], g[3]), (c['pos'][0], c['pos'][2])):.0f} m)")
    # prima il viaggio, poi la resurrezione a mappa caricata (on_map_loaded): dopo 0x105 il client
    # rimanda la vecchia posizione con un MOVE_STOP, che sovrascriverebbe quella del cimitero
    s.revive_after_load = hp
    s.teleport.go(g[6], (g[1], g[2], g[3]), g[4])


def on_map_loaded(s):
    hp = getattr(s, "revive_after_load", None)
    if hp is not None:
        s.revive_after_load = None
        s.combat.revive(hp)


def on_revive_here(s):
    cb = s.combat
    if not cb.dead:
        return
    if currency.get(s.hero, currency.EMBLEMS) < REVIVE_HERE_EMBLEMS:
        log(f"resurrezione sul posto: servono {REVIVE_HERE_EMBLEMS} emblemi")
        reopen(s)
        return
    currency.give(s, currency.EMBLEMS, -REVIVE_HERE_EMBLEMS, "resurrezione sul posto")
    cb.revive(cb.hero_max())
    s.save()
