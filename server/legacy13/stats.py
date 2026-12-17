"""Scheda Attributi della finestra Character.

  C->S 0x108 u32 eroe, u32 ...   il client chiede le statistiche (aprendo la scheda e poi ogni 0,1 s)
  S->C 0x109 68 x u32/float      0x1400e37c0 -> 0x140082030: copiati in +0x8de8 dell'eroe

Posizioni (indice = byte / 4), dalla pagina 0x14018e6b0.. e dalle schede 0x140192d10 (corpo a corpo),
0x140194140 (distanza), 0x140195160 (magia), 0x140191630 (difesa). Le probabilità sono frazioni
(il client moltiplica per 100), le velocità in millisecondi.
   0 recupero mana/morale      1 recupero vita ogni 8 s
   2 forza  3 agilità  4 resistenza  5 saggezza  6 armatura
   7 8 9  mano principale: danno min, max, ms      12 mano secondaria presente (0 = no), 13 14 15 idem
  19 potenza d'attacco  20 f dps    21 colpire  22 f % colpire  23 critico  24 f % critico  25 f dps totale
  26 27 28 distanza: min, max, ms   34 potenza  35 f dps  32 f % colpire  36 critico  37 f %  38 f dps totale
  39..44 bonus danno magico (per scuola)  45 cure  46 colpire  48 f %  47 critico  49 f %
  50 f riduzione fisica   51 52 53 schivata/parata/blocco  55 56 57 f %  54 valore di blocco
  58..63 resistenze   64 resilienza  65 f   66 67 ?
"""
import struct

import combat
import equipment

FLOATS = {20, 22, 24, 25, 32, 35, 37, 38, 48, 49, 50, 55, 56, 57, 65}
CRIT = 0.15             # combat.Combat.hit
HIT = 1.0               # l'eroe non manca mai


def values(c):
    st = equipment.stats(c)
    v = [0] * 68
    mx = combat.hero_max_hp(c)
    v[1] = 4 * max(1, mx // 20)                  # 5% ogni 2 s fuori combattimento
    v[2], v[3], v[4], v[5] = st[equipment.STR], st[equipment.AGI], st[equipment.STA], st[equipment.WIS]
    v[6] = st["armor"]
    lo, hi = (st["min"], st["max"]) if st["max"] else combat.UNARMED
    ms = combat.attack_ms(c)
    ap = combat.attack_power(c, st)
    v[7], v[8], v[9] = lo, hi, int(ms)
    v[19] = ap
    dps = ((lo + hi) / 2 + ap) * (1 + CRIT * 0.5) / (ms / 1000)
    v[20] = v[25] = dps
    v[22], v[24] = HIT, CRIT
    v[32], v[37] = HIT, CRIT
    v[34] = ap
    r = equipment.ranged(c)
    if r:
        rlo, rhi, rms = r
        rms = rms or combat.HERO_ATTACK_MS
        v[26], v[27], v[28] = rlo, rhi, rms
        v[35] = v[38] = ((rlo + rhi) / 2 + ap) * (1 + CRIT * 0.5) / (rms / 1000)
    v[45] = st[equipment.WIS]
    v[48], v[49] = HIT, CRIT
    v[50] = 1 - combat.armor_factor(c, c.get("level", 1))
    return v


def packet(c):
    return b"".join(struct.pack("<f" if i in FLOATS else "<I", float(x) if i in FLOATS else int(x) & 0xffffffff)
                    for i, x in enumerate(values(c)))
