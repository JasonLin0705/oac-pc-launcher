"""Abilità di classe: abilità iniziali, primi gradi sbloccati col livello, gradi superiori dai libri.

Ogni catena di gradi (spell_new col 29 = abilità base) appartiene a uno dei tre insiemi della classe
(character_class col 3..5). Le catene sono di tre tipi:
  - senza libro né talento per il grado I: l'abilità iniziale (Swift strike, fireball, Rapid shot, Arrow of faith);
  - grado I da un libro del maestro di classe di livello 1 o 3 (Courage, Pounding Glow, Energy Field, Frostbolt,
    Sneak, Shadow strike, Blessing of Vitality, Rapid healing): qui li diamo da soli al livello del libro;
  - grado I da un talento (talents.py).
I gradi II e oltre si imparano con i libri (items: col 13 maschera di classe 1 << classe, col 16 livello,
col 19 abilità richiesta, col 58 abilità "Learn X" con effetto "Learn Spell" misc = grado insegnato).
Il grado imparato sostituisce il precedente: hero["ranks"] = {abilità base: grado più alto}.
"""
import struct

import tables
import talents
from common import log

SPELLS = {r[0]: r for r in tables.load("spell_new")[1]}
_EFFECTS = {r[0]: r for r in tables.load("spell_effect")[1]}
_ITEMS = tables.load("items")[1]


def base(spell):
    r = SPELLS.get(spell)
    return (r[29] or spell) if r else spell


def rank(spell):
    r = SPELLS.get(spell)
    return r[6] if r else 0


# libri: grado insegnato -> livello richiesto
BOOK_LEVEL = {}
for _it in _ITEMS:
    _s = SPELLS.get(_it[58])
    if not _s:
        continue
    for _e in _s[33:38]:
        _x = _EFFECTS.get(_e)
        if _x and _x[22].startswith("Learn Spell"):
            BOOK_LEVEL.setdefault(_x[11], _it[16])

_TALENT_SPELLS = {s for t in talents.TALENTS.values() for s in t.spells}


def class_sets(kind):
    return set(talents.CLASS_TREES.get(kind, ()))


def is_class_spell(spell):
    r = SPELLS.get(spell)
    return bool(r) and any(r[1] in sets for sets in talents.CLASS_TREES.values())


def _starting():
    """classe -> [(grado I, livello)] delle catene che non vengono dai talenti."""
    out = {}
    for kind, sets in talents.CLASS_TREES.items():
        lst = []
        for r in SPELLS.values():
            if r[1] in sets and r[6] == 1 and base(r[0]) == r[0] and r[0] not in _TALENT_SPELLS:
                lst.append((r[0], BOOK_LEVEL.get(r[0], 1)))
        out[kind] = sorted(lst, key=lambda x: (x[1], x[0]))
    return out


STARTING = _starting()


def level_spells(c):
    """Primi gradi che l'eroe ha per classe e livello (abilità iniziale e quelle dei libri di 1° e 3° livello)."""
    lvl = c.get("level", 1)
    return [s for s, need in STARTING.get(c.get("kind", 1), []) if lvl >= need]


def upgrade(c, spell):
    """Il grado più alto imparato dai libri per la catena di spell (o spell stesso)."""
    return c.get("ranks", {}).get(str(base(spell)), spell)


def learn(s, spell):
    """Libro di classe: impara il grado spell al posto del precedente. True se imparato."""
    c = s.hero
    r = SPELLS[spell]
    if r[1] not in class_sets(c.get("kind", 1)):
        log(f"{r[3]}: abilità di un'altra classe")
        return False
    known = s.known_spells()
    if spell in known:
        log(f"{r[3]}: già conosciuta")
        return False
    b = base(spell)
    have = next((x for x in known if base(x) == b), None)
    need = BOOK_LEVEL.get(spell, 1)
    if c.get("level", 1) < need:
        log(f"{r[3]}: serve il livello {need}")
        return False
    if r[6] > 1:
        if have is None:
            log(f"{r[3]}: serve prima il grado precedente")
            return False
        if rank(have) >= r[6]:
            log(f"{r[3]}: conosci già un grado uguale o superiore")
            return False
        if rank(have) < r[6] - 1:
            log(f"{r[3]}: serve prima il grado {r[6] - 1}")
            return False
    elif b in _TALENT_SPELLS:
        log(f"{r[3]}: si sblocca con i talenti")
        return False
    # ordine: grado nuovo, pulsante, poi via il vecchio (togliendolo il client svuota i pulsanti che lo
    # contengono e manda 0x240 con 0: se il pulsante ha già il nuovo grado non succede)
    s.send(0x297, struct.pack("<I", spell))
    s.place_spell(spell, have)                 # prima di aggiornare i gradi: trova il pulsante del vecchio
    c.setdefault("ranks", {})[str(b)] = spell
    if have is not None:
        s.send(0x298, struct.pack("<I", have))
    log(f"imparata {r[3]} ({spell}){' al posto di ' + SPELLS[have][3] if have else ''}")
    s.save()
    return True
