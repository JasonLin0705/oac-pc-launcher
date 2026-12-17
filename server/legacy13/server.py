"""Server privato Order & Chaos - prima versione (sonda + scheletro).

Frame del protocollo di gioco (ricavato da OrderAndChaos.exe, funzione 0x1400ee410):
    u16 lunghezza (header incluso, little-endian)
    u16 opcode
    payload
La connessione e' TLS ma il client non verifica il certificato.
"""
import asyncio
import os
import ssl
import math
import struct
import sys

from common import CERT, KEY, hexdump, log, opname

HOST = "127.0.0.1"
PORT = int(os.environ.get("OAC_PORT", "9001"))


class Session:
    def __init__(self, reader, writer):
        self.r, self.w = reader, writer
        self.peer = writer.get_extra_info("peername")

    def send(self, op, payload=b""):
        pkt = struct.pack("<HH", len(payload) + 4, op) + payload
        if op in QUIET_SEND and op not in QUIET:
            log(f"S->C {opname(op)} (0x{op:03x}) len={len(payload)} id={payload[:8][::-1].hex()}")
        elif op not in QUIET:
            log(f"S->C {opname(op)} (0x{op:03x}) len={len(payload)}\n{hexdump(payload)}")
        self.w.write(pkt)

    async def run(self):
        log(f"connessione da {self.peer}")
        buf = b""
        try:
            while True:
                data = await self.r.read(65536)
                if not data:
                    break
                buf += data
                while len(buf) >= 4:
                    ln, op = struct.unpack_from("<HH", buf)
                    if ln < 4:
                        log(f"frame non valido ln={ln}; dati grezzi:\n{hexdump(buf[:256])}")
                        buf = b""
                        break
                    if len(buf) < ln:
                        break
                    payload, buf = buf[4:ln], buf[ln:]
                    if op in QUIET and op not in (0x0d2,):
                        pass
                    elif op in QUIET or op in MOVE_OPS:
                        log(f"C->S {opname(op)} {payload.hex()}")
                    else:
                        log(f"C->S {opname(op)} (0x{op:03x}) len={len(payload)}\n{hexdump(payload)}")
                    await self.dispatch(op, payload)
                await self.w.drain()
        except (ConnectionError, ssl.SSLError) as e:
            log(f"errore connessione: {e!r}")
        finally:
            log(f"disconnesso {self.peer}")
            chat.leave(self)
            if getattr(self, "combat", None):
                try:
                    self.combat.stop_all()
                except Exception:  # noqa: BLE001
                    pass
            save_hero(self)
            self.w.close()

    async def dispatch(self, op, payload):
        h = HANDLERS.get(op)
        if h:
            h(self, payload)


HANDLERS = {}
QUIET = {0x0d2, 0x0d3, 0x108, 0x109}  # ping/pong e statistiche (ogni 0,1 s): non registrati
QUIET_SEND = QUIET | {0x102}  # creazione oggetti: non registrata per esteso
MOVE_OPS = {0x150, 0x151, 0x152, 0x153}  # movimento: registrati su una riga


def handler(op):
    def deco(fn):
        HANDLERS[op] = fn
        return fn
    return deco


@handler(0x603)  # "Revive from cemetery" nella finestra della morte
def on_revive_cemetery(s, p):
    if getattr(s, "combat", None):
        death.on_cemetery(s)


@handler(0x04a)  # u32: pulsante verde della finestra della morte nella versione senza uccisore
def on_04a(s, p):
    if getattr(s, "combat", None) and s.combat.dead:
        death.on_revive_here(s)


@handler(0xa02)  # "Revive here" (emblemi) nella finestra della morte
def on_revive_here(s, p):
    if getattr(s, "combat", None):
        death.on_revive_here(s)


@handler(0x290)  # CMSG_AURA_CANCEL: u32 abilità
def on_aura_cancel(s, p):
    if len(p) >= 4 and getattr(s, "usable", None):
        spell = struct.unpack_from("<I", p)[0]
        if spell == s.mounts.mounted:
            s.mounts.dismount("annullata")
        else:
            s.usable.cancel_buff(spell)


@handler(0x329)  # CMSG_ITEM_USE (0x140103050): u32 posizione, u64 oggetto, bersaglio (u32 tipo, u64 id, ...)
def on_item_use(s, p):
    if len(p) < 24 or getattr(s, "hero", None) is None:
        return
    target = struct.unpack_from("<Q", p, 16)[0]
    if target >> 32 == objects.OBJECT_TYPE:
        use_object(s, target)
    else:
        slot, item = struct.unpack_from("<IQ", p)
        s.usable.on_use(slot, item, target)


def use_object(s, guid):
    """Clic su un oggetto a terra utile a una quest: dà l'oggetto della quest e lo fa sparire per un po'."""
    o = objects.get(guid)
    if o is None or not o.available():
        return
    hx, _, hz = hero_pos(s.hero)
    if (o.pos[0] - hx) ** 2 + (o.pos[2] - hz) ** 2 > 8.0 ** 2:
        log(f"oggetto {o.name} troppo lontano")
        return
    needs = s.quests.object_needs(o.proto)
    if not needs:
        log(f"oggetto {o.name} (proto {o.proto}): nessuna quest lo richiede")
        return
    q, item = needs[0]
    if not give_item(s, item, 1):
        log("zaino pieno")
        return
    o.use()
    s.objects.discard(o.guid)
    s.send(0x10c, struct.pack("<Q", o.guid))          # sparisce; ricompare dopo o.respawn secondi
    log(f"raccolto {o.name} (proto {o.proto}) -> {loot.name(item)} per la quest {q}")
    s.quests.update_items()
    save_hero(s)


@handler(0x32d)  # tocco su uno Storage Box (oggetto tipo 9): u64 oggetto
def on_storage_open(s, p):
    # S->C 0x32f u8 (0x140104a30): 1 apre la finestra della banca (interfaccia +0x4e8, vfunc +0x80),
    # 0 la chiude. Le caselle della banca sono già note al client (oggetti con posizione >= 0x103).
    if len(p) < 8:
        return
    o = objects.get(u64(p))
    if o is None or o.kind != objects.STORAGE_BOX:
        log(f"banca: oggetto {u64(p):x} non è uno Storage Box")
        return
    hx, _, hz = hero_pos(s.hero)
    if (o.pos[0] - hx) ** 2 + (o.pos[2] - hz) ** 2 > 8.0 ** 2:
        log("banca: troppo lontano")
        return
    s.equipment.send_worn()          # rinfresca le griglie (+0x1050 = caselle della banca)
    s.send(0x32f, struct.pack("<B", 1))
    log("banca aperta")


