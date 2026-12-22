"""Sessione HOST: topologia a stella, l'host esegue TUTTA la simulazione.

    amico 1 ──┐
    amico 2 ──┼── HOST (simulazione autoritativa a 30 tick/s)
    amico N ──┘      + il giocatore dell'host, collegato in memoria (loopback)

Una RTCPeerConnection SEPARATA per ogni slot; i client parlano solo con
l'host, mai fra loro. I client mandano solo intenzioni (input); l'host le
valida (net/validation.py), le applica e rimanda a ciascuno uno snapshot
delta a 30 Hz, filtrato per visione della sua squadra.

THREAD
La simulazione gira in un thread proprio (HostSession._run), indipendente dal
rendering dell'host. La UI della lobby (thread di gioco) non tocca mai gli
slot direttamente: chiama open_slot/submit_answer/request_start, che mettono
un comando in una queue.Queue letta dal thread dell'host, e legge `view`, una
fotografia degli slot ripubblicata a ogni giro (sostituzione atomica di una
lista). Il WebRTC vive nel suo thread asyncio (net/rtc.py).

ROBUSTEZZA
- Client caduto in partita: il suo Pokémon resta ESATTAMENTE dov'è, fermo,
  bersagliabile e uccidibile; smette solo di ricevere comandi (staccare il
  cavo non salva da un gank). L'host può riaprire lo slot con una nuova
  offerta e il giocatore rientra con lo stesso Pokémon.
- Host chiuso: manda R_END(END_HOST_QUIT) a tutti; se invece muore di colpo
  i client se ne accorgono da soli in 10 s (net/client.py HOST_TIMEOUT).
- Buco di rete (Wi-Fi che salta, router): WebRTC regge da solo decine di
  secondi, quindi la partita NON si chiude prima di CLIENT_TIMEOUT. Dopo
  STALL_AFTER s di silenzio l'host smette di mandare snapshot, stato visivo ed
  effetti a quel client (resterebbero in coda nell'SCTP e arriverebbero tutti
  insieme, già vecchi, ritardando quelli nuovi); dopo STALL_STOP s il Pokémon
  si ferma dov'è, come faceva prima la caduta. Appena il client si rifà vivo
  riceve un delta dall'ultimo snapshot confermato (o un keyframe).
"""
from __future__ import annotations

import collections
import json
import logging
import queue
import random
import secrets
import threading
import time
from pathlib import Path

import config

from . import protocol as P
from . import replay
from . import roles as R
from . import validation as V
from .client import ClientSession
from .draft import DONE_TIME, Draft
from .signaling import ANSWER, OFFER, ManualSignaling, SignalingError, SignalMessage, new_session_id
from .transport import CLOSED, CONNECTED, FAILED, LoopbackTransport

log = logging.getLogger("pokemoba.host")

ROOT = Path(__file__).resolve().parent.parent
MAX_SLOTS = 10                 # 5v5
CLIENT_TIMEOUT = 10.0          # s senza nulla dal client = caduto (prima: buco di rete)
STALL_AFTER = 1.0              # s senza nulla dal client: niente più snapshot finché non torna
STALL_STOP = 3.0               # s senza nulla dal client: il suo Pokémon si ferma dov'è
CONNECT_TIMEOUT = 45.0         # s per completare ICE dopo la risposta
STANDIN_DELAY = 15.0          # s di assenza dopo cui un bot guida il Pokémon di chi è caduto
LOAD_TIMEOUT = 90.0            # s massimo di attesa del caricamento mappa
SNAP_EVERY = max(1, round(config.TICK_RATE / config.SNAPSHOT_RATE))   # tick fra due snapshot
SNAP_HISTORY = 96              # snapshot inviati tenuti come basi (~3.2 s)
KEY_RESEND = 1.0               # s: keyframe non confermato -> se ne manda un altro
VIS_HISTORY = 64               # stati visivi inviati e non ancora superati da una conferma
VIS_RESEND = 0.05               # s: stato visivo non confermato -> si ripete
VIS_FULL_RESEND = 1.0          # s: stato visivo intero non confermato -> se ne manda un altro

# Stato di uno slot, mostrato in lobby.
S_EMPTY = "new"
S_GATHERING = "gathering"
S_WAITING = "waiting"
S_CONNECTING = "connecting"
S_CONNECTED = "connected"
S_FAILED = "failed"
S_DISCONNECTED = "disconnected"
S_LOCAL = "host"


def map_team_size(map_index: int) -> int:
    path = ROOT / config.MAPS[map_index][1]
    try:
        return int(json.loads(path.read_text(encoding="utf-8")).get("team_size", 3))
    except (OSError, ValueError):
        return 3


class Slot:
    def __init__(self, index):
        self.index = index
        self.reset()

    def reset(self):
        self.transport = None
        self.status = S_EMPTY
        self.error = ""
        self.code = ""
        self.session = 0
        self.offer_future = None
        self.answer_future = None
        self.connect_deadline = 0.0
        self.name = ""
        self.avatar = 0               # immagine profilo (n. di Pokédex, 0 = nessuna)
        self.team = 0
        self.role = None              # posto nella squadra (net/roles.py)
        self.pokemon = 0
        self.ready = False
        self.joined = False           # HELLO ricevuto
        self.loaded = False           # mappa caricata dal client
        self.entity_id = 0
        self.guard = V.ClientGuard()
        self.reset_net()

    def reset_net(self):
        """Stato di rete di una sessione client (si azzera a ogni (ri)connessione)."""
        self.history: collections.OrderedDict = collections.OrderedDict()
        self.snap_seq = 0
        self.ack = None
        self.last_key = None          # (seq, istante) dell'ultimo keyframe
        self.last_cmd_seq = None
        self.last_cmd_tick = 0
        self.snap_bytes = 0
        self.halted = False           # fermato per silenzio (STALL_STOP), fino al ritorno
        self.reset_vis()

    def reset_vis(self):
        """Stato visivo (S_VIS): si riparte da uno stato intero."""
        self.vis_seq = 0
        self.vis_hist: collections.OrderedDict = collections.OrderedDict()   # vseq -> (squadra, sue)
        self.vis_ack = None           # ultimo vseq confermato dal client (base delle differenze)
        self.vis_full = None          # (vseq, istante) dell'ultimo stato intero (reliable)
        self.vis_sent_at = -1e9       # ultimo invio (per le ripetizioni)


