"""Usare oggetti dello zaino (pozioni, cibo, sacchetti di emblemi, ...).

Il client (pulsante Use del popup dell'oggetto) manda
  C->S 0x329 u32 posizione nello zaino, u64 oggetto, u32 1, u64 bersaglio (0 = se stessi), 12 byte a 0

items col 58 = abilità lanciata dall'oggetto, col 59 = quando (1 = all'uso). L'abilità (spell_new,
vedi spells.py) dice cosa fa: col 17 ricarica (ms), col 31 durata (ms), col 32 intervallo dei tick
(ms), effetti col 33..37. spell_effect: 9 valore base, 10 valore casuale in più, 11 misc,
22 descrizione. Effetti gestiti:
  "Health"                   cura base + rand(0..col 10)               (pozioni)
  "Health by PCT"            cura col 9 % della vita massima
  "Eat" / "Periodic Health"  aura: cura col 9 ogni col 32 ms per col 31 ms; il cibo si interrompe se
                             l'eroe si muove o combatte. "Drink" = mana nel tempo.
                             S->C 0x252 u64 unità: si siede a mangiare; 0x253 u64 unità: si rialza
                             (stesso gestore 0x1401179f0: evento 0x7000 con l'animazione 7 / 0x800)
  "Mod Currency"             valuta misc + base (es. Hero Emblem, Package of Hero Emblems)
  "Product" (Gift Bag)       il contenuto è scritto nella descrizione dell'oggetto ("Includes: ...",
                             vedi contents); col 1 = 964 è una ricetta di spell_creation, non c'entra
  "Modifier Attribute" / "Modify Attribute Percent" / "Modifier Attribute by PCT"  (pergamene,
                             benedizioni) buff per col 31 ms: attributo misc (25 forza, 26 agilità,
                             27 resistenza, 28 saggezza, 0 armatura) + base (o + base %). Salvati in
                             hero["buffs"], contano in equipment.stats. Gli altri attributi (89
                             resilienza, 82, 32/34/40 delle torte...) si mostrano ma non fanno niente.
                             S->C 0x291 AURA_ADD (0x140117cd0 -> 0x1400b4960): u64 unità, u64 chi
                               l'ha lanciata, u32 abilità, u32 ?, u32 durata rimasta (ms), u32 ?, u8 ?,
                               u32 ? (aura +0 lanciatore, +8 abilità, +0xc, +0x20 = adesso + durata,
                               +0x10, +0x18 byte, +0x14; con stesso lanciatore e abilità aggiorna)
                             S->C 0x293 AURA_REMOVE (0x140117d80): u64 lanciatore, u64 unità,
                               u32 abilità, u32 ?
                             C->S 0x290 AURA_CANCEL u32 abilità (icona sotto il ritratto -> Cancel)
  "Learn Spell"              insegna l'abilità misc (legami, permessi, equitazione: vedi mounts.py).
                             Le abilità di equitazione (skillset 102) non hanno effetti: servono solo
                             come requisito (items col 19/20) dei legami.
  "Capture mount"            trappola sulla creatura bersaglio, base = % di riuscita (mounts.py)
  "Teleport Spot"            pergamena di teletrasporto: dopo il lancio (col 16, 6 s, barra di lancio
                             S->C 0x246; muoversi la interrompe con 0x24d) porta l'eroe al punto misc
                             di teleport_spot. L'oggetto si consuma solo a teletrasporto avvenuto.
  "Power Recover"            pozioni di mana: base punti di mana (solo per chi usa il mana)
  "Reset Talent"             Reset Scroll: azzera i talenti (talents.on_reset)
Gli altri (ricette, libri di sintesi, fuochi d'artificio) non sono ancora gestiti:
l'oggetto non viene consumato.
"""
import asyncio
import random
import re
import struct
import time

import currency
import loot
import power
import tables
from common import log

SPELLS = {r[0]: r for r in tables.load("spell_new")[1]}
EFFECTS = {r[0]: r for r in tables.load("spell_effect")[1]}
ON_USE = 1


def effects(spell):
    r = SPELLS.get(spell)
    return [EFFECTS[e] for e in (r[33:38] if r else []) if e in EFFECTS]


DESC = {r[0]: r[-1] for r in tables.load("String_Item_en")[1]}
_BY_NAME = {}
for _e in sorted(loot.ITEMS):
    _BY_NAME.setdefault(loot.name(_e), _e)


