"""Interfaccia del negozio (overlay). Comprare/vendere solo in base.

Tre colonne, pensate per chi non ha mai giocato:
- a sinistra le CATEGORIE (Consigliati in cima);
- al centro la griglia di sole icone col prezzo (il nome al passaggio del
  mouse), divisa in sezioni Base / Intermedi / Completi; nei Consigliati:
  oggetti consigliati, i PEZZI per costruirli e gli oggetti d'inizio partita;
- a destra i DETTAGLI dell'oggetto scelto e il suo ALBERO DI COSTRUZIONE: i
  pezzi già posseduti hanno la spunta, il pezzo più utile che si può comprare
  adesso lampeggia in verde e, se l'oggetto completo costa troppo, un riquadro
  spiega che conviene comprare i pezzi intermedi (lo sconto resta).
In basso: i 6 oggetti posseduti (clic = dettagli, destro = vendi; tasti 1-6
li attivano) e lo slot visione.

Clic su un'icona = la sceglie (dettagli + albero); doppio clic o tasto destro =
compra; clic su un nodo dell'albero = dettagli di quel pezzo, che si compra col
pulsante. Ritorna le azioni come ('buy', id) / ('sell', n) / ('trinket', tipo):
la validità la controlla la simulazione, qui si mostra solo il motivo.

Sfondo del pannello pre-renderizzato per dimensione; testi in cache.
Icone: assets/items/<icon>.png (tools/fetch_items.py, da PokeAPI/sprites),
scalate nearest; se il file manca, segnaposto colorato con l'iniziale.
"""
from __future__ import annotations

from pathlib import Path

import pygame

from engine.items import ITEM_SLOTS
from engine.wards import TRINKET_NAMES, TRINKETS

from . import ui_theme as ui
from . import ward_fx

_MAX_W, _MAX_H = 1080, 620
_HEAD_H, _FOOT_H = 48, 84
_SIDE_W, _DETAIL_W = 150, 384
_TILE_W, _TILE_H, _TILE_GAP = 60, 74, 8
_LEAF_W, _LEVEL_H = 50, 60          # albero: larghezza di una foglia, passo tra livelli
_DOUBLE_MS = 400
_ICON_DIR = Path(__file__).resolve().parents[1] / "assets" / "items"
_REC_TAB = ("rec", "Consigliati")
_TIER_NAMES = {1: "Base", 2: "Intermedi", 3: "Completi"}
_TIER_LABEL = {1: "Oggetto base", 2: "Oggetto intermedio", 3: "Oggetto completo"}
_TRINKET_HELP = {
    "ward": ("Tasto V: pianta un lume entro 5 tile (anche oltre i muri). Vede 7 tile per "
             "2 minuti, poi sparisce; dopo 1 s è invisibile ai nemici e si rompe con 3 "
             "attacchi. 2 cariche, massimo 3 lumi in piedi."),
    "sweeper": ("Tasto V: per 7 s scopre i lumi nemici entro 5,5 tile: si vedono, si "
                "possono attaccare e smettono di dare visione. Ricarica 90-60 s."),
}

# Colori (palette dei menu, ui_theme) + stati del negozio.
_OK = (120, 214, 128)        # comprabile / posseduto
_OK_DIM = (52, 104, 62)
_PRICE = (226, 196, 108)     # prezzo non ancora raggiungibile
_NO = (120, 124, 118)        # non comprabile (gruppo, massimo, inventario)
_STAT = (150, 214, 156)
_NOTE = (222, 214, 160)
_WIRE = (120, 134, 112)

# Etichette delle statistiche (chiavi di items.json -> testo, percentuale?).
_STAT_LABELS = [
    ("hp", "HP", False), ("attack", "Att.", False), ("defense", "Dif.", False),
    ("sp_attack", "Att.Sp.", False), ("sp_defense", "Dif.Sp.", False),
    ("attack_speed", "vel.att.", True), ("move_speed_pct", "vel.mov.", True),
    ("crit", "brutto colpo", True), ("lifesteal", "rubavita", True),
    ("omnivamp", "rubavita (anche mosse)", True), ("cdr", "rid. ricariche", True),
    ("heal_power", "cure/scudi", True),
    ("armor_pen_pct", "penetr. Dif.", True), ("magic_pen_pct", "penetr. Dif.Sp.", True),
]


