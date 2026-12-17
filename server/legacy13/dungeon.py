"""Modalità dei dungeon (Normal / Legend) e progresso settimanale dei dungeon leggendari.

Nel client (menu del gruppo, scheda "Dungeon Setting" in alto a destra):
  C->S 0x709  u8 modalità (0 Normal, 1 Legend; 2..5 "Challenge %s", non usati) dopo la conferma
              "Changing the Dungeon mode will reset all your progress in all Dungeons" (0x14010a870)
  S->C 0x70a  u8 modalità, u32 esito (0x14010f540): 0 = fatto, scrive "Current Dungeon mode is %s" e
              salva la modalità nell'eroe (+0x9300); altro = la scelta torna indietro e compare il
              testo d'errore 0x14016b100(esito)
  S->C 0x70b  u8 modalità (0x14010f600): imposta la modalità (al login) e scrive lo stesso messaggio
  C->S 0x704  vuoto: "Reset All Dungeons" (conferma 0x5d4); la risposta non è ancora nota
  barra "Weekly progress %d/%d" (0x1402cd190): campi dell'eroe 73 (fatto) e 74 (limite); con limite 0
              la barra non compare

Regole nostre (le vere stavano sul server di Gameloft):
- in Legend i dungeon usano la versione leggendaria di ogni mostro (creature_spawns col 35, livello
  60-62); Swamp Eye ha una mappa a parte (15 -> 16);
- ogni boss leggendario ucciso vale 1 nel progresso settimanale (si azzera il lunedì); arrivati al
  limite i boss leggendari non lasciano più bottino fino alla settimana dopo."""
import datetime
import struct

from common import log

NORMAL, LEGEND = 0, 1
DUNGEON_MAPS = {14, 15, 16, 17, 18, 19, 22}
LEGEND_MAP = {15: 16}                    # dungeon con una mappa leggendaria a parte
WEEKLY_LIMIT = 20
FIELD_DONE, FIELD_LIMIT = 73, 74


def week():
    y, w, _ = datetime.date.today().isocalendar()
    return f"{y}-{w}"


def mode(c):
    return c.get("dungeon_mode", NORMAL)


def legend_here(c):
    """Le creature della mappa attuale sono quelle leggendarie (creature_spawns col 35)?"""
    return mode(c) == LEGEND and c.get("map", 1) in DUNGEON_MAPS


def done(c):
    if c.get("legend_week") != week():
        c["legend_week"], c["legend_done"] = week(), 0
    return c.get("legend_done", 0)


def exhausted(c):
    return done(c) >= WEEKLY_LIMIT


def target_map(c, map_id):
    """Mappa in cui entrare: in Legend Swamp Eye porta alla sua mappa leggendaria (e viceversa)."""
    if mode(c) == LEGEND:
        return LEGEND_MAP.get(map_id, map_id)
    back = {v: k for k, v in LEGEND_MAP.items()}
    return back.get(map_id, map_id)


def send_progress(s):
    import combat
    c = s.hero
    s.send(0x10e, combat.value_update(s.hero_guid, {FIELD_DONE: done(c), FIELD_LIMIT: WEEKLY_LIMIT}))


def on_map_loaded(s):
    s.send(0x70b, struct.pack("<B", mode(s.hero)))
    send_progress(s)


def on_set_mode(s, new):
    c = s.hero
    if new not in (NORMAL, LEGEND):
        s.send(0x70a, struct.pack("<BI", mode(c), 1))
        return
    if c.get("map", 1) in DUNGEON_MAPS and new != mode(c):
        log(f"modalità dungeon: rifiutata ({new}), l'eroe è dentro un dungeon")
        s.send(0x70a, struct.pack("<BI", new, 1))
        return
    c["dungeon_mode"] = new
    s.send(0x70a, struct.pack("<BI", new, 0))
    log(f"modalità dungeon: {'Legend' if new == LEGEND else 'Normal'}")
    s.save()


def on_boss_killed(s, cr):
    """Boss leggendario ucciso: +1 al progresso settimanale. Restituisce False se il limite è già
    raggiunto (niente bottino)."""
    c = s.hero
    if not getattr(cr, "legend", False):
        return True
    if exhausted(c):
        log(f"progresso leggendario: limite settimanale raggiunto ({WEEKLY_LIMIT}), niente bottino")
        import mail
        mail.notify(s, f"Weekly legend limit reached ({WEEKLY_LIMIT}/{WEEKLY_LIMIT}): no loot until next week.")
        return False
    c["legend_done"] = done(c) + 1
    send_progress(s)
    log(f"progresso leggendario: {c['legend_done']}/{WEEKLY_LIMIT}")
    return True
