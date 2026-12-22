"""Formato di TUTTI i pacchetti del multiplayer online (unico file condiviso).

Host e client importano solo da qui: se cambia un campo, cambia in un posto.
Tutto binario (modulo struct), little-endian, niente JSON.

QUANTIZZAZIONE
- Posizioni: int16 = tile × POS_SCALE (128) -> ±256 tile, passo 1/128 di tile
  (la mappa più grande, 5v5, è 150×150).
- Angoli: uint8, 0..255 = 0..360°. La direzione dello sprite (0..7) viaggia
  come angolo (indice × 32).
- HP: uint16 arrotondati. Raggi: uint8 = tile × 100.

DUE DATA CHANNEL (negotiated, id fissi, vedi CH_*)
- state    (id 0): non ordinato, maxRetransmits 0. Input, snapshot delta, FX.
                   Un pacchetto perso non si ritrasmette: arriva il successivo.
- reliable (id 1): ordinato e affidabile. Lobby, chat, keyframe, azioni
                   critiche (acquisti, gradi, scelte), eventi, fine partita, ping.

NUMERI DI SEQUENZA a 16 bit con ARITMETICA CIRCOLARE (RFC 1982): a 30 Hz un
contatore u16 si riavvolge dopo ~36 minuti, quindi MAI confronti con "<": si
usa seq_newer(). Nessun valore è riservato come sentinella: il keyframe si
segnala con un BIT dei flag (F_KEYFRAME), non con base_seq = 0xFFFF.

Ogni messaggio inizia con un byte di tipo. Il byte HEARTBEAT (0x01) è del
trasporto (net/rtc.py) e non arriva mai al gioco.
"""
from __future__ import annotations

import math
import struct

from .roles import ROLES

PROTO_VERSION = 17      # 2: avatar; 3: draft (R_DRAFT/R_PICK); 4: stato visivo (R_VIS); 5: Smite
                        # 6: ping e chat rapida di squadra (R_TEAM), resa (ACT_SURRENDER)
                        # 7: custodi della tana alta (neutrali e minion nuovi, Chiave Regi),
                        #    via dallo snapshot lo stato della tana di Arceus
                        # 8: lumi (K_WARD), slot visione (ACT_VISION, ACT_TRINKET),
                        #    punto mirato in ACT_USE
                        # 9: stato visivo a differenze
                        # 10: stato visivo sul canale state (S_VIS) con numero, base e conferma
                        # 11: eventi FX compatti (campi e testi a tabella, numeri corti)
                        # 12: roster 3.4.1 (Chimecho, Kommo-o, Flygon): una 3.4.0 non li conosce
                        # 13: auto-acquisto (ACT_AUTOBUY), acquisti da KO
                        # 14: campi a piu' unita' con la specie nella variante (CAMP_SPECIES)
                        # 15: verifica della simulazione a fine partita (net/replay.py)
                        # 16: Dondozo: Tatsugiri tra i minion, scelta della forma (CHOICE_SLOTS)
                        # 17: ruoli della lobby (R_LOBBY, R_CHOICE, R_DRAFT; net/roles.py)

# --- data channel -------------------------------------------------------------
CH_STATE = 0
CH_RELIABLE = 1

# --- tipi di messaggio ----------------------------------------------------------
HEARTBEAT = 0x01        # trasporto: tiene viva la connessione (filtrato da rtc.py)

# canale state
C_INPUT = 0x10          # client -> host: comandi non confermati (ridondanti) + ack snapshot
                        # e ack dello stato visivo
S_SNAP = 0x20           # host -> client: snapshot (delta; keyframe sul canale reliable)
S_FX = 0x21             # host -> client: eventi visivi cosmetici (persi = pazienza)
S_VIS = 0x22            # host -> client: stato visivo a differenze (come R_VIS, vedi pack_vis)

# canale reliable
R_HELLO = 0x40          # client -> host: versione protocollo + nome + avatar
R_WELCOME = 0x41        # host -> client: il tuo slot
R_LOBBY = 0x42          # host -> client: stato della lobby
R_CHOICE = 0x43         # client -> host: squadra, Pokémon, pronto
R_START = 0x44          # host -> client: partita avviata (mappa, la tua entità, giocatori)
R_LOADED = 0x45         # client -> host: mappa caricata, pronto a ricevere snapshot
R_ACTION = 0x46         # client -> host: azione critica (grado, scelta, compra, vendi)
R_CHAT = 0x47           # entrambi i versi
R_EVENT = 0x48          # host -> client: giocatore disconnesso / rientrato
R_END = 0x49            # host -> client: fine partita (vittoria o host chiuso)
R_PING = 0x4A           # client -> host: tempo del client
R_PONG = 0x4B           # host -> client: eco + tempo e tick dell'host
R_BYE = 0x4C            # chiusura volontaria
R_DRAFT = 0x4D          # host -> client: stato del draft (ordine, scelte, turno, tempo)
R_PICK = 0x4E           # client -> host: Pokémon in anteprima o confermato nel draft
R_VIS = 0x4F            # host -> client: STATO VISIVO (stati sulle unità, effetti che
                        # durano, pilastri, spiriti, ricariche): vedi net/visual.py
R_SEED = 0x51           # host -> client: impronta del segreto del seme (net/replay.py)
R_NONCE = 0x52          # client -> host: il suo contributo al seme
R_CHECK = 0x53          # host -> client: impronta dello stato a un certo tick
R_REPLAY = 0x54         # host -> client: registro della partita, a pezzi
R_TEAM = 0x50           # entrambi i versi: ping sulla mappa o frase di chat rapida, SOLO alla
                        # propria squadra (slot, tipo, codice, x, y)

TEAM_PING = 0           # codice = tipo di ping (game/team_comm.PINGS)
TEAM_CHAT = 1           # codice = frase della chat rapida (game/team_comm.QUICK_CHAT)
TEAM_CODES = 16         # codici ammessi: 0..15

# --- comandi sul canale state (dentro C_INPUT) -----------------------------------
CMD_MOVE = 0
CMD_ATTACK = 1
CMD_ATTACKMOVE = 2
CMD_CAST = 3
CMD_STOP = 6
CMD_RECALL = 9
CMD_ATTACKMOVE_CHAMP = 10   # attacco-movimento col tasto "solo Pokémon"
CMD_SMITE = 11              # Smite sul neutrale migliore a portata (deciso dall'host)
STATE_CMDS = (CMD_MOVE, CMD_ATTACK, CMD_ATTACKMOVE, CMD_CAST, CMD_STOP, CMD_RECALL,
              CMD_ATTACKMOVE_CHAMP, CMD_SMITE)
MAX_CMDS_PER_INPUT = 16      # comandi ridondanti al massimo per pacchetto
SLOTS_QWER = ["Q", "W", "E", "R"]   # indice di slot mossa 0..3 nei comandi
# Slot delle SCELTE (ACT_CHOOSE, bitmask delle scelte in sospeso): dopo le mosse, la
# forma di Tatsugiri (Dondozo, engine/evolution.FORM_SLOT, tre opzioni).
CHOICE_SLOTS = SLOTS_QWER + ["T"]
# Nel byte dello slot di CMD_CAST i 6 bit alti portano la pressione del tasto
# (mosse a carica, Tiro Lungo) a passi di CAST_HOLD_STEP s: il formato non cambia.
CAST_HOLD_STEP = 0.05


def pack_cast_slot(slot: int, hold: float = 0.0) -> int:
    q = max(0, min(63, int(round(float(hold or 0.0) / CAST_HOLD_STEP))))
    return (int(slot) & 3) | (q << 2)

