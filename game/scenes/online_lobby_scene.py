"""Lobby ONLINE: squadre, ruoli e scambio dei codici (WebRTC, signaling manuale).

LOBBY (uguale per host e amici): due squadre con un posto grande per ruolo
(game/lobby_ui.py). Un clic su un posto libero e ci si siede; i posti rimasti
li prendono i bot, che giocano quel ruolo (net/roles.py). L'host decide: la scena
mostra sempre lo stato che manda lui (ClientSession.my_seat).
HOST:  in basso "Invita gli amici": un codice per ogni amico in due passi (copia il
       codice, incolla la risposta). La risposta sa da sola di quale amico e'.
AMICO: tre passi grandi (incolla il codice, copia la risposta, aspetta), poi lobby.
Il Pokémon NON si sceglie qui: quando l'host avvia si passa al DRAFT
(online_draft_scene.py).
"""
from __future__ import annotations

import socket
import time

import pygame

import config
from net import client as C
from net.host import (S_CONNECTED, S_CONNECTING, S_DISCONNECTED, S_EMPTY, S_FAILED,
                      S_GATHERING, S_WAITING, HostSession)

from .. import clipboard
from .. import lobby_ui as L
from .. import ui_theme as UI

BG = (14, 20, 17)
PANEL = (24, 34, 29)
BORDER = (60, 84, 66)
GOLD = (235, 210, 90)
TEXT = (230, 232, 225)
DIM = (150, 160, 150)
RED = (240, 120, 110)
GREEN = (130, 220, 140)

_fonts = {}


def font(size, bold=False):
    if (size, bold) not in _fonts:
        _fonts[(size, bold)] = pygame.font.SysFont("consolas", size, bold=bold)
    return _fonts[(size, bold)]


def player_name(app=None) -> str:
    prof = getattr(app, "profile", None)
    return prof["name"] if prof else (socket.gethostname() or "Giocatore")[:16]


def player_avatar(app=None) -> int:
    prof = getattr(app, "profile", None)
    return prof["avatar"] if prof else 0


# --- widget minimi ----------------------------------------------------------------------
class TextField:
    """Campo di testo a una riga: clic per il focus, Ctrl+V incolla, INVIO conferma."""

    def __init__(self, placeholder="", limit=4000):
        self.text = ""
        self.placeholder = placeholder
        self.focused = False
        self.rect = pygame.Rect(0, 0, 0, 0)
        self.limit = limit

    def handle_event(self, ev):
        """Ritorna "submit" su INVIO, True se l'evento è stato consumato."""
        if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
            self.focused = self.rect.collidepoint(ev.pos)
            return self.focused
        if not self.focused or ev.type != pygame.KEYDOWN:
            return False
        if ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            return "submit"
        if ev.key == pygame.K_ESCAPE:
            self.focused = False
            return True
        if ev.key == pygame.K_BACKSPACE:
            self.text = "" if ev.mod & pygame.KMOD_CTRL else self.text[:-1]
        elif ev.key == pygame.K_v and ev.mod & pygame.KMOD_CTRL:
            self.text = (self.text + clipboard.paste().strip())[:self.limit]
        elif ev.unicode and ev.unicode.isprintable():
            self.text = (self.text + ev.unicode)[:self.limit]
        return True

    def draw(self, surface, rect, f):
        self.rect = pygame.Rect(rect)
        pygame.draw.rect(surface, (12, 16, 14), self.rect, border_radius=4)
        pygame.draw.rect(surface, GOLD if self.focused else BORDER, self.rect, 1, border_radius=4)
        shown = self.text or self.placeholder
        col = TEXT if self.text else (110, 118, 110)
        # Mostra la FINE del testo (un codice lungo non entra tutto).
        while shown and f.size(shown)[0] > self.rect.w - 12:
            shown = "…" + shown[2:]
        if self.focused and int(time.monotonic() * 2) % 2 == 0:
            shown += "_"
        surface.blit(f.render(shown, True, col), (self.rect.x + 6, self.rect.y + 5))