@handler(0x321)  # CMSG_ITEM_SWAP_BY_SLOT: u32 da, u32 a (trascinare tra zaino e banca)
def on_item_swap(s, p):
    # S->C 0x322 (0x140103fb0): u64 oggetto in "da", u32 da, u64 oggetto in "a" (0 se vuota), u32 a;
    # il client controlla gli oggetti e scambia le due caselle (0x140093590)
    if len(p) < 8 or not getattr(s, "hero", None):
        return
    src, dst = struct.unpack_from("<II", p)
    c = s.hero
    ok = lambda x: x in loot.bag_range(c) or x in loot.bank_range(c)
    a = next((i for i in c.get("bag", []) if i["slot"] == src), None)
    b = next((i for i in c.get("bag", []) if i["slot"] == dst), None)
    if a is None or not ok(src) or not ok(dst) or src == dst:
        log(f"scambio {src} -> {dst} rifiutato")
        return
    s.send(0x322, struct.pack("<QIQI", loot.item_guid(a), src, loot.item_guid(b) if b else 0, dst))
    a["slot"] = dst
    if b:
        b["slot"] = src
    where = lambda x: "banca" if x in loot.bank_range(c) else "zaino"
    log(f"spostato {loot.name(a['entry'])}: {where(src)} {src} -> {where(dst)} {dst}"
        + (f" (scambiato con {loot.name(b['entry'])})" if b else ""))
    save_hero(s)


@handler(0x2c0)  # impara un grado di talento: u32 talento
def on_talent_learn(s, p):
    # u32 talento, u32 gradi da aggiungere (con + ripetuto prima di Confirm)
    if len(p) >= 4 and getattr(s, "talents", None):
        tid = struct.unpack_from("<I", p)[0]
        n = struct.unpack_from("<I", p, 4)[0] if len(p) >= 8 else 1
        s.talents.on_learn(tid, max(1, min(n, 5)))
        save_hero(s)


@handler(0x60c)  # clic su un NPC con dialogo: u64 npc -> S->C 0x60d u64 npc, u32 testo (String_Menu)
def on_npc_talk(s, p):
    if len(p) < 8:
        return
    g = struct.unpack_from("<Q", p)[0]
    cr = getattr(s, "creatures", {}).get(g)
    menu = cr.menu if cr else 0
    log(f"dialogo NPC {g & 0xffffffff} (voce {cr.entry if cr else '?'}): menu {menu}")
    s.send(0x60d, struct.pack("<QI", g, menu))


@handler(0x310)  # clic su un mercante: u64 npc -> lista 0x315
def on_vendor_open(s, p):
    if len(p) >= 8 and getattr(s, "merchant", None):
        s.merchant.on_open(u64(p))


@handler(0x311)  # compra: u64 npc, u32 0, u32 posizione nella scheda, u32 voce, u32 quantità
def on_vendor_buy(s, p):
    log(f"mercante: compra {p.hex()}")
    if len(p) >= 24 and getattr(s, "merchant", None):
        npc, _, pos, entry, n = struct.unpack_from("<QIIII", p)
        s.merchant.on_buy(npc, pos, entry, n)


@handler(0x313)  # vendi: u64 npc, u32 posizione nello zaino, u64 oggetto
def on_vendor_sell(s, p):
    log(f"mercante: vendi {p.hex()}")
    if len(p) >= 20 and getattr(s, "merchant", None):
        npc, slot, item = struct.unpack_from("<QIQ", p)
        s.merchant.on_sell(npc, slot, item)


@handler(0x316)  # scheda Buy Back (anche dopo un acquisto): u64 npc -> lista 0x317
def on_vendor_buyback_list(s, p):
    if len(p) >= 8 and getattr(s, "merchant", None):
        s.merchant.send_buyback()


@handler(0x318)  # ricompra (scheda Buy Back): u64 npc, u64 oggetto venduto
def on_vendor_buyback(s, p):
    log(f"mercante: ricompra {p.hex()}")
    if len(p) >= 16 and getattr(s, "merchant", None):
        npc, item = struct.unpack_from("<QQ", p)
        s.merchant.on_buyback(npc, item)


@handler(0x330)  # compra caselle (inventario): u32 tipo, u32 col 2, u32 nuova capienza
def on_storage_buy(s, p):
    log(f"caselle: compra {p.hex()}")
    if len(p) >= 12 and getattr(s, "storage", None):
        s.storage.on_buy(*struct.unpack_from("<III", p))


@handler(0x60e)  # opzione del dialogo NPC: u64 npc, u32 script, u32
def on_npc_script(s, p):
    if len(p) >= 12:
        npc, script = struct.unpack_from("<QI", p)
        log(f"dialogo NPC {npc & 0xffffffff}: scelta l'azione {script} ({p.hex()})")
        if getattr(s, "teleport", None):
            s.teleport.on_menu_script(npc, script)


@handler(0x60f)  # link_menu=0 nel dialogo NPC (u64 npc)
def on_npc_link0(s, p):
    log(f"dialogo NPC: link 0 {p.hex()}")


@handler(0x610)  # il client chiede il permesso di mostrare un menu NPC con opzioni (u64 npc)
def on_npc_610(s, p):
    # S->C 0x611 (0x14010e740 -> 0x140247680): u8 1 = mostra, u64 npc (deve essere quello del dialogo)
    if len(p) >= 8:
        s.send(0x611, struct.pack("<BQ", 1, struct.unpack_from("<Q", p)[0]))


@handler(0x15d)  # mappa del Teleporter: u32 partenza, u32 destinazione
def on_teleport_ask(s, p):
    if len(p) >= 8 and getattr(s, "teleport", None):
        s.teleport.on_ask(*struct.unpack_from("<II", p))


@handler(0x15f)
def on_teleport_confirm(s, p):
    if getattr(s, "teleport", None):
        if len(p) >= 8:
            s.teleport.on_confirm(*struct.unpack_from("<II", p))


@handler(0x327)  # CMSG_ITEM_EQUIP: u32 posizione, u64 oggetto, u8, u32 nuova posizione
def on_item_equip(s, p):
    if len(p) >= 17 and getattr(s, "equipment", None):
        src, guid, _, dst = struct.unpack_from("<IQBI", p)
        had = equipment.ranged(s.hero)
        s.equipment.on_equip(src, guid & 0xffffffff, dst)
        has = equipment.ranged(s.hero)
        shoot = combat.AUTO_SHOOT.get(s.hero.get("kind", 1), 58)
        if bool(had) != bool(has):                # arma a distanza messa / tolta: tiro automatico
            s.send(0x297 if has else 0x298, struct.pack("<I", shoot))


@handler(0x240)  # abilità trascinata sulla barra (dal libro Spells o da un altro pulsante)
def on_set_slot(s, p):
    # u32 pulsante (0..5), u32 abilità (0 = pulsante svuotato), u32, u32 (0x140115510)
    if len(p) < 8 or not getattr(s, "hero", None):
        return
    slot, spell = struct.unpack_from("<II", p)
    if not 0 <= slot < 6 or (spell and spell not in s.known_spells()):
        log(f"pulsante {slot}: abilità {spell} rifiutata")
        return
    slots = main_slots(s.hero)
    slots[slot] = spell
    s.hero["slots"] = slots
    save_hero(s)
    log(f"pulsante {slot}: {spells.name(spell) if spell else 'vuoto'}")