# --- azioni sul canale reliable (dentro R_ACTION) --------------------------------
ACT_RANK = 4
ACT_CHOOSE = 5
ACT_BUY = 7
ACT_SELL = 8
ACT_USE = 9             # attiva l'oggetto di uno slot (Mentalerba, Palla Fumo)
ACT_SURRENDER = 10      # voto di resa (1 = sì, 0 = no); il primo sì apre la votazione
ACT_VISION = 11         # tasto V verso (x, y): lume, Spettrosonda o Chiave Regi
ACT_TRINKET = 12        # cambia lo strumento dello slot visione (indice in TRINKET_KINDS)
ACT_AUTOBUY = 13        # auto-acquisto dei consigliati (1 = attivo, 0 = no)
TRINKET_KINDS = ("ward", "sweeper")   # come engine/wards.TRINKETS
ACTIONS = (ACT_RANK, ACT_CHOOSE, ACT_BUY, ACT_SELL, ACT_USE, ACT_SURRENDER, ACT_VISION,
           ACT_TRINKET, ACT_AUTOBUY)

# --- tipi di entità --------------------------------------------------------------
K_POKEMON = 0
K_MINION = 1
K_TOWER = 2
K_CORE = 3
K_WILD = 4              # neutrali della giungla (campi, leggendario, custodi, Arceus)
K_WARD = 5              # lume o Lume Rivelatore: hp = colpi che restano
# `extra` di un lume: somma di questi bit.
WARD_CONTROL, WARD_REVEALED, WARD_DISABLED, WARD_HIDDEN = 1, 2, 4, 8
WARD_BUBBLE = 16        # bolla sospesa della linea Popplio (engine/primarina.py)

# Significato del campo `extra` per tipo di entità.
#   Pokémon: numero di dex (forma attuale)   Torre: tier
#   Minion: indice in MINION_TYPES           Neutrale: kind | (variante << 4)
#   (variante = indice del meteo, della forma per gli Unown, della specie per i campi)
MINION_TYPES = ["melee", "caster", "cannon", "regigigas",
                "tatsugiri_arricciato", "tatsugiri_afflosciato", "tatsugiri_teso"]   # con Dondozo
WILD_KINDS = ["camp", "meteo", "arceus", "unown", "regigigas"]
WILD_WEATHERS = ["", "sun", "rain", "wind"]
CAMP_SPECIES = ["", "slowbro", "magmortar", "carnivine", "tangela", "ariados", "spinarak",
                "hoppip"]   # Wild.species dei campi (engine/jungle.py)

# --- snapshot ----------------------------------------------------------------------
F_KEYFRAME = 0x01       # nessuna base: tutte le entità sono complete
F_GLOBAL = 0x02         # blocco globale presente (cambiato rispetto alla base)
F_HUD = 0x04            # blocco HUD presente (cambiato rispetto alla base)
F_ME = 0x08             # blocco "io" presente (sempre, se il giocatore ha un'entità)

# Maschera dei campi di un'entità nel delta.
M_NEW = 0x01            # entità nuova rispetto alla base: tutti i campi
M_POS = 0x02
M_HP = 0x04
M_LOOK = 0x08           # angolo + flag
M_SIZE = 0x10           # hp max + raggio
M_EXTRA = 0x20          # squadra + extra (dex / tipo minion / tier)

# Indici della tupla-entità (valori GIÀ quantizzati, confrontabili con ==).
E_KIND, E_TEAM, E_X, E_Y, E_ANG, E_FLAGS, E_HP, E_MAXHP, E_RAD, E_EXTRA = range(10)
EF_MOVING = 0x01
EF_ALIVE = 0x02
EF_DISCONNECTED = 0x04  # Pokémon di un giocatore caduto

# Blocco "io" (per la riconciliazione).
ME_ALIVE = 0x01
ME_CAN_MOVE = 0x02
ME_MOVING = 0x04        # l'host lo sta muovendo (per capire che è arrivato)
ME_HAS_ACK = 0x08       # ack_seq è valido (all'inizio non c'è ancora nessun comando)

# Fine partita.
END_VICTORY = 0
END_HOST_QUIT = 1
END_KICKED = 2

# Eventi.
EV_DISCONNECT = 1
EV_RECONNECT = 2
EV_JOIN = 3

# Stato degli slot in lobby.
SLOT_EMPTY = 0
SLOT_WAITING = 1
SLOT_CONNECTED = 2
SLOT_DISCONNECTED = 3

POS_SCALE = 128
MAX_STATE_PACKET = 1100  # oltre, il pacchetto va sul canale reliable (che frammenta)
SEQ_MOD = 1 << 16


class ProtocolError(ValueError):
    """Pacchetto malformato o troncato."""


# --- aritmetica dei numeri di sequenza --------------------------------------------
def seq_next(s: int) -> int:
    return (s + 1) & 0xFFFF


def seq_diff(a: int, b: int) -> int:
    """a - b in aritmetica circolare a 16 bit, nell'intervallo [-32768, 32767]."""
    d = (a - b) & 0xFFFF
    return d - SEQ_MOD if d >= 0x8000 else d


def seq_newer(a: int, b: int) -> bool:
    """True se a è più recente di b (vale anche dopo il riavvolgimento)."""
    return seq_diff(a, b) > 0


# --- quantizzazione ------------------------------------------------------------------
def q_pos(v: float) -> int:
    return max(-32768, min(32767, round(v * POS_SCALE)))


def dq_pos(q: int) -> float:
    return q / POS_SCALE


def q_angle(rad: float) -> int:
    return round(rad / (2 * math.pi) * 256) & 0xFF


def dq_angle(q: int) -> float:
    return q / 256 * 2 * math.pi


def facing_to_angle(idx: int) -> int:
    return (int(idx) % 8) * 32


def angle_to_facing(q: int) -> int:
    return round(q / 32) % 8


# --- scrittura / lettura ---------------------------------------------------------------
class Writer:
    __slots__ = ("b",)

    def __init__(self):
        self.b = bytearray()

    def u8(self, v): self.b += struct.pack("<B", int(v) & 0xFF); return self
    def i8(self, v): self.b += struct.pack("<b", max(-128, min(127, int(v)))); return self
    def u16(self, v): self.b += struct.pack("<H", int(v) & 0xFFFF); return self
    def i16(self, v): self.b += struct.pack("<h", max(-32768, min(32767, int(v)))); return self
    def u32(self, v): self.b += struct.pack("<I", int(v) & 0xFFFFFFFF); return self
    def i32(self, v): self.b += struct.pack("<i", max(-2**31, min(2**31 - 1, int(v)))); return self
    def f32(self, v): self.b += struct.pack("<f", float(v)); return self
    def f64(self, v): self.b += struct.pack("<d", float(v)); return self

    def pos(self, v):
        return self.i16(q_pos(v))

    def s(self, text, limit=255):
        data = (text or "").encode("utf-8")[:min(255, limit)]
        self.u8(len(data)); self.b += data
        return self

    def bytes(self):
        return bytes(self.b)


class Reader:
    __slots__ = ("d", "i")

    def __init__(self, data):
        self.d = data
        self.i = 0

    def _unpack(self, fmt, n):
        if self.i + n > len(self.d):
            raise ProtocolError("pacchetto troncato")
        v = struct.unpack_from(fmt, self.d, self.i)[0]
        self.i += n
        return v

    def u8(self): return self._unpack("<B", 1)
    def i8(self): return self._unpack("<b", 1)
    def u16(self): return self._unpack("<H", 2)
    def i16(self): return self._unpack("<h", 2)
    def u32(self): return self._unpack("<I", 4)
    def i32(self): return self._unpack("<i", 4)
    def f32(self): return self._unpack("<f", 4)
    def f64(self): return self._unpack("<d", 8)
    def pos(self): return dq_pos(self.i16())

    def s(self):
        n = self.u8()
        if self.i + n > len(self.d):
            raise ProtocolError("stringa troncata")
        v = bytes(self.d[self.i:self.i + n]).decode("utf-8", "replace")
        self.i += n
        return v

    def remaining(self):
        return len(self.d) - self.i


