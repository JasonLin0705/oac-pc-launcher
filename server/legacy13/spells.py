"""Abilità lette dalle tabelle del client (spell_new, spell_effect), per usarle in combattimento senza
scriverle una per una.

spell_new (colonne usate): 0 id, 1 insieme di abilità (skillset), 3 nome, 6 grado, 16 tempo di lancio
(ms), 17 ricarica (ms), 21 portata (m, 0 = mischia), 28 ricarica globale (ms), 29 abilità base della catena di gradi,
30 bersaglio (0 se stessi/area intorno, 1 nemico, 4 alleato), 31 durata (ms), 33..37 effetti,
40 risorsa consumata (0 = passiva, vedi power.py), 41 costo.
spell_effect: 0 id, 5 raggio (cm, 0 = un solo bersaglio), 6 1 = aura (effetto nel tempo),
9 valore base, 11 valore secondario (per i colpi d'arma: percentuale del danno dell'arma),
21 quando, 22 descrizione (es. "DamageByMainhandWeapon", "Damage", "Periodic Health").
"""
import tables

_SPELLS = {r[0]: r for r in tables.load("spell_new")[1]}
_EFFECTS = {r[0]: r for r in tables.load("spell_effect")[1]}

MELEE_RANGE = 5.0
TARGET_SELF, TARGET_ENEMY, TARGET_ALLY = 0, 1, 4


def exists(spell):
    return spell in _SPELLS


def name(spell):
    r = _SPELLS.get(spell)
    return r[3] if r else f"abilità {spell}"


def passive(spell):
    r = _SPELLS.get(spell)
    return r is None or r[40] == 0


class Info:
    """Riassunto di cosa fa l'abilità: danno (colpo d'arma e/o magico), cura, area."""

    def __init__(self, spell):
        r = _SPELLS[spell]
        self.spell, self.name = spell, r[3]
        self.target = r[30]
        self.range = r[21] or MELEE_RANGE
        self.cooldown = r[17] / 1000
        self.cast_ms = r[16]      # tempo di lancio (0 = istantanea)
        self.gcd = r[28] / 1000   # ricarica globale
        self.power = r[40]        # risorsa consumata (power.py: 1 mana, 2 rabbia, 3 energia)
        self.cost = r[41]
        self.weapon_pct = 0       # percentuale del danno dell'arma
        self.weapon_base = 0
        self.magic = 0            # danno magico base
        self.dot = 0              # danno nel tempo (aura): a tick, vedi auras.py
        self.heal = 0
        self.radius = 0.0         # metri
        for e in r[33:38]:
            ef = _EFFECTS.get(e)
            if not ef:
                continue
            desc, aura, base, misc = ef[22], ef[6], ef[9], ef[11]
            if ef[5] > 0:
                self.radius = max(self.radius, ef[5] / 100)
            if desc.startswith("DamageByOffhand"):
                continue                      # seconda arma: per ora un'arma sola
            if desc.startswith("DamageBy"):
                self.weapon_pct += misc or 100
                self.weapon_base += max(base, 0)
            elif desc.startswith("Periodic Damage"):
                self.dot += max(base, 0)
            elif desc.startswith("Damage") and not aura:
                self.magic += max(base, 0)
            elif not aura and ("Health" in desc or "Heal" in desc):   # le cure nel tempo: auras.py
                self.heal += max(base, 0)

    @property
    def direct(self):
        """Danno subito (le abilità con solo danno nel tempo non colpiscono all'istante)."""
        return bool(self.weapon_pct or self.magic)

    @property
    def damaging(self):
        return bool(self.weapon_pct or self.magic or self.dot)

    def damage(self, weapon_roll, level):
        """Danno a un bersaglio: weapon_roll = tiro del danno base dell'eroe."""
        d = weapon_roll * self.weapon_pct / 100 * 1.6 + self.weapon_base
        if self.magic:
            d += self.magic * (1 + 0.05 * level) + weapon_roll * 0.8   # i valori base crescono già con la fila del talento
        return max(1, int(d))

    def heal_amount(self, level):
        return int(self.heal * (1 + 0.1 * level) * 1.5)


_info = {}


def info(spell):
    if spell not in _info and spell in _SPELLS:
        _info[spell] = Info(spell)
    return _info.get(spell)
