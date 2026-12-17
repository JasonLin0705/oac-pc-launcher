"""Albero dei talenti (finestra Spells -> Talents del client).

Tabelle: character_class (classe -> 3 insiemi di abilità: i primi due sono i due alberi, es. guerriero
114 Battle e 115 Guardian), spell_talent (id, fila 1..8, colonna 1..3, insieme, punti richiesti
nell'albero, talento richiesto, ?, ?, gradi massimi, poi 5 x (abilità del grado, 4 u32), icona,
testo, ...).

Pacchetti (ricavati da OrderAndChaos.exe):
  campo 59 dell'eroe          punti talento da spendere ("Usable points", 0x1402bd860)
  SMSG_SPELL_INIT 0x242       dopo le abilità conosciute (0x1401160e0): 3 x (u32 insieme, u32 punti
                              spesi in quell'albero), u32 n, n x (u32 talento, u32 grado)
  C->S 0x2c0                  u32 talento, u32 gradi da aggiungere (0x140115770)
  S->C 0x2c1                  u32 talento, u32 grado, u32 punti aggiunti (sommati ai punti spesi
                              nell'albero; 0 = nessun cambiamento) (0x140118320)
  C->S 0x2c4                  (vuoto) azzera i talenti (0x140115920)
  S->C 0x2c5                  u64, poi il blocco talenti come in 0x242 (0x140118630)
  S->C 0x297 / 0x298          u32 abilità: aggiunta / tolta dalle abilità conosciute (0x140118070)
  S->C 0x241                  u32 pulsante (0..5), u32 abilità, u8 0, u16 0: abilità su un pulsante
                              della barra (0x140118110)
Il primo punto arriva al livello 5, poi uno per livello (fila n: 5 x (n-1) punti nell'albero).
"""
import struct

import spells
import tables

FIELD_POINTS = 59
FIRST_LEVEL = 5

CLASS_TREES = {r[0]: (r[3], r[4], r[5]) for r in tables.load("character_class")[1]}


class Talent:
    def __init__(self, r):
        self.id, self.tier, self.column, self.tree = r[0], r[1], r[2], r[3]
        self.need_points, self.parent, self.max_rank = r[4], r[5], r[8]
        self.spells = [r[9 + 5 * i] for i in range(5) if r[9 + 5 * i]][:self.max_rank]


TALENTS = {r[0]: Talent(r) for r in tables.load("spell_talent")[1]}


def total_points(level):
    return max(0, level - FIRST_LEVEL + 1)


def free_points(c):
    """Punti da spendere dell'eroe c (dizionario del personaggio)."""
    return max(0, total_points(c.get("level", 1)) - sum(c.get("talents", {}).values()))


def spells_of(c):
    return [TALENTS[int(t)].spells[r - 1] for t, r in c.get("talents", {}).items() if r > 0]


class Talents:
    def __init__(self, s, log):
        self.s, self.log = s, log

    @property
    def hero(self):
        return self.s.hero

    def ranks(self):
        return self.hero.setdefault("talents", {})      # "id talento" -> grado

    def trees(self):
        return CLASS_TREES.get(self.hero.get("kind", 1), (0, 0, 0))

    def spent(self, tree=None):
        return sum(r for t, r in self.ranks().items()
                   if tree is None or TALENTS[int(t)].tree == tree)

    def free(self):
        return free_points(self.hero)

    def spells(self):
        """Abilità date dai talenti (il grado attuale di ciascuno)."""
        return spells_of(self.hero)

    def block(self):
        """Blocco talenti di SMSG_SPELL_INIT / 0x2c5."""
        d = b"".join(struct.pack("<II", t, self.spent(t) if t else 0) for t in self.trees())
        rk = [(int(t), r) for t, r in self.ranks().items() if r > 0]
        return d + struct.pack("<I", len(rk)) + b"".join(struct.pack("<II", t, r) for t, r in rk)

    def why_not(self, tal):
        if tal is None or tal.tree not in self.trees()[:2]:
            return "talento non della classe"
        rank = self.ranks().get(str(tal.id), 0)
        if rank >= tal.max_rank:
            return "grado massimo"
        if self.free() <= 0:
            return "nessun punto"
        if self.spent(tal.tree) < tal.need_points:
            return f"servono {tal.need_points} punti nell'albero"
        if tal.parent and self.ranks().get(str(tal.parent), 0) <= 0:
            return f"serve prima il talento {tal.parent}"
        return None

    def send_points(self):
        from combat import value_update
        self.s.send(0x10e, value_update(self.s.hero_guid, {FIELD_POINTS: self.free()}))

    def on_learn(self, tid, count=1):
        tal = TALENTS.get(tid)
        start = rank = self.ranks().get(str(tid), 0)
        for _ in range(count):
            err = self.why_not(tal)
            if err:
                self.log(f"talento {tid}: grado {rank + 1} non imparato ({err})")
                break
            rank += 1
            self.ranks()[str(tid)] = rank
        if rank == start:
            self.s.send(0x2c1, struct.pack("<III", tid, rank, 0))
            return
        old = tal.spells[start - 1] if start else None
        new = tal.spells[rank - 1]
        if old and old != new:
            self.s.send(0x298, struct.pack("<I", old))
        self.s.send(0x297, struct.pack("<I", new))
        # il terzo u32 sono i punti aggiunti: il client li somma ai punti spesi nell'albero (sblocca le file)
        self.s.send(0x2c1, struct.pack("<III", tid, rank, rank - start))
        self.send_points()
        self.log(f"talento {tid} grado {rank}: {spells.name(new)} ({self.free()} punti rimasti)")
        if not spells.passive(new):
            self.s.place_spell(new, old)

    def on_reset(self):
        keep = set(self.s.starter_spells())     # es. Lacerate I: talento ma anche abilità iniziale
        for sp in self.spells():
            if sp in keep:
                continue
            self.s.send(0x298, struct.pack("<I", sp))
            self.s.unplace_spell(sp)
        self.ranks().clear()
        self.s.send(0x2c5, struct.pack("<Q", 0) + self.block())
        self.send_points()
        self.log("talenti azzerati")
