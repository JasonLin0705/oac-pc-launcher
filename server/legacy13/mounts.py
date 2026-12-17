"""Cavalcature: permesso della razza, cattura con la trappola, legame, evocazione.

Come funziona nel gioco:
  1. Permesso: Emma (3579, Mount Association, mappa 13) vende gratis "Riding Permit for <razza>"
     (items class 14/1). Usato, insegna l'abilità passiva "<razza>'s Riding Permission" (skillset 102:
     6995 umani, 6996 elfi, 6997 orchi, 6998 non morti, 7393 Mendel). Si impara solo il permesso della
     propria razza.
  2. Cattura: la "Capture Trap" (8329, effetto "Capture mount" base 30 = 30%) o la "Bond Stone"
     (8328, 5%) usate su una creatura "Trappable Mount". L'id della creatura è lo stesso id di
     mountprototype: se riesce, la creatura sparisce e nello zaino arriva il "Bond: X" corrispondente.
  3. Legame: "Bond: X" (items class 14/0) lancia "Learn X": effetto "Learn Spell" misc = abilità della
     cavalcatura (skillset 101, scheda Mount della finestra Spells).
  4. Evocazione: Use nella scheda Mount -> C->S 0x243 abilità. Serve il permesso della propria razza e
     la cavalcatura deve essere del tipo della razza (cavalli umani, cervi elfi, leoni orchi, cani non
     morti, cincillà Mendel; orsi, lupi e incubi per tutti). Lancio di col 16 ms (3 s): si annulla se
     l'eroe si muove o combatte. Poi si sale: effetto "MOUNT: <base..., misc: model id" misc =
     mountprototype, "MOUNT: Speedup" base = % di velocità in più.
  Si scende rilanciando l'abilità, con Cancel sull'icona dell'aura, attaccando, lanciando un'abilità,
  morendo.

Pacchetti:
  S->C 0x750 (0x14010c800) u64 unità, u32 mountprototype, 4 x u32 0   sale in groppa (SetMount 0x1400b7790)
  S->C 0x751 u64 unità                                                scende
  S->C 0x246 SPELL_START u64 lanciatore, u32 abilità, u32 ms, u32 0, bersaglio (u32 0, u64, 3f)
  S->C 0x247 SPELL_GO    u64 lanciatore, u32 abilità, u32 0, f 0, bersaglio, u8 0
  S->C 0x297 u32 abilità                                              abilità imparata
  campo 20 dell'eroe = velocità in più (float, velocità = 6 x (1 + campo))
"""
import asyncio
import random
import struct
import time

import tables
from common import log

SPELLS = {r[0]: r for r in tables.load("spell_new")[1]}
EFFECTS = {r[0]: r for r in tables.load("spell_effect")[1]}
ITEMS = {r[0]: r for r in tables.load("items")[1]}

SKILLSET_MOUNT = 101
SPEED_FIELD = 20
CAPTURE_RANGE = 10.0
CLAIM_SECONDS = 300             # la cavalcatura catturata resta da raccogliere per 5 minuti
CAPTURE_RESPAWN = 300           # secondi prima che la creatura catturata ricompaia

# razza (character_race) -> (abilità del permesso, parola nei nomi)
PERMITS = {0: (6995, "Human"), 1: (6996, "Elf"), 2: (6997, "Orc"), 3: (6998, "Undead"), 7: (7393, "Mendel")}
PERMIT_SPELLS = {v[0]: k for k, v in PERMITS.items()}
# tipo di cavalcatura -> razza, dal nome dell'abilità
FAMILY = [(("horse", "destrier"), 0), (("deer", "stag", "buck", "reindeer", "mother tree"), 1),
          (("lion",), 2), (("dog",), 3), (("chinchilla", "eothenomy", "snow ball"), 7)]


def _effects(spell):
    r = SPELLS.get(spell)
    return [EFFECTS[e] for e in (r[33:38] if r else []) if e in EFFECTS]


def _mounts():
    """abilità -> (mountprototype, % velocità)"""
    out = {}
    for sid, r in SPELLS.items():
        if r[1] != SKILLSET_MOUNT:
            continue
        proto = speed = None
        for e in _effects(sid):
            if e[22].startswith("MOUNT: <base"):
                proto = e[11]
            elif e[22].startswith("MOUNT: Speedup"):
                speed = e[9]
        if proto:
            out[sid] = (proto, speed or 0)
    return out


MOUNT_SPELLS = _mounts()
PROTO_SPELL = {p: s for s, (p, _) in MOUNT_SPELLS.items()}


def _bonds():
    """abilità della cavalcatura -> oggetto del legame"""
    out = {}
    for iid, r in ITEMS.items():
        for e in _effects(r[58]):
            if e[22].startswith("Learn Spell") and e[11] in MOUNT_SPELLS:
                out.setdefault(e[11], iid)
    return out