@handler(0x2c4)  # azzera i talenti
def on_talent_reset(s, p):
    if getattr(s, "talents", None):
        s.talents.on_reset()
        save_hero(s)


@handler(0x0d2)  # CMSG_PING -> SMSG_PONG
def on_ping(s, p):
    s.send(0x0d3, p)


@handler(0x062)  # CMSG_ECHO -> SMSG_ECHO
def on_echo(s, p):
    s.send(0x063, p)


def pstr(s):
    """Stringa del protocollo di gioco: u16 LE lunghezza + byte."""
    b = s.encode("utf-8") if isinstance(s, str) else bytes(s)
    return struct.pack("<H", len(b)) + b


LOGIN_OK = 0x4001


@handler(0x007)  # CMSG_MMORPG_LOGIN -> SMSG_LOGIN_RESP (0x1400e1a00: u32 esito, u32 livello, stringa token)
def on_mmorpg_login(s, p):
    s.send(0x006, struct.pack("<II", LOGIN_OK, 0) + pstr("localtoken"))


# ---- personaggi -------------------------------------------------------------
import json

import tables
import world
import bosses
import dungeon
import stats
import combat
import quests
import talents
import spells
import objects
import loot
import equipment
import teleport
import currency
import merchants
import storage
import usable
import mounts
import wildmounts
import power
import auras
import crafting
import chat
import mail
import skills
import death

VIEW_RADIUS = 60.0
CHARS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "characters.json")