def _icon_color(item_id: str):
    h = sum((i + 1) * ord(c) for i, c in enumerate(item_id))   # stabile tra un avvio e l'altro
    return (70 + h % 120, 70 + (h // 7) % 120, 70 + (h // 53) % 120)


def stats_text(it) -> str:
    return ", ".join(_stat_parts(it))


def _stat_parts(it) -> list:
    parts = []
    for key, label, pct in _STAT_LABELS:
        v = it.stats.get(key)
        if not v:
            continue
        parts.append(f"{v * 100:+.0f}% {label}" if pct else f"{v:+.0f} {label}")
    return parts


class ShopUI:
    def __init__(self):
        self.open = False
        self.tab = _REC_TAB[0]
        self.root = None         # oggetto di cui si mostra l'albero
        self.focus = None        # oggetto di cui si mostrano i dettagli (nodo dell'albero)
        self.focus_slot = None   # oppure: slot posseduto scelto (dettagli + vendi)
        self._scroll = 0
        self._max_scroll = 0
        self._hits = []          # (rect, tipo, valore): l'ultimo disegnato vince
        self._grid_rect = pygame.Rect(0, 0, 0, 0)
        self._panel = pygame.Rect(0, 0, _MAX_W, _MAX_H)
        self._icons: dict = {}   # (item_id, size) -> Surface
        self._txt: dict = {}     # (testo, size, bold, colore) -> Surface
        self._bg = None          # (size, Surface) sfondo statico del pannello
        self._last_click = (None, 0)
        self._evo = {}
        self._hints = {}

    def toggle(self):
        self.open = not self.open

    # --- input ----------------------------------------------------------------
    def handle_event(self, ev):
        if not self.open or ev.type != pygame.MOUSEBUTTONDOWN:
            return None
        if ev.button in (4, 5):   # rotellina sulla griglia
            if self._grid_rect.collidepoint(ev.pos):
                step = -40 if ev.button == 4 else 40
                self._scroll = max(0, min(self._max_scroll, self._scroll + step))
            return None
        for rect, kind, val in reversed(self._hits):
            if rect.collidepoint(ev.pos):
                return self._click(kind, val, ev.button)
        return None  # clic dentro il pannello ma non su un bottone

    def _click(self, kind, val, button):
        if kind == "tab":
            self.tab, self._scroll = val, 0
            return None
        if kind == "trinket":
            return ("trinket", val)
        if kind == "buy":
            return ("buy", val)
        if kind == "sell":
            self.focus_slot = None
            return ("sell", val)
        if kind == "slot":
            if button == 3:
                self.focus_slot = None
                return ("sell", val)
            self.focus_slot = val
            return None
        # tile della griglia, nodo dell'albero, "si usa per"
        now = pygame.time.get_ticks()
        double = self._last_click[0] == (kind, val) and now - self._last_click[1] < _DOUBLE_MS
        self._last_click = ((kind, val), now)
        self.focus_slot = None
        if kind == "node":
            self.focus = val
        else:
            self.root = self.focus = val
        if button == 3 or double:
            self._last_click = (None, 0)
            return ("buy", val)
        return None

    def consumes(self, pos):
        return self.open and self._panel.collidepoint(pos)

    # --- icone e testi --------------------------------------------------------
    def _icon(self, catalog, iid, size, font):
        key = (iid, size)
        surf = self._icons.get(key)
        if surf is not None:
            return surf
        it = catalog.get(iid)
        path = _ICON_DIR / f"{it.icon}.png" if it is not None and it.icon else None
        surf = None
        if path is not None and path.exists():
            try:
                img = pygame.image.load(str(path))
                img = img.convert_alpha() if pygame.display.get_surface() else img
                # crop del bordo trasparente, poi scala intera NEAREST (pixel art)
                bb = img.get_bounding_rect()
                if bb.w and bb.h:
                    img = img.subsurface(bb).copy()
                big = max(bb.w, bb.h, 1)
                if big > size:   # icona piu' grande della casella (Scudo Rovinato 64x64)
                    img = pygame.transform.scale(img, (max(1, bb.w * size // big),
                                                       max(1, bb.h * size // big)))
                else:
                    k = max(1, size // big)
                    img = pygame.transform.scale(img, (bb.w * k, bb.h * k))
                surf = pygame.Surface((size, size), pygame.SRCALPHA)
                surf.blit(img, ((size - img.get_width()) // 2, (size - img.get_height()) // 2))
            except (pygame.error, ValueError):
                surf = None
        if surf is None:   # segnaposto: quadrato colorato con l'iniziale
            surf = pygame.Surface((size, size), pygame.SRCALPHA)
            col = _icon_color(iid)
            pygame.draw.rect(surf, col, surf.get_rect(), border_radius=4)
            pygame.draw.rect(surf, tuple(max(0, c - 50) for c in col), surf.get_rect(), 2,
                             border_radius=4)
            letter = (it.name[:1] if it is not None else iid[:1]).upper()
            t = font.render(letter, True, (245, 245, 245))
            surf.blit(t, ((size - t.get_width()) // 2, (size - t.get_height()) // 2))
        self._icons[key] = surf
        return surf

    def _t(self, text, size, color, bold=False):
        key = (text, size, bold, color)
        s = self._txt.get(key)
        if s is None:
            if len(self._txt) > 800:
                self._txt.clear()
            s = self._txt[key] = ui.font(size, bold).render(text, True, color)
        return s

    @staticmethod
    def _wrap(text, size, max_w, bold=False):
        f = ui.font(size, bold)
        lines, line = [], ""
        for w in text.split(" "):
            trial = (line + " " + w).strip()
            if f.size(trial)[0] > max_w and line:
                lines.append(line)
                line = w
            else:
                line = trial
        if line:
            lines.append(line)
        return lines

    @staticmethod
    def _fit(font, text, max_w):
        if font.size(text)[0] <= max_w:
            return text
        while text and font.size(text + "…")[0] > max_w:
            text = text[:-1]
        return text + "…"

    # --- regole (solo per mostrare stato e motivo; decide la simulazione) -----
    def _status(self, catalog, iid, owned, gold, near_base):
        """(prezzo da pagare, comprabile?, motivo se no)."""
        price = catalog.effective_price(iid, owned)
        if not catalog.group_ok(iid, owned):
            return price, False, "Ne hai già uno di questo tipo"
        if not catalog.count_ok(iid, owned):
            return price, False, "Ne hai già il massimo"
        if len(owned) - len(catalog.components_in(iid, owned)) + 1 > ITEM_SLOTS:
            return price, False, "Inventario pieno: vendi qualcosa"
        if gold < price:
            return price, False, f"Mancano {int(price - gold)} oro"
        if not near_base:
            return price, False, "Torna in base per comprare"
        return price, True, ""

    def _tree(self, catalog, iid, owned):
        """Nodi dell'albero come dict(id, d, cov, kids, x): `cov` = pezzo coperto
        da un oggetto posseduto, nello stesso ordine di ItemCatalog.components_in."""
        pool = list(owned)
        nodes = []

        def build(cid, depth, covered, parent):
            idx = len(nodes)
            nodes.append({"id": cid, "d": depth, "cov": covered, "kids": []})
            if parent is not None:
                nodes[parent]["kids"].append(idx)
            it = catalog.get(cid)
            for c in (it.build_from if it is not None and depth < 3 else []):
                if not covered and c in pool:
                    pool.remove(c)
                    build(c, depth + 1, True, idx)
                else:
                    build(c, depth + 1, covered, idx)

        build(iid, 0, False, None)
        cursor = [0]

        def place(idx):   # x in unità di foglia: centro dei figli
            kids = nodes[idx]["kids"]
            if not kids:
                nodes[idx]["x"] = cursor[0] + 0.5
                cursor[0] += 1
            else:
                for k in kids:
                    place(k)
                nodes[idx]["x"] = (nodes[kids[0]]["x"] + nodes[kids[-1]]["x"]) / 2
        place(0)
        return nodes, cursor[0]

    @staticmethod
    def _uses(catalog, iid):
        """Oggetti che usano `iid` come pezzo (un livello sopra)."""
        return [i for i in catalog.intermediate_ids + catalog.completed_ids
                if iid in catalog.get(i).build_from]

    # --- disegno --------------------------------------------------------------
    def _background(self, size, layout):
        if self._bg is not None and self._bg[0] == size:
            return self._bg[1]
        w, h = size
        s = pygame.Surface(size, pygame.SRCALPHA)
        pygame.draw.rect(s, (*ui.BG, 246), s.get_rect(), border_radius=12)
        head = pygame.Rect(0, 0, w, _HEAD_H)
        pygame.draw.rect(s, (*ui.PANEL, 255), head, border_top_left_radius=12,
                         border_top_right_radius=12)
        pygame.draw.line(s, ui.BORDER, (0, _HEAD_H), (w, _HEAD_H))
        side, grid, det, foot = layout
        pygame.draw.rect(s, (*ui.CARD, 255), side)
        pygame.draw.rect(s, (18, 26, 22, 255), det)
        pygame.draw.line(s, ui.LINE, (side.right, side.y), (side.right, side.bottom))
        pygame.draw.line(s, ui.LINE, (det.x, det.y), (det.x, det.bottom))
        pygame.draw.line(s, ui.BORDER, (0, foot.y), (w, foot.y))
        pygame.draw.rect(s, (*ui.PANEL, 255), foot, border_bottom_left_radius=12,
                         border_bottom_right_radius=12)
        pygame.draw.rect(s, ui.BORDER, s.get_rect(), 2, border_radius=12)
        # filo dorato in alto (luce da in alto a sinistra)
        pygame.draw.line(s, (120, 104, 52), (14, 1), (w // 2, 1))
        self._bg = (size, s)
        return s

    def draw(self, surface, font, catalog, gold, owned, recommended, near_base,
             cooldowns=None, now=0.0, evo=None, hints=None, trinket=None, dead=False, auto_buy=False):
        """`recommended` = lista di id (o un ruolo: si usano i consigliati del ruolo).
        `evo` = oggetti evolutivi da evidenziare (id -> forma che danno; Scyther).
        `dead` = KO in attesa del respawn: si compra e si vende anche lontano dalla
        base (lo slot visione no). `auto_buy` = auto-acquisto attivo (intestazione)."""
        self._evo = dict(evo or {})       # oggetto -> forma in cui fa evolvere
        self._hints = dict(hints or {})   # oggetto -> frase per questo Pokémon
        if isinstance(recommended, str):
            recommended = catalog.recommended_for(recommended)
        recommended = [i for i in recommended if catalog.get(i)]
        owned = list(owned)
        self._hits = []
        self._tip = None
        if self.focus_slot is not None and self.focus_slot >= len(owned):
            self.focus_slot = None
        if self.root is None or catalog.get(self.root) is None:
            self.root = self.focus = (recommended or catalog.completed_ids or [None])[0]
        if self.focus is None:
            self.focus = self.root

        W, H = surface.get_size()
        pw, ph = min(W - 24, _MAX_W), min(H - 24, _MAX_H)
        p = self._panel = pygame.Rect((W - pw) // 2, (H - ph) // 2, pw, ph)
        body_h = ph - _HEAD_H - _FOOT_H
        side = pygame.Rect(0, _HEAD_H + 1, _SIDE_W, body_h - 1)
        det = pygame.Rect(pw - _DETAIL_W, _HEAD_H + 1, _DETAIL_W, body_h - 1)
        grid = pygame.Rect(side.right + 1, _HEAD_H + 1, det.x - side.right - 1, body_h - 1)
        foot = pygame.Rect(0, ph - _FOOT_H, pw, _FOOT_H)
        surface.blit(self._background((pw, ph), (side, grid, det, foot)), p)
        mouse = pygame.mouse.get_pos()

        shop_ok = near_base or dead
        self._draw_header(surface, p, gold, near_base, dead, auto_buy)
        self._draw_tabs(surface, catalog, side.move(p.x, p.y), mouse)
        self._draw_grid(surface, font, catalog, grid.move(p.x, p.y), recommended, owned,
                        gold, shop_ok, mouse)
        self._draw_detail(surface, font, catalog, det.move(p.x, p.y), owned, gold,
                          shop_ok, mouse)
        self._draw_footer(surface, font, catalog, foot.move(p.x, p.y), owned, cooldowns,
                          now, trinket, near_base, mouse)
        if self._tip is not None:
            self._draw_tip(surface, *self._tip)

    # header ------------------------------------------------------------------
    def _draw_header(self, surface, p, gold, near_base, dead=False, auto_buy=False):
        ui.title(surface, "NEGOZIO", p.x + 18, p.y + 9, 24, shadow=2)
        # oro
        x = p.x + 168
        cy = p.y + _HEAD_H // 2
        pill = pygame.Rect(x, cy - 14, 118, 28)
        pygame.draw.rect(surface, (30, 26, 12), pill, border_radius=14)
        pygame.draw.rect(surface, (110, 92, 34), pill, 1, border_radius=14)
        pygame.draw.circle(surface, (150, 112, 24), (x + 15, cy + 1), 8)
        pygame.draw.circle(surface, ui.GOLD, (x + 14, cy), 8)
        pygame.draw.circle(surface, (255, 240, 160), (x + 12, cy - 2), 3)
        t = self._t(f"{int(gold)}", 16, ui.GOLD, True)
        surface.blit(t, (x + 30, cy - t.get_height() // 2))
        # stato base
        if near_base:
            msg, col = "Sei in base: puoi comprare", _OK
        elif dead:
            msg, col = "KO: puoi comprare fino al rientro in campo", _OK
        else:
            msg, col = "Lontano dalla base: torna in base per comprare", ui.RED
        t = self._t(msg, 13, col)
        surface.blit(t, (pill.right + 16, cy - t.get_height() // 2))
        msg_right = pill.right + 16 + t.get_width()
        # chiudi
        t = self._t("chiudi", 12, ui.DIM)
        tx = p.right - 16 - t.get_width()
        surface.blit(t, (tx, cy - t.get_height() // 2))
        ui.keycap(surface, "P", tx - 30, cy - 11)
        if auto_buy:   # promemoria (si cambia dalle opzioni, ESC), se c'è posto
            a = self._t("AUTO-ACQUISTO", 11, _OK, True)
            ax = tx - 30 - 18 - a.get_width()
            if ax > msg_right + 16:
                surface.blit(a, (ax, cy - a.get_height() // 2))

    # categorie ---------------------------------------------------------------
    def _draw_tabs(self, surface, catalog, side, mouse):
        y = side.y + 10
        tabs = [_REC_TAB] + list(catalog.categories)
        for i, (tid, label) in enumerate(tabs):
            r = pygame.Rect(side.x + 8, y, side.w - 16, 28)
            sel = tid == self.tab
            hov = r.collidepoint(mouse)
            if sel:
                pygame.draw.rect(surface, ui.SEL, r, border_radius=6)
                pygame.draw.rect(surface, ui.GOLD, (r.x, r.y + 5, 3, r.h - 10))
            elif hov:
                pygame.draw.rect(surface, ui.PANEL_HI, r, border_radius=6)
            col = ui.GOLD if sel else ui.TEXT if hov else ui.SOFT
            if tid == _REC_TAB[0]:
                self._star(surface, r.x + 15, r.centery, ui.GOLD if sel else ui.DIM)
                t = self._t(label, 14, col, True)
                surface.blit(t, (r.x + 27, r.centery - t.get_height() // 2))
            else:
                t = self._t(label, 13, col)
                surface.blit(t, (r.x + 14, r.centery - t.get_height() // 2))
            self._hits.append((r, "tab", tid))
            y += 30
            if i == 0:   # i Consigliati separati dalle categorie
                pygame.draw.line(surface, ui.LINE, (side.x + 14, y + 3), (side.right - 14, y + 3))
                y += 10

    @staticmethod
    def _star(surface, cx, cy, col):
        pts = []
        import math
        for k in range(10):
            rad = 6 if k % 2 == 0 else 2.6
            a = -math.pi / 2 + k * math.pi / 5
            pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
        pygame.draw.polygon(surface, col, pts)

    # griglia -----------------------------------------------------------------
    def _sections(self, catalog, recommended):
        if self.tab == _REC_TAB[0]:
            pieces = []
            for rid in recommended:
                nodes, _ = self._tree(catalog, rid, [])
                for n in nodes[1:]:
                    if n["id"] not in pieces and n["id"] not in recommended:
                        pieces.append(n["id"])
            pieces.sort(key=lambda i: (-catalog.get(i).tier, catalog.get(i).price))
            start = catalog.in_category("starter") + catalog.in_category("consumable")
            return [("Consigliati per il tuo Pokémon", recommended),
                    ("Pezzi per costruirli: comprali man mano", pieces),
                    ("Inizio partita", start)]
        ids = catalog.in_category(self.tab)
        out = []
        for tier in (3, 2, 1):
            part = [i for i in ids if catalog.get(i).tier == tier]
            if part:
                out.append((_TIER_NAMES[tier], part))
        if len(out) == 1:   # una sola fascia: il titolo è il nome della scheda
            label = dict(catalog.categories).get(self.tab, out[0][0])
            out = [(label, out[0][1])]
        return out

    def _draw_grid(self, surface, font, catalog, grid, recommended, owned, gold,
                   near_base, mouse):
        self._grid_rect = grid
        inner = grid.inflate(-28, -16)
        cols = max(1, (inner.w + _TILE_GAP) // (_TILE_W + _TILE_GAP))
        prev_clip = surface.get_clip()
        surface.set_clip(grid.inflate(0, -4))
        y = inner.y - self._scroll
        for title, ids in self._sections(catalog, recommended):
            ids = [i for i in ids if catalog.get(i)]
            if not ids:
                continue
            t = self._t(title.upper(), 12, ui.GOLD, True)
            surface.blit(t, (inner.x, y))
            lx = inner.x + t.get_width() + 10
            pygame.draw.line(surface, ui.LINE, (lx, y + 8), (inner.right, y + 8))
            y += 24
            for i, iid in enumerate(ids):
                r = pygame.Rect(inner.x + (i % cols) * (_TILE_W + _TILE_GAP),
                                y + (i // cols) * (_TILE_H + _TILE_GAP), _TILE_W, _TILE_H)
                self._draw_tile(surface, font, catalog, iid, r, owned, gold, near_base, mouse)
            y += ((len(ids) + cols - 1) // cols) * (_TILE_H + _TILE_GAP) + 10
        surface.set_clip(prev_clip)
        content = y + self._scroll - inner.y
        self._max_scroll = max(0, content - inner.h)
        self._scroll = min(self._scroll, self._max_scroll)
        if self._max_scroll:   # barra di scorrimento sottile
            track = pygame.Rect(grid.right - 7, inner.y, 3, inner.h)
            pygame.draw.rect(surface, ui.LINE, track, border_radius=2)
            hh = max(24, track.h * inner.h // max(1, content))
            ty = track.y + (track.h - hh) * self._scroll // self._max_scroll
            pygame.draw.rect(surface, ui.DIM, (track.x, ty, 3, hh), border_radius=2)

    def _draw_tile(self, surface, font, catalog, iid, r, owned, gold, near_base, mouse):
        it = catalog.get(iid)
        price, ok, why = self._status(catalog, iid, owned, gold, near_base)
        blocked = why and not why.startswith(("Mancano", "Torna"))
        hov = r.collidepoint(mouse) and self._grid_rect.collidepoint(mouse)
        sel = iid == self.root
        pygame.draw.rect(surface, ui.PANEL_HI if hov else ui.CARD, r, border_radius=7)
        special = iid in self._evo or iid in self._hints
        border = ui.GOLD if sel else (240, 200, 90) if special else \
            ui.BORDER if hov else ui.CARD_LINE
        pygame.draw.rect(surface, border, r, 2 if sel or special else 1,
                         border_radius=7)
        ic = self._icon(catalog, iid, 44, font)
        if blocked:
            ic = ic.copy()
            ic.fill((120, 120, 120, 150), special_flags=pygame.BLEND_RGBA_MULT)
        surface.blit(ic, (r.centerx - 22, r.y + 6))
        col = _NO if blocked else _OK if ok else _PRICE
        t = self._t(str(price), 13, col, True)
        surface.blit(t, (r.centerx - t.get_width() // 2, r.bottom - 21))
        n = owned.count(iid)
        if n:   # già posseduto
            badge = pygame.Rect(r.right - 18, r.y + 3, 15, 15)
            pygame.draw.rect(surface, _OK_DIM, badge, border_radius=4)
            if n > 1:
                t = self._t(str(n), 11, ui.TEXT, True)
                surface.blit(t, t.get_rect(center=badge.center))
            else:
                self._check(surface, badge.center, ui.TEXT)
        if special:
            self._star(surface, r.x + 9, r.y + 9, (255, 220, 120))
        if hov:
            name = it.name + (f"  -> {self._evo[iid]}" if iid in self._evo else "")
            if iid in self._hints:
                name += ": " + self._hints[iid]
            self._tip = (name, r.centerx, r.y - 4)
        self._hits.append((r.clip(self._grid_rect), "tile", iid))

    @staticmethod
    def _check(surface, c, col):
        x, y = c
        pygame.draw.lines(surface, col, False, [(x - 4, y), (x - 1, y + 3), (x + 4, y - 3)], 2)

    def _draw_tip(self, surface, text, cx, bottom):
        t = self._t(text, 13, ui.TEXT, True)
        r = pygame.Rect(0, 0, t.get_width() + 14, t.get_height() + 8)
        r.midbottom = (cx, bottom)
        r.clamp_ip(surface.get_rect())
        pygame.draw.rect(surface, (10, 14, 12), r, border_radius=5)
        pygame.draw.rect(surface, ui.BORDER, r, 1, border_radius=5)
        surface.blit(t, (r.x + 7, r.y + 4))

    # dettagli + albero -------------------------------------------------------
    def _draw_detail(self, surface, font, catalog, det, owned, gold, near_base, mouse):
        x, w = det.x + 16, det.w - 32
        slot = self.focus_slot
        iid = owned[slot] if slot is not None else self.focus
        it = catalog.get(iid) if iid else None
        if it is None:
            return
        price, ok, why = self._status(catalog, iid, owned, gold, near_base)
        y = det.y + 14
        # intestazione: icona, nome, tipo, prezzo
        card = pygame.Rect(x, y, 56, 56)
        pygame.draw.rect(surface, ui.CARD, card, border_radius=8)
        pygame.draw.rect(surface, ui.BORDER, card, 1, border_radius=8)
        surface.blit(self._icon(catalog, iid, 48, font), (x + 4, y + 4))
        tx = x + 68
        surface.blit(self._t(self._fit(ui.font(17, True), it.name, w - 68), 17, ui.TEXT, True),
                     (tx, y + 1))
        cat = dict(catalog.categories).get(it.category, "")
        kind = _TIER_LABEL.get(it.tier, "") + (f" · {cat}" if cat and it.tier > 1 else "")
        surface.blit(self._t(kind, 12, ui.FAINT), (tx, y + 23))
        if slot is not None:
            line = [(f"Rivendita {catalog.sell_value(iid)} oro", ui.GOLD)]
        elif price < it.price:
            line = [(f"{price} oro", _OK if ok else _PRICE),
                    (f"  su {it.price}: hai già dei pezzi", ui.FAINT)]
        else:
            line = [(f"{price} oro", _OK if ok else _PRICE)]
        lx = tx
        for text, col in line:
            t = self._t(text, 13, col, col != ui.FAINT)
            surface.blit(t, (lx, y + 40))
            lx += t.get_width()
        y += 66
        # statistiche (chip) ed effetto
        parts = _stat_parts(it)
        if iid in self._evo:
            parts.append(f"fa evolvere in {self._evo[iid]}")
        if iid in self._hints:
            parts.append(self._hints[iid])
        cx = x
        for ptxt in parts:
            t = self._t(ptxt, 12, _STAT, True)
            cw = t.get_width() + 12
            if cx + cw > x + w:
                cx, y = x, y + 22
            pygame.draw.rect(surface, (26, 44, 32), (cx, y, cw, 19), border_radius=5)
            surface.blit(t, (cx + 6, y + 10 - t.get_height() // 2))
            cx += cw + 5
        if parts:
            y += 26
        button = pygame.Rect(x, det.bottom - 52, w, 38)
        if it.note:
            lines = self._wrap(it.note, 12, w)
            root = iid if slot is not None else self.root
            rit = catalog.get(root)
            if rit is not None and rit.build_from:   # spazio per albero (+ consiglio)
                nodes, _ = self._tree(catalog, root, owned)
                reserve = 17 + max(n["d"] for n in nodes) * _LEVEL_H + 52
                if not self._status(catalog, root, owned, gold, near_base)[1] and \
                        len(lines) <= (button.y - 14 - y - reserve - 62) // 16:
                    reserve += 62   # posto al consiglio solo se la descrizione resta intera
            else:
                reserve = 52 if self._uses(catalog, root) else 0
            room = max(2, (button.y - 14 - y - reserve) // 16)
            if len(lines) > room:
                lines = lines[:room]
                lines[-1] = self._fit(ui.font(12), lines[-1] + " …", w)
            for ln in lines:
                surface.blit(self._t(ln, 12, _NOTE), (x, y))
                y += 16
            y += 6
        # albero (dell'oggetto radice; per uno slot posseduto, di quell'oggetto)
        root = iid if slot is not None else self.root
        piece = None
        if catalog.get(root) is not None and catalog.get(root).build_from:
            y, piece = self._draw_tree(surface, font, catalog, root, owned, gold, near_base, mouse,
                                det, x, w, y, focus=None if slot is not None else self.focus)
        # "si usa per"
        uses = self._uses(catalog, root) if catalog.get(root) is not None else []
        if piece is not None:   # spiegazione: comprare i pezzi intermedi
            pname = catalog.get(piece[0]).name
            msg = (f"Per {it.name} {why.lower()}, ma non serve aspettare: compra ora "
                   f"{pname}! Vale subito e il suo prezzo si scala dal completo.")
            lines = self._wrap(msg, 12, w - 34)
            room = min(3, (button.y - 8 - y - 12) // 16)
            if room >= 2:
                lines = lines[:room]
                box = pygame.Rect(x, y, w, 12 + 16 * len(lines))
                pygame.draw.rect(surface, (24, 46, 32), box, border_radius=7)
                pygame.draw.rect(surface, _OK_DIM, box, 1, border_radius=7)
                pygame.draw.circle(surface, _OK, (box.x + 14, box.y + 14), 7)
                t = self._t("!", 12, ui.BG, True)
                surface.blit(t, t.get_rect(center=(box.x + 14, box.y + 14)))
                for k, ln in enumerate(lines):
                    surface.blit(self._t(ln, 12, ui.TEXT), (box.x + 28, box.y + 6 + 16 * k))
                y = box.bottom + 10
        elif uses and y + 50 < button.y:
            surface.blit(self._t("SI USA PER COSTRUIRE", 11, ui.FAINT, True), (x, y))
            y += 17
            for k, uid in enumerate(uses[: (w + 6) // 36]):
                r = pygame.Rect(x + k * 36, y, 32, 32)
                hov = r.collidepoint(mouse)
                pygame.draw.rect(surface, ui.PANEL_HI if hov else ui.CARD, r, border_radius=5)
                pygame.draw.rect(surface, ui.BORDER if hov else ui.CARD_LINE, r, 1,
                                 border_radius=5)
                surface.blit(self._icon(catalog, uid, 28, font), (r.x + 2, r.y + 2))
                self._hits.append((r, "uses", uid))
                if hov:
                    self._tip = (catalog.get(uid).name, r.centerx, r.y - 4)
        # pulsante
        hov = button.collidepoint(mouse)
        if slot is not None:
            can = near_base
            label = f"VENDI   +{catalog.sell_value(iid)}" if can else "Torna in base per vendere"
            fill = ((150, 70, 60) if hov else (128, 58, 50)) if can else ui.CARD
            act = ("sell", slot)
        elif piece is not None:   # il completo costa troppo: si compra il pezzo
            can = True
            label = f"COMPRA IL PEZZO: {catalog.get(piece[0]).name}   {piece[1]}"
            fill = ui.GREEN_HI if hov else ui.GREEN
            act = ("buy", piece[0])
        else:
            can = ok
            label = f"COMPRA   {price}" if can else why
            fill = (ui.GREEN_HI if hov else ui.GREEN) if can else ui.CARD
            act = ("buy", iid)
        pygame.draw.rect(surface, fill, button, border_radius=9)
        if not can:
            pygame.draw.rect(surface, ui.LINE, button, 1, border_radius=9)
        size = 15 if can and ui.font(15, True).size(label)[0] < button.w - 20 else 13
        t = self._t(label, size, ui.ON_GREEN if can else ui.DIM, can)
        surface.blit(t, t.get_rect(center=button.center))
        if can:
            self._hits.append((button, *act))

    def _draw_tree(self, surface, font, catalog, root, owned, gold, near_base, mouse,
                   det, x, w, y, focus):
        nodes, leaves = self._tree(catalog, root, owned)
        surface.blit(self._t("COME SI COSTRUISCE", 11, ui.FAINT, True), (x, y))
        y += 17
        depth = max(n["d"] for n in nodes)
        leaf_w = min(_LEAF_W, w // max(1, leaves))
        x0 = x + (w - leaf_w * leaves) // 2
        st = {}
        for i, n in enumerate(nodes):
            st[i] = self._status(catalog, n["id"], owned, gold, near_base)
        # pezzo consigliato ora: il più caro che si può già comprare (non posseduto)
        best, best_price = None, -1
        for i, n in enumerate(nodes[1:], start=1):
            price, ok, _ = st[i]
            if not st[0][1] and ok and not n["cov"] and price > best_price:
                best, best_price = i, price
        root_ok = st[0][1]

        def pos(n):
            size = 40 if n["d"] == 0 else 34
            return int(x0 + n["x"] * leaf_w), y + n["d"] * _LEVEL_H, size

        # collegamenti
        for n in nodes:
            if not n["kids"]:
                continue
            cx, ny, size = pos(n)
            py = ny + size + 15
            kids = [nodes[k] for k in n["kids"]]
            ky = pos(kids[0])[1]
            mid = py + (ky - py) // 2
            xs = [pos(k)[0] for k in kids]
            pygame.draw.line(surface, _WIRE, (cx, py), (cx, mid))
            pygame.draw.line(surface, _WIRE, (min(xs), mid), (max(xs), mid))
            for k, kx in zip(kids, xs):
                pygame.draw.line(surface, _OK_DIM if k["cov"] else _WIRE, (kx, mid), (kx, ky - 1))
        pulse = (pygame.time.get_ticks() // 300) % 2
        for i, n in enumerate(nodes):
            cx, ny, size = pos(n)
            r = pygame.Rect(cx - size // 2 - 2, ny - 2, size + 4, size + 4)
            hov = r.collidepoint(mouse)
            pygame.draw.rect(surface, ui.PANEL_HI if hov else ui.CARD, r, border_radius=6)
            ic = self._icon(catalog, n["id"], size, font)
            if n["cov"]:
                ic = ic.copy()
                ic.fill((150, 150, 150, 200), special_flags=pygame.BLEND_RGBA_MULT)
            surface.blit(ic, (r.x + 2, r.y + 2))
            if n["cov"]:
                border, bw = _OK, 2
            elif i == best:
                border, bw = (_OK if pulse else (200, 255, 200)), 2
            elif n["id"] == focus:
                border, bw = ui.GOLD, 2
            else:
                border, bw = ui.BORDER if hov else ui.CARD_LINE, 1
            pygame.draw.rect(surface, border, r, bw, border_radius=6)
            if n["id"] == focus and border != ui.GOLD:   # scelto: angolo dorato
                pygame.draw.rect(surface, ui.GOLD, r.inflate(4, 4), 1, border_radius=7)
            if n["cov"]:
                b = pygame.Rect(r.right - 13, r.y - 4, 15, 15)
                pygame.draw.rect(surface, _OK_DIM, b, border_radius=4)
                self._check(surface, b.center, ui.TEXT)
                t = self._t("preso", 11, _OK)
            else:
                price, ok, why = st[i]
                blocked = why and not why.startswith(("Mancano", "Torna"))
                t = self._t(str(price), 11, _NO if blocked else _OK if ok else _PRICE, True)
            surface.blit(t, (cx - t.get_width() // 2, r.bottom + 1))
            if hov:
                self._tip = (catalog.get(n["id"]).name, cx, r.y - 4)
            self._hits.append((r, "node", n["id"]))
        y += depth * _LEVEL_H + 40 + 12
        # per chi non ha mai giocato: il pezzo da comprare subito (vedi _draw_detail)
        if not root_ok and best is not None and focus == root:
            return y, (nodes[best]["id"], st[best][0])
        return y, None

    # oggetti posseduti + slot visione ------------------------------------------
    def _draw_footer(self, surface, font, catalog, foot, owned, cooldowns, now, trinket,
                     near_base, mouse):
        x = foot.x + 16
        surface.blit(self._t(f"I TUOI OGGETTI  {len(owned)}/{ITEM_SLOTS}", 11, ui.FAINT, True),
                     (x, foot.y + 9))
        for i in range(ITEM_SLOTS):
            r = pygame.Rect(x + i * 54, foot.y + 27, 48, 48)
            hov = r.collidepoint(mouse)
            sel = i == self.focus_slot
            pygame.draw.rect(surface, ui.PANEL_HI if hov else ui.BG, r, border_radius=6)
            pygame.draw.rect(surface, ui.GOLD if sel else ui.BORDER if hov else ui.LINE, r,
                             2 if sel else 1, border_radius=6)
            if i < len(owned):
                surface.blit(self._icon(catalog, owned[i], 42, font), (r.x + 3, r.y + 3))
                left = (cooldowns or {}).get(owned[i], 0.0) - now
                if left > 0.0:
                    veil = pygame.Surface((r.w, r.h), pygame.SRCALPHA)
                    veil.fill((0, 0, 0, 150))
                    surface.blit(veil, r)
                    t = self._t(str(int(left) + 1), 15, ui.TEXT, True)
                    surface.blit(t, t.get_rect(center=r.center))
                self._hits.append((r, "slot", i))
                if hov:
                    self._tip = (catalog.get(owned[i]).name if catalog.get(owned[i])
                                 else owned[i], r.centerx, r.y - 4)
            surface.blit(self._t(str(i + 1), 10, ui.FAINT), (r.x + 4, r.y + 2))
        # aiuti
        hx = x + ITEM_SLOTS * 54 + 18
        rows = [[("Clic", "dettagli"), ("Doppio clic", "compra")],
                [("Destro", "compra / vendi"), ("1-6", "attiva")]]
        for k, row in enumerate(rows):
            xx = hx
            for key, txt in row:
                kw = ui.keycap(surface, key, xx, foot.y + 18 + k * 28, size=10, h=20)
                t = self._t(txt, 12, ui.DIM)
                surface.blit(t, (xx + kw + 6, foot.y + 28 + k * 28 - t.get_height() // 2))
                xx += kw + 6 + t.get_width() + 16
        if trinket is not None:
            self._draw_trinkets(surface, foot, trinket, near_base, mouse)

    def _draw_trinkets(self, surface, foot, current, near_base, mouse):
        """Scelta dello strumento dello slot visione, a destra."""
        cw = 142
        x = foot.right - 16 - 2 * cw - 6
        surface.blit(self._t("SLOT VISIONE  [V]  gratis", 11, ui.FAINT, True), (x, foot.y + 9))
        for i, kind in enumerate(TRINKETS):
            r = pygame.Rect(x + i * (cw + 6), foot.y + 27, cw, 48)
            sel = kind == current
            hov = r.collidepoint(mouse)
            pygame.draw.rect(surface, ui.SEL if sel else ui.PANEL_HI if hov else ui.BG, r,
                             border_radius=6)
            pygame.draw.rect(surface, ui.GOLD if sel else ui.BORDER if hov else ui.LINE, r,
                             2 if sel else 1, border_radius=6)
            surface.blit(ward_fx.icon(kind, 32), (r.x + 6, r.y + 8))
            name = self._fit(ui.font(13, sel), TRINKET_NAMES[kind], r.w - 48)
            col = ui.GOLD if sel else ui.TEXT if near_base else ui.FAINT
            t = self._t(name, 13, col, sel)
            surface.blit(t, (r.x + 44, r.centery - t.get_height() // 2))
            self._hits.append((r, "trinket", kind))
            if hov:   # spiegazione sopra il pannello dei dettagli
                lines = self._wrap(_TRINKET_HELP[kind], 12, 300)
                box = pygame.Rect(0, 0, 320, 14 + 16 * len(lines))
                box.bottomright = (foot.right - 16, foot.y - 6)
                self._tip = None
                pygame.draw.rect(surface, (10, 14, 12), box, border_radius=6)
                pygame.draw.rect(surface, ui.BORDER, box, 1, border_radius=6)
                for k, ln in enumerate(lines):
                    surface.blit(self._t(ln, 12, _NOTE), (box.x + 10, box.y + 7 + 16 * k))