BOND_ITEM = _bonds()


def family(spell):
    """Razza che può cavalcare questa cavalcatura (None = tutte)."""
    n = SPELLS[spell][3].lower()
    return next((race for words, race in FAMILY if any(w in n for w in words)), None)


def f2u(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


class Mounts:
    def __init__(self, s):
        self.s = s
        self.mounted = None      # abilità della cavalcatura su cui si è
        self.casting = None      # task del lancio in corso
        self.cast_pos = None

    # --- imparare (oggetti "Learn Spell") ---------------------------------------------------
    def can_learn(self, spell):
        race = self.s.hero.get("race", 0)
        r = SPELLS.get(spell)
        if r is None:
            return False
        if spell in PERMIT_SPELLS and PERMIT_SPELLS[spell] != race:
            log(f"{r[3]}: non è il permesso della razza dell'eroe")
            return False
        if r[1] == 102 and "Riding Skill" in r[3]:
            word = PERMITS.get(race, (0, ""))[1]
            if not r[3].startswith(word):
                log(f"{r[3]}: non è l'equitazione della razza dell'eroe")
                return False
        return True

    def learn(self, spell):
        import skills
        if skills.is_class_spell(spell):           # libri delle abilità di classe
            return skills.learn(self.s, spell)
        learned = self.s.hero.setdefault("learned", [])
        if spell in learned or spell in self.s.known_spells():
            log(f"{SPELLS[spell][3]}: già conosciuta")
            return False
        import crafting
        mine, _ = crafting.profession(self.s.known_spells())
        other = crafting.PROF_OF.get(spell) or (crafting.CREATION.get(spell) or [0] * 42)[41]
        if mine and other and other != mine:
            log(f"{SPELLS[spell][3]}: si può avere un solo mestiere")
            return False
        learned.append(spell)
        self.s.send(0x297, struct.pack("<I", spell))
        log(f"imparata {SPELLS[spell][3]} ({spell})")
        self.s.crafting.send_fields()
        return True

    # --- evocazione -------------------------------------------------------------------------
    def on_cast(self, spell):
        """True se l'abilità è una cavalcatura (gestita qui)."""
        if spell not in MOUNT_SPELLS:
            return False
        if self.mounted:
            self.dismount("rilanciata")
            return True
        if self.casting:
            return True
        race = self.s.hero.get("race", 0)
        known = self.s.known_spells()
        if spell not in known:
            log(f"cavalcatura {spell} non conosciuta")
            return True
        if PERMITS.get(race, (None,))[0] not in known:
            log(f"{SPELLS[spell][3]}: serve il permesso di cavalcare della razza")
            return True
        fam = family(spell)
        if fam is not None and fam != race:
            log(f"{SPELLS[spell][3]}: cavalcatura di un'altra razza")
            return True
        if self.s.combat.in_combat():
            log(f"{SPELLS[spell][3]}: non in combattimento")
            return True
        ms = SPELLS[spell][16]
        g = self.s.hero_guid
        x, y, z = self.s.hero.get("pos", [0, 0, 0])
        tgt = struct.pack("<IQ3f", 0, g, x, y, z)
        self.s.send(0x246, struct.pack("<QIII", g, spell, ms, 0) + tgt)
        self.cast_pos = (x, z)
        self.casting_spell = spell
        self.casting = asyncio.ensure_future(self._cast(spell, ms / 1000, tgt))
        log(f"evoca {SPELLS[spell][3]}: {ms} ms")
        return True

    async def _cast(self, spell, secs, tgt):
        try:
            await asyncio.sleep(secs)
        except asyncio.CancelledError:
            return
        self.casting = None
        self.s.send(0x247, struct.pack("<QIIf", self.s.hero_guid, spell, 0, 0.0) + tgt + b"\0")
        self.mount(spell)

    def interrupt(self, why):
        if self.casting:
            self.casting.cancel()
            self.casting = None
            self.s.send(0x24d, struct.pack("<QII", self.s.hero_guid, self.casting_spell, 0))
            log(f"evocazione interrotta ({why})")

    def mount(self, spell):
        proto, speed = MOUNT_SPELLS[spell]
        g = self.s.hero_guid
        self.mounted = spell
        self.s.send(0x750, struct.pack("<QIIIII", g, proto, 0, 0, 0, 0))
        self.s.send(0x291, struct.pack("<QQIIIIBI", g, g, spell, 0, 0, 0, 0, 1))
        self.set_speed(speed / 100)
        log(f"in groppa a {SPELLS[spell][3]} (modello {proto}, +{speed}% velocità)")

    def dismount(self, why=""):
        self.interrupt(why)
        if not self.mounted:
            return
        g = self.s.hero_guid
        spell, self.mounted = self.mounted, None
        self.s.send(0x751, struct.pack("<Q", g))
        self.s.send(0x293, struct.pack("<QQII", g, g, spell, 0))
        self.set_speed(0.0)
        log(f"sceso da {SPELLS[spell][3]}" + (f" ({why})" if why else ""))

    def set_speed(self, bonus):
        import combat
        self.s.send(0x10e, combat.value_update(self.s.hero_guid, {SPEED_FIELD: f2u(bonus)}))

    def on_move(self):
        if self.casting and self.cast_pos:
            x, _, z = self.s.hero.get("pos", [0, 0, 0])
            if (x - self.cast_pos[0]) ** 2 + (z - self.cast_pos[1]) ** 2 > 1.0:
                self.interrupt("l'eroe si è mosso")

    # --- cattura ----------------------------------------------------------------------------
    def capture(self, target, chance, anywhere=False):
        """Trappola usata sulla creatura target. Restituisce False se non si può usare (l'oggetto
        resta), True se usata (riuscita o no)."""
        cr = self.s.creatures.get(target) if target else None
        if cr is None or cr.dead or cr.entry not in PROTO_SPELL or getattr(cr, "captured", False):
            log("trappola: serve come bersaglio una cavalcatura catturabile")
            return False
        hx, _, hz = self.s.hero.get("pos", [0, 0, 0])
        if not anywhere and (cr.pos[0] - hx) ** 2 + (cr.pos[2] - hz) ** 2 > CAPTURE_RANGE ** 2:
            log("trappola: creatura troppo lontana")
            return False
        spell = PROTO_SPELL[cr.entry]
        bond = BOND_ITEM.get(spell)
        if bond is None:
            log(f"trappola: nessun legame per {SPELLS[spell][3]}")
            return False
        roll = random.randint(1, 100)
        if roll > chance:
            log(f"trappola: {SPELLS[spell][3]} è scappata ({roll} > {chance}%)")
            return True
        # come nel gioco originale l'oggetto non va nello zaino: la cavalcatura resta lì, luccica e
        # chi l'ha catturata la raccoglie (bottino solo suo) entro CLAIM_SECONDS, poi sparisce
        # il client lascia raccogliere solo dalle creature morte (vfunc +0x238 = +0x558 bit 0, controllata
        # al clic in 0x14008a410): la cavalcatura catturata si accascia (0x204) e resta lì, luccicante
        cr.captured = True
        cr.hp = 0
        import wildmounts
        if wildmounts.is_wild(cr):
            wildmounts.on_captured(cr)       # si ferma e si accascia per tutti; sparisce raccolta o dopo 5 min
        else:
            import combat
            self.s.send(0x106, combat.status(cr.guid, cr.level, 0, cr.max_hp))   # vita 0: si accascia
            self.s.send(0x204, struct.pack("<Q", cr.guid))
            asyncio.get_running_loop().call_later(CLAIM_SECONDS, self.on_claimed, cr)
        # dopo 0x204 (che azzera il luccichio, 0x140074540): bottino solo di chi l'ha catturata
        self.s.loot[cr.guid] = {"money": 0, "items": [{"entry": bond, "count": 1}], "capture": True}
        self.s.send(0x305, struct.pack("<QI", cr.guid, 1))
        log(f"trappola: catturata {SPELLS[spell][3]} ({roll} <= {chance}%) a {tuple(round(v, 1) for v in cr.pos)}: "
            f"resta lì da raccogliere (oggetto {bond})")
        return True

    def on_claimed(self, cr):
        """Bottino della cattura raccolto (o tempo scaduto): la cavalcatura sparisce."""
        import wildmounts
        if not getattr(cr, "captured", False):
            return
        if wildmounts.is_wild(cr):
            wildmounts.on_claimed(cr)
            return
        cr.captured, cr.dead = False, True
        self.s.loot.pop(cr.guid, None)
        if self.s.creatures.pop(cr.guid, None) is not None:
            self.s.send(0x10c, struct.pack("<Q", cr.guid))
        asyncio.get_running_loop().call_later(CAPTURE_RESPAWN, self._respawn, cr)

    def _respawn(self, cr):
        cr.hp, cr.dead = cr.max_hp, False
        hx, _, hz = self.s.hero.get("pos", [0, 0, 0])
        if (cr.pos[0] - hx) ** 2 + (cr.pos[2] - hz) ** 2 <= 60 ** 2:
            self.s.creatures[cr.guid] = cr
            self.s.send(0x102, struct.pack("<Q", cr.guid) + cr.data())