def load_chars():
    try:
        with open(CHARS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def save_chars(chars):
    os.makedirs(os.path.dirname(CHARS_FILE), exist_ok=True)
    with open(CHARS_FILE, "w", encoding="utf-8") as f:
        json.dump(chars, f, indent=1)


CREATE_OK = 0x5001
PLAYER_TYPE = 0x20a  # parte alta dell'id oggetto: personaggio giocante (vedi 0x14009f5b0)


def guid(c):
    return (PLAYER_TYPE << 32) | c["id"]


@handler(0x1c7)  # -> 0x1c8 (0x1400e18f0): stringa + u32
def on_1c7(s, p):
    s.send(0x1c8, pstr("") + struct.pack("<I", 0))


@handler(0x04c)  # -> 0x04d (0x1400f7190): u32 quanti + quanti x (u32 tipo, u32 valore)
def on_04c(s, p):
    s.send(0x04d, struct.pack("<I", 0))


@handler(0x052)  # -> 0x053 (0x1400f8cc0): u32
def on_052(s, p):
    s.send(0x053, struct.pack("<I", 0))


@handler(0x021)  # CMSG_CHARACTER_CREATE -> 0x022 u32 esito (0x5001 = creato)
def on_create(s, p):
    """stringa nome, u8 classe, u8 sesso (0 maschio, 1 femmina), u8 razza (character_race: 0, 1, 2, 3, 7),
    u8, poi 4 u8 di aspetto (pelle, acconciatura, colore capelli, volto)."""
    n = struct.unpack_from("<H", p)[0]
    name = p[2:2 + n].decode("utf-8", "replace")
    rest = p[2 + n:] + bytes(8)
    chars = load_chars()
    cid = max([c["id"] for c in chars] + [1000]) + 1
    c = {"id": cid, "name": name, "kind": rest[0] or 1, "sex": rest[1], "race": rest[2],
         "looks": list(rest[4:8]), "level": 1, "bag_slots": loot.BAG_START}
    chars.append(c)
    save_chars(chars)
    log(f"creato personaggio {name!r} id={cid} classe={c['kind']} sesso={c['sex']} razza={c['race']} aspetto={c['looks']}")
    s.send(0x022, struct.pack("<I", CREATE_OK))


DELETE_OK = 0x5002


@handler(0x023)  # CMSG_CHARACTER_DELETE u64 id + stringa nome (Yes tenuto 3 s) -> 0x024 (0x1400e3110):
def on_delete(s, p):  # u32 esito (0x5002 = eliminato) + u32 > 0; poi il client richiede la lista
    log(f"eliminazione personaggio: {p.hex()}")
    cid = struct.unpack_from("<Q", p)[0] & 0xffffffff if len(p) >= 8 else 0
    chars = load_chars()
    left = [c for c in chars if c["id"] != cid]
    if len(left) == len(chars):
        log(f"personaggio {cid} da eliminare non trovato")
        s.send(0x024, struct.pack("<II", 0, 0))
        return
    gone = next(c for c in chars if c["id"] == cid)
    save_chars(left)
    log(f"eliminato personaggio {gone['name']!r} id={cid}")
    s.send(0x024, struct.pack("<II", DELETE_OK, cid))


def fix_char(c):
    """Personaggi salvati prima che il pacchetto di creazione fosse decodificato."""
    k = c.get("kind", 1)
    if k > 0xff:   # il primo u32 era stato salvato intero: classe | sesso << 8 | razza << 16
        c["kind"], c["sex"], c["race"] = k & 0xff, (k >> 8) & 0xff, (k >> 16) & 0xff
    c.setdefault("race", 0)
    c.setdefault("sex", 1)
    c.setdefault("looks", [1, 1, 1, 1])
    return c


# record della lista 0x026 (letto da 0x1400a1490): id, nome, 10 u32 = campi dell'eroe in questo ordine,
# 3 float (posizione), 24 u32 = altri campi (-1 = valore letto ma scartato)
LIST_HEAD = (4, 3, 5, 32, 6, 33, 34, 35, 36, None)
LIST_TAIL = (52, 53, 37, -1, 38, 39, 40, 41, 42, 43, -1, -1, -1, -1, 44, 45, 47, 49, 24, 25, 26, 27, 54, -1)


def char_record(c):
    f = hero_fields(fix_char(c))
    head = [f[i] if i is not None else 1 for i in LIST_HEAD]
    tail = [f[i] if i >= 0 else 0 for i in LIST_TAIL]
    x, y, z = hero_pos(c)
    return (struct.pack("<Q", guid(c)) + pstr(c["name"]) + struct.pack("<10I", *head)
            + struct.pack("<3f", x, y, z) + struct.pack("<24I", *tail))


@handler(0x025)  # CMSG_CHARACTER_LIST -> SMSG_CHARACTER_LIST_RESP 0x026: u32 quanti + personaggi (max 10)
def on_char_list(s, p):
    chars = load_chars()[:10]
    s.send(0x026, struct.pack("<I", len(chars)) + b"".join(char_record(c) for c in chars) + struct.pack("<I", 0))


@handler(0x027)  # CMSG_CHARACTER_LOGIN -> SMSG_CHARACTER_LOGIN_RESP 0x028 (0x1400e21c0):
def on_char_login(s, p):  # u32 esito (0x4001 ok), u64 id personaggio, u16 mappa, 3 float posizione
    chars = load_chars()
    cid = (struct.unpack_from("<Q", p)[0] & 0xffffffff) if len(p) >= 8 else (chars[0]["id"] if chars else 0)
    c = next((c for c in chars if c["id"] == cid), chars[0] if chars else None)
    if c is None:
        log("login personaggio: nessun personaggio")
        return
    log(f"login personaggio {c['name']!r} id={c['id']}")
    s.hero = fix_char(c)
    s.hero_guid = guid(c)
    c["max_hp"] = combat.hero_max_hp(c)
    c["hp"] = c["max_hp"]
    s.creatures = {}
    s.loot = {}
    s.combat = combat.Combat(s)
    s.quests = quests.Quests(s, log)
    s.talents = talents.Talents(s, log)
    s.teleport = teleport.Teleport(s)
    s.merchant = merchants.Merchant(s)
    s.storage = storage.Storage(s)
    s.usable = usable.Usable(s)
    s.mounts = mounts.Mounts(s)
    s.auras = auras.Auras(s)
    s.crafting = crafting.Crafting(s)
    s.mail = mail.Mail(s)
    chat.join(s)
    s.equipment = equipment.Equipment(s, None, free_slot, lambda: (s.combat.on_gear_change() if getattr(s, "combat", None) else None, save_hero(s)))
    c["slots"] = main_slots(c)          # fissa la barra prima di imparare altro
    s.quests.update_items(silent=True)   # allinea i conteggi agli oggetti nello zaino
    x, y, z = hero_pos(c)
    s.send(0x028, struct.pack("<IQH3f", LOGIN_OK, guid(c), c.get("map", 1), x, y, z))
    # SMSG_CHARACTER_LOAD_MAP 0x02d (0x1400e2b30): u64 id personaggio, u16 mappa, 3 float posizione
    s.send(0x02d, struct.pack("<QH3f", guid(c), c.get("map", 1), x, y, z))


@handler(0x02e)  # CMSG_CHARACTER_LOAD_MAP_FINISH
def on_load_map_finish(s, p):
    log("il client ha finito di caricare la mappa")
    c = getattr(s, "hero", None)
    if c:
        # SMSG_CREATE_OBJECT 0x102 (0x1400e5ee0): u64 id oggetto + dati dell'oggetto.
        # Per l'eroe il client usa l'oggetto creato con 0x028 e ne legge i dati (0x140088340).
        s.send(0x102, struct.pack("<Q", guid(c)) + hero_data(c))
        s.send(0x242, spell_init(c))
        # di nuovo dopo che l'interfaccia di gioco è stata creata (il primo può arrivare prima della HUD)
        asyncio.get_running_loop().call_later(6, lambda: s.send(0x242, spell_init(c)))
        s.usable.send_auras()
        if s.mounts.mounted:                 # dopo un teletrasporto si resta in sella
            s.mounts.interrupt("teletrasporto")
            s.mounts.mount(s.mounts.mounted)
        s.send(0x054, death.cost_packet())
        s.map_loading = False
        death.on_map_loaded(s)
        dungeon.on_map_loaded(s)
        s.combat.send_stats()            # scheda Attributi
        # creature vicine (tabelle originali del client)
        s.creatures = {}
        for cr in world.creatures_near(c.get("map", 1), hero_pos(c), VIEW_RADIUS, dungeon.legend_here(c)):
            send_creature(s, cr)
        log(f"inviate {len(s.creatures)} creature")
        s.objects = set()
        send_objects(s)
        s.quests.sync_objects(reset=True)
        for it in c.setdefault("bag", []):
            if (it["slot"] not in loot.bag_range(c) and it["slot"] not in equipment.EQUIP_SLOTS
                    and it["slot"] not in loot.bank_range(c)):
                it["slot"] = -1
                it["slot"] = free_slot(c)
            if it["slot"] not in equipment.EQUIP_SLOTS:
                s.send(0x102, struct.pack("<Q", loot.item_guid(it)) + loot.item_data(it))
        s.equipment.send_worn()       # oggetti indossati (0x32e: il client aggiorna anche l'aspetto)


def send_creature(s, cr):
    """0x102 di una creatura; una cavalcatura catturata si accascia di nuovo (0x204) e, se il bottino è
    di questa sessione, torna a luccicare (0x305 dopo 0x204, che azzera il luccichio)."""
    s.creatures[cr.guid] = cr
    s.send(0x102, struct.pack("<Q", cr.guid) + cr.data())
    if getattr(cr, "captured", False):
        s.send(0x106, combat.status(cr.guid, cr.level, 0, cr.max_hp))      # vita 0: si accascia
        s.send(0x204, struct.pack("<Q", cr.guid))
        if cr.guid in s.loot:
            s.send(0x305, struct.pack("<QI", cr.guid, 1))


def hero_pos(c):
    return tuple(c.get("pos", (0.0, 0.0, 0.0)))


def on_move(s, p):
    """CMSG_MOVE_START/STOP/TURN_DIR/JUMP: u64 id personaggio, float x, y, z, float angolo, ..."""
    c = getattr(s, "hero", None)
    if c is None or len(p) < 24:
        return
    x, y, z, o = struct.unpack_from("<4f", p, 8)
    if getattr(s, "map_loading", False):
        return              # teletrasporto in corso: la posizione vecchia del client non vale più
    if all(math.isfinite(v) for v in (x, y, z, o)):
        c["pos"], c["facing"] = [x, y, z], o
        refresh_view(s)
        if getattr(s, "teleport", None):
            s.teleport.on_move()
            s.usable.on_move()
            s.crafting.on_move()
            s.mounts.on_move()
            s.combat.on_move()


def refresh_view(s):
    """Creature e oggetti attorno all'eroe: invia quelli entrati nel raggio, toglie (0x10c) le creature
    uscite oltre 1,5 x il raggio (vive e senza bottino da raccogliere)."""
    c = getattr(s, "hero", None)
    if c is None or not hasattr(s, "objects"):
        return
    near = world.creatures_near(c.get("map", 1), hero_pos(c), VIEW_RADIUS, dungeon.legend_here(c))
    for cr in near:
        if cr.guid not in s.creatures:
            send_creature(s, cr)
    keep = {cr.guid for cr in world.creatures_near(c.get("map", 1), hero_pos(c), VIEW_RADIUS * 1.5, dungeon.legend_here(c))}
    for g, cr in list(s.creatures.items()):
        if g not in keep and not cr.dead and g not in s.loot:
            del s.creatures[g]
            s.send(0x10c, struct.pack("<Q", g))
    send_objects(s)


Session.refresh_view = refresh_view


def send_objects(s):
    """Oggetti cliccabili a terra entro VIEW_RADIUS non ancora inviati (0x102 con id di tipo 0x12)."""
    c = getattr(s, "hero", None)
    if c is None or not hasattr(s, "objects"):
        return
    new = [o for o in objects.near(c.get("map", 1), hero_pos(c), VIEW_RADIUS) if o.guid not in s.objects]
    for o in new:
        s.objects.add(o.guid)
        s.send(0x102, struct.pack("<Q", o.guid) + o.data())
    if new:
        log(f"inviati {len(new)} oggetti a terra: {sorted({o.name for o in new})}")


for _op in MOVE_OPS:
    handler(_op)(on_move)


@handler(0x151)  # CMSG_MOVE_STOP: aggiorna la posizione e la salva
def on_move_stop(s, p):
    on_move(s, p)
    save_hero(s)


def save_hero(s):
    """Scrive posizione, direzione, livello ed esperienza dell'eroe in data/characters.json."""
    c = getattr(s, "hero", None)
    if c is None or "pos" not in c:
        return
    chars = load_chars()
    for e in chars:
        if e["id"] == c["id"]:
            e["pos"], e["facing"] = c["pos"], c.get("facing", 0.0)
            e["map"] = c.get("map", 1)
            e["level"], e["xp"] = c.get("level", 1), c.get("xp", 0)
            e["money"], e["bag"] = c.get("money", 0), c.get("bag", [])
            e["next_item"] = c.get("next_item", 1)
            e["quests"], e["quests_done"] = c.get("quests", {}), c.get("quests_done", [])
            e["quest_slots"] = c.get("quest_slots", {})
            e["dungeon_mode"] = c.get("dungeon_mode", 0)
            e["legend_week"], e["legend_done"] = c.get("legend_week", ""), c.get("legend_done", 0)
            e["talents"], e["slots"] = c.get("talents", {}), c.get("slots", [])
            e["bag_slots"] = loot.bag_slots(c)
            e["bank_slots"] = loot.bank_slots(c)
            e["currency"] = c.get("currency", {})
            e["buffs"] = c.get("buffs", [])
            e["learned"] = c.get("learned", [])
            e["ranks"] = c.get("ranks", {})
            save_chars(chars)
            log(f"posizione salvata {c['name']!r}: {[round(v, 2) for v in c['pos']]}")
            return


Session.save = save_hero


@handler(0x912)
def on_912(s, p):
    s.send(0x913, struct.pack("<I", 0))


# abilità iniziali per classe: vedi skills.py (iniziale + libri di 1° e 3° livello, gradi dai libri)
BASE_SPELLS = [108, 7585]   # 108 attacco automatico, 7585 cambia bersaglio


def hero_spells(c):
    out = BASE_SPELLS + skills.level_spells(c)
    if equipment.ranged(c):                       # tiro automatico (58 arco, 89 bacchetta)
        out = out + [combat.AUTO_SHOOT.get(c.get("kind", 1), 58)]
    out = out + [x for x in talents.spells_of(c) if x not in out]
    out = [skills.upgrade(c, x) for x in out]     # gradi superiori imparati dai libri
    return out + [x for x in c.get("learned", []) if x not in out]   # cavalcature, equitazione (mounts.py)


def main_slots(c):
    """6 pulsanti della barra: 0 = attacco automatico, poi le abilità attive (salvati in "slots")."""
    sp = hero_spells(c)
    slots = [skills.upgrade(c, x) for x in c.get("slots", [])]
    slots = [x if x in sp else 0 for x in slots][:6]
    if not slots:
        slots = ([108] + [x for x in sp if x not in BASE_SPELLS and not spells.passive(x)
                          and x not in combat.AUTO_SHOOT.values()])[:6]
    return (slots + [0] * 6)[:6]


def place_spell(s, spell, old=None):
    """Mette un'abilità appena imparata sulla barra (al posto del grado precedente o nel primo libero)."""
    slots = main_slots(s.hero)
    if spell in slots:
        return
    i = slots.index(old) if old in slots else next((k for k in range(1, 6) if not slots[k]), None)
    if i is None:
        return
    slots[i] = spell
    s.hero["slots"] = slots
    s.send(0x241, struct.pack("<IIBH", i, spell, 0, 0))
    log(f"{spells.name(spell)} sul pulsante {i}")


def unplace_spell(s, spell):
    slots = main_slots(s.hero)
    if spell in slots:
        i = slots.index(spell)
        slots[i] = 0
        s.hero["slots"] = slots      # il client toglie da solo il pulsante con 0x298


Session.place_spell = place_spell
Session.unplace_spell = unplace_spell
Session.starter_spells = lambda s: skills.level_spells(s.hero)
Session.known_spells = lambda s: hero_spells(s.hero)


def spell_init(c):
    # SMSG_SPELL_INIT 0x242 (0x140116540)
    sp = hero_spells(c)
    d = struct.pack("<H", len(sp)) + b"".join(struct.pack("<I", x) for x in sp)  # abilità conosciute
    d += talents.Talents(type("S", (), {"hero": c})(), None).block()   # 0x1401160e0: alberi e talenti
    d += struct.pack("<III", 0, 0, 0)                                    # 0x1401163a0: tre liste vuote
    # slot 0 = pulsante grande (attacco automatico, trattato a parte dal client in 0x140184640)
    main = main_slots(c)
    d += b"".join(struct.pack("<IBH", x, 0, 0) for x in main)           # 6 pulsanti abilità (+0x8f18)
    d += struct.pack("<IBH", 0, 0, 0) * 32                               # 32 scorciatoie (+0x8f48)
    return d

# character_race.tbl: id razza -> (modello maschile, modello femminile) nelle colonne 3 e 4
RACES = {r[0]: (r[3], r[4]) for r in tables.load("character_race")[1]}


def race_display(race, sex):
    m, f = RACES.get(race, RACES[0])
    return f if sex else m


def hero_fields(c):
    """Campi dell'oggetto (u32 per indice, [obj+0x18]+idx*4). Significato ricavato dal client:
    3 livello, 4 tipo (come nella lista), 7/8 vita attuale/massima, 10/11 mana attuale/massimo,
    19 velocita' di corsa (float) e 20 suo bonus (float, <= -1 blocca il movimento), 21/22 seconda
    velocita' (float), 23 flag di blocco (0x18012 = stordito/radicato), 52/53 esperienza attuale/prossima."""
    f = [0] * 0x4b
    f[0] = PLAYER_TYPE
    for idx in (5, 6, 32, 33, 34, 35, 36):   # come nella lista personaggi (char_record)
        f[idx] = 1
    f[3] = c.get("level", 1)
    # il client legge la classe dal campo 32 e il sesso dal campo 4: l'etichetta della classe nella
    # selezione personaggio usa l'indice 2*campo32 + campo4 (0x1401e4050: Warrior/Mage/Ranger/Monk, m/f)
    f[4] = c.get("sex", 0)
    # 5 razza, 6 modello (creaturedisplayinfo: con un id inesistente il client usa un modello di
    # ripiego, con 0 va in crash); 4 sesso, 32 classe; 33..36 pelle, acconciatura, colore capelli, volto
    f[5], f[6] = c.get("race", 0), race_display(c.get("race", 0), c.get("sex", 0))
    f[32] = c.get("kind", 1)
    f[33:37] = (list(c.get("looks", [])) + [1, 1, 1, 1])[:4]
    f[7], f[8] = c.get("hp", 250), c.get("max_hp", 250)
    f[10], f[11] = min(c.get("mp", power.start_value(c)), power.max_of(c)), power.max_of(c)
    fl = lambda x: struct.unpack("<I", struct.pack("<f", x))[0]
    f[19] = fl(6.0); f[20] = fl(0.0)
    f[21] = fl(6.0); f[22] = fl(0.0)
    f[52] = c.get("xp", 0); f[53] = combat.xp_next(f[3])
    f[talents.FIELD_POINTS] = talents.free_points(c)   # punti talento da spendere
    for k, v in equipment.visible_fields(c).items():   # aspetto dell'equipaggiamento indossato
        f[k] = v
    f[54] = c.get("money", 0)
    for k, v in crafting.fields(c, hero_spells(c)).items():   # scheda del mestiere
        f[k] = v   # denaro in rame (100 = 1 argento, 10000 = 1 oro); 58 gemme blu, 72 emblemi
    for k, v in currency.hero_fields(c).items():   # altre valute (emblemi, gemme blu, ...)
        f[k] = v
    return f


def hero_data(c):
    """Formato letto da 0x140088340 -> 0x1400a6c20 -> 0x1400bd4b0."""
    f = hero_fields(c)
    x, y, z = hero_pos(c)
    o = c.get("facing", 0.0)  # angolo dei pacchetti di movimento; direzione = (sin, 0, -cos)
    d = struct.pack("<IQ6fI", c.get("map", 1), 0, x, y, z, math.sin(o), 0.0, -math.cos(o), 0)  # posizione (0x140096f20)
    d += struct.pack("<30I", *f[1:31])
    d += bytes([0, 0, 0]) + struct.pack("<II", 0, 0)        # u8, u8 flag, u8, u32, numero voci (0)
    d += pstr(c["name"]) + pstr(c["name"])
    d += struct.pack("<44I", *f[31:0x4b])
    d += struct.pack("<18I", *(f[i] for i in (37, 38, 39, 40, 41, 42, 43, 44, 45, 24, 25, 47, 26, 27, 49, 28, 29, 51)))
    # 0x140082030: 66 u32 di statistiche (ancora a zero). Dalla scheda Attributi: 3 rigenerazione
    # vita ogni 8 s, 4 forza, 5 agilità, 6 resistenza, 7 saggezza
    d += bytes(66 * 4)
    # contenitore (0x140093a60): u32 capienza zaino (+0x1048), u32 banca (+0x104c), u32 caselle dello
    # zaino attive nelle griglie di tipo 1 (+0x1050, es. scheda Sell del mercante: 0x140077c40 le usa
    # come numero di caselle, 0 diventa 1 = solo la prima casella toccabile), u32 (+0x1054),
    # poi u8 numero oggetti + (u64 id, dati oggetto); gli oggetti arrivano dopo con 0x102
    d += struct.pack("<IIII", loot.bag_slots(c), loot.bank_slots(c), loot.store_cells(c), 0) + bytes(1)
    # registro quest (0x140088340): il client legge il numero di quest 8 byte dopo la fine del blocco
    # zaino (verificato col debugger: lettura all'offset 728 invece di 720)
    d += bytes(8) + quests.Quests(type("S", (), {"hero": c})(), None).hero_block()
    return d + bytes(4096)                                  # resto ancora a zero


LIVE = []           # sessioni aperte
DEV_CMD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "cmd.txt")


async def dev_commands():
    """Comandi per le prove (scritti in data/cmd.txt, eseguiti e cancellati): "hp N" mette la vita
    dell'eroe a N (0 = muore), "raw OP HEX" manda un pacchetto (G = guid dell'eroe),
    "valuta ID N" aggiunge N della valuta ID."""
    while True:
        await asyncio.sleep(1)
        try:
            if not os.path.exists(DEV_CMD):
                continue
            with open(DEV_CMD, encoding="utf-8") as f:
                cmds = f.read().splitlines()
            os.remove(DEV_CMD)
            for line in filter(None, (x.strip() for x in cmds)):
                log(f"comando di prova: {line}")
                for s in [x for x in LIVE if getattr(x, "combat", None)]:
                    w = line.split()
                    if w[0] == "raw":            # raw OP HEX ("G" = guid dell'eroe, 8 byte)
                        s.send(int(w[1], 16), bytes.fromhex("".join(w[2:]).replace(
                            "G", struct.pack("<Q", s.hero_guid).hex())))
                    if w[0] == "aggro":          # il mostro più vicino attacca l'eroe
                        foes = [cr for cr in s.creatures.values() if not cr.dead and not cr.friendly]
                        if foes:
                            cr = min(foes, key=lambda cr: combat.dist2(cr.pos, s.combat.hero_pos()))
                            log(f"aggro: {cr.entry} a {combat.dist2(cr.pos, s.combat.hero_pos()) ** 0.5:.0f} m")
                            s.combat.aggro(cr)
                    if w[0] == "cammina":        # cammina DX DZ: il mostro più vicino corre di (DX, DZ)
                        foes = [cr for cr in s.creatures.values() if not cr.dead]
                        if foes:
                            cr = min(foes, key=lambda cr: combat.dist2(cr.pos, s.combat.hero_pos()))
                            x, y, z = cr.pos
                            t = (x + float(w[1]), y, z + float(w[2]))
                            log(f"cammina: {cr.entry} da {cr.pos} a {t}")
                            asyncio.ensure_future(s.combat.run_to(cr, lambda t=t: t, 0.3))
                    if w[0] == "valuta":         # valuta ID N
                        currency.give(s, int(w[1]), int(w[2]), "comando di prova")
                    if w[0] == "quest":          # quest N: accetta la quest N senza requisiti (prove)
                        q = int(w[1])
                        s.quests.send_accept(q)
                        s.quests.refresh()
                    if w[0] == "dai":            # dai OGGETTO [N]
                        give_item(s, int(w[1]), int(w[2]) if len(w) > 2 else 1)
                    if w[0] == "vai":            # vai MAPPA X Y Z
                        s.teleport.go(int(w[1]), tuple(float(v) for v in w[2:5]))
                    if w[0] == "impara":         # impara ABILITÀ
                        s.mounts.learn(int(w[1]))
                    if w[0] == "campi" and len(w) >= 3:   # campi A B [V]: campi A..B = V (o i) (prove)
                        a, b = int(w[1]), int(w[2])
                        v = (lambda i: int(w[3])) if len(w) > 3 else (lambda i: i)
                        s.send(0x10e, combat.value_update(s.hero_guid, {i: v(i) for i in range(a, b + 1)}))
                    if w[0] == "xp":             # xp N: esperienza (sale di livello come in gioco)
                        s.combat.give_xp(int(w[1]))
                    if w[0] == "colpisci":       # colpisci N: N danni al bersaglio (prove)
                        cr = s.combat.creature(s.combat.target)
                        if cr:
                            s.combat.hit(cr, dmg=int(w[1]), what="comando di prova", crit_ok=False)
                    if w[0] == "boss":           # il boss più vicino attacca l'eroe
                        foes = [cr for cr in s.creatures.values() if not cr.dead and bosses.is_boss(cr)]
                        if foes:
                            s.combat.aggro(min(foes, key=lambda cr: combat.dist2(cr.pos, s.combat.hero_pos())))
                    if w[0] == "cattura":        # cattura [PERCENTUALE]: trappola sul bersaglio attuale (prove)
                        tgt = s.combat.target
                        wm = wildmounts.ACTIVE.get(s.hero.get("map", 1))
                        if wm and (tgt is None or tgt not in s.creatures or not wildmounts.is_wild(s.creatures[tgt])):
                            tgt = wm.cr.guid                 # senza bersaglio: la cavalcatura selvatica della mappa
                        s.mounts.capture(tgt, int(w[1]) if len(w) > 1 else 100, anywhere=True)
                    if w[0] == "selvatica":      # selvatica [CREATURA]: nuova cavalcatura selvatica sulla mappa, l'eroe va lì
                        m = s.hero.get("map", 1)
                        if m in wildmounts.SPAWNS:
                            wildmounts.remove(m, "sostituita (comando di prova)")
                            x, y, z = wildmounts.spawn(m, int(w[1]) if len(w) > 1 else None).cr.pos
                            s.teleport.go(m, (x + 8, y + 2, z))
                    if w[0] == "hp":
                        s.combat.set_hero_hp(int(w[1]))
                        if s.hero["hp"] <= 0:
                            s.combat.hero_died()
        except Exception as e:  # noqa: BLE001
            log(f"errore comando di prova: {e!r}")