def msg_type(data) -> int:
    return data[0] if data else 0


# ==================================================================================
# CANALE STATE
# ==================================================================================
def enc_input(ack_snap, cmds, ack_vis=None) -> bytes:
    """ack_snap: ultimo snapshot applicato (None = nessuno ancora).
    cmds: lista di dict {seq, kind, ...} NON ancora confermati, dal più vecchio.
    Ogni pacchetto li ripete tutti: se un pacchetto si perde, il successivo
    porta gli stessi comandi e l'host scarta quelli già applicati."""
    cmds = cmds[-MAX_CMDS_PER_INPUT:]
    flags = (0 if ack_snap is None else 1) | (0 if ack_vis is None else 2)
    w = Writer().u8(C_INPUT).u8(flags).u16(ack_snap or 0).u16(ack_vis or 0).u8(len(cmds))
    for c in cmds:
        k = c["kind"]
        w.u16(c["seq"]).u8(k)
        if k in (CMD_MOVE, CMD_ATTACKMOVE, CMD_ATTACKMOVE_CHAMP):
            w.pos(c["x"]).pos(c["y"])
        elif k == CMD_ATTACK:
            w.u16(c["target_id"])
        elif k == CMD_CAST:
            w.u8(pack_cast_slot(c["slot"], c.get("hold", 0.0))).pos(c["x"]).pos(c["y"])
        elif k in (CMD_STOP, CMD_RECALL, CMD_SMITE):
            pass
        else:
            raise ValueError(f"comando sconosciuto {k}")
    return w.bytes()


def dec_input(data) -> dict:
    r = Reader(data); r.u8()
    flags = r.u8()
    ack = r.u16()
    ack_vis = r.u16()
    n = r.u8()
    if n > MAX_CMDS_PER_INPUT:
        raise ProtocolError("troppi comandi")
    cmds = []
    for _ in range(n):
        c = {"seq": r.u16(), "kind": r.u8()}
        k = c["kind"]
        if k in (CMD_MOVE, CMD_ATTACKMOVE, CMD_ATTACKMOVE_CHAMP):
            c["x"] = r.pos(); c["y"] = r.pos()
        elif k == CMD_ATTACK:
            c["target_id"] = r.u16()
        elif k == CMD_CAST:
            b = r.u8()
            c["slot"] = b & 3; c["x"] = r.pos(); c["y"] = r.pos()
            if b >> 2:
                c["hold"] = (b >> 2) * CAST_HOLD_STEP
        elif k in (CMD_STOP, CMD_RECALL, CMD_SMITE):
            pass
        else:
            raise ProtocolError(f"comando sconosciuto {k}")
        cmds.append(c)
    return {"ack": ack if flags & 1 else None, "ack_vis": ack_vis if flags & 2 else None,
            "cmds": cmds}


# --- snapshot ------------------------------------------------------------------------
class MissingBase(Exception):
    """Il delta si riferisce a una base che il client non ha (più)."""


class Frame:
    """Stato COMPLETO ricostruito di uno snapshot (dopo aver applicato il delta)."""
    __slots__ = ("seq", "tick", "ents", "glob", "hud", "me", "keyframe", "size")

    def __init__(self, seq, tick, ents, glob, hud, me, keyframe=False, size=0):
        self.seq = seq
        self.tick = tick
        self.ents = ents        # {id: tupla E_*}
        self.glob = glob        # (core0, core1, winner, weather)
        self.hud = hud          # tupla HUD (vedi _w_hud)
        self.me = me            # (x, y, speed_q, flags, ack_seq, ack_tick) o None
        self.keyframe = keyframe
        self.size = size


def _w_ent_full(w, e):
    w.u8(e[E_KIND]).u8(e[E_TEAM]).i16(e[E_X]).i16(e[E_Y]).u8(e[E_ANG]).u8(e[E_FLAGS])
    w.u16(e[E_HP]).u16(e[E_MAXHP]).u8(e[E_RAD]).u16(e[E_EXTRA])


def _r_ent_full(r):
    return (r.u8(), r.u8(), r.i16(), r.i16(), r.u8(), r.u8(), r.u16(), r.u16(), r.u8(), r.u16())


def _w_hud(w, h):
    # (level, xp_q, points, pending, v,r,cd ×4, gold, items)
    w.u8(h[0]).u32(h[1]).u8(h[2]).u8(h[3])
    for i in range(4):
        w.i8(h[4 + i * 3]).u8(h[5 + i * 3]).u16(h[6 + i * 3])
    w.u32(h[16]).u8(len(h[17]))
    for iid in h[17]:
        w.s(iid, 48)


def _r_hud(r):
    out = [r.u8(), r.u32(), r.u8(), r.u8()]
    for _ in range(4):
        out += [r.i8(), r.u8(), r.u16()]
    out.append(r.u32())
    n = r.u8()
    if n > 12:
        raise ProtocolError("troppi oggetti")
    out.append(tuple(r.s() for _ in range(n)))
    return tuple(out)


def _ents_block(ents, bents) -> bytes:
    """Parte delle entità di uno snapshot: aggiornate (solo i gruppi di campi
    cambiati rispetto a `bents`) e rimosse."""
    upd = Writer()
    n_upd = 0
    for eid, e in ents.items():
        b = bents.get(eid)
        if b is None or b[E_KIND] != e[E_KIND]:
            upd.u16(eid).u8(M_NEW)
            _w_ent_full(upd, e)
            n_upd += 1
            continue
        if b == e:
            continue
        m = 0
        if b[E_X] != e[E_X] or b[E_Y] != e[E_Y]:
            m |= M_POS
        if b[E_HP] != e[E_HP]:
            m |= M_HP
        if b[E_ANG] != e[E_ANG] or b[E_FLAGS] != e[E_FLAGS]:
            m |= M_LOOK
        if b[E_MAXHP] != e[E_MAXHP] or b[E_RAD] != e[E_RAD]:
            m |= M_SIZE
        if b[E_TEAM] != e[E_TEAM] or b[E_EXTRA] != e[E_EXTRA]:
            m |= M_EXTRA
        upd.u16(eid).u8(m)
        if m & M_POS:
            upd.i16(e[E_X]).i16(e[E_Y])
        if m & M_HP:
            upd.u16(e[E_HP])
        if m & M_LOOK:
            upd.u8(e[E_ANG]).u8(e[E_FLAGS])
        if m & M_SIZE:
            upd.u16(e[E_MAXHP]).u8(e[E_RAD])
        if m & M_EXTRA:
            upd.u8(e[E_TEAM]).u16(e[E_EXTRA])
        n_upd += 1
    removed = [eid for eid in bents if eid not in ents]
    w = Writer().u16(n_upd)
    w.b += upd.b
    w.u16(len(removed))
    for eid in removed:
        w.u16(eid)
    return bytes(w.b)


def enc_snapshot(seq, tick, ents, glob, hud, me, base=None, blocks=None) -> bytes:
    """Codifica uno snapshot. base = Frame confermato dal client (None = keyframe).
    blocks: dict facoltativo, valido per UN solo giro di invio, dove la parte delle
    entità si ricorda per (base, stato): i compagni di squadra che hanno confermato
    lo stesso snapshot ricevono le stesse differenze, calcolate una volta sola.

    DELTA ENCODING: per ogni entità si scrivono solo i gruppi di campi cambiati
    rispetto alla base; le entità uguali non si scrivono affatto; quelle che
    nella base c'erano e ora no finiscono nella lista "rimosse"."""
    key = base is None
    flags = F_KEYFRAME if key else 0
    if key or glob != base.glob:
        flags |= F_GLOBAL
    if hud is not None and (key or hud != base.hud):
        flags |= F_HUD
    if me is not None:
        flags |= F_ME
    w = Writer().u8(S_SNAP).u16(seq).u16(0 if key else base.seq).u8(flags).u32(tick)
    if flags & F_ME:
        x, y, spd, mf, aseq, atick = me
        w.i16(x).i16(y).u16(spd).u8(mf).u16(aseq).u32(atick)
    if flags & F_GLOBAL:
        w.u16(glob[0]).u16(glob[1]).i8(glob[2]).u8(glob[3])
    if flags & F_HUD:
        _w_hud(w, hud)

    bents = {} if key else base.ents
    if blocks is None:
        w.b += _ents_block(ents, bents)
    else:
        k = (id(bents) if not key else None, id(ents))
        blk = blocks.get(k)
        if blk is None:
            blk = blocks[k] = _ents_block(ents, bents)
        w.b += blk
    return w.bytes()