class Buttons:
    """Pulsanti ridisegnati a ogni frame: rect -> azione."""

    def __init__(self):
        self.items = []

    def clear(self):
        self.items = []

    def draw(self, surface, rect, label, action, f, enabled=True):
        r = pygame.Rect(rect)
        pygame.draw.rect(surface, (44, 66, 52) if enabled else (30, 36, 32), r, border_radius=4)
        pygame.draw.rect(surface, GOLD if enabled else BORDER, r, 1, border_radius=4)
        t = f.render(label, True, TEXT if enabled else DIM)
        surface.blit(t, (r.centerx - t.get_width() // 2, r.centery - t.get_height() // 2))
        if enabled:
            self.items.append((r, action))
        return r

    def click(self, pos):
        for r, action in self.items:
            if r.collidepoint(pos):
                action()
                return True
        return False


def _scale(surface):
    """(S, ox, oy): misure pensate per 1280x720, scalate e centrate nella finestra."""
    W, H = surface.get_size()
    k = min(W / 1280, H / 720)
    return (lambda v: int(v * k)), (W - int(1280 * k)) // 2, (H - int(720 * k)) // 2


def _dots() -> str:
    return "." * (1 + int(time.monotonic() * 2) % 3)


# --- codici degli amici (host) ----------------------------------------------------------------
class SlotPanel:
    """Un'etichetta per amico e, sotto, i due passi grandi di quello scelto. In partita
    (in_match) serve a far rientrare chi è caduto (F2)."""

    def __init__(self, host: HostSession, in_match=False):
        self.host = host
        self.in_match = in_match
        self.sel = None
        self.errors = {}
        self.copied = {}             # slot -> (sessione del codice copiato, istante)
        self.buttons = Buttons()

    def _rows(self):
        return [v for v in self.host.view[:self.host.max_players]
                if not v["local"] and (v["entity_id"] or not self.in_match)]

    def handle_event(self, ev) -> bool:
        if ev.type == pygame.KEYDOWN and ev.key == pygame.K_v and ev.mod & pygame.KMOD_CTRL:
            self._paste()
            return True
        if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
            return self.buttons.click(ev.pos)
        return False

    def _paste(self):
        """Risposta dagli appunti: il codice dice da sé di quale amico è."""
        from net.signaling import ManualSignaling, SignalingError
        text = clipboard.paste().strip()
        if not text:
            self.errors[self.sel] = "Gli appunti sono vuoti: copia prima la risposta dell'amico."
            return
        try:
            i = ManualSignaling.decode(text).slot
        except SignalingError as e:
            self.errors[self.sel] = str(e)
            return
        if any(v["index"] == i for v in self._rows()):
            self.sel = i
        self.errors[self.sel] = self.host.submit_answer(i, text) or ""

    def _copy(self, v):
        if clipboard.copy(v["code"]):
            self.copied[v["index"]] = (v["session"], time.monotonic())
            self.errors[v["index"]] = ""
        else:
            self.errors[v["index"]] = "Non riesco a scrivere negli appunti: riprova."

    def _open(self, i):
        self.sel = i
        self.errors[i] = ""
        self.host.open_slot(i)

    def _choose(self, v):
        self.sel = v["index"]
        if v["status"] == S_EMPTY and not self.in_match:
            self._open(v["index"])

    def update(self):
        pass

    def draw(self, surface, f, rect=None):
        S, _ox, _oy = _scale(surface)
        mouse = pygame.mouse.get_pos()
        W, H = surface.get_size()
        if rect is None:                      # finestra sopra la partita
            rect = pygame.Rect(0, 0, S(800), S(236))
            rect.center = (W // 2, H // 2)
            UI.alpha_rect(surface, (0, 0, 0, 120), (0, 0, W, H))
        self.buttons.clear()
        pygame.draw.rect(surface, UI.CARD, rect, border_radius=S(12))
        pygame.draw.rect(surface, UI.LINE, rect, 1, border_radius=S(12))
        sm = UI.font(max(10, S(12)))
        x, w = rect.x + S(16), rect.w - S(32)
        t = UI.title_font(max(15, S(20))).render(
            "Fai rientrare un amico" if self.in_match else "Invita gli amici", True, UI.TEXT)
        surface.blit(t, (x, rect.y + S(9)))
        h = sm.render("F2 o ESC per chiudere" if self.in_match
                      else "un codice diverso per ogni amico", True, UI.DIM)
        surface.blit(h, (rect.right - S(16) - h.get_width(), rect.y + S(14)))
        rows = self._rows()
        if not rows:
            surface.blit(sm.render("In questa partita ci sono solo bot.", True, UI.DIM),
                         (x, rect.y + S(60)))
            return
        v = next((r for r in rows if r["index"] == self.sel), None)
        if v is None:
            v = next((r for r in rows if r["status"] == S_DISCONNECTED), rows[0])
            self.sel = v["index"]

        # Etichette degli amici: pallino = stato del collegamento.
        gap, y = S(6), rect.y + S(42)
        cw = min(S(150), (w - gap * (len(rows) - 1)) // len(rows))
        cf = UI.font(max(10, S(12)), bold=True)
        for k, r in enumerate(rows):
            c = pygame.Rect(x + k * (cw + gap), y, cw, S(32))
            on, st = r["index"] == self.sel, r["status"]
            hover = c.collidepoint(mouse)
            pygame.draw.rect(surface, UI.SEL if on or hover else UI.BG, c, border_radius=S(8))
            pygame.draw.rect(surface, GOLD if on else UI.LINE, c, 2 if on else 1,
                             border_radius=S(8))
            col = {S_EMPTY: UI.FAINT, S_CONNECTED: GREEN, S_FAILED: RED,
                   S_DISCONNECTED: RED}.get(st, GOLD)
            pygame.draw.circle(surface, col, (c.x + S(13), c.centery), max(3, S(4)))
            name = r["name"] if r["name"] else f"Amico {r['index']}"
            if not r["name"] and cf.size(name)[0] > cw - S(28):
                name = str(r["index"])               # finestra piccola: basta il numero
            tt = cf.render(L.fit(cf, name, cw - S(28)), True,
                           TEXT if st != S_EMPTY or on else UI.DIM)
            surface.blit(tt, (c.x + S(22), c.centery - tt.get_height() // 2))
            self.buttons.items.append((c, lambda r=r: self._choose(r)))

        # I due passi dell'amico scelto.
        i, st = v["index"], v["status"]
        who = v["name"] or f"Amico {i}"
        by, bh = rect.y + S(86), S(66)
        half = (w - S(12)) // 2
        r1 = pygame.Rect(x, by, half, bh)
        r2 = pygame.Rect(x + half + S(12), by, w - half - S(12), bh)
        whole = pygame.Rect(x, by, w, bh)
        done = self.copied.get(i, (None, 0.0))
        copied = st == S_WAITING and done[0] == v["session"]
        note, ncol = "", UI.DIM
        btn = lambda *a, **kw: L.button(surface, self.buttons, *a, S, mouse, **kw)  # noqa: E731
        if st == S_EMPTY:
            btn(whole, f"Crea il codice per {who}", lambda: self._open(i), kind="primary",
                sub="poi glielo mandi su Discord o WhatsApp", size=17)
        elif st in (S_FAILED, S_DISCONNECTED):
            btn(whole, f"Crea un nuovo codice per {who}", lambda: self._open(i), kind="primary",
                sub="il vecchio codice non vale più", size=17)
            note, ncol = ("Collegamento caduto: con un codice nuovo rientra."
                          if st == S_DISCONNECTED else "Collegamento non riuscito."), RED
        elif st == S_CONNECTED:
            if self.in_match:
                btn(whole, f"{who} è collegato", None, enabled=False, size=17)
            else:
                nxt = next((r for r in rows if r["status"] == S_EMPTY), None)
                if nxt is not None:
                    btn(whole, "Invita un altro amico", lambda: self._open(nxt["index"]),
                        sub=f"{who} è già nella lobby", size=17)
                else:
                    btn(whole, "La lobby è piena", None, enabled=False, size=17)
        else:
            wait = st == S_GATHERING
            btn(r1, f"Preparo il codice{_dots()}" if wait else
                ("Codice copiato!" if copied and time.monotonic() - done[1] < 2 else "Copia il codice"),
                lambda: self._copy(v), num=1, enabled=st == S_WAITING, size=17,
                kind="ghost" if copied else "primary", sub=f"e mandalo a {who}")
            btn(r2, f"Mi collego{_dots()}" if st == S_CONNECTING else "Incolla la risposta",
                self._paste, num=2, enabled=st == S_WAITING, size=17,
                kind="primary" if copied else "ghost", sub="il codice che ti rimanda (Ctrl+V)")
            note = {S_GATHERING: "Ci vogliono al massimo 3 secondi.",
                    S_CONNECTING: "Risposta ricevuta: collegamento in corso."}.get(st) or (
                f"Aspetto la risposta di {who}: copiala dalla chat e premi il passo 2."
                if copied else f"Codice pronto ({len(v['code'])} caratteri).")
        err = self.errors.get(i) or v["error"]
        if err:
            note, ncol = err, RED

        # Riga in basso: stato (o errore) e azioni secondarie.
        fy, fh = by + bh + S(10), S(28)
        right = rect.right - S(16)
        if st not in (S_EMPTY, S_CONNECTED) and not self.in_match:
            right -= S(84)
            btn((right, fy, S(84), fh), "Annulla", lambda: self.host.close_slot(i), size=12)
            right -= S(8)
        if st == S_WAITING:
            right -= S(120)
            btn((right, fy, S(120), fh), "Nuovo codice", lambda: self._open(i), size=12)
            right -= S(8)
        cols = max(20, (right - x) // max(1, sm.size("M")[0]))
        for k, line in enumerate(_wrap(note, cols)[:2]):
            surface.blit(sm.render(line, True, ncol), (x, fy + S(4) + k * (sm.get_height() + 1)))


# --- parte comune della lobby ---------------------------------------------------------------------
class _Lobby:
    """Squadre, chat, pronto e tasti: uguali per l'host e per gli amici."""

    def _init_lobby(self, app):
        self.app = app
        self.next_scene = None
        self.chat = TextField("scrivi in chat (Invio per mandare)", limit=120)
        self.buttons = Buttons()

    def fixed_update(self):
        pass

    def draw(self, surface):
        surface.fill(BG)

    def hud_lines(self):
        return []

    def _menu(self):
        from .menu_scene import MenuScene
        self.next_scene = MenuScene(self.app)

    # --- scelte (le decide l'host: qui si chiedono) ----------------------------------
    def _sit(self, team, role=None):
        me = self.session.my_seat()
        if me is not None:
            self.session.send_choice(team, 0, me["ready"], role)   # il Pokémon è nel draft

    def _toggle_ready(self):
        me = self.session.my_seat()
        if me is not None:
            self.session.send_choice(me["team"], 0, not me["ready"], me["role"])

    def _lobby_event(self, ev) -> bool:
        """Chat, clic e tasti della lobby. True se l'evento è stato usato."""
        r = self.chat.handle_event(ev)
        if r == "submit":
            self.session.send_chat(self.chat.text)
            self.chat.text = ""
        if r:
            return True
        if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
            return self.buttons.click(ev.pos)
        me = self.session.my_seat()
        if ev.type != pygame.KEYDOWN or me is None:
            return False
        lob = self.session.lobby
        roles = L.R.seats(lob["max_slots"] // 2)
        if ev.key == pygame.K_t:
            other = 1 - me["team"]
            taken = {p["role"] for p in lob["players"] if p["team"] == other}
            self._sit(other, None if me["role"] in taken else me["role"])
        elif ev.key == pygame.K_SPACE:
            self._toggle_ready()
        elif 0 <= ev.key - pygame.K_1 < len(roles):
            self._sit(me["team"], roles[ev.key - pygame.K_1])
        else:
            return False
        return True

    # --- disegno --------------------------------------------------------------------
    def _header(self, surface, S, ox, oy, mouse, title, sub, back, on_back):
        W, H = surface.get_size()
        surface.fill(BG)
        UI.top_glow(surface, W, H)
        self.buttons.clear()
        x, y = ox + S(48), oy + S(24)
        r = UI.back_button(surface, back, x, y)
        if r.collidepoint(mouse):
            r = UI.back_button(surface, back, x, y, hover=True)
        self.buttons.items.append((r, on_back))
        tr = UI.title(surface, title, r.right + S(22), oy + S(14), max(22, S(32)))
        surface.blit(UI.font(max(11, S(13))).render(sub, True, DIM), (tr.x, tr.bottom))

    def _draw_lobby(self, surface, S, ox, oy, mouse, on_kick=None):
        """Le squadre (sopra) e la colonna in basso a destra: chat e pulsanti."""
        lob = self.session.lobby
        if lob is None:
            return
        L.draw_teams(surface, pygame.Rect(ox + S(48), oy + S(92), S(1184), S(368)), lob,
                     self.session.slot, self.buttons, self._sit, S, mouse, on_kick)

    def _draw_chat(self, surface, S, rect):
        pygame.draw.rect(surface, UI.CARD, rect, border_radius=S(12))
        pygame.draw.rect(surface, UI.LINE, rect, 1, border_radius=S(12))
        f = UI.font(max(10, S(12)))
        fh = f.get_height() + 12
        self.chat.draw(surface, (rect.x + S(10), rect.bottom - fh - S(9), rect.w - S(20), fh), f)
        lh = f.get_height() + 3
        room = rect.h - fh - S(9) - S(14)
        msgs = list(self.session.chat)[-max(1, room // lh):]
        y = rect.y + S(9)
        if not msgs:
            surface.blit(f.render("Chat della lobby", True, UI.FAINT), (rect.x + S(14), y))
        for name, text in msgs:
            nt = f.render(L.fit(f, name, rect.w // 3) + ": ", True, GOLD)
            surface.blit(nt, (rect.x + S(14), y))
            surface.blit(f.render(L.fit(f, text, rect.w - S(28) - nt.get_width()), True, TEXT),
                         (rect.x + S(14) + nt.get_width(), y))
            y += lh

    def _ready_button(self, surface, S, rect, mouse, primary=True):
        ready = (self.session.my_seat() or {}).get("ready", False)
        L.button(surface, self.buttons, rect, "Pronto! (annulla)" if ready else "Sono pronto",
                 self._toggle_ready, S, mouse, sub="Spazio", size=16,
                 kind="primary" if primary and not ready else "ghost")

    def _hints(self, surface, S, ox, oy, extra=()):
        n = len(L.R.seats((self.session.lobby or {"max_slots": 6})["max_slots"] // 2))
        UI.hints(surface, [("clic", "prendi un posto"), (f"1-{n}", "ruolo"), ("T", "squadra"),
                           ("Spazio", "pronto"), *extra], ox + S(48), oy + S(690))


# --- scena dell'host ---------------------------------------------------------------------------
class OnlineHostLobbyScene(_Lobby):
    def __init__(self, app, map_index=0):
        self._init_lobby(app)
        self.host = HostSession(map_index, player_name(app), host_avatar=player_avatar(app))
        self.host.start()
        self.session = self.host.local
        self.panel = SlotPanel(self.host)

    def _leave(self):
        self.host.shutdown()
        self._menu()

    def handle_events(self, events):
        for ev in events:
            if self._lobby_event(ev) or self.panel.handle_event(ev) or ev.type != pygame.KEYDOWN:
                continue
            if ev.key == pygame.K_ESCAPE:
                self._leave()
            elif ev.key == pygame.K_m:
                self.host.set_map((self.host.map_index + 1) % len(config.MAPS))
            elif ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.host.request_start()

    def update(self, dt):
        self.session.poll()
        if self.session.phase == C.DRAFT:
            from .online_draft_scene import OnlineDraftScene
            self.next_scene = OnlineDraftScene(self.app, self.session, host=self.host)

    def draw_fullres(self, surface, f):
        S, ox, oy = _scale(surface)
        mouse = pygame.mouse.get_pos()
        h = self.host
        self._header(surface, S, ox, oy, mouse, "Lobby online",
                     "Scegli squadra e ruolo: i posti liberi li prendono i bot.", "Chiudi",
                     self._leave)
        # Mappa: due pulsanti in alto a destra.
        bw, right = S(92), ox + S(1232)
        for i, (name, _) in enumerate(config.MAPS):
            r = pygame.Rect(right - (len(config.MAPS) - i) * (bw + S(8)) + S(8), oy + S(26), bw, S(38))
            on = i == h.map_index
            L.button(surface, self.buttons, r, name, lambda i=i: h.set_map(i), S, mouse, size=16,
                     kind="primary" if on else "ghost")
        lab = UI.font(max(11, S(13))).render("Mappa", True, DIM)
        surface.blit(lab, (right - len(config.MAPS) * (bw + S(8)) - S(6) - lab.get_width(),
                           oy + S(45) - lab.get_height() // 2))
        self._draw_lobby(surface, S, ox, oy, mouse, on_kick=h.close_slot)
        y = oy + S(474)
        self.panel.draw(surface, f, pygame.Rect(ox + S(48), y, S(772), S(204)))
        x, w = ox + S(834), S(398)
        self._draw_chat(surface, S, pygame.Rect(x, y, w, S(106)))
        players = (self.session.lobby or {}).get("players", [])
        late = [p["name"] for p in players if not p["ready"]]
        half = (w - S(10)) // 2
        self._ready_button(surface, S, pygame.Rect(x, y + S(116), half, S(56)), mouse)
        L.button(surface, self.buttons, pygame.Rect(x + half + S(10), y + S(116), half, S(56)),
                 "Avvia il draft", h.request_start, S, mouse, size=16, sub="Invio",
                 enabled=bool(players) and not late, kind="primary")
        msg, col = (h.message, RED) if h.message else (
            ("Manca il pronto di: " + ", ".join(late), DIM) if late else
            ("Tutti pronti: si può partire.", GREEN))
        sf = UI.font(max(10, S(12)))
        surface.blit(sf.render(L.fit(sf, msg, w), True, col), (x + S(2), y + S(182)))
        self._hints(surface, S, ox, oy, [("M", "mappa"), ("Invio", "avvia")])


# --- scena dell'amico ----------------------------------------------------------------------------
class OnlineJoinScene(_Lobby):
    def __init__(self, app):
        self._init_lobby(app)
        self.notice = ""              # avviso (es. rientro in una partita in corso)
        self._reset()

    def _reset(self):
        self.peer = None
        self.session = None
        self.future = None
        self.answer_code = ""
        self.error = ""
        self.copied = 0.0

    def _in_lobby(self) -> bool:
        return self.session is not None and self.session.phase == C.LOBBY

    def _step(self) -> int:
        """Passo da fare: 1 incolla il codice, 2 copia la risposta, 3 aspetta l'host."""
        if not self.answer_code:
            return 1
        return 3 if self.copied else 2

    def _paste(self):
        """Codice dell'host dagli appunti: si prepara subito la risposta."""
        from net import rtc
        from net.signaling import ANSWER, ManualSignaling, SignalingError, SignalMessage
        if self.future is not None or self.answer_code:
            return
        text = clipboard.paste().strip()
        if not text:
            self.error = "Gli appunti sono vuoti: copia prima il codice che ti ha mandato l'host."
            return
        try:
            msg = ManualSignaling.decode(text)
        except SignalingError as e:
            self.error = str(e)
            return
        if msg.kind != "O":
            self.error = "Questo è un codice RISPOSTA: serve l'OFFERTA che ti ha mandato l'host."
            return
        if not rtc.available():
            self.error = "Manca aiortc: installa con  pip install aiortc"
            return
        self.error = ""
        self.peer = rtc.RtcPeer()
        rtc.patient_answerer()           # l'host potrebbe incollare la risposta dopo minuti
        self.future = self.peer.accept_offer(msg.sdp)
        self._encode = lambda sdp: ManualSignaling.encode(
            SignalMessage(ANSWER, msg.slot, msg.session, sdp))

    def _copy(self):
        if clipboard.copy(self.answer_code):
            self.copied = time.monotonic()
        else:
            self.error = "Non riesco a scrivere negli appunti: riprova."

    def _retry(self):
        if self.peer is not None:
            self.peer.close()
        self._reset()

    def _leave(self):
        if self.session is not None:
            self.session.close()
        elif self.peer is not None:
            self.peer.close()
        self._menu()

    def handle_events(self, events):
        for ev in events:
            if self._in_lobby():
                if self._lobby_event(ev):
                    continue
            elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                self.buttons.click(ev.pos)
                continue
            elif ev.type == pygame.KEYDOWN:
                ctrl, enter = ev.mod & pygame.KMOD_CTRL, ev.key in (pygame.K_RETURN,
                                                                    pygame.K_KP_ENTER)
                if self._step() == 1 and (enter or (ctrl and ev.key == pygame.K_v)):
                    self._paste()
                elif self._step() > 1 and (enter or (ctrl and ev.key == pygame.K_c)):
                    self._copy()
            if ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE:
                self._leave()

    def update(self, dt):
        from net.client import ClientSession
        from net.transport import FAILED
        if self.future is not None and self.future.done():
            f, self.future = self.future, None
            try:
                self.answer_code = self._encode(f.result())
                self.session = ClientSession(self.peer, player_name(self.app), player_avatar(self.app))
            except Exception as e:
                self.error = f"Offerta non valida: {e}"
                self.peer.close()
                self.peer = None
        if self.peer is not None and self.peer.state == FAILED and not self.error:
            self.error = self.peer.error
        if self.session is not None:
            self.session.poll()
            ph = self.session.phase
            if ph == C.DRAFT or (ph == C.LOADING and self.session.start_info):
                # LOADING diretto = RIENTRO a partita in corso: la scena del draft
                # mostra il caricamento e poi apre la partita (stesso Pokémon).
                from .online_draft_scene import OnlineDraftScene
                self.next_scene = OnlineDraftScene(self.app, self.session)
            if ph in (C.LOST, C.ENDED) and not self.error:
                self.error = self.session.lost_reason or (self.session.end_info or {}).get(
                    "message", "Connessione chiusa.")

    # --- disegno --------------------------------------------------------------------
    def draw_fullres(self, surface, f):
        S, ox, oy = _scale(surface)
        mouse = pygame.mouse.get_pos()
        if self._in_lobby() and not self.notice:
            self._draw_room(surface, S, ox, oy, mouse)
            return
        self._header(surface, S, ox, oy, mouse, "Unisciti a un amico",
                     "Tre passi: vi scambiate due codici su Discord o WhatsApp.", "Menu",
                     self._leave)
        y = oy + S(112)
        big = UI.font(max(13, S(16)), bold=True)
        if self._in_lobby():             # rientro: la partita sta per ripartire
            surface.blit(big.render("Connesso! Rientro in partita...", True, GOLD), (ox + S(48), y))
            return
        if self.notice:
            for line in _wrap(self.notice, S(1184) // big.size("M")[0])[:2]:
                surface.blit(big.render(line, True, GOLD), (ox + S(48), y))
                y += big.get_height() + 4
            y += S(10)
        self._draw_steps(surface, S, pygame.Rect(ox + S(48), y, S(1184), S(400)), mouse)
        if self.error:
            ef = UI.font(max(11, S(14)))
            box = pygame.Rect(ox + S(48), y + S(418), S(1184), S(84))
            pygame.draw.rect(surface, (50, 28, 27), box, border_radius=S(12))
            pygame.draw.rect(surface, (140, 70, 64), box, 1, border_radius=S(12))
            lines = _wrap(self.error, (box.w - S(220)) // ef.size("M")[0])[:3]
            ty = box.centery - len(lines) * (ef.get_height() + 3) // 2
            for i, line in enumerate(lines):
                surface.blit(ef.render(line, True, RED), (box.x + S(20), ty + i * (ef.get_height() + 3)))
            L.button(surface, self.buttons, (box.right - S(170), box.centery - S(23), S(150), S(46)),
                     "Ricomincia", self._retry, S, mouse, size=15)
        UI.hints(surface, [("Ctrl+V", "incolla il codice"), ("Ctrl+C", "copia la risposta"),
                           ("Esc", "menu")], ox + S(48), oy + S(690))

    def _draw_steps(self, surface, S, rect, mouse):
        step, busy = self._step(), self.future is not None
        just = self.copied and time.monotonic() - self.copied < 2
        steps = [
            ("Incolla il codice", "Copia il codice dell'host dalla chat (comincia con PKO), "
             "poi premi qui sotto.", f"Preparo la risposta{_dots()}" if busy else "Incolla il codice",
             self._paste, "Ctrl+V", step == 1 and not busy),
            ("Manda la risposta", "Il gioco ti dà un codice PKA: copialo e rimandalo "
             "all'host nella stessa chat.", "Copiata!" if just else "Copia la risposta",
             self._copy, "Ctrl+C", step >= 2),
            ("Aspetta l'host", "Appena incolla la tua risposta entri nella lobby e scegli "
             "squadra e ruolo. Hai qualche minuto.", None, None, "", False)]
        gap = S(18)
        w = (rect.w - 2 * gap) // 3
        tf, df = UI.title_font(max(17, S(25))), UI.font(max(11, S(17)))
        for i, (title, text, label, act, sub, on) in enumerate(steps, 1):
            r = pygame.Rect(rect.x + (i - 1) * (w + gap), rect.y, w, rect.h)
            now, done = i == step and not self.error, i < step
            pygame.draw.rect(surface, UI.SEL if now else UI.CARD, r, border_radius=S(14))
            pygame.draw.rect(surface, GOLD if now else UI.LINE, r, 2 if now else 1,
                             border_radius=S(14))
            c = pygame.Rect(r.x + S(24), r.y + S(24), S(56), S(56))
            pygame.draw.rect(surface, UI.GREEN if done else ((92, 78, 28) if now else UI.BG), c,
                             border_radius=c.w // 2)
            pygame.draw.rect(surface, GREEN if done else (GOLD if now else UI.LINE), c, 2,
                             border_radius=c.w // 2)
            if done:
                pygame.draw.lines(surface, UI.ON_GREEN, False, [
                    (c.x + S(16), c.y + S(29)), (c.x + S(25), c.y + S(38)), (c.x + S(41), c.y + S(19))],
                    max(2, S(4)))
            else:
                n = tf.render(str(i), True, GOLD if now else DIM)
                surface.blit(n, (c.centerx - n.get_width() // 2, c.centery - n.get_height() // 2))
            t = tf.render(title, True, TEXT if now or done else DIM)
            surface.blit(t, (c.right + S(16), c.centery - t.get_height() // 2))
            y = c.bottom + S(24)
            for line in _wrap(text, (r.w - S(48)) // df.size("M")[0]):
                surface.blit(df.render(line, True, UI.SOFT if now or done else UI.FAINT),
                             (r.x + S(24), y))
                y += df.get_height() + S(5)
            b = pygame.Rect(r.x + S(24), r.bottom - S(24) - S(80), r.w - S(48), S(80))
            if label:
                L.button(surface, self.buttons, b, label, act, S, mouse, size=19, sub=sub,
                         enabled=on and not self.error or (on and i == 1),
                         kind="primary" if now else "ghost")
            elif now:
                t = UI.font(max(13, S(19)), bold=True).render("In attesa" + _dots(), True, GOLD)
                surface.blit(t, (b.x, b.centery - t.get_height() // 2))

    def _draw_room(self, surface, S, ox, oy, mouse):
        s = self.session
        lob = s.lobby or {}
        name = config.MAPS[lob["map_index"]][0] if lob else "?"
        self._header(surface, S, ox, oy, mouse, "Lobby online",
                     "Scegli squadra e ruolo: i posti liberi li prendono i bot.", "Esci", self._leave)
        tf, sm = UI.title_font(max(18, S(26))), UI.font(max(11, S(13)))
        t = tf.render(f"Mappa {name}", True, TEXT)
        surface.blit(t, (ox + S(1232) - t.get_width(), oy + S(20)))
        if s.clock.rtt:
            p = sm.render(f"ping {s.clock.rtt * 1000:.0f} ms", True, DIM)
            surface.blit(p, (ox + S(1232) - p.get_width(), oy + S(20) + t.get_height()))
        self._draw_lobby(surface, S, ox, oy, mouse)
        y = oy + S(474)
        self._draw_chat(surface, S, pygame.Rect(ox + S(48), y, S(772), S(204)))
        side = pygame.Rect(ox + S(834), y, S(398), S(204))
        self._ready_button(surface, S, pygame.Rect(side.x, side.y, side.w, S(84)), mouse)
        late = [p["name"] for p in lob.get("players", []) if not p["ready"]]
        msg = ("Manca il pronto di: " + ", ".join(late) if late
               else "Tutti pronti: ora l'host avvia il draft.")
        yy = side.y + S(98)
        for line in _wrap(msg, side.w // sm.size("M")[0])[:2]:
            surface.blit(sm.render(line, True, UI.SOFT if late else GREEN), (side.x + S(2), yy))
            yy += sm.get_height() + 3
        for line in _wrap("Il Pokémon si sceglie dopo, nel draft.", side.w // sm.size("M")[0]):
            surface.blit(sm.render(line, True, DIM), (side.x + S(2), yy + S(4)))
        self._hints(surface, S, ox, oy)


def _wrap(text, n):
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > n:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines
