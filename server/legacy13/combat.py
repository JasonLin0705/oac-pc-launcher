"""Combattimento: attacco automatico, abilità, danni, morte e ricomparsa delle creature.

Pacchetti (ricavati da OrderAndChaos.exe):
  C->S 0x201 CMSG_CHANGE_TARGET   u64 bersaglio (0 = nessuno)
  C->S 0x243 CMSG_SPELL_CAST      u32 abilità, u64 bersaglio (108 = attacco automatico)
  S->C 0x202 MELEE_ATTACK_START   u64 attaccante, u64 bersaglio           (0x1400e8870)
  S->C 0x204 ATTACK_STOP          u64 attaccante                          (0x1400e8910)
  S->C 0x206 ATTACK_MELEE_HIT     u64 attaccante, u64 attaccante, u64 colpito, u64 colpito,
                                  u32 tipo (0 mancato, 1 schivato, 2 parato, 7 normale; 5 critico?), u32 danno, u32, u32 (>0)
                                                                          (0x1400e8920)
  S->C 0x10e VALUE_UPDATE         u64 oggetto, u32 numero bit, maschera (u32 ogni 32 bit),
                                  poi un u32 per ogni campo indicato      (0x140097410)
  S->C 0x10c REMOVE_OBJECT        u64 oggetto
  S->C 0x106 UPDATE_OBJECT_STATUS u64 oggetto, u32 livello, u32 vita, u32 mana, u32 vita max,
                                  u32 mana max (0x1400b0890): con vita 0 il client fa morire
                                  l'unità (si accascia a terra)
  S->C 0x150 MOVE_START / 0x151 MOVE_STOP valgono solo per i giocatori (coda di movimenti a
                                  +0x720): mandati per una creatura fanno crashare il client.
  S->C 0x104 UPDATE_POSITION      u64 unità, poi (0x1400be5d0, oggetto movimento a unità+0x5d0):
                                  u8, u8, i32 modo (<0 ferma; 5 = flag a +0x2b5), f velocità
                                  (campo 0x13), f bonus (campo 0x14), 3f posizione attuale,
                                  i32 n punti (-1 = fermo in posizione, >32 azzera); n volte 3f
                                  punto; i32 indice punto corrente; u8 (+0x1b0); 3f (+0x1a0);
                                  i32 k (se k >= 0: u8; con k = 1 e u8 != 0 segue altro).
                                  Con n = -1 (0x1400bdcc0) la creatura cammina fino alla posizione
                                  data: è quello che usiamo. Con n = 1 il client non la muove.
Inseguimento: la creatura colpita corre verso l'eroe (CHASE_SPEED), attacca quando è a portata; se
l'eroe si allontana più di LEASH dal punto di partenza della creatura, questa torna a casa e si cura.
"""
import asyncio
import math
import random
import time
import struct

import bosses
import equipment
import loot
import power
import spells
import talents
import world
from common import log

AUTO_ATTACK = 108
# tiro automatico (spell_new 58 fisico: arco/fucile per guerriero e ranger; 89 magico: bacchetta per
# mago e monaco): portata 4..25 m (col 20/21), usa l'arma della posizione 15 (items col 48/49/55)
AUTO_SHOOT = {1: 58, 3: 58, 2: 89, 4: 89}
SHOOT_RANGE = 25.0
ARROW_SPEED = 30.0       # m/s: ritardo fra il tiro e il colpo
HERO_ATTACK_MS = 2000
UNARMED = (3, 6)          # danno a mani nude; con un'arma si usa il suo danno (items col 48/49)
MELEE_RANGE = 5.0
CHASE_SPEED = 5.0      # m/s
CHASE_TICK = 0.4       # s tra due aggiornamenti della corsa
LEASH = 35.0           # m dal punto di partenza oltre i quali la creatura rinuncia
# aggressione a distanza (regola nostra: le tabelle del client non hanno un raggio): un mostro ostile
# attacca l'eroe entro AGGRO_RADIUS m, un metro in più o in meno per ogni livello di differenza
# (tra AGGRO_MIN e AGGRO_MAX); se l'eroe ha GRAY_LEVELS livelli o più del mostro, lo ignora
AGGRO_RADIUS, AGGRO_MIN, AGGRO_MAX = 7.0, 3.0, 12.0
GRAY_LEVELS = 5
AGGRO_TICK = 0.5
# abilità dei mostri (regola nostra, vedi foe_loop): animazioni prese da abilità vere del gioco
CASTER_RANGE = 18.0
CASTER_SPELL, CASTER_CAST_MS, CASTER_MULT = 5121, 2000, 1.4   # Frostbolt I
SPECIAL_EVERY, SPECIAL_MULT = 9.0, 1.8
SPECIAL_SPELL = {0: 5233, 2: 5815}                            # Swift strike I, Shadow strike I


def aggro_radius(cr_level, hero_level):
    if hero_level - cr_level >= GRAY_LEVELS:
        return 0.0
    return max(AGGRO_MIN, min(AGGRO_MAX, AGGRO_RADIUS + cr_level - hero_level))


def move_packet(guid, dest, speed=CHASE_SPEED):
    """S->C 0x104 con n punti = -1: il client fa camminare la creatura da dove si trova fino a dest
    alla velocità data (l'altezza la ricava dal terreno). Con dest = posizione attuale si ferma."""
    x, y, z = dest
    return 0x104, struct.pack("<QBBIff3fi", guid, 0, 0, 1, speed, 0.0, x, y, z, -1)


CORPSE_SECONDS = 60     # il cadavere resta a terra, poi sparisce
RESPAWN_SECONDS = 30    # dopo quanto ricompare
# le abilità (danni, cure, area) si ricavano dalle tabelle del client: vedi spells.py
HP, MAXHP = 7, 8
HIT_MISS, HIT_DODGE, HIT_PARRY, HIT_CRIT, HIT_NORMAL = 0, 1, 2, 5, 7   # tipo nel pacchetto 0x206
LEVEL, XP, XP_NEXT = 3, 52, 53
MAX_LEVEL = 60     # livello massimo del client 1.3 ("Only level 60 players can join the arena", 56 punti talento)


def xp_next(level):
    """Esperienza per passare al livello successivo (il client non ha una tabella: formula nostra)."""
    return int(100 + 80 * (level - 1) ** 1.6)


def hero_max_hp(c):
    """Vita massima: cresce col livello e con la resistenza dell'equipaggiamento."""
    st = equipment.stats(c)
    return 200 + 20 * (c.get("level", 1) - 1) + 10 * st[equipment.STA]   # la resistenza base vale 5 + 2/livello


def weapon_roll(c):
    """Tiro del danno base dell'eroe: arma (o mani nude) + livello + forza/agilità."""
    st = equipment.stats(c)
    lo, hi = (st["min"], st["max"]) if st["max"] else UNARMED
    bonus = attack_power(c, st)
    return random.randint(lo, max(lo, hi)) + bonus


def attack_power(c, st=None):
    """Danno aggiunto a ogni colpo (forza+agilità base valgono 10 + 2/livello: v. equipment.base_stats)."""
    st = st or equipment.stats(c)
    return 10 + 2 * (c.get("level", 1) - 1) + (st[equipment.STR] + st[equipment.AGI]) // 2


def attack_ms(c):
    return equipment.stats(c)["speed"] or HERO_ATTACK_MS


def armor_factor(c, mob_level):
    """Quanto danno passa l'armatura (1.0 = tutto)."""
    a = equipment.stats(c)["armor"]
    return 1 - a / (a + 40 * mob_level + 150)


def kill_xp(hero_level, mob_level):
    """Esperienza per un'uccisione: cresce col livello del mostro, cala se è molto più debole."""
    base = 20 + 10 * mob_level
    diff = mob_level - hero_level
    mult = max(0.0, min(1.5, 1 + 0.1 * diff)) if diff > -5 else 0.0
    return max(1 if diff > -8 else 0, int(base * mult))


def value_update(guid, fields):
    """fields: {indice campo: valore u32}"""
    n = max(fields) + 1
    mask = [0] * ((n + 31) // 32)
    for i in fields:
        mask[i // 32] |= 1 << (i % 32)
    d = struct.pack("<QI", guid, n) + struct.pack(f"<{len(mask)}I", *mask)
    return d + b"".join(struct.pack("<I", fields[i] & 0xffffffff) for i in sorted(fields))


def status(guid, level, hp, max_hp, mp=0, max_mp=0):
    return struct.pack("<QIIIII", guid, level, hp, mp, max_hp, max_mp)


def melee_hit(attacker, victim, dmg, crit=False):
    return struct.pack("<QQQQIIII", attacker, attacker, victim, victim, HIT_CRIT if crit else HIT_NORMAL, dmg, 0, 1)


def dist2(a, b):
    return (a[0] - b[0]) ** 2 + (a[2] - b[2]) ** 2


class Combat:
    """Stato del combattimento di una sessione."""

    def __init__(self, s):
        self.s = s
        self.target = 0
        self.auto = None          # attacco automatico dell'eroe
        self.foes = {}            # guid creatura -> compito del suo attacco all'eroe
        self.bosses = {}          # guid boss -> bosses.Fight dello scontro in corso
        self.regen = asyncio.ensure_future(self.regen_loop())
        self.watch = asyncio.ensure_future(self.aggro_loop())
        self.power = power.Power(s, self.in_combat)
        self.ready_at = {}        # abilità -> istante (loop) in cui la ricarica finisce
        self.gcd_until = 0.0
        self.casting = None       # (task, abilità, posizione) del lancio in corso

    # --- eroe ---------------------------------------------------------------------------------
    @property
    def hero(self):
        return self.s.hero

    def hero_guid(self):
        return self.s.hero_guid

    def hero_pos(self):
        return tuple(self.hero.get("pos", (0.0, 0.0, 0.0)))

    def set_hero_hp(self, hp):
        self.hero["hp"] = max(0, min(hp, self.hero_max()))
        self.s.send(0x10e, value_update(self.hero_guid(), {HP: self.hero["hp"]}))

    def hero_max(self):
        return self.hero.get("max_hp", 250)

    def on_gear_change(self):
        """Equipaggiamento cambiato: ricalcola la vita massima."""
        c = self.hero
        old = c.get("max_hp", 250)
        c["max_hp"] = hero_max_hp(c)
        fields = equipment.visible_fields(c)        # aspetto dell'eroe
        # 0x323: il client riscrive i campi dell'aspetto e ricostruisce il modello (VALUE_UPDATE non basta)
        self.s.send(0x323, equipment.visible_packet(self.hero_guid(), c))
        if c["max_hp"] != old:
            c["hp"] = max(1, min(c.get("hp", old) + c["max_hp"] - old, c["max_hp"]))
            fields.update({HP: c["hp"], MAXHP: c["max_hp"]})
        self.s.send(0x10e, value_update(self.hero_guid(), fields))
        self.send_stats()

    def send_stats(self):
        """Scheda Attributi (stats.py): il client legge i valori quando apre la scheda, quindi li
        teniamo aggiornati invece di aspettare la sua richiesta (0x108)."""
        import stats
        self.s.send(0x109, stats.packet(self.hero))

    def on_stats_change(self):
        """Statistiche cambiate senza toccare l'aspetto (buff): ricalcola solo la vita massima."""
        c = self.hero
        old = c.get("max_hp", 250)
        c["max_hp"] = hero_max_hp(c)
        if c["max_hp"] != old:
            c["hp"] = max(1, min(c.get("hp", old) + c["max_hp"] - old, c["max_hp"]))
            self.s.send(0x10e, value_update(self.hero_guid(), {HP: c["hp"], MAXHP: c["max_hp"]}))
        self.send_stats()

    # --- comandi del client -------------------------------------------------------------------
    def on_change_target(self, guid):
        self.target = guid

    def on_cast(self, spell, guid):
        if self.dead:
            return
        if spell == AUTO_ATTACK or spell in AUTO_SHOOT.values():
            cr = self.creature(guid or self.target)
            if cr:
                self.target = cr.guid
                self.start_auto(cr)
            return
        if spell not in self.s.known_spells():
            log(f"abilità {spell} non conosciuta")
            return
        info = spells.info(spell)
        if info is None or spells.passive(spell):
            return
        now = asyncio.get_running_loop().time()
        if self.casting:
            log(f"{info.name}: sta già lanciando")
            return
        if now < self.ready_at.get(spell, 0) - 0.1 or now < self.gcd_until - 0.1:
            log(f"{info.name}: in ricarica")
            return
        if not self.power.can_pay(info.power, info.cost):
            log(f"{info.name}: {power.NAMES.get(info.power)} insufficiente ({self.power.cur}/{info.cost})")
            return
        cr = self.creature(guid or self.target)
        if info.damaging and info.target == spells.TARGET_ENEMY:
            if cr is None or dist2(self.hero_pos(), cr.pos) > (info.range + 1) ** 2:
                return
        self.gcd_until = now + info.gcd
        if info.gcd:
            self.s.send(0x24b, struct.pack("<II", 2, int(info.gcd * 1000)))
        if info.cast_ms:
            tgt = self.target_struct(cr)
            self.s.send(0x246, struct.pack("<QIII", self.hero_guid(), spell, info.cast_ms, 0) + tgt)
            task = asyncio.ensure_future(self.finish_cast(info, cr, tgt))
            self.casting = (task, spell, self.hero_pos())
            log(f"{info.name}: lancio di {info.cast_ms} ms")
        else:
            self.resolve(info, cr)

    def target_struct(self, cr):
        g, (x, y, z) = (cr.guid, cr.pos) if cr else (self.hero_guid(), self.hero_pos())
        return struct.pack("<IQ3f", 0, g, x, y, z)

    async def finish_cast(self, info, cr, tgt):
        try:
            await asyncio.sleep(info.cast_ms / 1000)
        except asyncio.CancelledError:
            return
        self.casting = None
        if self.dead or (cr is not None and cr.dead):
            return
        if info.damaging and info.target == spells.TARGET_ENEMY and cr is not None \
                and dist2(self.hero_pos(), cr.pos) > (info.range + 3) ** 2:
            log(f"{info.name}: bersaglio fuori portata")
            return
        self.s.send(0x247, struct.pack("<QIIf", self.hero_guid(), info.spell, 0, 0.0) + tgt + b"\0")
        self.resolve(info, cr)

    def interrupt(self, why):
        if self.casting:
            task, spell, _ = self.casting
            task.cancel()
            self.casting = None
            # SMSG_SPELL_CAST_FAILED 0x24d (0x140116810): u64 lanciatore, u32 abilità, u32 motivo
            # (0 = nessun messaggio); per l'eroe chiude la barra di lancio. 0x249 (stesso formato)
            # interrompe l'animazione ma lascia la barra.
            self.s.send(0x24d, struct.pack("<QII", self.hero_guid(), spell, 0))
            log(f"lancio interrotto ({why})")

    def on_move(self):
        if self.casting:
            x, _, z = self.hero_pos()
            ox, _, oz = self.casting[2]
            if (x - ox) ** 2 + (z - oz) ** 2 > 0.5 ** 2:
                self.interrupt("l'eroe si è mosso")

    def resolve(self, info, cr):
        """Effetto dell'abilità: paga la risorsa, fa partire la ricarica, applica danni o cure."""
        spell = info.spell
        au = getattr(self.s, "auras", None)
        if au:
            au.break_stealth()
        self.power.pay(info.power, info.cost)
        if info.cooldown:
            self.ready_at[spell] = asyncio.get_running_loop().time() + info.cooldown
            ms = int(info.cooldown * 1000)
            # SMSG_SPELL_COOLDOWN 0x24b (0x140117aa0): u32 tipo (0 abilità, 2 globale: solo u32 ms),
            # u32 abilità, u32 ms rimanenti, u32 ms totali, u32 abilità, u32 0
            self.s.send(0x24b, struct.pack("<IIIIII", 0, spell, ms, ms, spell, 0))
        level = self.hero.get("level", 1)
        if info.heal:
            self.set_hero_hp(self.hero.get("hp", self.hero_max()) + info.heal_amount(level))
            log(f"{info.name}: vita {self.hero['hp']}/{self.hero_max()}")
        if au:
            au.apply(spell, cr if info.target == spells.TARGET_ENEMY else None, level)
        if not info.damaging:
            return
        if info.target == spells.TARGET_ENEMY:
            if cr is None or cr.dead:
                return
            center, victims = cr.pos, [cr]
        else:
            center, victims = self.hero_pos(), []      # colpo ad area intorno all'eroe
        if info.radius:
            r2 = (info.radius + 1) ** 2
            victims += [c for c in list(self.s.creatures.values())
                        if c not in victims and not c.dead and not c.friendly and dist2(center, c.pos) <= r2]
        for v in victims:
            if info.direct:
                self.hit(v, dmg=info.damage(weapon_roll(self.hero), level), what=info.name)
            elif v is not cr and au:
                au.apply(spell, v, level)                 # danno nel tempo ad area
            else:
                self.aggro(v)
        if cr is not None and not cr.dead:
            self.target = cr.guid
            self.start_auto(cr)

    def creature(self, guid):
        cr = self.s.creatures.get(guid) if guid else None
        return cr if cr and not cr.dead and not cr.friendly else None

    # --- attacco dell'eroe --------------------------------------------------------------------
    def start_auto(self, cr):
        if self.auto and not self.auto.done() and self.auto_target == cr.guid:
            return
        self.stop_auto()
        self.auto_target = cr.guid
        self.s.send(0x202, struct.pack("<QQ", self.hero_guid(), cr.guid))
        self.auto = asyncio.ensure_future(self.auto_loop(cr))

    def stop_auto(self):
        if self.auto and not self.auto.done():
            self.auto.cancel()
            self.s.send(0x204, struct.pack("<Q", self.hero_guid()))
        self.auto = None

    async def auto_loop(self, cr):
        try:
            while not cr.dead and self.hero.get("hp", 1) > 0:
                d2 = dist2(self.hero_pos(), cr.pos)
                ranged = equipment.ranged(self.hero)
                if d2 <= MELEE_RANGE ** 2:
                    if getattr(self.s, "auras", None):
                        self.s.auras.break_stealth()
                    self.hit(cr, 1.0)
                    self.power.on_hit_dealt()
                elif ranged and d2 <= SHOOT_RANGE ** 2:
                    if getattr(self.s, "auras", None):
                        self.s.auras.break_stealth()
                    asyncio.ensure_future(self.shoot(cr, ranged, math.sqrt(d2)))
                    await asyncio.sleep((ranged[2] or HERO_ATTACK_MS) / 1000)
                    continue
                await asyncio.sleep(attack_ms(self.hero) / 1000)
        except asyncio.CancelledError:
            pass
        except Exception as e:  # noqa: BLE001
            log(f"errore attacco automatico: {e!r}")

    async def shoot(self, cr, ranged, d):
        """Tiro automatico: SPELL_GO col proiettile, poi il colpo quando arriva."""
        spell = AUTO_SHOOT.get(self.hero.get("kind", 1), 58)
        tgt = struct.pack("<IQfff", 0, cr.guid, *cr.pos)
        self.s.send(0x247, struct.pack("<QIIf", self.hero_guid(), spell, 0, 0.0) + tgt + b"\0")
        await asyncio.sleep(d / ARROW_SPEED)
        if cr.dead or self.dead:
            return
        lo, hi = ranged[0], ranged[1]
        st = equipment.stats(self.hero)
        bonus = attack_power(self.hero, st)
        self.hit(cr, dmg=random.randint(lo, max(lo, hi)) + bonus, what="tiro")
        self.power.on_hit_dealt()

    def hit(self, cr, mult=1.0, dmg=None, what="attacco", crit_ok=True):
        crit = crit_ok and random.random() < 0.15
        if dmg is None:
            dmg = weapon_roll(self.hero) * mult
        dmg = int(dmg * (1.5 if crit else 1))
        cr.hp = max(0, cr.hp - dmg)
        self.s.send(0x206, melee_hit(self.hero_guid(), cr.guid, dmg, crit))
        self.s.send(0x106, status(cr.guid, cr.level, cr.hp, cr.max_hp))
        log(f"{what}: colpito {cr.guid & 0xffffffff} (voce {cr.entry}): -{dmg}{' critico' if crit else ''}, vita {cr.hp}/{cr.max_hp}")
        if cr.hp <= 0:
            self.kill(cr)
        else:
            self.aggro(cr)

    # --- attacco delle creature ---------------------------------------------------------------
    def aggro(self, cr):
        t = self.foes.get(cr.guid)
        if t and not t.done():
            return
        self.s.send(0x202, struct.pack("<QQ", cr.guid, self.hero_guid()))
        if getattr(self.s, "mounts", None):
            self.s.mounts.dismount("attaccato")
        self.foes[cr.guid] = asyncio.ensure_future(self.foe_loop(cr))

    async def foe_loop(self, cr):
        """Attacco della creatura all'eroe. Abilità per tipo (world.Creature.mob_class, regola nostra):
        incantatori: restano a CASTER_RANGE e lanciano un dardo (CASTER_SPELL, lancio CASTER_CAST_MS,
        danno x CASTER_MULT) al posto dell'attacco; agili e combattenti: attacco normale e ogni
        SPECIAL_EVERY s un colpo speciale (x SPECIAL_MULT) con l'animazione di un'abilità vera."""
        home = getattr(cr, "home", None) or cr.pos
        cr.home = home
        caster = cr.mob_class == 1 and not bosses.is_boss(cr)   # i boss vengono a contatto
        reach = CASTER_RANGE if caster else MELEE_RANGE
        fight = None
        if bosses.is_boss(cr):
            fight = self.bosses.get(cr.guid)
            if fight is None:
                fight = self.bosses[cr.guid] = bosses.Fight(self, cr)
                fight.start()
        try:
            await asyncio.sleep(0.5)
            loop = asyncio.get_running_loop()
            next_hit = 0.0
            next_special = loop.time() + random.uniform(3, SPECIAL_EVERY)
            while not cr.dead and self.hero.get("hp", 1) > 0:
                hero = self.hero_pos()
                if dist2(hero, home) > LEASH ** 2:
                    break   # l'eroe è scappato: si torna a casa
                if dist2(hero, cr.pos) > reach ** 2 and time.monotonic() >= getattr(cr, "disabled_until", 0):
                    await self.run_to(cr, lambda: self.hero_pos(), reach * 0.7,
                                      stop=lambda: dist2(self.hero_pos(), home) > LEASH ** 2)
                    continue
                now = loop.time()
                if time.monotonic() < getattr(cr, "disabled_until", 0):
                    await asyncio.sleep(CHASE_TICK)          # stordita / addormentata
                    continue
                if now < next_hit:
                    await asyncio.sleep(min(next_hit - now, CHASE_TICK))
                    continue
                if fight and await fight.turn():          # abilità del boss (bosses.py)
                    next_hit = loop.time() + cr.attack_ms / 1000
                    if self.hero.get("hp", 1) <= 0:
                        self.hero_died()
                        break
                    continue
                if caster:
                    await self.foe_cast(cr)
                    next_hit = loop.time() + cr.attack_ms / 1000
                else:
                    special = now >= next_special
                    if special:
                        next_special = now + SPECIAL_EVERY * random.uniform(0.8, 1.2)
                    next_hit = now + cr.attack_ms / 1000
                    self.foe_hit(cr, SPECIAL_MULT if special else 1.0,
                                 SPECIAL_SPELL.get(cr.mob_class) if special else None)
                if self.hero.get("hp", 1) <= 0:
                    self.hero_died()
                    break
            self.s.send(0x204, struct.pack("<Q", cr.guid))
            if fight and not cr.dead:
                if self.dead:
                    fight.on_hero_died()
                self.bosses.pop(cr.guid, None)
                fight.reset()
            if not cr.dead and cr.temp:   # rinforzo di un boss: sparisce invece di tornare a casa
                return
            if not cr.dead:            # eroe scappato o morto
                await self.go_home(cr)
        except asyncio.CancelledError:
            pass
        except Exception as e:  # noqa: BLE001
            log(f"errore attacco creatura: {e!r}")

    def foe_hit(self, cr, mult=1.0, spell=None):
        dmg = max(1, int(random.randint(*cr.dmg) * mult * armor_factor(self.hero, cr.level)))
        if getattr(self.s, "auras", None):
            dmg = self.s.auras.absorb(dmg)
        if spell:
            self.s.send(0x247, struct.pack("<QIIf", cr.guid, spell, 0, 0.0) + self.hero_target() + b"\0")
            log(f"creatura {cr.guid & 0xffffffff}: {spells.name(spell)} -{dmg}")
        self.s.send(0x206, melee_hit(cr.guid, self.hero_guid(), dmg))
        self.set_hero_hp(self.hero.get("hp", self.hero_max()) - dmg)
        self.power.on_hit_taken()

    def hero_target(self):
        x, y, z = self.hero_pos()
        return struct.pack("<IQ3f", 0, self.hero_guid(), x, y, z)

    async def foe_cast(self, cr):
        """L'incantatore lancia il dardo: barra di lancio, poi danno se l'eroe è ancora a portata."""
        tgt = self.hero_target()
        self.s.send(0x246, struct.pack("<QIII", cr.guid, CASTER_SPELL, CASTER_CAST_MS, 0) + tgt)
        await asyncio.sleep(CASTER_CAST_MS / 1000)
        if cr.dead or self.dead:
            return
        if dist2(self.hero_pos(), cr.pos) > (CASTER_RANGE + 3) ** 2:
            self.s.send(0x24d, struct.pack("<QII", cr.guid, CASTER_SPELL, 0))
            return
        self.foe_hit(cr, CASTER_MULT, CASTER_SPELL)

    async def run_to(self, cr, target, near, stop=lambda: False):
        """Fa correre la creatura verso target() finché è a meno di near metri (o stop())."""
        moved = False
        while not cr.dead and not stop():
            t = target()
            d = math.sqrt(dist2(t, cr.pos))
            if d <= near:
                break
            x, y, z = cr.pos
            f = (d - near * 0.8) / d                  # punto d'arrivo: poco dentro la portata
            dest = (x + (t[0] - x) * f, y + (t[1] - y) * f, z + (t[2] - z) * f)
            sp = CHASE_SPEED * (1 - cr.slow_pct / 100) if time.monotonic() < getattr(cr, "slow_until", 0) else CHASE_SPEED
            self.s.send(*move_packet(cr.guid, dest, sp))
            moved = True
            await asyncio.sleep(CHASE_TICK)
            speed = CHASE_SPEED
            if time.monotonic() < getattr(cr, "slow_until", 0):
                speed *= 1 - cr.slow_pct / 100              # rallentata (Frostbolt, ...)
            if time.monotonic() < getattr(cr, "disabled_until", 0):
                break
            step = min(speed * CHASE_TICK, d - near * 0.8)
            cr.pos = (x + (t[0] - x) * step / d, y + (t[1] - y) * step / d, z + (t[2] - z) * step / d)
        if moved and not cr.dead:
            self.s.send(*move_packet(cr.guid, cr.pos))

    async def go_home(self, cr):
        """La creatura rinuncia: torna al punto di partenza e si cura del tutto."""
        log(f"creatura {cr.guid & 0xffffffff} torna a casa")
        self.foes.pop(cr.guid, None)
        cr.returning = True
        try:
            await self.run_to(cr, lambda: cr.home, 0.5)
        finally:
            cr.returning = False
        if not cr.dead:
            cr.pos = cr.home
            cr.hp = cr.max_hp
            self.s.send(0x106, status(cr.guid, cr.level, cr.hp, cr.max_hp))

    def in_combat(self):
        return any(not t.done() for t in self.foes.values())

    async def aggro_loop(self):
        """Ogni AGGRO_TICK s i mostri ostili vicini all'eroe lo attaccano da soli."""
        try:
            while True:
                await asyncio.sleep(AGGRO_TICK)
                if self.dead or getattr(self.s, "map_loading", False) or not self.s.hero:
                    continue
                if getattr(self.s, "auras", None) and self.s.auras.stealthed:
                    continue                                 # invisibile (Sneak)
                hero, lvl = self.hero_pos(), self.hero.get("level", 1)
                for cr in list(getattr(self.s, "creatures", {}).values()):
                    if cr.dead or not getattr(cr, "aggressive", False) or cr.returning:
                        continue
                    t = self.foes.get(cr.guid)
                    if t and not t.done():
                        continue
                    r = aggro_radius(cr.level, lvl)
                    if r and dist2(hero, cr.pos) <= r * r:
                        log(f"aggressione: {cr.guid & 0xffffffff} (voce {cr.entry}, liv {cr.level}) "
                            f"a {dist2(hero, cr.pos) ** 0.5:.1f} m")
                        self.aggro(cr)
        except asyncio.CancelledError:
            pass
        except Exception as e:  # noqa: BLE001
            log(f"errore aggressione: {e!r}")

    async def regen_loop(self):
        # fuori dal combattimento l'eroe recupera il 5% della vita ogni 2 secondi
        try:
            while True:
                await asyncio.sleep(2)
                hp = self.hero.get("hp", self.hero_max())
                if 0 < hp < self.hero_max() and not self.in_combat():
                    self.set_hero_hp(hp + max(1, self.hero_max() // 20))
        except asyncio.CancelledError:
            pass
        except Exception as e:  # noqa: BLE001
            log(f"errore rigenerazione: {e!r}")

    # --- morte dell'eroe (vedi death.py) --------------------------------------------------------
    @property
    def dead(self):
        return self.hero.get("hp", 1) <= 0

    def hero_died(self):
        """Vita a 0: 0x106 con vita 0 fa cadere l'eroe; dopo qualche secondo il client apre da solo la
        finestra "You are dead!" (resurrezione al cimitero o sul posto con gli emblemi)."""
        log("l'eroe è morto")
        self.interrupt("morte")
        if getattr(self.s, "mounts", None):
            self.s.mounts.dismount("morte")
        self.stop_auto()       # le creature smettono da sole (vita 0) e tornano a casa
        self.hero["hp"] = 0
        self.s.send(0x106, status(self.hero_guid(), self.hero.get("level", 1), 0, self.hero_max()))

    def revive(self, hp):
        """S->C 0x105 SMSG_OBJECT_REVIVE u64 unità: l'eroe si rialza."""
        self.set_hero_hp(max(1, hp))
        self.s.send(0x105, struct.pack("<Q", self.hero_guid()))
        self.power.set(power.start_value(self.hero), send_max=True)
        log(f"l'eroe è risorto con {self.hero['hp']}/{self.hero_max()} di vita")

    # --- morte e ricomparsa -------------------------------------------------------------------
    def kill(self, cr):
        cr.dead = True
        fight = self.bosses.pop(cr.guid, None)
        if fight:
            fight.on_death()
        import dungeon
        reward = not bosses.is_boss(cr) or dungeon.on_boss_killed(self.s, cr)
        log(f"creatura {cr.guid & 0xffffffff} uccisa")
        xp = kill_xp(self.hero.get("level", 1), cr.level)
        if xp:
            self.give_xp(xp)
        self.stop_auto()
        t = self.foes.pop(cr.guid, None)
        if t:
            t.cancel()
        self.s.send(0x204, struct.pack("<Q", cr.guid))
        if getattr(self.s, "quests", None):
            self.s.quests.on_kill(cr.entry)
        money, items = loot.roll(cr.level) if reward else (0, [])
        import currency
        currency.on_kill(self.s)
        if getattr(self.s, "quests", None):
            items += self.s.quests.extra_loot(cr)     # oggetti delle quest attive
        self.s.loot[cr.guid] = {"money": money, "items": [{"entry": e, "count": n} for e, n in items]}
        log(f"bottino: {money} rame, {[(loot.name(e), n) for e, n in items]}")
        self.s.send(0x305, struct.pack("<QI", cr.guid, 1))   # il cadavere luccica: si può raccogliere
        asyncio.ensure_future(self.corpse(cr))

    async def corpse(self, cr):
        try:
            await asyncio.sleep(CORPSE_SECONDS)
            self.s.loot.pop(cr.guid, None)
            self.s.send(0x10c, struct.pack("<Q", cr.guid))
            self.s.creatures.pop(cr.guid, None)
            if cr.temp:
                return                 # rinforzo evocato da un boss: non ricompare
            await asyncio.sleep(RESPAWN_SECONDS)
            cr.hp, cr.dead = cr.max_hp, False
            cr.pos = getattr(cr, "home", None) or cr.pos
            if dist2(self.hero_pos(), cr.pos) <= 60 ** 2:
                self.s.creatures[cr.guid] = cr
                self.s.send(0x102, struct.pack("<Q", cr.guid) + cr.data())
                log(f"creatura {cr.guid & 0xffffffff} ricomparsa")
        except Exception as e:  # noqa: BLE001
            log(f"errore ricomparsa: {e!r}")

    # --- esperienza --------------------------------------------------------------------------
    def give_xp(self, amount):
        c = self.hero
        lvl, xp = c.get("level", 1), c.get("xp", 0) + amount
        before = set(self.s.known_spells())
        up = False
        while lvl < MAX_LEVEL and xp >= xp_next(lvl):
            xp -= xp_next(lvl)
            lvl += 1
            up = True
        if lvl >= MAX_LEVEL:
            xp = 0
        c["level"], c["xp"] = lvl, xp
        fields = {LEVEL: lvl, XP: xp, XP_NEXT: xp_next(lvl)}
        if up:
            c["max_hp"] = hero_max_hp(c)
            c["hp"] = c["max_hp"]
            fields.update({HP: c["hp"], MAXHP: c["max_hp"], talents.FIELD_POINTS: talents.free_points(c)})
        self.s.send(0x10e, value_update(self.hero_guid(), fields))
        # SMSG_PLAYER_GET_EXP 0x110 (0x1400e64d0): u32 esperienza guadagnata (messaggio),
        # u8 passaggio di livello (effetto e avviso)
        if up:
            self.power.on_level()
            self.send_stats()
            for sp in self.s.known_spells():          # abilità che si sbloccano col livello (skills.py)
                if sp not in before:
                    self.s.send(0x297, struct.pack("<I", sp))
                    self.s.place_spell(sp)
        self.s.send(0x110, struct.pack("<IB", amount, 1 if up else 0))
        log(f"esperienza +{amount}: livello {lvl}, {xp}/{xp_next(lvl)}" + (" - LIVELLO SUPERIORE" if up else ""))

    def stop_all(self):
        self.regen.cancel()
        if getattr(self.s, "auras", None):
            self.s.auras.stop()
        self.power.stop()
        if self.casting:
            self.casting[0].cancel()
        self.watch.cancel()
        self.stop_auto()
        for t in self.foes.values():
            t.cancel()