def peek_snapshot(data) -> tuple:
    """(seq, base_seq, keyframe) senza decodificare tutto."""
    r = Reader(data); r.u8()
    seq, base, flags = r.u16(), r.u16(), r.u8()
    return seq, base, bool(flags & F_KEYFRAME)


def dec_snapshot(data, get_base) -> Frame:
    """Decodifica e ricostruisce lo stato completo. get_base(seq) -> Frame|None."""
    r = Reader(data); r.u8()
    seq, base_seq, flags, tick = r.u16(), r.u16(), r.u8(), r.u32()
    key = bool(flags & F_KEYFRAME)
    base = None
    if not key:
        base = get_base(base_seq)
        if base is None:
            raise MissingBase(base_seq)
    me = None
    if flags & F_ME:
        me = (r.i16(), r.i16(), r.u16(), r.u8(), r.u16(), r.u32())
    if flags & F_GLOBAL:
        glob = (r.u16(), r.u16(), r.i8(), r.u8())
    else:
        glob = base.glob if base is not None else (0, 0, -1, 0)
    if flags & F_HUD:
        hud = _r_hud(r)
    else:
        hud = base.hud if base is not None else None
    ents = {} if key else dict(base.ents)
    for _ in range(r.u16()):
        eid = r.u16()
        m = r.u8()
        if m & M_NEW:
            ents[eid] = _r_ent_full(r)
            continue
        old = ents.get(eid)
        if old is None:
            raise ProtocolError(f"delta su entità sconosciuta {eid}")
        e = list(old)
        if m & M_POS:
            e[E_X] = r.i16(); e[E_Y] = r.i16()
        if m & M_HP:
            e[E_HP] = r.u16()
        if m & M_LOOK:
            e[E_ANG] = r.u8(); e[E_FLAGS] = r.u8()
        if m & M_SIZE:
            e[E_MAXHP] = r.u16(); e[E_RAD] = r.u8()
        if m & M_EXTRA:
            e[E_TEAM] = r.u8(); e[E_EXTRA] = r.u16()
        ents[eid] = tuple(e)
    for _ in range(r.u16()):
        ents.pop(r.u16(), None)
    return Frame(seq, tick, ents, glob, hud, me, keyframe=key, size=len(data))


# --- eventi FX (codifica generica di dict semplici) -------------------------------------
_T_NONE, _T_TRUE, _T_FALSE, _T_INT, _T_FLOAT, _T_STR, _T_NUMS = range(7)