class HostSession:
    def __init__(self, map_index=0, host_name="Host", host_plays=True, host_avatar=0):
        self.map_index = map_index
        self.team_size = map_team_size(map_index)
        self.slots = [Slot(i) for i in range(MAX_SLOTS)]
        self.phase = "lobby"          # lobby / draft / loading / match / ended / closed
        self.message = ""
        self.view: list = []
        self.local = None
        self.match = self.world = self.sim = None
        self.disconnected: set = set()
        self._dc_since: dict = {}     # entity_id -> istante della caduta (bot sostituto)
        self.rejected_total = 0
        self._cmds: queue.Queue = queue.Queue()
        self._fx: list = []
        self._fx_again: list = []     # [copie rimaste, evento] dell'attacco base (FX_RESEND)
        self._fx_rid = 0
        self._running = False
        self._thread = None
        self._next_tick = 0.0
        self._last_snap_tick = 0
        self._last_step_wall = 0.0
        self._load_deadline = 0.0
        self._ended_sent = False
        # Seme del caso e registro per la verifica a fine partita (net/replay.py).
        self._secret = secrets.token_bytes(32)
        self._nonces: dict = {}       # slot -> contributo del client al seme
        self.recorder = None
        self._checks: list = []       # (tick, impronta) ancora da mandare
        self.draft = None             # net/draft.Draft durante la fase "draft"
        self._draft_done_at = None
        from engine.items import ItemCatalog
        self._item_ids = set(ItemCatalog.load(str(ROOT / "data/items.json")).items)
        if host_plays:
            a, b = LoopbackTransport.pair()
            s0 = self.slots[0]
            s0.transport, s0.status = a, S_LOCAL
            self.local = ClientSession(b, V.clean_text(host_name, 24) or "Host", host_avatar)
            self.local.verify_replay = False
        self._publish()

    # ==================================================================================
    # API per la UI (thread di gioco). Nessuna tocca gli slot: solo code e `view`.
    # ==================================================================================
    @property
    def max_players(self) -> int:
        return min(MAX_SLOTS, 2 * self.team_size)

    def start(self):
        # Il motore (e numpy) si importa QUI, nel thread chiamante, non la prima
        # volta dentro il thread dell'host: su Windows caricare la DLL di numpy in
        # un thread secondario mentre girano i thread nativi di WebRTC puo' restare
        # bloccato per sempre (deadlock del loader). Nel gioco numpy e' gia'
        # caricato dal renderer; senza grafica (collaudo, host dedicato) no.
        import engine.content, engine.match, engine.world, sim.simulation  # noqa: F401,E401
        import game.scenes.char_select_scene  # noqa: F401  (corsie: _suited)
        self._running = True
        self._thread = threading.Thread(target=self._run, name="host-sim", daemon=True)
        self._thread.start()

    def open_slot(self, i):
        """Crea (o rigenera) l'offerta per lo slot i."""
        self._cmds.put(("open", i))

    def attach_transport(self, i, transport):
        """Collega allo slot i un trasporto GIÀ connesso (test, o un futuro
        signaling server che fa la negoziazione per conto suo)."""
        self._cmds.put(("attach", i, transport))

    def close_slot(self, i):
        self._cmds.put(("close", i))

    def submit_answer(self, i, text) -> str | None:
        """Risposta incollata dall'host per lo slot i. Ritorna un errore leggibile o None."""
        try:
            msg = ManualSignaling.decode(text)
        except SignalingError as e:
            return str(e)
        if msg.kind != ANSWER:
            return "Questo è un codice OFFERTA: serve la RISPOSTA che ti ha mandato l'amico."
        if msg.slot != i:
            return f"Questa risposta è per lo slot {msg.slot}, non per lo slot {i}."
        v = self.view[i] if i < len(self.view) else None
        if v is None or v["status"] != S_WAITING or v["session"] != msg.session:
            return "Risposta vecchia o di un'altra offerta: rigenera il codice e rimandalo."
        self._cmds.put(("answer", i, msg))
        return None

    def set_map(self, map_index):
        self._cmds.put(("map", map_index))

    def request_start(self):
        self._cmds.put(("start",))

    def shutdown(self, message="L'host ha chiuso la partita."):
        """Chiusura PULITA: avvisa tutti, poi chiude le connessioni."""
        self._cmds.put(("shutdown", message))
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._running = False

    # ==================================================================================
    # Thread dell'host
    # ==================================================================================
    def _run(self):
        try:
            while self._running:
                now = time.monotonic()
                try:
                    self._process_cmds(now)
                    if not self._running:
                        break
                    self._poll_futures()
                    for s in self.slots:
                        if s.transport is None:
                            continue
                        for ch, data in s.transport.recv():
                            try:
                                self._on_message(s, ch, data, now)
                            except (P.ProtocolError, ValueError, KeyError, IndexError):
                                self._strike(s)
                            except Exception:
                                # Un pacchetto che fa saltare un bug del motore non deve
                                # far cadere la partita di tutti: conta come violazione.
                                self._log_error("messaggio dello slot %d" % s.index)
                                self._strike(s)
                    self._check_links(now)
                    self._advance(now)
                    self._publish()
                except Exception:
                    # Errore nella simulazione o nell'invio: si registra e si va avanti
                    # (prima chiudeva il thread dell'host e tutti venivano disconnessi).
                    self._log_error("ciclo dell'host")
                    if self.phase == "match":
                        self._next_tick = time.monotonic() + config.TICK_DT
                wake = self._next_tick if self.phase == "match" else now + 0.01
                time.sleep(min(0.01, max(0.001, wake - time.monotonic())))
        finally:
            self._close_all()

    def _log_error(self, where):
        """Traccia nel log, al massimo una volta al secondo per non riempire il disco
        se lo stesso errore si ripete a ogni tick."""
        now = time.monotonic()
        self.errors_total = getattr(self, "errors_total", 0) + 1
        if now - getattr(self, "_last_error_log", -10.0) >= 1.0:
            self._last_error_log = now
            log.exception("errore nell'host (%s), totale %d", where, self.errors_total)

    def _advance(self, now):
        if self.phase == "draft":
            self._draft_step(now)
        if self.phase == "loading":
            if (all(s.loaded for s in self._players()) or now > self._load_deadline):
                self.phase = "match"
                self._next_tick = now
                self._last_snap_tick = 0
                self._last_step_wall = now
        if self.phase != "match":
            return
        steps = 0
        while now >= self._next_tick and steps < 8:
            self.sim.step()
            if self.sim.tick_count % replay.CHECK_EVERY == 0:
                self._checks.append((self.sim.tick_count, replay.state_digest(self.sim)))
            self._last_step_wall = now
            if self.match.fx_events:
                self._fx.extend(self.match.fx_events)
                self.match.fx_events.clear()
            self._next_tick += config.TICK_DT
            steps += 1
        if steps == 8:                           # rallentamento: niente spirale di recupero
            self._next_tick = now + config.TICK_DT
        self._standins(now)
        # Subito dopo lo step, contando i TICK: un timer a parte li farebbe partire
        # già vecchi e a intervalli irregolari.
        if steps and self.sim.tick_count - self._last_snap_tick >= SNAP_EVERY:
            self._last_snap_tick = self.sim.tick_count
            self._send_snapshots(now)
        for tick, digest in self._checks:
            self._broadcast(P.enc_check(tick, digest))
        self._checks.clear()
        if self.match.winner is not None and not self._ended_sent:
            self._ended_sent = True
            self.phase = "ended"
            self._send_snapshots(now)
            self._broadcast(P.enc_end(self.match.winner, P.END_VICTORY))
            self._send_replay()

    def _send_replay(self, slot=None):
        parts = replay.chunks(self.recorder.pack(self.sim.tick_count))
        for i, part in enumerate(parts):
            data = P.enc_replay(i, len(parts), part)
            if slot is None:
                self._broadcast(data)
            else:
                self._send(slot, data)

    def _host_action(self, code, p):
        """Intervento dell'host su un Pokemon (rete caduta, bot sostituto, rientro):
        si applica e si registra, perche' il replay deve rifarlo."""
        if p is None:
            return
        replay.HOST_ACTIONS[code](p)
        self.recorder.action(self.sim.tick_count, code, p.id)

    def _standins(self, now):
        """Chi resta fuori per STANDIN_DELAY secondi viene guidato da un bot
        (combatte, farma, alza le mosse) finché non rientra. Il bot NON compra
        oggetti e NON sceglie le evoluzioni: quelle restano al giocatore."""
        for eid, t0 in self._dc_since.items():
            if now - t0 < STANDIN_DELAY:
                continue
            p = self.world.get(eid)
            if p is not None and not p.is_bot:
                self._host_action("s", p)

    def host_clock(self, now=None) -> float:
        """Orologio della partita (s) continuo: tick * dt + frazione del tick in corso."""
        if self.sim is None:
            return 0.0
        now = time.monotonic() if now is None else now
        return (self.sim.tick_count * config.TICK_DT
                + min(config.TICK_DT, max(0.0, now - self._last_step_wall)))

    def _players(self):
        """Slot con un giocatore presente (HELLO ricevuto e connesso)."""
        return [s for s in self.slots[:self.max_players]
                if s.joined and s.status in (S_CONNECTED, S_LOCAL)]

    def _publish(self):
        view = []
        for s in self.slots:
            view.append({"index": s.index, "status": s.status, "error": s.error,
                         "code": s.code, "session": s.session, "name": s.name,
                         "team": s.team, "role": s.role, "pokemon": s.pokemon, "ready": s.ready,
                         "joined": s.joined, "entity_id": s.entity_id,
                         "rejected": s.guard.rejected, "snap_bytes": s.snap_bytes,
                         "local": s.status == S_LOCAL})
        self.view = view

    # --- comandi dalla UI -------------------------------------------------------------------
    def _process_cmds(self, now):
        while True:
            try:
                cmd = self._cmds.get_nowait()
            except queue.Empty:
                return
            op = cmd[0]
            if op == "open":
                self._open_slot(cmd[1], now)
            elif op == "close":
                s = self._slot(cmd[1])
                if s is not None and s.status != S_LOCAL:
                    self._drop(s, "chiuso dall'host")
                    if self.phase == "lobby":
                        s.reset()
            elif op == "attach":
                s = self._slot(cmd[1])
                if s is not None and s.status not in (S_LOCAL, S_CONNECTED):
                    if s.transport is not None:
                        s.transport.close()
                    s.transport, s.status, s.error = cmd[2], S_CONNECTING, ""
                    s.connect_deadline = now + CONNECT_TIMEOUT
            elif op == "answer":
                self._accept_answer(cmd[1], cmd[2], now)
            elif op == "map":
                self._set_map(cmd[1])
            elif op == "start":
                self._start_draft(now)
            elif op == "shutdown":
                self._broadcast(P.enc_end(None, P.END_HOST_QUIT, cmd[1]))
                time.sleep(0.3)                  # lascia partire il messaggio
                self._running = False
                self.phase = "closed"
                return

    def _slot(self, i):
        if isinstance(i, int) and 0 <= i < self.max_players:
            return self.slots[i]
        return None

    def _open_slot(self, i, now):
        s = self._slot(i)
        if s is None or s.status in (S_LOCAL, S_CONNECTED):
            return
        if self.phase != "lobby" and not s.entity_id:
            s.error = "Partita già iniziata: si può riaprire solo lo slot di chi è caduto."
            return
        from . import rtc
        if not rtc.available():
            s.status, s.error = S_FAILED, "Manca aiortc: installa con  pip install aiortc"
            return
        if s.transport is not None:
            s.transport.close()
        s.transport = rtc.RtcPeer()
        s.session = new_session_id()
        s.status, s.error, s.code = S_GATHERING, "", ""
        s.offer_future = s.transport.create_offer()
        s.answer_future = None

    def _accept_answer(self, i, msg, now):
        s = self._slot(i)
        if s is None or s.status != S_WAITING or msg.session != s.session:
            return
        s.status = S_CONNECTING
        s.connect_deadline = now + CONNECT_TIMEOUT
        s.answer_future = s.transport.accept_answer(msg.sdp)

    def _poll_futures(self):
        for s in self.slots:
            f = s.offer_future
            if f is not None and f.done():
                s.offer_future = None
                try:
                    sdp = f.result()
                    s.code = ManualSignaling.encode(SignalMessage(OFFER, s.index, s.session, sdp))
                    s.status = S_WAITING
                except Exception as e:
                    s.status, s.error = S_FAILED, f"Errore nel creare l'offerta: {e}"
            f = s.answer_future
            if f is not None and f.done():
                s.answer_future = None
                try:
                    f.result()
                except Exception as e:
                    s.status, s.error = S_FAILED, f"Risposta non valida: {e}"

    def _set_map(self, map_index):
        if self.phase != "lobby" or not (0 <= map_index < len(config.MAPS)):
            return
        ts = map_team_size(map_index)
        busy = [s for s in self.slots if s.status not in (S_EMPTY, S_FAILED)]
        if any(s.index >= 2 * ts for s in busy):
            self.message = "Troppi slot aperti per questa mappa: chiudi gli ultimi slot prima."
            return
        self.map_index, self.team_size = map_index, ts
        self.message = ""
        # Posti diversi (3v3 senza support, meno giocatori per squadra): ognuno tiene il
        # suo se esiste ancora, se no il primo libero nella sua squadra o nell'altra.
        seated = []
        for s in self.slots:
            if s.joined:
                s.team, s.role = (R.pick_seat(ts, seated, s.team, s.role)
                                  or R.pick_seat(ts, seated, s.team)
                                  or R.pick_seat(ts, seated, 1 - s.team))
                seated.append((s.team, s.role))
        self._broadcast_lobby()

    def _sit(self, s, team, role=None) -> bool:
        """Mette lo slot nel posto chiesto, se e' libero (role None = il primo libero)."""
        others = [(x.team, x.role) for x in self.slots if x.joined and x is not s]
        seat = R.pick_seat(self.team_size, others, team, role)
        if seat is not None:
            s.team, s.role = seat
        return seat is not None

    # --- connessioni ------------------------------------------------------------------------
    def _check_links(self, now):
        for s in self.slots:
            tr = s.transport
            if tr is None or s.status == S_LOCAL:
                continue
            if s.status in (S_GATHERING, S_WAITING, S_CONNECTING):
                if tr.state == FAILED:
                    s.status, s.error = S_FAILED, tr.error or "Connessione fallita."
                elif tr.state == CONNECTED:
                    s.status, s.error = S_CONNECTED, ""
                elif s.status == S_CONNECTING and now > s.connect_deadline:
                    s.status = S_FAILED
                    s.error = ("Nessuna risposta dalla rete dell'amico. Probabile NAT "
                               "simmetrico: servirebbe un server TURN.")
                    tr.close()
            elif s.status == S_CONNECTED:
                quiet = now - tr.last_rx
                if tr.state in (FAILED, CLOSED):
                    self._drop(s, "connessione persa")
                elif quiet > CLIENT_TIMEOUT:
                    self._drop(s, "non risponde")
                elif quiet > STALL_STOP and s.loaded and not s.halted:
                    s.halted = True                  # buco di rete lungo: resta dov'è
                    self._host_action("h", self.world.get(s.entity_id) if self.world else None)
                elif quiet <= STALL_AFTER:
                    s.halted = False

    def _drop(self, s, reason):
        """Un client se n'è andato (o è caduto)."""
        was_joined = s.joined
        if s.transport is not None:
            s.transport.close()
            s.transport = None
        s.joined = s.loaded = False
        s.offer_future = s.answer_future = None
        s.code, s.session = "", 0           # il vecchio codice non vale più
        if self.phase == "lobby" or not s.entity_id:
            name = s.name
            if self.phase == "draft" and self.draft.drop_slot(s.index, time.monotonic()):
                self._broadcast_draft(time.monotonic())     # il suo posto passa a un bot
            s.reset()
            if was_joined:
                self._broadcast_lobby()
                self._broadcast(P.enc_event(P.EV_DISCONNECT, s.index, name))
            return
        s.status, s.error = S_DISCONNECTED, reason
        self._host_action("h", self.world.get(s.entity_id))
        self.disconnected.add(s.entity_id)
        self._dc_since[s.entity_id] = time.monotonic()
        self._broadcast(P.enc_event(P.EV_DISCONNECT, s.index, s.name))
        self._broadcast_lobby()

    def _strike(self, s):
        self.rejected_total += 1
        if s.guard.strike() and s.status != S_LOCAL:
            if s.transport is not None:
                s.transport.send_reliable(P.enc_end(None, P.END_KICKED,
                                                    "Espulso: troppi pacchetti non validi."))
            self._drop(s, "espulso")

    def _send(self, s, data, reliable=True):
        if s.transport is not None:
            if reliable:
                s.transport.send_reliable(data)
            else:
                s.transport.send_state(data)

    def _broadcast(self, data):
        for s in self.slots:
            if s.joined:
                self._send(s, data)

    def _broadcast_lobby(self):
        players = []
        for s in self.slots[:self.max_players]:
            if s.joined or s.status == S_DISCONNECTED:
                conn = P.SLOT_DISCONNECTED if s.status == S_DISCONNECTED else P.SLOT_CONNECTED
                players.append({"slot": s.index, "team": s.team, "pokemon": s.pokemon,
                                "ready": s.ready, "conn": conn, "name": s.name,
                                "avatar": s.avatar, "role": s.role})
        self._broadcast(P.enc_lobby(self.map_index, self.max_players, players))

    # --- messaggi ---------------------------------------------------------------------------
    def _on_message(self, s, ch, data, now):
        t = P.msg_type(data)
        if ch == P.CH_STATE:
            if t != P.C_INPUT:
                raise P.ProtocolError("tipo non ammesso sul canale state")
            if s.joined:
                self._on_input(s, data)
            return
        if not s.guard.reliable.take():
            self._strike(s)                      # flood sul canale reliable
            return
        is_lock = t == P.R_PICK and len(data) > 2 and data[2] & 1   # scelta definitiva
        if t in (P.R_CHOICE, P.R_PICK) and not is_lock and not s.guard.lobby.take():
            return                               # troppe scelte/anteprime: scartate
        if t == P.R_HELLO:
            self._on_hello(s, P.dec_hello(data))
        elif not s.joined:
            raise P.ProtocolError("messaggio prima di HELLO")
        elif t == P.R_CHOICE:
            if self.phase == "lobby":
                c = P.dec_choice(data)
                team = c["team"] % 2
                if c["role"] is not None or team != s.team:
                    self._sit(s, team, c["role"])        # posto preso: resta dov'e'
                s.pokemon = c["pokemon"] % len(config.ROSTER)
                s.ready = c["ready"]
                self._broadcast_lobby()
        elif t == P.R_PICK:
            pk = P.dec_pick(data)
            d = self.draft
            if self.phase == "draft" and d is not None and d.current_slot() == s.index:
                ok = (d.lock(s.index, pk["pokemon"], now) if pk["lock"]
                      else d.hover_pick(s.index, pk["pokemon"]))
                if ok and pk["lock"]:
                    s.flower_color = pk.get("color", 0)   # Flabébé: colore dei fiori
                if ok:
                    self._broadcast_draft(now)
        elif t == P.R_LOADED:
            if s.entity_id:
                s.loaded = True
                s.reset_vis()            # comincia da uno stato visivo intero
        elif t == P.R_NONCE:
            nonce = P.dec_nonce(data)
            if self.recorder is None:          # a partita iniziata il seme e' gia' fatto
                self._nonces.setdefault(s.index, nonce)
        elif t == P.R_ACTION:
            self._on_action(s, P.dec_action(data))
        elif t == P.R_CHAT:
            text = V.clean_text(P.dec_chat(data)["text"])
            if not s.guard.chat.take():
                self._strike(s)
            elif text:
                self._broadcast(P.enc_chat(s.index, text))
        elif t == P.R_TEAM:
            self._on_team(s, P.dec_team(data))
        elif t == P.R_PING:
            self._send(s, P.enc_pong(P.dec_ping(data), self.host_clock(now),
                                     self.sim.tick_count if self.sim else 0))
        elif t == P.R_BYE:
            self._drop(s, "uscito")
        else:
            raise P.ProtocolError(f"tipo sconosciuto {t}")

    def _on_hello(self, s, h):
        if h["version"] != P.PROTO_VERSION:
            self._send(s, P.enc_end(None, P.END_KICKED,
                                    "Versione del gioco diversa da quella dell'host: aggiornate."))
            self._drop(s, "versione diversa")
            return
        if s.joined:
            return
        s.name = V.clean_text(h["name"], 24) or f"Giocatore {s.index}"
        s.avatar = V.valid_avatar(h["avatar"])
        s.joined = True
        s.reset_net()
        self._send(s, P.enc_welcome(s.index, self.max_players))
        self._send(s, P.enc_seed(replay.commitment(self._secret), self.recorder is not None))
        if self.phase == "lobby":
            t0 = sum(1 for x in self._players() if x.team == 0 and x is not s)
            t1 = sum(1 for x in self._players() if x.team == 1 and x is not s)
            self._sit(s, 0 if t0 <= t1 else 1)
            s.ready = False
            self._broadcast(P.enc_event(P.EV_JOIN, s.index, s.name))
            self._broadcast_lobby()
            return
        if s.entity_id:
            # RIENTRO dopo una disconnessione: stesso slot, stesso Pokémon. Se lo
            # guidava un bot, torna al giocatore (fermo, senza ordini del bot).
            self.disconnected.discard(s.entity_id)
            self._dc_since.pop(s.entity_id, None)
            p = self.world.get(s.entity_id) if self.world is not None else None
            if p is not None and getattr(p, "bot_standin", False):
                self._host_action("r", p)
            self._send(s, P.enc_start(config.MAPS[self.map_index][1], s.entity_id,
                                      self._players_info()))
            self._broadcast(P.enc_event(P.EV_RECONNECT, s.index, s.name))
            self._broadcast_lobby()
            if self.phase == "ended" and self.match is not None:
                self._send(s, P.enc_end(self.match.winner, P.END_VICTORY))
                self._send_replay(s)
        else:
            self._send(s, P.enc_end(None, P.END_KICKED, "La partita è già iniziata."))
            self._drop(s, "partita già iniziata")

    # --- input (canale state) -----------------------------------------------------------------
    def _on_input(self, s, data):
        if not s.guard.packets.take():
            self._strike(s)
            return
        m = P.dec_input(data)
        ack = m["ack"]
        if ack is not None and ack in s.history and (s.ack is None or P.seq_newer(ack, s.ack)):
            s.ack = ack
        va = m["ack_vis"]
        if (va is not None and va in s.vis_hist
                and (s.vis_ack is None or P.seq_newer(va, s.vis_ack))):
            s.vis_ack = va
            while next(iter(s.vis_hist)) != va:      # le basi più vecchie non servono più
                s.vis_hist.popitem(last=False)
        if self.phase != "match" or not s.loaded:
            return
        p = self.world.get(s.entity_id)
        if p is None:
            return
        for c in m["cmds"]:
            if s.last_cmd_seq is not None:
                d = P.seq_diff(c["seq"], s.last_cmd_seq)
                if d <= 0:
                    continue                     # già applicato (copia ridondante)
                if d > 1024:
                    self._strike(s)              # fuori finestra: pacchetto falso
                    continue
            s.last_cmd_seq = c["seq"]
            # Si applica all'inizio del prossimo step: lo stato DOPO quello step
            # è il tick tick_count+1 (serve alla riconciliazione del client).
            s.last_cmd_tick = self.sim.tick_count + 1
            if not s.guard.commands.take():
                self._strike(s)
                continue
            cmd = self._validate_cmd(s, p, c)
            if cmd is None:
                self._strike(s)
                continue
            self.sim.queue_command(cmd)

    def _validate_cmd(self, s, p, c):
        from sim.commands import (AttackCommand, AttackMoveCommand, CastMoveCommand,
                                  MoveCommand, RecallCommand, SmiteCommand, StopCommand)
        g = self.world.grid
        k, eid, seq = c["kind"], s.entity_id, c["seq"]   # entità SEMPRE dallo slot
        if k in (P.CMD_MOVE, P.CMD_ATTACKMOVE, P.CMD_ATTACKMOVE_CHAMP, P.CMD_CAST):
            pt = V.clamp_point(c["x"], c["y"], g.width, g.height)
            if pt is None:
                return None
            if k == P.CMD_MOVE:
                return MoveCommand(seq=seq, entity_id=eid, x=pt[0], y=pt[1])
            if k in (P.CMD_ATTACKMOVE, P.CMD_ATTACKMOVE_CHAMP):
                return AttackMoveCommand(seq=seq, entity_id=eid, x=pt[0], y=pt[1],
                                         champs_only=k == P.CMD_ATTACKMOVE_CHAMP)
            if not V.valid_move_slot(c["slot"]):
                return None
            return CastMoveCommand(seq=seq, entity_id=eid, slot=P.SLOTS_QWER[c["slot"]],
                                   x=pt[0], y=pt[1], hold=float(c.get("hold", 0.0)))
        if k == P.CMD_ATTACK:
            from engine.entities import Structure
            tgt = self.world.get(c["target_id"])
            if (tgt is None or not getattr(tgt, "alive", False)
                    or getattr(tgt, "team", s.team) == s.team):
                return None
            if not isinstance(tgt, Structure) and not self.match.vision.is_enemy_visible(
                    s.team, tgt.id):
                return None                      # nella nebbia: non si può mirare
            return AttackCommand(seq=seq, entity_id=eid, target_id=tgt.id)
        if k == P.CMD_STOP:
            return StopCommand(seq=seq, entity_id=eid)
        if k == P.CMD_RECALL:
            return RecallCommand(seq=seq, entity_id=eid)
        if k == P.CMD_SMITE:
            return SmiteCommand(seq=seq, entity_id=eid)
        return None

    def _action_point(self, a):
        """Punto mirato di un'azione, dentro la mappa (None se non valido)."""
        g = self.world.grid
        return V.clamp_point(a["x"], a["y"], g.width, g.height)

    def _on_team(self, s, m):
        """Ping o chat rapida: solo in partita, solo alla squadra di chi lo manda."""
        if self.phase != "match" or not s.entity_id:
            return
        if not s.guard.team.take():
            return                      # troppi ping: scartati (non e' un attacco)
        data = P.enc_team(s.index, m["kind"], m["code"], m["x"], m["y"])
        for o in self.slots:
            if o.joined and o.team == s.team:
                self._send(o, data)

    def _on_action(self, s, a):
        from sim.commands import (AutoBuyCommand, BuyItemCommand, ChooseUpgradeCommand,
                                  RankMoveCommand,
                                  SellItemCommand, SurrenderVoteCommand, TrinketCommand,
                                  UseItemCommand, VisionCommand)
        if not s.guard.actions.take():
            self._strike(s)
            return
        if self.phase != "match" or not s.entity_id:
            return
        k, eid, seq = a["kind"], s.entity_id, a["seq"]
        cmd = None
        if k == P.ACT_RANK and V.valid_move_slot(a["slot"]):
            cmd = RankMoveCommand(seq=seq, entity_id=eid, slot=P.SLOTS_QWER[a["slot"]])
        elif k == P.ACT_CHOOSE and V.valid_choice(a["slot"], a["index"]):
            cmd = ChooseUpgradeCommand(seq=seq, entity_id=eid, slot=P.CHOICE_SLOTS[a["slot"]],
                                       index=a["index"])
        elif k == P.ACT_BUY and a["item_id"] in self._item_ids:
            cmd = BuyItemCommand(seq=seq, entity_id=eid, item_id=a["item_id"])
        elif k == P.ACT_SELL and V.valid_item_slot(a["slot"]):
            cmd = SellItemCommand(seq=seq, entity_id=eid, slot=a["slot"])
        elif k == P.ACT_USE and V.valid_item_slot(a["slot"]):
            pt = self._action_point(a) if "x" in a else (None, None)
            if pt is not None:
                cmd = UseItemCommand(seq=seq, entity_id=eid, slot=a["slot"], x=pt[0], y=pt[1])
        elif k == P.ACT_SURRENDER:
            cmd = SurrenderVoteCommand(seq=seq, entity_id=eid, yes=a["yes"])
        elif k == P.ACT_VISION:
            pt = self._action_point(a)
            if pt is not None:
                cmd = VisionCommand(seq=seq, entity_id=eid, x=pt[0], y=pt[1])
        elif k == P.ACT_TRINKET and 0 <= a["index"] < len(P.TRINKET_KINDS):
            cmd = TrinketCommand(seq=seq, entity_id=eid, kind=P.TRINKET_KINDS[a["index"]])
        elif k == P.ACT_AUTOBUY:
            cmd = AutoBuyCommand(seq=seq, entity_id=eid, on=a["on"])
        if cmd is None:
            self._strike(s)
        else:
            self.sim.queue_command(cmd)

    # --- avvio partita ---------------------------------------------------------------------------
    def _start_draft(self, now):
        """INVIO dell'host in lobby: controlli, poi si passa al DRAFT (net/draft.py)."""
        if self.phase != "lobby":
            return
        players = self._players()
        if not players:
            self.message = "Nessun giocatore."
            return
        if not all(s.ready for s in players):
            self.message = "Non sono tutti pronti."
            return
        for team in (0, 1):
            if sum(1 for s in players if s.team == team) > self.team_size:
                self.message = f"Squadra {'BLU' if team == 0 else 'ROSSA'} troppo numerosa."
                return
        # Gli slot non usati (offerte mai accettate) si chiudono: da qui non entra più nessuno.
        for s in self.slots:
            if not s.joined and s.status not in (S_LOCAL,):
                if s.transport is not None:
                    s.transport.close()
                s.reset()
        humans = {t: [s.index for s in players if s.team == t] for t in (0, 1)}
        self.draft = Draft(self.team_size, humans, len(config.ROSTER), now,
                           roles={s.index: s.role for s in players}, suited=self._suited())
        self._draft_done_at = None
        self.phase = "draft"
        self.message = ""
        self._broadcast_draft(now)

    @staticmethod
    def _suited() -> dict:
        """{ruolo: indici del roster adatti}, dalle corsie della selezione personaggio."""
        from engine.content import load_pokemon_def
        from game.scenes.char_select_scene import lanes_of
        lanes = [lanes_of(load_pokemon_def(str(ROOT / rel))) for rel in config.ROSTER]
        return {r: {i for i, ls in enumerate(lanes) if r in ls} for r in R.ROLES}

    def _draft_step(self, now):
        d = self.draft
        if d.tick(now):
            self._broadcast_draft(now)
        if d.done and self._draft_done_at is None:
            self._draft_done_at = now
            self._broadcast_draft(now)
        if self._draft_done_at is not None and now - self._draft_done_at >= DONE_TIME:
            self._start_match(now)

    def _broadcast_draft(self, now):
        d = self.draft
        entries = []
        for e in d.entries:
            s = self.slots[e["slot"]] if e["slot"] is not None else None
            entries.append({**e, "name": s.name if s else "", "avatar": s.avatar if s else 0})
        self._broadcast(P.enc_draft(self.map_index, entries, d.turn, d.hover,
                                    d.time_left(now), d.done))

    def _start_match(self, now):
        """Fine del draft: si costruisce la partita coi Pokémon scelti (umani e bot)."""
        units, humans = [], []
        for e in sorted(self.draft.entries, key=lambda e: (e["team"], e["pos"])):
            s = self.slots[e["slot"]] if e["slot"] is not None else None
            human = s is not None and s.joined
            if human:
                s.team, s.pokemon = e["team"], e["poke"]
            units.append({"team": e["team"], "pos": e["pos"], "poke": e["poke"], "human": human,
                          "role": e["role"],
                          "color": getattr(s, "flower_color", 0) if human else 0})
            humans.append(s if human else None)
        setup = {"map": self.map_index, "units": units}
        nonces = {s.index: self._nonces[s.index] for s in humans
                  if s is not None and s.index in self._nonces}
        gen = random.Random(replay.match_seed(self._secret, nonces))
        self.world, self.match, self.sim, ids = replay.build_match(setup, gen)
        for s, eid in zip(humans, ids):
            if s is not None:
                s.entity_id = eid
        self.recorder = replay.Recorder(setup, self._secret, nonces,
                                        {s.entity_id: s.index for s in humans if s is not None})
        self.sim.record = self.recorder.commands
        info = self._players_info()
        for s in self._players():
            if s.entity_id:
                s.reset_net()
                self._send(s, P.enc_start(config.MAPS[self.map_index][1], s.entity_id, info))
        self.phase = "loading"
        self._load_deadline = now + LOAD_TIMEOUT
        self.message = ""

    def _players_info(self):
        return [{"slot": s.index, "entity_id": s.entity_id, "team": s.team,
                 "pokemon": s.pokemon, "name": s.name, "avatar": s.avatar}
                for s in self.slots if s.entity_id]

    # --- snapshot -----------------------------------------------------------------------------------
    def _base_for(self, s, now):
        """Base del delta: l'ultimo snapshot CONFERMATO dal client. Se non c'è (inizio,
        rientro, buco più lungo della storia) si usa il keyframe appena mandato sul
        canale reliable, che arriverà di sicuro; altrimenti None = nuovo keyframe."""
        if s.ack is not None and s.ack in s.history:
            return s.history[s.ack]
        if s.last_key is not None and s.last_key[0] in s.history and now - s.last_key[1] < KEY_RESEND:
            return s.history[s.last_key[0]]
        return None

    def _send_snapshots(self, now):
        from .snapshot import (FX_RESEND, capture_global, capture_hud, capture_me,
                               capture_team, fx_must_arrive, fx_redact,
                               fx_visible)
        from .visual import capture_own_visual, capture_team_visual
        tick = self.sim.tick_count
        glob = capture_global(self.match)
        deltas = {}         # stato visivo: differenze già calcolate per squadra e base
        blocks = {}         # snapshot: parte delle entità già codificata per base e stato
        teams = {}          # per squadra: entità, stato visivo e pacchetti FX già codificati
        fx = self._fx
        self._fx = []
        # Attacco base: id e copie negli snapshot successivi (il canale perde pacchetti).
        again = [e for _n, e in self._fx_again]
        for item in self._fx_again:
            item[0] -= 1
        self._fx_again = [it for it in self._fx_again if it[0] > 0]
        for e in fx:
            if fx_must_arrive(e):
                self._fx_rid = (self._fx_rid + 1) & 0x3FFFFFFF
                e["rid"] = self._fx_rid
                self._fx_again.append([FX_RESEND, e])
        fx = fx + again
        for s in self.slots:
            if not (s.joined and s.loaded and s.transport is not None):
                continue
            if now - s.transport.last_rx > STALL_AFTER:
                continue        # buco di rete: tutto resterebbe in coda e arriverebbe vecchio
            # Assolo (Primarina): i compagni della vittima ricevono pacchetti senza di
            # lei, la vittima quelli interi. Di solito l'insieme è vuoto per tutti.
            hidden = self.match.prim_isolated(s.team, s.entity_id)
            shared = teams.get((s.team, hidden))
            if shared is None:
                shared = teams[(s.team, hidden)] = (
                    capture_team(self.match, s.team, self.disconnected, hidden),
                    P.vis_items(capture_team_visual(self.match, s.team, hidden)),
                    P.enc_fx(tick, [fx_redact(self.match, s.team, e) for e in fx
                                    if fx_visible(self.match, s.team, e, hidden)]))
            ents, team_vis, fx_pkts = shared
            p = self.world.get(s.entity_id)
            hud = capture_hud(p)
            me = capture_me(self.match, p, s.last_cmd_seq, s.last_cmd_tick)
            base = self._base_for(s, now)
            s.snap_seq = P.seq_next(s.snap_seq)
            data = P.enc_snapshot(s.snap_seq, tick, ents, glob, hud, me, base, blocks)
            s.history[s.snap_seq] = P.Frame(s.snap_seq, tick, ents, glob, hud, me)
            while len(s.history) > SNAP_HISTORY:
                s.history.popitem(last=False)
            if base is None:
                s.last_key = (s.snap_seq, now)
            # Keyframe e delta troppo grandi vanno sul reliable, che frammenta e
            # riassembla da sé; il canale state resta per i delta piccoli.
            self._send(s, data, reliable=base is None or len(data) > P.MAX_STATE_PACKET)
            s.snap_bytes = len(data)
            self._send_vis(s, p, team_vis, deltas, now)
            for pkt in fx_pkts:
                self._send(s, pkt, reliable=False)

    def _send_vis(self, s, p, team_vis, deltas, now):
        """Stato visivo (stati, effetti che durano, ricariche) sul canale state.
        Le differenze sono sempre rispetto all'ultimo stato CONFERMATO dal client:
        un pacchetto perso non conta, e finché la conferma non arriva l'ultimo
        stato si ripete ogni VIS_RESEND. Di solito la base è la stessa per tutta la
        squadra: la differenza della parte di squadra si calcola una volta sola."""
        from .visual import capture_own_visual
        own_vis = P.vis_items(capture_own_visual(self.match, p))
        last = s.vis_hist[next(reversed(s.vis_hist))] if s.vis_hist else None
        if last is None or last[0] != team_vis or last[1] != own_vis:
            s.vis_seq = P.seq_next(s.vis_seq)
            s.vis_hist[s.vis_seq] = (team_vis, own_vis)
            while len(s.vis_hist) > VIS_HISTORY:
                old, _ = s.vis_hist.popitem(last=False)
                if old == s.vis_ack:
                    s.vis_ack = None
        elif s.vis_ack == s.vis_seq or now - s.vis_sent_at < VIS_RESEND:
            return                                   # confermato, o ripetuto da poco
        base_seq = s.vis_ack
        if base_seq is None and s.vis_full is not None and now - s.vis_full[1] < VIS_FULL_RESEND \
                and s.vis_full[0] in s.vis_hist:
            base_seq = s.vis_full[0]                 # lo stato intero arriva di sicuro (reliable)
        if base_seq == s.vis_seq:
            return                                   # il client ha già questo stato
        base = s.vis_hist.get(base_seq) if base_seq is not None else None
        team_vis, own_vis = s.vis_hist[s.vis_seq]
        if base is None:
            data = P.pack_vis(*P.vis_delta({**team_vis, **own_vis}, None), full=True,
                              vseq=s.vis_seq)
            s.vis_full = (s.vis_seq, now)
            self._send(s, data)
        else:
            key = (s.team, id(base[0]), id(team_vis))
            if key not in deltas:
                deltas[key] = P.vis_delta(team_vis, base[0])
            ch, rm = deltas[key]
            mine, gone = P.vis_delta(own_vis, base[1])
            data = P.pack_vis(ch + mine, rm + gone, vseq=s.vis_seq, base=base_seq, state=True)
            if len(data) > P.MAX_STATE_PACKET:
                data = P.pack_vis(ch + mine, rm + gone, vseq=s.vis_seq, base=base_seq)
                self._send(s, data)
            else:
                self._send(s, data, reliable=False)
        s.vis_sent_at = now

    def _close_all(self):
        for s in self.slots:
            if s.transport is not None and s.status != S_LOCAL:
                s.transport.close()
        if self.slots[0].transport is not None and self.slots[0].status == S_LOCAL:
            self.slots[0].transport.close()
        self.phase = "closed"