async def main():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(CERT, KEY)

    async def on_conn(r, w):
        s = Session(r, w)
        LIVE.append(s)
        try:
            await s.run()
        finally:
            LIVE.remove(s)

    asyncio.ensure_future(dev_commands())
    asyncio.ensure_future(wildmounts.run(lambda: list(LIVE)))

    srv = await asyncio.start_server(on_conn, HOST, PORT, ssl=ctx)
    log(f"server di gioco in ascolto su {HOST}:{PORT} (TLS)")
    import lobby
    import webserver
    await webserver.start_web()
    await lobby.start_lobby(webserver.LOBBY_PORT)
    async with srv:
        await srv.serve_forever()


@handler(0x108)  # il client chiede le statistiche della scheda Attributi (stats.py)
def on_stats_request(s, p):
    if getattr(s, "hero", None):
        s.send(0x109, stats.packet(s.hero))


@handler(0x332)  # CMSG_SORT_ITEMS: u8 1 = zaino, 0 = Storage Box (loot.sort_items)
def on_sort_items(s, p):
    if not getattr(s, "hero", None):
        return
    where = p[0] if p else 1
    rng = loot.bag_range(s.hero) if where == 1 else loot.bank_range(s.hero)
    n = loot.sort_items(s, rng)
    log(f"riordino {'zaino' if where == 1 else 'magazzino'} ({where}): {n} spostamenti")
    s.save()