def _w_value(w, v) -> bool:
    if v is None:
        w.u8(_T_NONE)
    elif v is True:
        w.u8(_T_TRUE)
    elif v is False:
        w.u8(_T_FALSE)
    elif isinstance(v, int):
        w.u8(_T_INT).i32(v)
    elif isinstance(v, float):
        w.u8(_T_FLOAT).f32(v)
    elif isinstance(v, str):
        w.u8(_T_STR).s(v, 64)
    elif isinstance(v, (tuple, list)) and len(v) <= 8 and all(
            isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
        w.u8(_T_NUMS).u8(len(v))
        for x in v:
            w.f32(x)
    elif hasattr(v, "x") and hasattr(v, "y"):     # Vec2
        w.u8(_T_NUMS).u8(2).f32(v.x).f32(v.y)
    else:
        return False
    return True


def _r_value(r):
    t = r.u8()
    if t == _T_NONE:
        return None
    if t == _T_TRUE:
        return True
    if t == _T_FALSE:
        return False
    if t == _T_INT:
        return r.i32()
    if t == _T_FLOAT:
        return r.f32()
    if t == _T_STR:
        return r.s()
    if t == _T_NUMS:
        n = r.u8()
        if n > 8:
            raise ProtocolError("tupla troppo lunga")
        return tuple(r.f32() for _ in range(n))
    raise ProtocolError(f"tipo valore sconosciuto {t}")


# --- valori annidati (stato visivo): dict, liste e Vec2 sopra i valori semplici ----------
_T_LIST, _T_DICT, _T_VEC = 7, 8, 9
MAX_NEST = 6


def _w_any(w, v, depth=0) -> bool:
    """Come _w_value, più dict (chiavi str/int), liste e Vec2. Ciò che non si
    sa rappresentare (oggetti del motore, set) si salta: è solo grafica."""
    return _any_into(w.b, v, depth)


_PK_B = struct.Struct("<B").pack
_PK_H = struct.Struct("<H").pack
_PK_i = struct.Struct("<i").pack
_PK_f = struct.Struct("<f").pack
_PK_TT = struct.Struct("<BB").pack
_B_NONE, _B_TRUE, _B_FALSE = bytes([_T_NONE]), bytes([_T_TRUE]), bytes([_T_FALSE])
_B_INT, _B_FLOAT, _B_STR = bytes([_T_INT]), bytes([_T_FLOAT]), bytes([_T_STR])
_B_DICT, _B_LIST, _B_VEC = bytes([_T_DICT]), bytes([_T_LIST]), bytes([_T_VEC])
_B_KSTR, _B_KINT = b"\x00", b"\x01"
_I32_MIN, _I32_MAX = -2**31, 2**31 - 1


def _is_nums(v) -> bool:
    """Tupla/lista corta di soli numeri (si scrive come _T_NUMS)."""
    if len(v) > 8:
        return False
    for x in v:
        t = type(x)
        if t is not int and t is not float and (
                not isinstance(x, (int, float)) or isinstance(x, bool)):
            return False
    return True


def _any_into(b, v, depth) -> bool:
    """_w_any scritto direttamente in un bytearray (stato visivo: ogni tick, per
    ogni giocatore). Stessi byte della versione con un Writer per valore: ciò che
    non si sa scrivere non lascia traccia (si tronca)."""
    if depth > MAX_NEST:
        return False
    t = type(v)
    if t is float:
        b += _B_FLOAT
        b += _PK_f(v)
        return True
    if t is int:
        b += _B_INT
        b += _PK_i(_I32_MIN if v < _I32_MIN else _I32_MAX if v > _I32_MAX else v)
        return True
    if t is str:
        data = v.encode("utf-8")[:64]
        b += _B_STR
        b += _PK_B(len(data))
        b += data
        return True
    if t is bool:
        b += _B_TRUE if v else _B_FALSE
        return True
    if v is None:
        b += _B_NONE
        return True
    if t is dict or isinstance(v, dict):
        b += _B_DICT
        at = len(b)
        b += b"\x00\x00"
        n = 0
        d1 = depth + 1
        for k, x in v.items():
            tk = type(k)
            mark = len(b)
            if tk is str:
                kd = k.encode("utf-8")[:48]
                b += _B_KSTR
                b += _PK_B(len(kd))
                b += kd
            elif tk is int or (isinstance(k, int) and not isinstance(k, bool)):
                b += _B_KINT
                b += _PK_i(max(_I32_MIN, min(_I32_MAX, int(k))))
            elif isinstance(k, str):
                kd = (k or "").encode("utf-8")[:48]
                b += _B_KSTR
                b += _PK_B(len(kd))
                b += kd
            else:
                continue
            if _any_into(b, x, d1):
                n += 1
            else:
                del b[mark:]
        b[at:at + 2] = _PK_H(n & 0xFFFF)
        return True
    if t is list or t is tuple or isinstance(v, (list, tuple)):
        if _is_nums(v):
            if t is not list and t is not tuple and hasattr(v, "x") and hasattr(v, "y"):
                b += _B_VEC                      # tupla con nome (x, y): come prima
                b += _PK_f(float(v.x))
                b += _PK_f(float(v.y))
                return True
            b += _PK_TT(_T_NUMS, len(v))
            for x in v:
                b += _PK_f(float(x))
            return True
        b += _B_LIST
        at = len(b)
        b += b"\x00\x00"
        n = 0
        d1 = depth + 1
        for x in v:
            mark = len(b)
            if _any_into(b, x, d1):
                n += 1
            else:
                del b[mark:]
        b[at:at + 2] = _PK_H(n & 0xFFFF)
        return True
    if hasattr(v, "x") and hasattr(v, "y") and not isinstance(v, (int, float, str)):
        b += _B_VEC
        b += _PK_f(float(v.x))
        b += _PK_f(float(v.y))
        return True
    w = Writer()                    # sottoclassi di int/float/str e casi rari
    if _w_value(w, v):
        b += w.b
        return True
    return False


def _r_any(r, depth=0):
    if depth > MAX_NEST:
        raise ProtocolError("annidamento eccessivo")
    t = r.d[r.i] if r.i < len(r.d) else None
    if t == _T_DICT:
        r.u8()
        out = {}
        for _ in range(r.u16()):
            k = r.s() if r.u8() == 0 else r.i32()
            out[k] = _r_any(r, depth + 1)
        return out
    if t == _T_LIST:
        r.u8()
        return [_r_any(r, depth + 1) for _ in range(r.u16())]
    if t == _T_VEC:
        r.u8()
        from engine.vec import Vec2
        return Vec2(r.f32(), r.f32())
    return _r_value(r)


# STATO VISIVO A DIFFERENZE. Di solito viaggia sul canale state (S_VIS), che non
# ritrasmette: ogni pacchetto ha un numero (vseq) e porta le differenze rispetto a uno
# stato già CONFERMATO dal client (base, ack in C_INPUT), così un pacchetto perso non
# rompe i successivi e l'host lo ripete finché non arriva la conferma. Lo stato intero
# (full) e le differenze troppo grandi vanno sul reliable (R_VIS), stesso formato.
# Lo stato si divide in VOCI indipendenti, ognuna già in byte: una per chiave, e una
# per sotto-chiave nei dizionari grandi di VIS_SPLIT (una unità, un campo del proprio
# Pokémon, una riga del tabellone). Si mandano solo le voci cambiate e quelle sparite.
VIS_SPLIT = ("u", "me", "score")
_VIS_WHOLE, _VIS_STR, _VIS_INT = 0, 1, 2


def vis_items(state: dict) -> dict:
    """{(chiave, sotto-chiave o None): byte} di uno stato visivo."""
    out = {}
    for k, v in state.items():
        if k in VIS_SPLIT:
            subs = v.items() if isinstance(v, dict) else enumerate(v)     # lista: indice
            for sk, x in subs:
                b = bytearray()
                if _any_into(b, x, 2):
                    out[(k, sk)] = bytes(b)
        else:
            b = bytearray()
            if _any_into(b, v, 1):
                out[(k, None)] = bytes(b)
    return out


def vis_delta(items: dict, base: dict | None) -> tuple:
    """(voci cambiate o nuove, voci sparite) rispetto a `base` (None = tutto)."""
    if base is None:
        return list(items.items()), []
    return ([(p, b) for p, b in items.items() if base.get(p) != b],
            [p for p in base if p not in items])


def _w_vis_path(w, path):
    k, sk = path
    w.s(k, 48)
    if sk is None:
        w.u8(_VIS_WHOLE)
    elif isinstance(sk, str):
        w.u8(_VIS_STR).s(sk, 48)
    else:
        w.u8(_VIS_INT).i32(sk)


def _r_vis_path(r):
    k, t = r.s(), r.u8()
    if t == _VIS_WHOLE:
        return k, None
    if k not in VIS_SPLIT or t not in (_VIS_STR, _VIS_INT):
        raise ProtocolError("voce dello stato visivo non valida")
    return k, (r.s() if t == _VIS_STR else r.i32())


def pack_vis(changed, removed, full=False, vseq=0, base=0, state=False) -> bytes:
    w = (Writer().u8(S_VIS if state else R_VIS).u8(1 if full else 0)
         .u16(vseq).u16(0 if full else base).u16(len(changed)))
    for path, b in changed:
        _w_vis_path(w, path)
        w.b += b
    w.u16(len(removed))
    for path in removed:
        _w_vis_path(w, path)
    return w.bytes()


def enc_vis(state: dict) -> bytes:
    """Stato visivo intero (primo pacchetto di una connessione)."""
    return pack_vis(*vis_delta(vis_items(state), None), full=True)


def peek_vis(data) -> tuple:
    """(vseq, base, full) di un pacchetto S_VIS / R_VIS."""
    r = Reader(data); r.u8()
    full = bool(r.u8())
    return r.u16(), r.u16(), full


def dec_vis(data, prev: dict | None = None) -> dict:
    """Nuovo stato visivo: `prev` (lo stato base, che non si tocca) più le
    differenze del pacchetto. Le voci non cambiate restano gli stessi oggetti."""
    r = Reader(data); r.u8()
    full = r.u8()
    r.u16(); r.u16()
    out = {} if full else dict(prev or {})
    copied = set()

    def sub(k):
        """Sotto-dizionario da modificare: copiato la prima volta."""
        if k not in copied:
            copied.add(k)
            old = out.get(k, {})
            out[k] = dict(enumerate(old)) if isinstance(old, list) else dict(old)
        return out[k]

    for _ in range(r.u16()):
        k, sk = _r_vis_path(r)
        if sk is None:
            out[k] = _r_any(r, 1)
        else:
            sub(k)[sk] = _r_any(r, 2)
    for _ in range(r.u16()):
        k, sk = _r_vis_path(r)
        if sk is None:
            out.pop(k, None)
        else:
            sub(k).pop(sk, None)
    if "score" in copied:                        # il tabellone è una lista di righe
        out["score"] = [out["score"][i] for i in sorted(out["score"])]
    for k in VIS_SPLIT:
        if k in copied and k != "u" and not out[k]:
            del out[k]
    out.setdefault("u", {})
    return out


# Gli eventi FX sono dict piccoli e ripetitivi (30 Hz, attacchi base in più copie):
# invece di nome del campo + valore a larghezza fissa si scrive
# - il campo come 1 byte (indice in FX_KEYS; 0xFF + testo se non è in elenco);
# - i testi frequenti come 1 byte (FX_STRS), quelli già scritti nello STESSO pacchetto
#   come riferimento, gli altri per intero (e da lì in poi sono riferibili);
# - gli interi a lunghezza variabile (zigzag), i decimali e le coppie (punti, direzioni)
#   in 1/128 di casella su 16 bit: è solo grafica. Fuori scala si torna a f32.
# Le tabelle si ALLUNGANO soltanto in coda: host e client devono avere la stessa.
(_FX_NONE, _FX_TRUE, _FX_FALSE, _FX_INT, _FX_F32, _FX_Q, _FX_STR, _FX_SREF, _FX_SKNOWN,
 _FX_NUMS, _FX_QNUMS, _FX_QPAIR) = range(12)
FX_Q = 128                  # passo dei decimali: 1/128 (coordinate in caselle, direzioni)
FX_Q_REL = 0.002            # un decimale isolato si arrotonda solo se l'errore è < 0,2%
_FX_KEY_TEXT = 0xFF
FX_KEYS = (
    'rid', 'kind', 'a', 'b', 'big', 'c', 'team', 'melee', 'eid', 'mtype', 'src', 'fx',
    'anim', 'aa', 'wu', 'cy', 'hit', 'move', 'aa_rel', 'tgt', 'spd', 'dmg', 'crit', 'who',
    'radius', 'g', 'aa_cancel', 'dir', 'color', 'o', 'range', 'angle', 'hit_id', 'hits',
    'web', 'pack', 'anim_speed', 'eid2', 'charge', 'stacks', 'dur', 'shock', 'burst',
    'fire', 'delay', 'pts', 'sign', 'stun', 'sweet', 't', 'explosive', 'miss', 'sneak',
    'to', 'wall', 'i', 'allies', 'ally', 'ambush', 'amount', 'at', 'attract', 'back',
    'bloom', 'born', 'bubble', 'bud', 'bulk', 'caster_id', 'category', 'cdr', 'circle',
    'cleared', 'cone', 'done', 'double', 'emp', 'end', 'extra', 'flame', 'foe', 'form',
    'gap', 'id', 'interval', 'land', 'left', 'lvl', 'mult', 'mv', 'n', 'name', 'next',
    'off', 'owner', 'pid', 'poison', 'pos', 'powder', 'power', 'projectile', 'push',
    'rank', 'ret', 'second', 'seed', 'shape', 'speed', 'start', 'storm', 'strike',
    'target_id', 'tele', 'tgt_id', 'total', 'tower', 'tx', 'ty', 'type', 'win', 'wind',
    'z',
)
FX_STRS = (
    # tipi di evento
    'minion_shot', 'attack', 'aa_hit', 'unit_death', 'tower_shot', 'gold', 'projectile',
    'area', 'buff', 'cone', 'dash', 'rockspike', 'ward_place', 'spiritburst', 'hit',
    'spiritbeamhit', 'arcbubble', 'beam', 'spiritbind', 'zone', 'pillar', 'pillarbreak',
    'ward_sweep', 'wishcast', 'wishheal', 'spiritpick', 'spiritwarp', 'ward_hit', 'miss',
    'knockup', 'ward_break', 'absorb', 'blink', 'charm', 'dive', 'endure', 'freeze',
    'futuremark', 'legionally', 'legioncast', 'legionfear', 'link', 'memento',
    'mementocurse', 'painlink', 'painsplit', 'shake', 'spiritawaken', 'starhit', 'sync',
    'thunderstrike', 'vortex',
    # tipi Pokémon e pose
    'Normal', 'Fire', 'Water', 'Electric', 'Grass', 'Ice', 'Fighting', 'Poison', 'Ground',
    'Flying', 'Psychic', 'Bug', 'Rock', 'Ghost', 'Dragon', 'Dark', 'Steel', 'Fairy',
    'Attack', 'Shoot', 'Rotate', '', 'Hop', 'Swing', 'Strike', 'Rumble', 'Charge', 'Hurt',
    'Sleep', 'Twirl', 'Walk', 'white', 'red',
    # effetti e mosse più frequenti (misurati in partite 5v5 di bot)
    'slash', 'florshot', 'totonip', 'ninclaw', 'venomshot', 'octishot', 'magshot',
    'gastorb', 'florseed', 'florstorm', 'spiritshot', 'psyshot', 'owlarrow', 'steelshot',
    'delisnow', 'octimuzzle', 'florpick', 'octihit', 'snvleaf', 'magbolthit',
    'totowatergun', 'charember', 'scyfury', 'polibubble', 'chargedust', 'iceshard',
    'sleevewhip', 'flashcannon', 'gastlick', 'scyslash', 'mothsilver', 'flamecharge',
    'charflamethrower', 'agitate', 'incinerate', 'ninscratch', 'totohydropump', 'poliarc',
    'deligiftthrow', 'deligiftopen', 'owlgigadrain', 'octazooka', 'bodyslam', 'polimud',
    'mothpsybeam', 'octilock', 'mothgust', 'sweetspot', 'tackle', 'scywing', 'psybeam',
    'psycast', 'psyburst', 'snvvinelash', 'florwilt', 'peck', 'mothgustdash',
    'florges_seed', 'scratch', 'florges_petalblizzard', 'watergun', 'lick',
    'venomoth_silverwind', 'deli_present', 'scyther_furycutter2', 'hydropump',
    'florges_roots', 'mudshot', 'venomoth_psybeam', 'venomoth_gust', 'octillery_watergun',
    'octillery_burst', 'gigadrain', 'florges_quickbloom', 'octillery_octazooka',
    'confusion', 'scyther_furycutter', 'ember', 'dragontail', 'wrap', 'vinelash',
    'leafage', 'smackdown', 'takedown', 'iceshardplus', 'bubble', 'deli_fly',
    'incinerateplus', 'shadowball', 'ancientpower', 'flashcannonlong',
    'scyther_wingattack', 'energyball', 'curse_hit', 'tailwhip', 'hammerarm',
    'thundershock', 'fakeout', 'moonblast', 'quickattack', 'hydropulse',
)
_FX_KEY_ID = {k: i for i, k in enumerate(FX_KEYS)}
_FX_STR_ID = {v: i for i, v in enumerate(FX_STRS)}
assert len(FX_KEYS) < _FX_KEY_TEXT and len(FX_STRS) <= 256 and len(_FX_KEY_ID) == len(FX_KEYS) \
    and len(_FX_STR_ID) == len(FX_STRS)
_FX_MAX_REFS = 256          # testi riferibili per pacchetto


def _w_uvar(w, n):
    while n >= 0x80:
        w.b.append((n & 0x7F) | 0x80)
        n >>= 7
    w.b.append(n)


def _r_uvar(r):
    n = shift = 0
    for _ in range(5):
        b = r.u8()
        n |= (b & 0x7F) << shift
        if not b & 0x80:
            return n
        shift += 7
    raise ProtocolError("intero troppo lungo")


def _fx_q(x):
    """x in passi di 1/FX_Q, o None se non sta in 16 bit."""
    if not -256.0 < x < 256.0:            # anche NaN e infiniti
        return None
    return round(x * FX_Q)


def _w_fx_value(w, v, refs: dict) -> bool:
    """Un valore di un evento FX; `refs` (testo -> indice) sono i testi già nel pacchetto."""
    if v is None:
        w.u8(_FX_NONE)
    elif v is True:
        w.u8(_FX_TRUE)
    elif v is False:
        w.u8(_FX_FALSE)
    elif isinstance(v, int):
        v = max(-2**31, min(2**31 - 1, v))
        w.u8(_FX_INT)
        _w_uvar(w, v * 2 if v >= 0 else -v * 2 - 1)        # zigzag: piccoli anche i negativi
    elif isinstance(v, float):
        q = _fx_q(v)
        if q is not None and abs(q / FX_Q - v) <= FX_Q_REL * abs(v):
            w.u8(_FX_Q).i16(q)
        else:
            w.u8(_FX_F32).f32(v)
    elif isinstance(v, str):
        if v in _FX_STR_ID:
            w.u8(_FX_SKNOWN).u8(_FX_STR_ID[v])
        elif v in refs:
            w.u8(_FX_SREF).u8(refs[v])
        else:
            w.u8(_FX_STR).s(v, 64)
            if len(refs) < _FX_MAX_REFS:
                refs[v] = len(refs)
    elif isinstance(v, (tuple, list)) and len(v) <= 8 and all(
            isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
        qs = [_fx_q(float(x)) for x in v]
        if None in qs:
            w.u8(_FX_NUMS).u8(len(v))
            for x in v:
                w.f32(x)
        else:
            if len(qs) == 2:
                w.u8(_FX_QPAIR)
            else:
                w.u8(_FX_QNUMS).u8(len(qs))
            for q in qs:
                w.i16(q)
    elif hasattr(v, "x") and hasattr(v, "y"):     # Vec2
        return _w_fx_value(w, (float(v.x), float(v.y)), refs)
    else:
        return False
    return True


def _r_fx_value(r, refs: list):
    t = r.u8()
    if t == _FX_NONE:
        return None
    if t == _FX_TRUE:
        return True
    if t == _FX_FALSE:
        return False
    if t == _FX_INT:
        z = _r_uvar(r)
        return (z >> 1) ^ -(z & 1)
    if t == _FX_Q:
        return r.i16() / FX_Q
    if t == _FX_F32:
        return r.f32()
    if t == _FX_STR:
        v = r.s()
        if len(refs) < _FX_MAX_REFS:
            refs.append(v)
        return v
    if t == _FX_SREF:
        i = r.u8()
        if i >= len(refs):
            raise ProtocolError("riferimento a un testo FX inesistente")
        return refs[i]
    if t == _FX_SKNOWN:
        i = r.u8()
        if i >= len(FX_STRS):
            raise ProtocolError("testo FX sconosciuto")
        return FX_STRS[i]
    if t == _FX_QPAIR:
        return (r.i16() / FX_Q, r.i16() / FX_Q)
    if t in (_FX_NUMS, _FX_QNUMS):
        n = r.u8()
        if n > 8:
            raise ProtocolError("tupla troppo lunga")
        if t == _FX_NUMS:
            return tuple(r.f32() for _ in range(n))
        return tuple(r.i16() / FX_Q for _ in range(n))
    raise ProtocolError(f"tipo valore FX sconosciuto {t}")


def _enc_fx_event(ev, refs: dict) -> tuple:
    """(byte dell'evento, testi riferibili dopo l'evento). `refs` non si tocca: se
    l'evento non entra nel pacchetto si ricodifica nel successivo."""
    refs = dict(refs)
    items = []
    for k, v in ev.items():
        vw = Writer()
        if _w_fx_value(vw, v, refs):
            items.append((k, vw.b))
    ew = Writer().u8(len(items))
    for k, vb in items:
        i = _FX_KEY_ID.get(k)
        if i is None:
            ew.u8(_FX_KEY_TEXT).s(k, 32)
        else:
            ew.u8(i)
        ew.b += vb
    return ew.b, refs


def enc_fx(tick, events, limit=MAX_STATE_PACKET) -> list:
    """Eventi FX -> lista di pacchetti, ognuno sotto `limit` byte. I campi con
    valori non rappresentabili (oggetti complessi) si saltano: sono cosmetici."""
    packets = []
    cur, n, refs = Writer(), 0, {}

    def flush():
        packets.append(Writer().u8(S_FX).u32(tick).u8(n).bytes() + cur.bytes())

    for ev in events:
        eb, new_refs = _enc_fx_event(ev, refs)
        if n and (len(cur.b) + len(eb) + 6 > limit or n >= 255):
            flush()
            cur, n, refs = Writer(), 0, {}
            eb, new_refs = _enc_fx_event(ev, refs)
        if len(eb) + 6 > limit:
            continue
        cur.b += eb
        refs = new_refs
        n += 1
    if n:
        flush()
    return packets


def dec_fx(data) -> tuple:
    r = Reader(data); r.u8()
    tick = r.u32()
    out, refs = [], []
    for _ in range(r.u8()):
        ev = {}
        for _ in range(r.u8()):
            i = r.u8()
            if i == _FX_KEY_TEXT:
                k = r.s()
            elif i < len(FX_KEYS):
                k = FX_KEYS[i]
            else:
                raise ProtocolError("campo FX sconosciuto")
            ev[k] = _r_fx_value(r, refs)
        out.append(ev)
    return tick, out


# ==================================================================================
# CANALE RELIABLE
# ==================================================================================
def enc_hello(name, avatar=0) -> bytes:
    """avatar = numero di Pokédex del ritratto profilo (0 = nessuno)."""
    return Writer().u8(R_HELLO).u8(PROTO_VERSION).s(name, 24).u16(avatar).bytes()


def dec_hello(data) -> dict:
    r = Reader(data); r.u8()
    version = r.u8()
    if version != PROTO_VERSION:             # versione vecchia: il resto può non tornare
        return {"version": version, "name": "", "avatar": 0}
    return {"version": version, "name": r.s(), "avatar": r.u16()}


def _enc_blob(kind, data: bytes) -> bytes:
    return Writer().u8(kind).bytes() + data


def enc_seed(commit: bytes, late: bool) -> bytes:
    return _enc_blob(R_SEED, bytes([bool(late)]) + commit)


def dec_seed(data) -> dict:
    if len(data) != 34:
        raise ProtocolError("seme non valido")
    return {"late": bool(data[1]), "commit": bytes(data[2:])}


def enc_nonce(nonce: bytes) -> bytes:
    return _enc_blob(R_NONCE, nonce)


def dec_nonce(data) -> bytes:
    if len(data) != 17:
        raise ProtocolError("contributo al seme non valido")
    return bytes(data[1:])


def enc_check(tick: int, digest: bytes) -> bytes:
    return Writer().u8(R_CHECK).u32(tick).bytes() + digest


def dec_check(data) -> tuple:
    r = Reader(data); r.u8()
    tick = r.u32()
    if len(data) != 21:
        raise ProtocolError("impronta non valida")
    return tick, bytes(data[5:])


def enc_replay(index: int, total: int, chunk: bytes) -> bytes:
    return Writer().u8(R_REPLAY).u16(index).u16(total).bytes() + chunk


def dec_replay(data) -> tuple:
    r = Reader(data); r.u8()
    index, total = r.u16(), r.u16()
    if not 0 <= index < total <= 1024:
        raise ProtocolError("pezzo di replay non valido")
    return index, total, bytes(data[5:])


def enc_welcome(slot, max_slots) -> bytes:
    return Writer().u8(R_WELCOME).u8(slot).u8(max_slots).bytes()


def dec_welcome(data) -> dict:
    r = Reader(data); r.u8()
    return {"slot": r.u8(), "max_slots": r.u8()}


NONE8 = 0xFF            # "nessuno" in un campo u8 (bot, non ancora scelto, ruolo qualsiasi)


def _role_id(role) -> int:
    return NONE8 if role is None else ROLES.index(role)


def _role_of(i):
    """Ruolo dal suo numero; fuori tabella = nessuno (lo assegna l'host)."""
    return ROLES[i] if i < len(ROLES) else None


def enc_lobby(map_index, max_slots, players) -> bytes:
    """players: lista di dict {slot, team, pokemon, ready, conn, name, avatar, role}."""
    w = Writer().u8(R_LOBBY).u8(map_index).u8(max_slots).u8(len(players))
    for p in players:
        w.u8(p["slot"]).u8(p["team"]).u8(p["pokemon"]).u8(1 if p["ready"] else 0)
        w.u8(p["conn"]).s(p["name"], 24).u16(p.get("avatar", 0)).u8(_role_id(p.get("role")))
    return w.bytes()


def dec_lobby(data) -> dict:
    r = Reader(data); r.u8()
    map_index, max_slots, n = r.u8(), r.u8(), r.u8()
    players = []
    for _ in range(n):
        players.append({"slot": r.u8(), "team": r.u8(), "pokemon": r.u8(),
                        "ready": bool(r.u8()), "conn": r.u8(), "name": r.s(),
                        "avatar": r.u16(), "role": _role_of(r.u8())})
    return {"map_index": map_index, "max_slots": max_slots, "players": players}


def enc_choice(team, pokemon, ready, role=None) -> bytes:
    """role None = va bene quello che ho (o il primo libero, se cambio squadra)."""
    return (Writer().u8(R_CHOICE).u8(team).u8(pokemon).u8(1 if ready else 0)
            .u8(_role_id(role)).bytes())


def dec_choice(data) -> dict:
    r = Reader(data); r.u8()
    return {"team": r.u8(), "pokemon": r.u8(), "ready": bool(r.u8()), "role": _role_of(r.u8())}


def enc_draft(map_index, entries, turn, hover, time_left, done) -> bytes:
    """entries: [{team, pos, slot (None = bot), poke (None), name, avatar, role}] nell'ordine
    di scelta; turn = indice di chi sceglie (None = finito); time_left in s."""
    def n8(v):
        return NONE8 if v is None else v
    w = Writer().u8(R_DRAFT).u8(map_index).u8(len(entries)).u8(n8(turn)).u8(n8(hover))
    w.u16(min(0xFFFF, int(time_left * 1000))).u8(1 if done else 0)
    for e in entries:
        w.u8(e["team"]).u8(e["pos"]).u8(n8(e["slot"])).u8(n8(e["poke"]))
        w.s(e.get("name", ""), 24).u16(e.get("avatar", 0)).u8(_role_id(e.get("role")))
    return w.bytes()


def dec_draft(data) -> dict:
    def o8(v):
        return None if v == NONE8 else v
    r = Reader(data); r.u8()
    map_index, n, turn, hover = r.u8(), r.u8(), o8(r.u8()), o8(r.u8())
    time_left, done = r.u16() / 1000.0, bool(r.u8())
    entries = []
    for _ in range(n):
        entries.append({"team": r.u8(), "pos": r.u8(), "slot": o8(r.u8()), "poke": o8(r.u8()),
                        "name": r.s(), "avatar": r.u16(), "role": _role_of(r.u8())})
    return {"map_index": map_index, "entries": entries, "turn": turn, "hover": hover,
            "time_left": time_left, "done": done}


def enc_pick(pokemon, lock, color=0) -> bytes:
    # bit 0 = scelta definitiva; bit 1-3 = colore dei fiori (Flabébé, 0-4)
    return Writer().u8(R_PICK).u8(pokemon).u8((1 if lock else 0) | ((color & 7) << 1)).bytes()


def dec_pick(data) -> dict:
    r = Reader(data); r.u8()
    poke = r.u8()
    fl = r.u8()
    return {"pokemon": poke, "lock": bool(fl & 1), "color": (fl >> 1) & 7}


def enc_start(map_path, your_entity_id, players) -> bytes:
    w = Writer().u8(R_START).s(map_path).u16(your_entity_id).u8(len(players))
    for p in players:
        w.u8(p["slot"]).u16(p["entity_id"]).u8(p["team"]).u8(p["pokemon"]).s(p["name"], 24)
        w.u16(p.get("avatar", 0))
    return w.bytes()


def dec_start(data) -> dict:
    r = Reader(data); r.u8()
    map_path, your, n = r.s(), r.u16(), r.u8()
    players = []
    for _ in range(n):
        players.append({"slot": r.u8(), "entity_id": r.u16(), "team": r.u8(),
                        "pokemon": r.u8(), "name": r.s(), "avatar": r.u16()})
    return {"map": map_path, "your_entity_id": your, "players": players}


def enc_loaded() -> bytes:
    return bytes([R_LOADED])


def enc_action(seq, kind, **f) -> bytes:
    w = Writer().u8(R_ACTION).u16(seq).u8(kind)
    if kind == ACT_RANK:
        w.u8(f["slot"])
    elif kind == ACT_CHOOSE:
        w.u8(f["slot"]).u8(f["index"])
    elif kind == ACT_BUY:
        w.s(f["item_id"], 48)
    elif kind == ACT_SELL:
        w.u8(f["slot"])
    elif kind == ACT_USE:
        x, y = f.get("x"), f.get("y")
        aimed = x is not None and y is not None
        w.u8(f["slot"]).u8(1 if aimed else 0)
        if aimed:
            w.pos(x).pos(y)
    elif kind == ACT_SURRENDER:
        w.u8(1 if f["yes"] else 0)
    elif kind == ACT_VISION:
        w.pos(f.get("x", 0.0)).pos(f.get("y", 0.0))
    elif kind == ACT_TRINKET:
        w.u8(f["index"])
    elif kind == ACT_AUTOBUY:
        w.u8(1 if f["on"] else 0)
    else:
        raise ValueError(f"azione sconosciuta {kind}")
    return w.bytes()


def dec_action(data) -> dict:
    r = Reader(data); r.u8()
    out = {"seq": r.u16(), "kind": r.u8()}
    k = out["kind"]
    if k == ACT_RANK:
        out["slot"] = r.u8()
    elif k == ACT_CHOOSE:
        out["slot"] = r.u8(); out["index"] = r.u8()
    elif k == ACT_BUY:
        out["item_id"] = r.s()
    elif k == ACT_SELL:
        out["slot"] = r.u8()
    elif k == ACT_USE:
        out["slot"] = r.u8()
        if r.u8() & 1:
            out["x"] = r.pos(); out["y"] = r.pos()
    elif k == ACT_SURRENDER:
        out["yes"] = bool(r.u8())
    elif k == ACT_VISION:
        out["x"] = r.pos(); out["y"] = r.pos()
    elif k == ACT_TRINKET:
        out["index"] = r.u8()
    elif k == ACT_AUTOBUY:
        out["on"] = bool(r.u8())
    else:
        raise ProtocolError(f"azione sconosciuta {k}")
    return out


def enc_chat(slot, text) -> bytes:
    """Dal client lo slot è ignorato (lo mette l'host: niente impersonificazioni)."""
    return Writer().u8(R_CHAT).u8(slot).s(text, 120).bytes()


def dec_chat(data) -> dict:
    r = Reader(data); r.u8()
    return {"slot": r.u8(), "text": r.s()}


def enc_team(slot, kind, code, x=0.0, y=0.0) -> bytes:
    """Ping o chat rapida. Dal client lo slot è ignorato (lo mette l'host)."""
    return (Writer().u8(R_TEAM).u8(slot).u8(kind).u8(code)
            .i16(q_pos(x)).i16(q_pos(y)).bytes())


def dec_team(data) -> dict:
    r = Reader(data); r.u8()
    out = {"slot": r.u8(), "kind": r.u8(), "code": r.u8()}
    out["x"] = dq_pos(r.i16()); out["y"] = dq_pos(r.i16())
    if out["kind"] not in (TEAM_PING, TEAM_CHAT) or out["code"] >= TEAM_CODES:
        raise ProtocolError("messaggio di squadra non valido")
    return out


def enc_event(kind, slot, name="") -> bytes:
    return Writer().u8(R_EVENT).u8(kind).u8(slot).s(name, 24).bytes()


def dec_event(data) -> dict:
    r = Reader(data); r.u8()
    return {"kind": r.u8(), "slot": r.u8(), "name": r.s()}


def enc_end(winner, reason, message="") -> bytes:
    return Writer().u8(R_END).i8(-1 if winner is None else winner).u8(reason).s(message).bytes()


def dec_end(data) -> dict:
    r = Reader(data); r.u8()
    w = r.i8()
    return {"winner": None if w < 0 else w, "reason": r.u8(), "message": r.s()}


def enc_ping(t_client_ms) -> bytes:
    return Writer().u8(R_PING).u32(t_client_ms).bytes()


def dec_ping(data) -> int:
    r = Reader(data); r.u8()
    return r.u32()


def enc_pong(t_client_ms, host_time, host_tick) -> bytes:
    return Writer().u8(R_PONG).u32(t_client_ms).f64(host_time).u32(host_tick).bytes()


def dec_pong(data) -> dict:
    r = Reader(data); r.u8()
    return {"t_client": r.u32(), "host_time": r.f64(), "host_tick": r.u32()}


def enc_bye(reason=0) -> bytes:
    return Writer().u8(R_BYE).u8(reason).bytes()