def contents(entry):
    """Contenuto di un sacchetto dalla sua descrizione (items col 71): "Includes: Saintly Blessing
    (Big) x 5, Morale Blessing x 5, Power Blessing x 5." -> [(voce, quantità)]. Senza descrizione
    (es. i Gift Bag 6554..6556) si usa quella del primo oggetto con lo stesso nome."""
    text = DESC.get(loot.ITEMS[entry][71]) or ""
    if "Includes:" not in text:
        same = _BY_NAME.get(loot.name(entry))
        text = DESC.get(loot.ITEMS[same][71]) or "" if same and same != entry else ""
    if "Includes:" not in text:
        return []
    out = []
    for part in text.split("Includes:", 1)[1].rstrip(" .").split(","):
        m = re.fullmatch(r"\s*(.+?)\s+x\s*(\d+)\s*", part)
        if not m or m.group(1) not in _BY_NAME:
            return []
        out.append((_BY_NAME[m.group(1)], int(m.group(2))))
    return out


class Usable:
    def __init__(self, s):
        self.s = s
        self.cooldown = {}      # abilità -> istante in cui si può riusare
        self.over_time = None   # task della cura nel tempo (cibo)
        self.casting = None     # pergamena di teletrasporto in lancio
        self.cast_pos = None

    def on_use(self, slot, item_guid, target=0):
        bag = self.s.hero.get("bag", [])
        it = next((x for x in bag if loot.item_guid(x) == item_guid), None)
        if it is None or it["slot"] < loot.BAG_FIRST:
            log(f"usa: oggetto {item_guid:x} (posizione {slot}) non nello zaino")
            return
        row = loot.ITEMS[it["entry"]]
        spell, when = row[58], row[59]
        if not spell or when != ON_USE or spell not in SPELLS:
            log(f"usa {loot.name(it['entry'])}: non si usa (abilità {spell}, quando {when})")
            return
        if row[16] > self.s.hero.get("level", 1):
            log(f"usa {loot.name(it['entry'])}: serve il livello {row[16]}")
            return
        # items col 19 / col 20: abilità che bisogna conoscere (legami: equitazione "Any one of Riding
        # Skill I..III" o quella della razza; libri: il grado I; manuali: il mestiere, es. Primary Garment)
        known = self.s.known_spells()
        need = [x for x in (row[19], row[20]) if x and x in SPELLS and x not in known]
        if need:
            log(f"usa {loot.name(it['entry'])}: serve {', '.join(SPELLS[x][3] for x in need)}")
            return
        now = time.monotonic()
        if self.cooldown.get(spell, 0) > now:
            log(f"usa {loot.name(it['entry'])}: in ricarica ancora {self.cooldown[spell] - now:.0f} s")
            return
        self.consumed = False
        self.target = target
        if not self.apply(spell, it):
            descs = [e[22] for e in effects(spell)]
            log(f"usa {loot.name(it['entry'])}: abilità {spell} ({SPELLS[spell][3]}) {descs} non gestita")
            return
        cd = SPELLS[spell][17] / 1000
        if cd:
            self.cooldown[spell] = now + cd
        if not self.consumed:
            self.s.take_item_at(it, 1)
        log(f"usato {loot.name(it['entry'])} (abilità {spell} {SPELLS[spell][3]})")
        self.s.save()

    def start_teleport(self, spell, it, spot, cast_ms):
        g = self.s.hero_guid
        tgt = struct.pack("<IQfff", 0, g, *self.s.hero.get("pos", [0, 0, 0]))
        if cast_ms:
            self.s.send(0x246, struct.pack("<QIII", g, spell, cast_ms, 0) + tgt)
        x, _, z = self.s.hero.get("pos", [0, 0, 0])
        self.cast_pos = (x, z)
        self.cast_spell = spell
        log(f"  teletrasporto verso {spot[1]} fra {cast_ms / 1000:.0f} s")

        async def run():
            try:
                await asyncio.sleep(cast_ms / 1000)
            except asyncio.CancelledError:
                return
            self.casting = None
            self.s.send(0x247, struct.pack("<QIIf", g, spell, 0, 0.0) + tgt + bytes(1))
            if it in self.s.hero.get("bag", []):
                self.s.take_item_at(it, 1)
            self.s.teleport.go(spot[2], spot[3:6], spot[6])
            log(f"teletrasportato a {spot[1]} (mappa {spot[2]})")
        self.casting = asyncio.ensure_future(run())

    def on_move(self):
        if self.casting and self.cast_pos:
            x, _, z = self.s.hero.get("pos", [0, 0, 0])
            if (x - self.cast_pos[0]) ** 2 + (z - self.cast_pos[1]) ** 2 > 1.0:
                self.casting.cancel()
                self.casting = None
                self.s.send(0x24d, struct.pack("<QII", self.s.hero_guid, self.cast_spell, 0))
                log("teletrasporto interrotto (l'eroe si è mosso)")

    def apply(self, spell, it=None):
        """Applica gli effetti dell'abilità all'eroe. False se nessun effetto è gestito (o se non si
        può: es. zaino pieno per un sacchetto regalo)."""
        cb = self.s.combat
        r = SPELLS[spell]
        done = False
        heal_tick = 0
        mana_tick = 0
        eat = False
        buff_mods = []
        for e in effects(spell):
            desc, base, rnd, misc = e[22], e[9], e[10], e[11]
            if desc == "Health":
                heal = base + random.randint(0, max(rnd, 0))
                cb.set_hero_hp(self.s.hero.get("hp", cb.hero_max()) + heal)
                log(f"  cura {heal}: vita {self.s.hero['hp']}/{cb.hero_max()}")
                done = True
            elif desc.startswith("Health by PCT"):
                heal = cb.hero_max() * base // 100
                cb.set_hero_hp(self.s.hero.get("hp", cb.hero_max()) + heal)
                log(f"  cura {heal} ({base}%): vita {self.s.hero['hp']}/{cb.hero_max()}")
                done = True
            elif desc in ("Eat", "Periodic Health"):
                heal_tick += base
                eat = eat or desc == "Eat"
                done = True
            elif desc == "Drink":
                mana_tick += base               # mana nel tempo (solo per chi usa il mana)
                eat = True
                done = True
            elif desc == "Product" and it is not None:
                items = contents(it["entry"])
                if not items:
                    continue
                free = sum(1 for i in loot.bag_range(self.s.hero)
                           if i not in {x["slot"] for x in self.s.hero.get("bag", [])})
                if free + (it["count"] == 1) < len(items):
                    log(f"  sacchetto: servono {len(items)} posti liberi nello zaino")
                    return False
                self.s.take_item_at(it, 1)        # prima, così il suo posto si libera
                self.consumed = True
                for e, n in items:
                    self.s.give_item(e, n)
                    log(f"  dal sacchetto: {loot.name(e)} x{n}")
                done = True
            elif desc.startswith("Modif") and r[31] > 0 and base and "Spell" not in desc:
                buff_mods.append((misc, base, "PCT" in desc or "Percent" in desc))
                done = True
            elif desc.startswith("Learn Spell"):
                if not self.s.mounts.can_learn(misc):
                    return False
                done = self.s.mounts.learn(misc) or done
                if not done:
                    return False
            elif desc == "Capture mount":
                if not self.s.mounts.capture(getattr(self, "target", 0), base):
                    return False
                done = True
            elif desc.startswith("Teleport Spot") and it is not None:
                import teleport
                spot = teleport.SPOTS.get(misc)
                if spot is None or self.casting:
                    return False
                self.start_teleport(spell, it, spot, r[16])
                self.consumed = True              # si consuma all'arrivo
                done = True
            elif desc.startswith("Power Recover") and not desc.startswith("Power Recover by"):
                pw = self.s.combat.power
                if pw.kind != 1:
                    log("  pozione di mana: questa classe non usa il mana")
                    return False
                gain = base + random.randint(0, max(rnd, 0))
                pw.set(pw.cur + gain)
                log(f"  mana +{gain}")
                done = True
            elif desc == "Reset Talent":
                self.s.talents.on_reset()
                done = True
            elif desc.startswith("Mod Currency"):
                if misc in currency.FIELDS:
                    currency.give(self.s, misc, base, "oggetto usato")
                    done = True
        if buff_mods:
            self.add_buff(spell, r[31], buff_mods)
        if heal_tick or mana_tick:
            self.start_over_time(heal_tick, r[32] or 2000, r[31] or 10000, eat, mana_tick)
        return done

    # --- buff (benedizioni, pergamene) ---

    def aura_add(self, spell, ms_left):
        g = self.s.hero_guid
        self.s.send(0x291, struct.pack("<QQIIIIBI", g, g, spell, 0, int(ms_left), 0, 0, 1))

    def aura_remove(self, spell):
        g = self.s.hero_guid
        self.s.send(0x293, struct.pack("<QQII", g, g, spell, 0))

    def add_buff(self, spell, duration_ms, mods):
        c = self.s.hero
        buffs = [b for b in c.get("buffs", []) if b["spell"] != spell]
        buffs.append({"spell": spell, "until": time.time() + duration_ms / 1000,
                      "mods": [list(m) for m in mods]})
        c["buffs"] = buffs
        self.aura_add(spell, duration_ms)
        self.s.combat.on_stats_change()
        log(f"  buff {SPELLS[spell][3]} per {duration_ms // 60000} min: {mods}")
        self.schedule_expiry()

    def cancel_buff(self, spell):
        c = self.s.hero
        if not any(b["spell"] == spell for b in c.get("buffs", [])):
            return
        c["buffs"] = [b for b in c["buffs"] if b["spell"] != spell]
        self.aura_remove(spell)
        self.s.combat.on_stats_change()
        log(f"buff annullato: {SPELLS.get(spell, [0] * 4)[3]}")
        self.schedule_expiry()
        self.s.save()

    def send_auras(self):
        """All'ingresso nel mondo: rimanda le aure dei buff ancora attivi."""
        now = time.time()
        for b in self.s.hero.get("buffs", []):
            if b["until"] > now:
                self.aura_add(b["spell"], (b["until"] - now) * 1000)
        self.schedule_expiry()

    def schedule_expiry(self):
        if getattr(self, "expiry", None):
            self.expiry.cancel()
        buffs = self.s.hero.get("buffs", [])
        if buffs:
            delay = max(0.0, min(b["until"] for b in buffs) - time.time())
            self.expiry = asyncio.get_running_loop().call_later(delay + 0.5, self.expire)

    def expire(self):
        c = self.s.hero
        now = time.time()
        gone = [b for b in c.get("buffs", []) if b["until"] <= now]
        if gone:
            c["buffs"] = [b for b in c["buffs"] if b["until"] > now]
            for b in gone:
                self.aura_remove(b["spell"])
                log(f"buff finito: {SPELLS.get(b['spell'], [0] * 4)[3]}")
            self.s.combat.on_stats_change()
        self.schedule_expiry()

    def start_over_time(self, per_tick, interval_ms, duration_ms, eat, mana_tick=0):
        self.stop_over_time()
        self.eat_pos = list(self.s.hero.get("pos", [0, 0, 0]))
        if eat:
            self.eating = True
            self.s.send(0x252, struct.pack("<Q", self.s.hero_guid))
        self.over_time = asyncio.get_running_loop().create_task(
            self._over_time(per_tick, interval_ms / 1000, duration_ms / 1000, eat, mana_tick))

    def stop_over_time(self, why=""):
        if self.over_time and not self.over_time.done():
            self.over_time.cancel()
            if why:
                log(f"  cura nel tempo interrotta ({why})")
        self.over_time = None
        if getattr(self, "eating", False):
            self.eating = False
            self.s.send(0x253, struct.pack("<Q", self.s.hero_guid))

    def on_move(self):
        """Il cibo si mangia da fermi."""
        if self.over_time and getattr(self.over_time, "eat", False):
            pos = self.s.hero.get("pos", [0, 0, 0])
            if sum((a - b) ** 2 for a, b in zip(pos, self.eat_pos)) > 1.0:
                self.stop_over_time("l'eroe si è mosso")

    async def _over_time(self, per_tick, interval, duration, eat, mana_tick=0):
        asyncio.current_task().eat = eat
        cb = self.s.combat
        ticks = max(1, int(duration / interval))
        try:
            for _ in range(ticks):
                await asyncio.sleep(interval)
                if eat and cb.in_combat():
                    log("  cibo interrotto (combattimento)")
                    break
                pw = cb.power
                if mana_tick and pw.kind == 1 and pw.cur < power.max_of(self.s.hero):
                    pw.set(pw.cur + mana_tick)
                hp = self.s.hero.get("hp", cb.hero_max())
                if not per_tick or hp >= cb.hero_max():
                    continue
                cb.set_hero_hp(hp + per_tick)
        except asyncio.CancelledError:
            return
        if self.over_time is asyncio.current_task():
            self.over_time = None
            if eat and self.eating:
                self.eating = False
                self.s.send(0x253, struct.pack("<Q", self.s.hero_guid))