@handler(0x709)  # CMSG_SET_DUNGEON_MODE: u8 0 Normal / 1 Legend -> 0x70a (dungeon.py)
def on_dungeon_mode(s, p):
    if getattr(s, "hero", None) and p:
        dungeon.on_set_mode(s, p[0])


@handler(0x704)  # CMSG_RESET_ALL_DUNGEONS (vuoto): risposta non nota, i dungeon non hanno ancora progressi
def on_reset_dungeons(s, p):
    log("reset di tutti i dungeon richiesto")


@handler(0x200)  # CMSG_ATTACK_START: u32 (il client lo manda col pulsante d'attacco su un bersaglio ostile)
def on_attack_start(s, p):
    if getattr(s, "combat", None):
        cr = s.combat.creature(s.combat.target)
        log(f"attacco automatico su {s.combat.target & 0xffffffff}: {'ok' if cr else 'nessun bersaglio'}")
        if cr is not None and not cr.dead and not cr.friendly:
            s.combat.start_auto(cr)


@handler(0x201)  # CMSG_CHANGE_TARGET: u64 bersaglio
def on_change_target(s, p):
    if getattr(s, "combat", None) and len(p) >= 8:
        s.combat.on_change_target(struct.unpack_from("<Q", p)[0])


@handler(0x243)  # CMSG_SPELL_CAST: u32 abilità, u64 bersaglio
def on_spell_cast(s, p):
    if getattr(s, "combat", None) and len(p) >= 12:
        spell, tgt = struct.unpack_from("<IQ", p)
        if s.mounts.on_cast(spell) or s.crafting.on_cast(spell):
            return
        s.mounts.dismount("abilità lanciata")
        s.combat.on_cast(spell, tgt)


@handler(0x400)  # CMSG_CHAT
def on_chat(s, p):
    chat.on_chat(s, p)


@handler(0x606)  # posta: cassetta, lettura, invio, ritiro, eliminazione (vedi mail.py)
def on_mail(s, p):
    if getattr(s, "mail", None):
        s.mail.on_packet(p)


@handler(0x244)  # CMSG_SPELL_CANCEL
def on_spell_cancel(s, p):
    if getattr(s, "mounts", None):
        s.mounts.interrupt("annullata dal client")
        s.crafting.interrupt("annullata dal client")


MONEY = 54   # campo dell'eroe con il denaro


def give_money(s, amount):
    s.hero["money"] = s.hero.get("money", 0) + amount
    s.send(0x10e, combat.value_update(s.hero_guid, {MONEY: s.hero["money"]}))


Session.give_money = give_money


@handler(0x500)  # CMSG_QUEST_QUEST_STATUS: u64 creatura -> 0x50a
def on_quest_status(s, p):
    if getattr(s, "quests", None) and len(p) >= 8:
        s.quests.on_status(u64(p))


@handler(0x501)  # CMSG_QUEST_GET_QUESTS: clic su un NPC -> 0x50b
def on_quest_get(s, p):
    log(f"richiesta quest: {p.hex()}")
    if getattr(s, "quests", None) and len(p) >= 8:
        s.quests.on_talk(u64(p))


@handler(0x502)  # CMSG_QUEST_ACCEPT_QUEST
def on_quest_accept(s, p):
    log(f"accetta quest: {p.hex()}")
    if getattr(s, "quests", None):
        q, npc = quest_args(p)
        s.quests.on_accept(q, npc)


@handler(0x503)  # CMSG_QUEST_FINISH_QUEST
def on_quest_finish(s, p):
    log(f"consegna quest: {p.hex()}")
    if getattr(s, "quests", None):
        q, npc = quest_args(p)
        choice = struct.unpack_from("<I", p, 12)[0] if len(p) >= 16 else None
        s.quests.on_finish(q, npc, None if choice == 0xffffffff else choice)


@handler(0x504)  # CMSG_QUEST_DROP: u32 posizione nel registro, u32 quest -> 0x511
def on_quest_drop(s, p):
    log(f"abbandona quest: {p.hex()}")
    if getattr(s, "quests", None) and len(p) >= 8:
        s.quests.on_drop(*struct.unpack_from("<II", p))


def quest_args(p):
    """u64 npc + u32 quest oppure u32 quest (+ u64 npc): si riconosce dal tipo nell'id."""
    if len(p) >= 12 and struct.unpack_from("<I", p, 4)[0] == world.CREATURE_TYPE:
        return struct.unpack_from("<I", p, 8)[0], u64(p)
    q = struct.unpack_from("<I", p)[0] if len(p) >= 4 else 0
    return q, (u64(p, 4) if len(p) >= 12 else None)


def u64(p, o=0):
    return struct.unpack_from("<Q", p, o)[0] if len(p) >= o + 8 else 0


@handler(0x300)  # CMSG_LOOT: clic sul cadavere -> SMSG_LOOT_RESPONSE 0x301
def on_loot(s, p):
    corpse = u64(p)
    lt = getattr(s, "loot", {}).get(corpse)
    if lt is None:
        log(f"niente bottino per {corpse:x}")
        s.send(0x301, struct.pack("<QIB", corpse, 0, 0))
        return
    s.loot_open = corpse
    s.send(0x301, loot_response(corpse, lt))


def loot_response(corpse, lt):
    items = [(i, it) for i, it in enumerate(lt["items"]) if it]
    d = struct.pack("<QIB", corpse, lt["money"], len(items))
    for i, it in items:
        d += struct.pack("<Q", 0) + loot.item_data(it, slot=i) + struct.pack("<I", i)
    return d


def free_slot(c):
    used = {it["slot"] for it in c.get("bag", [])}
    return next((i for i in loot.bag_range(c) if i not in used), None)


def give_item(s, entry, count):
    """Mette l'oggetto nello zaino (aggiunge alla pila se possibile). Restituisce False se è pieno."""
    c = s.hero
    bag = c.setdefault("bag", [])
    stack = loot.ITEMS[entry][25] or 1
    for it in bag:
        if it["entry"] == entry and it["count"] < stack:
            add = min(count, stack - it["count"])
            it["count"] += add
            count -= add
            s.send(0x10c, struct.pack("<Q", loot.item_guid(it)))   # ricrea l'oggetto con la nuova quantità
            s.send(0x102, struct.pack("<Q", loot.item_guid(it)) + loot.item_data(it))
            if not count:
                if getattr(s, "quests", None):
                    s.quests.on_item(entry)
                return True
    slot = free_slot(c)
    if slot is None:
        return False
    it = {"id": c.get("next_item", 1), "entry": entry, "count": count, "slot": slot}
    c["next_item"] = it["id"] + 1
    bag.append(it)
    s.send(0x102, struct.pack("<Q", loot.item_guid(it)) + loot.item_data(it))
    log(f"nello zaino: {loot.name(entry)} x{count} (posizione {slot})")
    if getattr(s, "quests", None):
        s.quests.on_item(entry)
    return True


def take_item(s, entry, count):
    """Toglie dallo zaino fino a count oggetti della voce data (es. consegna di una quest)."""
    bag = s.hero.setdefault("bag", [])
    for it in [x for x in bag if x["entry"] == entry and x["slot"] in loot.bag_range(s.hero)]:
        if count <= 0:
            break
        n = min(count, it["count"])
        it["count"] -= n
        count -= n
        s.send(0x10c, struct.pack("<Q", loot.item_guid(it)))
        if it["count"]:
            s.send(0x102, struct.pack("<Q", loot.item_guid(it)) + loot.item_data(it))
        else:
            bag.remove(it)
    log(f"tolti dallo zaino: {loot.name(entry)}")


Session.take_item = take_item
Session.give_item = give_item


def take_item_at(s, it, n):
    """Toglie n pezzi da un oggetto preciso dello zaino (vendita)."""
    it["count"] -= n
    s.send(0x10c, struct.pack("<Q", loot.item_guid(it)))
    if it["count"] > 0:
        s.send(0x102, struct.pack("<Q", loot.item_guid(it)) + loot.item_data(it))
    else:
        s.hero["bag"].remove(it)


Session.take_item_at = take_item_at


@handler(0x303)  # CMSG_LOOT_ITEM: u64 cadavere, u32 posizione (0xffffffff = denaro / prendi tutto)
def on_loot_item(s, p):
    corpse = u64(p) or getattr(s, "loot_open", 0)
    lt = getattr(s, "loot", {}).get(corpse)
    if lt is None or len(p) < 12:
        return
    idx = struct.unpack_from("<I", p, 8)[0]
    # SMSG_LOOT_REMOVED 0x304: u64 cadavere, u32 posizione (-1 = denaro), u64 chi raccoglie
    if idx == 0xffffffff:
        if lt["money"]:
            s.hero["money"] = s.hero.get("money", 0) + lt["money"]
            log(f"denaro raccolto: {lt['money']} (totale {s.hero['money']})")
            s.send(0x10e, combat.value_update(s.hero_guid, {MONEY: s.hero["money"]}))
            lt["money"] = 0
            s.send(0x304, struct.pack("<QIQ", corpse, 0xffffffff, s.hero_guid))
        take = range(len(lt["items"]))
    else:
        take = [idx]
    for i in take:
        if 0 <= i < len(lt["items"]) and lt["items"][i]:
            it = lt["items"][i]
            if give_item(s, it["entry"], it["count"]):
                lt["items"][i] = None
                s.send(0x304, struct.pack("<QIQ", corpse, i, s.hero_guid))
    if not lt["money"] and not any(lt["items"]) and not lt.get("empty"):
        lt["empty"] = True
        s.send(0x305, struct.pack("<QI", corpse, 0))   # vuoto: smette di luccicare
        if lt.get("capture"):                           # cavalcatura catturata raccolta: sparisce
            cr = s.creatures.get(corpse)
            if cr is not None:
                s.mounts.on_claimed(cr)
    if getattr(s, "quests", None):
        s.quests.update_items()                         # oggetti delle quest raccolti
    save_hero(s)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)

