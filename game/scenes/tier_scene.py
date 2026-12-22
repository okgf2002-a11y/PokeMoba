"""Tier list dei Pokémon di PokéVictoria, fatta da te.

Trascina un Pokémon dal gruppo "Da classificare" (o da un'altra riga) su una
riga S / A / B / C / D; trascinalo di nuovo nel gruppo in basso per toglierlo.
La classifica si salva sul PC (%APPDATA%/PokeMoba/tierlist.json), quindi la
ritrovi alla prossima apertura. "Azzera" rimette tutti in basso. ESC = menu.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pygame

import config
from engine.content import load_pokemon_def
from .char_select_scene import load_idle, scale_nearest
from .menu_scene import BG, BORDER, DIM, GOLD, PANEL, PANEL_HI, TEXT
from .online_lobby_scene import Buttons
from .. import ui_theme as UI

TIERS = [("S", (230, 90, 80)), ("A", (236, 150, 70)), ("B", (232, 205, 80)),
         ("C", (130, 200, 100)), ("D", (90, 160, 210))]


def tier_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "PokeMoba" / "tierlist.json"


class TierChoiceScene:
    """Scelta della tier list: Developer (dai bot) o Personale (la tua)."""

    def __init__(self, app):
        self.app = app
        self.next_scene = None
        self.buttons = Buttons()
        self._fonts = {}

    def _font(self, size, bold=False):
        key = (size, bold)
        if key not in self._fonts:
            self._fonts[key] = UI.font(size, bold)
        return self._fonts[key]

    def _personal(self):
        self.next_scene = TierListScene(self.app)

    def _developer(self):
        self.next_scene = DeveloperTierScene(self.app)

    def _back(self):
        from .menu_scene import MenuScene
        self.next_scene = MenuScene(self.app)

    def handle_events(self, events):
        for ev in events:
            if ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE:
                self._back()
            elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                self.buttons.click(ev.pos)

    def fixed_update(self):
        pass

    def update(self, dt):
        pass

    def draw(self, surface):
        surface.fill(BG)

    def hud_lines(self):
        return []

    def draw_fullres(self, surface, font):
        W, H = surface.get_size()
        surface.fill(BG)
        self.buttons.clear()
        title_f = self._font(max(30, H // 16), bold=True)
        big = self._font(max(22, H // 26), bold=True)
        small = self._font(max(13, H // 50))
        t = title_f.render("Tier list", True, GOLD)
        surface.blit(t, (W // 2 - t.get_width() // 2, H // 8))
        bw, bh = min(int(W * 0.34), 460), max(52, H // 11)
        y = int(H * 0.38)
        self.buttons.draw(surface, (W // 2 - bw // 2, y, bw, bh), "Developer",
                          self._developer, big)
        self.buttons.draw(surface, (W // 2 - bw // 2, y + bh + 16, bw, bh), "Personale",
                          self._personal, big)
        self.buttons.draw(surface, (W // 2 - bw // 2, y + 2 * (bh + 16) + 10, bw, bh),
                          "Indietro  (Esc)", self._back, small)


DEV_PATH = Path(__file__).resolve().parents[2] / "data" / "tier_developer.json"


def _wrap(font, text, width):
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if cur and font.size(t)[0] > width:
            lines.append(cur)
            cur = w
        else:
            cur = t
    if cur:
        lines.append(cur)
    return lines


class _DevBase:
    """Font e metodi comuni alle schermate Developer (sola lettura)."""

    def _font(self, size, bold=False):
        key = (size, bold)
        if key not in self._fonts:
            self._fonts[key] = UI.font(size, bold)
        return self._fonts[key]

    def fixed_update(self):
        pass

    def update(self, dt):
        pass

    def draw(self, surface):
        surface.fill(BG)

    def hud_lines(self):
        return []


def _load_dev():
    try:
        return json.loads(DEV_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class DeveloperTierScene(_DevBase):
    """Tier list ricavata dalle partite dei bot (tools/tier_sim.py + tier_build.py).

    Dentro ogni riga, piu' a sinistra = piu' forte; il numero e' la posizione
    assoluta (1 = il migliore). Non si sposta nulla: il clic apre la pagina del
    Pokemon con il perche' di quella posizione."""

    def __init__(self, app):
        self.app = app
        self.next_scene = None
        self.data = _load_dev()
        defs = [load_pokemon_def(str(app.root / rel)) for rel in config.ROSTER]
        self._frames = {}
        self.colors = {d.name: tuple(d.color) for d in defs}
        for d in defs:
            fr = load_idle(d.sprite_dir)
            self._frames[d.name] = fr[0][0] if fr else None
        self.buttons = Buttons()
        self._fonts = {}
        self._icons = {}
        self._cells = []
        self.hover = None

    def _back(self):
        self.next_scene = TierChoiceScene(self.app)

    def _open(self, name):
        self.next_scene = DeveloperDetailScene(self.app, name, self.data)

    def handle_events(self, events):
        for ev in events:
            if ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE:
                self._back()
            elif ev.type == pygame.MOUSEMOTION:
                self.hover = next((n for r, n in self._cells if r.collidepoint(ev.pos)), None)
            elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                if self.buttons.click(ev.pos):
                    continue
                n = next((n for r, n in self._cells if r.collidepoint(ev.pos)), None)
                if n:
                    self._open(n)

    def _icon(self, name, side):
        key = (name, side)
        if key not in self._icons:
            fr = self._frames.get(name)
            self._icons[key] = scale_nearest(fr, side - 8) if fr is not None else None
        return self._icons[key]

    def draw_fullres(self, surface, font):
        W, H = surface.get_size()
        surface.fill(BG)
        self.buttons.clear()
        self._cells = []
        title_f = self._font(max(28, H // 18), bold=True)
        mid = self._font(max(14, H // 46))
        small = self._font(max(12, H // 58))
        t = title_f.render("Tier list Developer", True, GOLD)
        surface.blit(t, (W // 2 - t.get_width() // 2, int(H * 0.025)))
        bh = mid.get_height() + 14
        x0 = int(W * 0.06)
        if not self.data:
            m = mid.render("Nessun dato: lancia tools/tier_sim.py e tools/tier_build.py.", True, DIM)
            surface.blit(m, (W // 2 - m.get_width() // 2, H // 2))
            self.buttons.draw(surface, (x0, H - bh - 10, 200, bh), "Indietro  (Esc)",
                              self._back, mid)
            return
        sub = small.render(f"Dalle partite dei bot ({self.data['matches']} partite 5v5 da {self.data['minutes']:.0f} min).  "
                           "Più a sinistra = più forte.  Clic su un Pokémon per il perché.",
                           True, DIM)
        surface.blit(sub, (W // 2 - sub.get_width() // 2, int(H * 0.025) + t.get_height() + 2))

        top = int(H * 0.025) + t.get_height() + sub.get_height() + 16
        rows = {}
        for e in self.data["list"]:
            rows.setdefault(e["tier"], []).append(e)
        avail = H - top - bh - 30
        row_h = max(52, min(avail // len(TIERS), int(H * 0.15)))
        cell = row_h - 10
        lab_w = max(48, int(row_h * 0.9))
        w = W - 2 * x0
        for i, (tier, col) in enumerate(TIERS):
            y = top + i * row_h
            r = pygame.Rect(x0, y, w, row_h - 4)
            pygame.draw.rect(surface, PANEL, r, border_radius=6)
            pygame.draw.rect(surface, BORDER, r, 1, border_radius=6)
            lab = pygame.Rect(r.x, r.y, lab_w, r.h)
            pygame.draw.rect(surface, col, lab, border_radius=6)
            lt = title_f.render(tier, True, (20, 24, 22))
            surface.blit(lt, (lab.centerx - lt.get_width() // 2, lab.centery - lt.get_height() // 2))
            cx = r.x + lab_w + 8
            for e in sorted(rows.get(tier, []), key=lambda e: e["pos"]):
                c = pygame.Rect(cx, r.y + 3, cell, cell)
                cx += cell + 6
                self._cells.append((c, e["name"]))
                on = e["name"] == self.hover
                pygame.draw.rect(surface, PANEL_HI if on else BG, c, border_radius=6)
                pygame.draw.rect(surface, GOLD if on else self.colors.get(e["name"], BORDER),
                                 c, 2, border_radius=6)
                img = self._icon(e["name"], c.w)
                if img is not None:
                    surface.blit(img, (c.centerx - img.get_width() // 2,
                                       c.centery - img.get_height() // 2))
                nb = small.render(str(e["pos"]), True, GOLD)
                surface.blit(nb, (c.x + 4, c.y + 2))
        if self.hover:
            e = next(e for e in self.data["list"] if e["name"] == self.hover)
            txt = mid.render(f"{e['pos']}º  {e['name']}  -  vittorie {e['winrate'] * 100:.0f}%",
                             True, TEXT)
            surface.blit(txt, (W // 2 - txt.get_width() // 2,
                               H - bh - 10 + (bh - txt.get_height()) // 2))
        self.buttons.draw(surface, (x0, H - bh - 10, 200, bh), "Indietro  (Esc)", self._back, mid)
        self.buttons.draw(surface, (x0 + 214, H - bh - 10, 200, bh), "Dati partite",
                          self._match_data, mid)

    def _match_data(self):
        self.next_scene = DeveloperMatchDataScene(self.app, self.data)


class DeveloperMatchDataScene(_DevBase):
    """Dati sull'insieme delle partite: jungler, Smite, supporti e rami forzati."""

    def __init__(self, app, data):
        self.app = app
        self.next_scene = None
        self.data = data
        self.buttons = Buttons()
        self._fonts = {}

    def _back(self):
        self.next_scene = DeveloperTierScene(self.app)

    def handle_events(self, events):
        for ev in events:
            if ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE:
                self._back()
            elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                self.buttons.click(ev.pos)

    def draw_fullres(self, surface, font):
        W, H = surface.get_size()
        surface.fill(BG)
        self.buttons.clear()
        md = self.data["match_data"]
        title_f = self._font(max(28, H // 18), bold=True)
        mid = self._font(max(14, H // 44))
        small = self._font(max(12, H // 56))
        t = title_f.render("Dati sulle partite", True, GOLD)
        surface.blit(t, (W // 2 - t.get_width() // 2, int(H * 0.03)))
        x0, y = int(W * 0.06), int(H * 0.03) + t.get_height() + 14
        GREEN = (130, 200, 100)

        def head(txt):
            nonlocal y
            surface.blit(mid.render(txt, True, GOLD), (x0, y))
            y += mid.get_height() + 4

        def row(txt, color=TEXT):
            nonlocal y
            for ln in _wrap(small, txt, W - 2 * x0 - 20):
                surface.blit(small.render(ln, True, color), (x0 + 16, y))
                y += small.get_height() + 2

        head("Generale")
        row(f"{md['matches']} partite 5v5 da {md['minutes']:.0f} minuti in media; "
            f"{md['decided_by_core']} finite con il nucleo distrutto, le altre decise a 18 minuti "
            f"da torri, uccisioni e danno. Vittorie squadra blu: {md['blue_wins'] * 100:.0f}%.")
        row(f"Ogni squadra ha sempre un jungler. Smite usati a partita: {md['smites']}.")
        if "first_blood_wins" in md and md["first_blood_wins"]["games"]:
            fb = md["first_blood_wins"]
            row(f"Chi ottiene il primo sangue vince il {fb['winrate'] * 100:.0f}% delle partite "
                f"({fb['games']}). Uccisioni a partita: {md['kills_per_match']}, torri abbattute: "
                f"{md['towers_per_match']}; {md['short_games']['games']} partite finite prima di "
                f"15 minuti (media {md['short_games']['minutes']:.0f} min).")
        y += 6
        head("Squadre con e senza supporto in bot lane")
        a, b = md["teams_with_support"], md["teams_without_support"]
        row(f"Con un supporto: {a['games']} squadre, vittorie {a['winrate'] * 100:.0f}%.", GREEN)
        row(f"Senza supporto: {b['games']} squadre, vittorie {b['winrate'] * 100:.0f}%.")
        y += 6
        head("Jungler")
        for n, j in sorted(md["junglers"].items(), key=lambda kv: -kv[1]["winrate"]):
            row(f"{n}: {j['games']} partite, vittorie {j['winrate'] * 100:.0f}%, "
                f"{j['camps']:.0f} campi, {j['smites']:.1f} Smite, {j['legend']:.1f} leggendari, "
                f"K {j['kills']:.1f} / A {j['assists']:.1f}, liv.5 a {int(j['t5'] // 60)}:{int(j['t5'] % 60):02d}")
        y += 6
        head("Forme scelte dalle regole di squadra")
        row(", ".join(f"{k} {v['winrate'] * 100:.0f}% ({v['games']})"
                      for k, v in md["forced_forms"].items()))
        bh = mid.get_height() + 14
        self.buttons.draw(surface, (x0, H - bh - 10, 200, bh), "Indietro  (Esc)", self._back, mid)


class DeveloperDetailScene(_DevBase):
    """Pagina di un Pokemon: posizione, tier, statistiche e il perche'."""

    def __init__(self, app, name, data):
        self.app = app
        self.next_scene = None
        self.name = name
        self.data = data
        self.entry = next(e for e in data["list"] if e["name"] == name)
        d = next(x for x in (load_pokemon_def(str(app.root / rel)) for rel in config.ROSTER)
                 if x.name == name)
        fr = load_idle(d.sprite_dir)
        self.frame = fr[0][0] if fr else None
        self.color = tuple(d.color)
        self.buttons = Buttons()
        self._fonts = {}
        self.scroll = 0
        self._max_scroll = 0
        self._page = 200
        self._canvas = None             # (W, H) -> Surface con tutta la pagina

    def _back(self):
        self.next_scene = DeveloperTierScene(self.app)

    def handle_events(self, events):
        for ev in events:
            if ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE:
                self._back()
            elif ev.type == pygame.KEYDOWN:
                step = {pygame.K_DOWN: 60, pygame.K_UP: -60, pygame.K_PAGEDOWN: self._page,
                        pygame.K_PAGEUP: -self._page, pygame.K_SPACE: self._page,
                        pygame.K_END: 10 ** 6, pygame.K_HOME: -10 ** 6}.get(ev.key)
                if step:
                    self._scroll_by(step)
            elif ev.type == pygame.MOUSEWHEEL:
                self._scroll_by(-ev.y * 70)
            elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                self.buttons.click(ev.pos)

    def _scroll_by(self, dy):
        self.scroll = max(0, min(self._max_scroll, self.scroll + dy))

    def draw_fullres(self, surface, font):
        """Tutta la pagina e' disegnata una volta su una tela alta; qui se ne mostra la
        finestra scorrevole (rotella, frecce, PagSu/PagGiu) con il tasto Indietro fisso."""
        W, H = surface.get_size()
        surface.fill(BG)
        self.buttons.clear()
        mid = self._font(max(14, H // 46))
        bh = mid.get_height() + 14
        view_h = H - bh - 24
        if self._canvas is None or self._canvas[0] != (W, H):
            canvas = pygame.Surface((W, H * 6))
            end = self._paint(canvas, W, H)
            self._canvas = ((W, H), canvas, end)
        _, canvas, end = self._canvas
        self._max_scroll = max(0, end + 16 - view_h)
        self._page = max(100, view_h - 60)
        self.scroll = min(self.scroll, self._max_scroll)
        surface.blit(canvas, (0, 0), pygame.Rect(0, self.scroll, W, view_h))
        if self._max_scroll > 0:
            tr = pygame.Rect(W - 10, 4, 6, view_h - 8)
            pygame.draw.rect(surface, PANEL, tr, border_radius=3)
            th = max(30, int(tr.h * view_h / (end + 16)))
            ty = tr.y + int((tr.h - th) * self.scroll / self._max_scroll)
            pygame.draw.rect(surface, GOLD, (tr.x, ty, tr.w, th), border_radius=3)
            if self.scroll < self._max_scroll:
                hint = self._font(max(12, H // 56)).render("▼ scorri per altre informazioni", True, DIM)
                hr = pygame.Rect(0, 0, hint.get_width() + 16, hint.get_height() + 4)
                hr.midbottom = (W // 2, view_h - 4)
                pygame.draw.rect(surface, PANEL_HI, hr, border_radius=6)
                surface.blit(hint, (hr.x + 8, hr.y + 2))
        pygame.draw.rect(surface, BG, (0, view_h, W, H - view_h))
        pygame.draw.line(surface, BORDER, (0, view_h), (W, view_h))
        self.buttons.draw(surface, (int(W * 0.05), H - bh - 12, 200, bh), "Indietro  (Esc)",
                          self._back, mid)

    def _paint(self, surface, W, H):
        surface.fill(BG)
        e = self.entry
        col = dict(TIERS)[e["tier"]]
        title_f = self._font(max(28, H // 16), bold=True)
        big = self._font(max(18, H // 32), bold=True)
        mid = self._font(max(14, H // 46))
        small = self._font(max(12, H // 56))
        pad = int(W * 0.05)

        # Colonna sinistra: ritratto, tier e dati base.
        side = int(min(W * 0.26, H * 0.38))
        box = pygame.Rect(pad, int(H * 0.06), side, side)
        pygame.draw.rect(surface, PANEL, box, border_radius=10)
        pygame.draw.rect(surface, self.color, box, 3, border_radius=10)
        if self.frame is not None:
            img = scale_nearest(self.frame, side - 16)
            surface.blit(img, (box.centerx - img.get_width() // 2,
                               box.centery - img.get_height() // 2))
        y = box.bottom + 14
        tb = pygame.Rect(pad, y, side, max(56, H // 10))
        pygame.draw.rect(surface, col, tb, border_radius=8)
        tt = title_f.render(f"Tier {e['tier']}", True, (20, 24, 22))
        surface.blit(tt, (tb.centerx - tt.get_width() // 2, tb.centery - tt.get_height() // 2))
        y = tb.bottom + 10
        for line in (f"Posizione {e['pos']} su {len(self.data['list'])}", f"Ruolo: {e['role']}",
                     "Tipo: " + "/".join(e["types"]), f"{e['games']} partite giocate"):
            surface.blit(mid.render(line, True, TEXT), (pad, y))
            y += mid.get_height() + 4

        # Colonna destra: titolo, riepilogo, statistiche, motivi, scontri.
        x = pad + side + int(W * 0.04)
        cw = W - x - pad
        surface.blit(title_f.render(e["name"], True, GOLD), (x, int(H * 0.05)))
        y = int(H * 0.05) + title_f.get_height() + 6
        for ln in _wrap(mid, e["summary"], cw):
            surface.blit(mid.render(ln, True, TEXT), (x, y))
            y += mid.get_height() + 2
        y += 10

        stats = [(s["label"], s["value"], s["avg"]) for s in e["stats"]]
        sw = cw // len(stats)
        sh = int(H * 0.11)
        for i, (lab, val, ref) in enumerate(stats):
            r = pygame.Rect(x + i * sw, y, sw - 6, sh)
            pygame.draw.rect(surface, PANEL, r, border_radius=6)
            pygame.draw.rect(surface, BORDER, r, 1, border_radius=6)
            surface.blit(small.render(lab, True, DIM), (r.x + 6, r.y + 4))
            surface.blit(big.render(val, True, TEXT), (r.x + 6, r.y + 4 + small.get_height()))
            surface.blit(small.render(f"media {ref}", True, DIM),
                         (r.x + 6, r.bottom - small.get_height() - 4))
        y += sh + 12

        # Due colonne: a sinistra i motivi, a destra forme, tipi e scontri.
        gap = 18
        colw = (cw - gap) // 2
        cur = {"x": x, "w": colw, "y": y}
        GREEN, RED = (130, 200, 100), (230, 120, 90)

        def title(txt, color):
            surface.blit(mid.render(txt, True, color), (cur["x"], cur["y"]))
            cur["y"] += mid.get_height() + 1

        def line(txt, color=TEXT, bullet=None, indent=14):
            if bullet:
                surface.blit(mid.render("•", True, bullet), (cur["x"] + 2, cur["y"]))
            for ln in _wrap(mid, txt, cur["w"] - indent - 4):
                surface.blit(mid.render(ln, True, color), (cur["x"] + indent, cur["y"]))
                cur["y"] += mid.get_height() + 1

        title("Punti di forza", GREEN)
        for it in e["pros"]:
            line(it, bullet=GREEN)
        cur["y"] += 6
        title("Punti deboli", RED)
        for it in e["cons"]:
            line(it, bullet=RED)
        cur["y"] += 6
        c = e.get("context", {})
        if c:
            title("Giungla e squadra", GOLD)

            def ctxline(label, d):
                extra = ""
                if d.get("camps"):
                    extra = f", {d['camps']:.0f} campi, {d['smites']:.1f} Smite"
                line(f"{label}: {d['winrate'] * 100:.0f}% ({d['games']} partite){extra}")
            if "jungler" in c:
                ctxline("Da jungler", c["jungler"])
            if "laner" in c:
                ctxline("In lane", c["laner"])
            if "as_support" in c:
                ctxline("Da supporto", c["as_support"])
            if "with_support" in c:
                ctxline("Con un supporto alleato", c["with_support"])
            if "no_support" in c:
                ctxline("Senza supporto", c["no_support"])
            lanes = c.get("lanes", {})
            if len(lanes) > 1:
                line("Corsie: " + ", ".join(f"{k} {v['winrate'] * 100:.0f}% ({v['games']})"
                                            for k, v in lanes.items()), DIM)

        left_end = cur["y"]
        cur.update(x=x + colw + gap, y=y)
        if e["forms"]:
            title("Classifica delle forme", GOLD)
            for f in e["forms"]:
                if f["score"] is None:
                    line(f"{f['name']}: poche partite ({f['games']})", DIM, indent=14)
                    continue
                line(f"{f['rank']}º {f['name']}  {f['winrate'] * 100:.0f}%  K/D {f['kda']:.1f}  "
                     f"({f['share'] * 100:.0f}%)", GOLD if f["rank"] == 1 else TEXT, indent=14)
                if f.get("rule") and len(e["forms"]) <= 3:
                    line(f["rule"], DIM, indent=26)
            cur["y"] += 6
        ti = e["types_info"]
        title("Tipi: " + "/".join(ti["types"]), GOLD)
        if ti["strong_vs"]:
            line("Superefficace su: " + ", ".join(ti["strong_vs"]), GREEN)
        if ti["weak_to"]:
            line("Debole contro: " + ", ".join(ti["weak_to"]), RED)
        if ti["resists"]:
            line("Resiste a: " + ", ".join(ti["resists"]), DIM)
        cur["y"] += 6

        def duels(label, items, color):
            if not items:
                return
            title(label, color)
            for d in items:
                tag = ("tipo favorevole" if d["off"] > d["dfn"] else
                       "tipo sfavorevole" if d["off"] < d["dfn"] else "tipi pari")
                line(f"{d['name']} {d['winrate'] * 100:.0f}% ({tag})", indent=14)
        duels("Va meglio contro", e["best"], GREEN)
        duels("Soffre contro", e["worst"], RED)

        end = max(left_end, cur["y"])
        end = self._paint_extra(surface, e, pad, end + 18, W - 2 * pad, small, mid, big)
        wtxt = "Punteggio per ruolo: " + ", ".join(f"{k} {int(v * 100)}%" for k, v in e["weights"].items())
        y = end + 12
        for ln in _wrap(small, wtxt, W - 2 * pad):
            surface.blit(small.render(ln, True, DIM), (pad, y))
            y += small.get_height() + 2
        return y

    def _paint_extra(self, surface, e, x, y, w, small, mid, big):
        """Informazioni extra (non entrano nel punteggio): carte con valore, media del
        roster e posizione; verde = tra i migliori, rosso = tra i peggiori."""
        groups = e.get("extra") or []
        if not groups:
            return y
        GREEN, RED = (130, 200, 100), (230, 120, 90)
        surface.blit(big.render("Informazioni extra", True, GOLD), (x, y))
        y += big.get_height() + 2
        note = small.render("Non cambiano la posizione in classifica: servono a capire perché. "
                            "Verde = tra i migliori del roster, rosso = tra i peggiori.", True, DIM)
        surface.blit(note, (x, y))
        y += note.get_height() + 10
        gap = 8
        cw = max(150, (w - 5 * gap) // 6)
        per_row = max(1, (w + gap) // (cw + gap))
        cw = (w - (per_row - 1) * gap) // per_row
        chh = small.get_height() * 2 + big.get_height() + 14
        for g in groups:
            surface.blit(mid.render(g["group"], True, TEXT), (x, y))
            y += mid.get_height() + 4
            for i, c in enumerate(g["cells"]):
                r = pygame.Rect(x + (i % per_row) * (cw + gap), y + (i // per_row) * (chh + gap), cw, chh)
                col = GREEN if c["good"] > 0 else RED if c["good"] < 0 else TEXT
                pygame.draw.rect(surface, PANEL, r, border_radius=6)
                pygame.draw.rect(surface, col if c["good"] else BORDER, r, 1, border_radius=6)
                surface.blit(small.render(c["label"], True, DIM), (r.x + 8, r.y + 5))
                surface.blit(big.render(c["value"], True, col), (r.x + 8, r.y + 5 + small.get_height()))
                surface.blit(small.render(f"media {c['avg']} · {c['rank']}º/{c['of']}", True, DIM),
                             (r.x + 8, r.bottom - small.get_height() - 5))
            rows_n = (len(g["cells"]) + per_row - 1) // per_row
            y += rows_n * (chh + gap) + 6
        return y


class TierListScene:
    def __init__(self, app):
        self.app = app
        self.next_scene = None
        defs = [load_pokemon_def(str(app.root / rel)) for rel in config.ROSTER]
        self.names = [d.name for d in defs]
        self.roles = {d.name: d.role for d in defs}
        self._frames = {}
        for d in defs:
            fr = load_idle(d.sprite_dir)
            self._frames[d.name] = fr[0][0] if fr else None
        self.colors = {d.name: tuple(d.color) for d in defs}
        self.rows = {t: [] for t, _ in TIERS}       # tier -> [nomi]
        self._load()
        self.drag = None                            # nome in trascinamento
        self.mouse = (0, 0)
        self.hover = None
        self._cells: list = []                      # (rect, nome)
        self._zones: dict = {}                      # tier|"pool" -> rect
        self.buttons = Buttons()
        self._fonts = {}
        self._icons = {}

    # --- salvataggio ----------------------------------------------------------------
    def _load(self):
        try:
            data = json.loads(tier_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        seen = set()
        for t, _ in TIERS:
            for n in data.get(t, []):
                if n in self.names and n not in seen:
                    self.rows[t].append(n)
                    seen.add(n)

    def _save(self):
        try:
            p = tier_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(self.rows, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def _pool(self):
        placed = {n for r in self.rows.values() for n in r}
        return [n for n in self.names if n not in placed]

    def _reset(self):
        self.rows = {t: [] for t, _ in TIERS}
        self._save()

    def _back(self):
        self.next_scene = TierChoiceScene(self.app)

    # --- input -------------------------------------------------------------------------
    def handle_events(self, events):
        for ev in events:
            if ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE:
                self._back()
            elif ev.type == pygame.MOUSEMOTION:
                self.mouse = ev.pos
                self.hover = next((n for r, n in self._cells if r.collidepoint(ev.pos)), None)
            elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                if self.buttons.click(ev.pos):
                    continue
                self.drag = next((n for r, n in self._cells if r.collidepoint(ev.pos)), None)
                self.mouse = ev.pos
            elif ev.type == pygame.MOUSEBUTTONUP and ev.button == 1 and self.drag:
                self._drop(self.drag, ev.pos)
                self.drag = None

    def _drop(self, name, pos):
        dest = next((z for z, r in self._zones.items() if r.collidepoint(pos)), None)
        if dest is None:
            return
        for r in self.rows.values():
            if name in r:
                r.remove(name)
        if dest != "pool":
            self.rows[dest].append(name)
        self._save()

    def fixed_update(self):
        pass

    def update(self, dt):
        pass

    def draw(self, surface):
        surface.fill(BG)

    def hud_lines(self):
        return []

    # --- disegno -------------------------------------------------------------------------
    def _font(self, size, bold=False):
        key = (size, bold)
        if key not in self._fonts:
            self._fonts[key] = UI.font(size, bold)
        return self._fonts[key]

    def _icon(self, name, side):
        key = (name, side)
        if key not in self._icons:
            fr = self._frames.get(name)
            self._icons[key] = scale_nearest(fr, side - 8) if fr is not None else None
        return self._icons[key]

    def _draw_cell(self, surface, name, rect, lift=False):
        col = self.colors.get(name, (120, 120, 120))
        on = name == self.hover or lift
        pygame.draw.rect(surface, PANEL_HI if on else PANEL, rect, border_radius=6)
        pygame.draw.rect(surface, GOLD if on else col, rect, 2, border_radius=6)
        img = self._icon(name, rect.w)
        if img is not None:
            surface.blit(img, (rect.centerx - img.get_width() // 2,
                               rect.centery - img.get_height() // 2))

    def draw_fullres(self, surface, font):
        W, H = surface.get_size()
        surface.fill(BG)
        self.buttons.clear()
        title_f = self._font(max(28, H // 18), bold=True)
        mid = self._font(max(14, H // 46))
        small = self._font(max(12, H // 58))
        t = title_f.render("Tier list", True, GOLD)
        surface.blit(t, (W // 2 - t.get_width() // 2, int(H * 0.025)))
        h = small.render("Trascina i Pokémon sulle righe per classificarli; trascinali in basso "
                         "per toglierli. Si salva da sola.", True, DIM)
        surface.blit(h, (W // 2 - h.get_width() // 2, int(H * 0.025) + t.get_height() + 2))

        top = int(H * 0.025) + t.get_height() + h.get_height() + 14
        pool_h = int(H * 0.22)
        avail = H - top - pool_h - 70
        row_h = max(48, min(avail // len(TIERS), int(H * 0.13)))
        cell = row_h - 8
        lab_w = max(48, int(row_h * 0.9))
        x0 = int(W * 0.06)
        w = W - 2 * x0
        self._cells = []
        self._zones = {}
        for i, (tier, col) in enumerate(TIERS):
            y = top + i * row_h
            r = pygame.Rect(x0, y, w, row_h - 4)
            self._zones[tier] = r
            hot = self.drag and r.collidepoint(self.mouse)
            pygame.draw.rect(surface, PANEL_HI if hot else PANEL, r, border_radius=6)
            pygame.draw.rect(surface, GOLD if hot else BORDER, r, 1, border_radius=6)
            lab = pygame.Rect(r.x, r.y, lab_w, r.h)
            pygame.draw.rect(surface, col, lab, border_radius=6)
            lt = title_f.render(tier, True, (20, 24, 22))
            surface.blit(lt, (lab.centerx - lt.get_width() // 2, lab.centery - lt.get_height() // 2))
            self._place(surface, self.rows[tier], r.x + lab_w + 8, r.y + 2, r.right - 6, cell)

        py = top + len(TIERS) * row_h + 10
        pr = pygame.Rect(x0, py, w, pool_h)
        self._zones["pool"] = pr
        hot = self.drag and pr.collidepoint(self.mouse)
        pygame.draw.rect(surface, PANEL_HI if hot else PANEL, pr, border_radius=6)
        pygame.draw.rect(surface, GOLD if hot else BORDER, pr, 1, border_radius=6)
        surface.blit(small.render("Da classificare", True, DIM), (pr.x + 8, pr.y + 4))
        self._place(surface, self._pool(), pr.x + 8, pr.y + small.get_height() + 8, pr.right - 6,
                    cell)

        # Nome e ruolo del Pokémon sotto il mouse.
        info = self.drag or self.hover
        if info:
            txt = mid.render(f"{info}  -  {self.roles.get(info, '')}", True, TEXT)
            surface.blit(txt, (W // 2 - txt.get_width() // 2, H - txt.get_height() - 46))
        bh = mid.get_height() + 14
        self.buttons.draw(surface, (x0, H - bh - 10, 200, bh), "Indietro  (Esc)", self._back, mid)
        self.buttons.draw(surface, (x0 + 214, H - bh - 10, 160, bh), "Azzera", self._reset, mid)

        if self.drag:
            d = pygame.Rect(0, 0, cell, cell)
            d.center = self.mouse
            self._draw_cell(surface, self.drag, d, lift=True)

    def _place(self, surface, names, x, y, xmax, cell):
        """Disposizione a righe di icone; le celle entrano in self._cells (per il clic)."""
        gap = 4
        cx, cy = x, y
        for n in names:
            if cx + cell > xmax:
                cx, cy = x, cy + cell + gap
            r = pygame.Rect(cx, cy, cell, cell)
            cx += cell + gap
            if n == self.drag:
                continue
            self._cells.append((r, n))
            self._draw_cell(surface, n, r)
