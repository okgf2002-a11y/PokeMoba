"""Pezzi grafici della lobby online: icone dei ruoli e squadre con i loro posti.

Solo disegno (lo usano online_lobby_scene e online_draft_scene). Le icone sono
pixel art 16x16 disegnate a codice e scalate NEAREST a multipli interi, luce da
in alto a sinistra: una mini mappa con la corsia accesa per top/mid/bottom, un
albero per la giungla, uno scudo per il support, la testa di un robot per i bot.
"""
from __future__ import annotations

import pygame

import config
from net import protocol as P
from net import roles as R

from . import avatars as A
from . import ui_theme as UI

ROLE_LABEL = {"top": "Top", "giungla": "Giungla", "mid": "Mid", "bottom": "Bottom",
              "support": "Support"}
ROLE_SUB = {"top": "corsia in alto", "giungla": "mostri e Smite", "mid": "corsia centrale",
            "bottom": "corsia in basso", "support": "aiuta il bottom"}
TEAM_NAME = ("Squadra Blu", "Squadra Rossa")

OK = (130, 220, 140)

_TREE = ("................", ".......oo.......", "......ohmo......", ".....ohmmdo.....",
         "....ohhmmddo....", "...ohhmmmmddo...", "....oommmddo....", "....ohhmmmdo....",
         "...ohhmmmmddo...", "..ohhmmmmmmddo..", "..oohmmmmmdddo..", "...ooooooooooo..",
         "......obbo......", "......obbo......", ".....obbbbo.....", "................")
_SHIELD = ("................", "..oooooooooooo..", "..ohhhhhhhhhmo..", "..ohhhhwwhmmmo..",
           "..ohhhhwwmmmmo..", "..ohhhhwwmmmdo..", "..ohwwwwwwwwdo..", "..ohwwwwwwwwdo..",
           "..ohhmmwwmmddo..", "...ohmmwwmddo...", "...ohmmwwmddo...", "....ommmmddo....",
           ".....ommddo.....", "......omdo......", ".......oo.......", "................")
_ROBOT = ("................", ".......rr.......", ".......oo.......", "...oooooooooo...",
          "..ohhhhhhhhmmo..", "..ohhmmmmmmmdo..", "..ohccmmmmccdo..", ".oohccmmmmccdoo.",
          ".oohmmmmmmmmdoo.", "..ohmmmmmmmmdo..", "..ohmooooooodo..", "..ommmmmmmdddo..",
          "...oooooooooo...", ".....ommmdo.....", "...oohhmmddoo...", "................")
_PAL = {
    "giungla": {"o": (16, 30, 20), "h": (134, 204, 104), "m": (74, 146, 74), "d": (42, 98, 60),
                "b": (134, 92, 58)},
    "support": {"o": (22, 30, 48), "h": (150, 196, 246), "m": (92, 142, 214), "d": (58, 96, 164),
                "w": (246, 246, 236)},
    "bot": {"o": (20, 26, 23), "h": (142, 154, 146), "m": (104, 116, 108), "d": (74, 84, 78),
            "c": (142, 214, 224), "r": (224, 110, 92)},
}
_GRID = {"giungla": _TREE, "support": _SHIELD, "bot": _ROBOT}

_cache: dict = {}


def _base_icon(name) -> pygame.Surface:
    s = pygame.Surface((16, 16), pygame.SRCALPHA)
    if name in _GRID:
        pal = _PAL[name]
        for y, row in enumerate(_GRID[name]):
            for x, c in enumerate(row):
                if c != ".":
                    s.set_at((x, y), pal[c])
        return s
    # Mini mappa: bordo, prato, le tre corsie spente e quella del ruolo accesa.
    pygame.draw.rect(s, (12, 20, 16), (0, 0, 16, 16))
    pygame.draw.rect(s, (38, 60, 46), (1, 1, 14, 14))
    paths = {"top": [(3, 12), (3, 3), (12, 3)], "bottom": [(3, 12), (12, 12), (12, 3)],
             "mid": [(3, 12), (12, 3)]}
    for k, pts in paths.items():
        if k != name:
            pygame.draw.lines(s, (66, 92, 72), False, pts)
    pts = paths[name]
    pygame.draw.lines(s, (150, 110, 34), False, [(x + 1, y + 1) for x, y in pts])   # ombra
    pygame.draw.lines(s, (250, 220, 100), False, pts)
    if name == "mid":
        pygame.draw.lines(s, (250, 220, 100), False, [(4, 12), (12, 4)])
    pygame.draw.rect(s, (96, 158, 255), (2, 11, 3, 3))
    pygame.draw.rect(s, (246, 104, 92), (11, 2, 3, 3))
    return s


def icon(name, side, dim=False) -> pygame.Surface:
    """Icona di un ruolo (o "bot"), grande al massimo `side` (multiplo intero di 16)."""
    k = max(1, int(side) // 16)
    key = (name, k, dim)
    if key not in _cache:
        s = pygame.transform.scale(_base_icon(name), (16 * k, 16 * k))
        if dim:
            s.fill((255, 255, 255, 165), special_flags=pygame.BLEND_RGBA_MULT)
        _cache[key] = s
    return _cache[key]


def fit(f, text, w) -> str:
    """Testo accorciato con "…" perché stia in `w` pixel."""
    if f.size(text)[0] <= w:
        return text
    while text and f.size(text + "…")[0] > w:
        text = text[:-1]
    return text + "…"


def pill(surface, text, color, f, right, cy) -> int:
    """Etichetta tonda allineata a destra; ritorna la x del suo bordo sinistro."""
    t = f.render(text, True, color)
    r = pygame.Rect(0, 0, t.get_width() + f.get_height() + 4, f.get_height() + 8)
    r.midright = (right, cy)
    UI.alpha_rect(surface, (*color, 34), r, radius=r.h // 2)
    pygame.draw.rect(surface, tuple(c * 6 // 10 for c in color), r, 1, border_radius=r.h // 2)
    surface.blit(t, (r.centerx - t.get_width() // 2, r.centery - t.get_height() // 2))
    return r.x


def button(surface, buttons, rect, label, action, S, mouse, sub="", num=None, kind="ghost",
           enabled=True, size=14):
    """Pulsante della lobby: riquadro, eventuale numero del passo, etichetta e riga piccola.
    kind: "primary" (verde, la prossima cosa da fare) o "ghost"."""
    r = pygame.Rect(rect)
    hover = enabled and r.collidepoint(mouse)
    primary = kind == "primary" and enabled
    if primary:
        fill, line, col, scol = (UI.GREEN_HI if hover else UI.GREEN), (112, 184, 118), \
            UI.ON_GREEN, (208, 232, 206)
    else:
        fill, line = (UI.PANEL_HI if hover else UI.PANEL), (UI.GOLD if hover else UI.BORDER)
        col, scol = (UI.TEXT, UI.DIM) if enabled else (UI.FAINT, UI.FAINT)
    pygame.draw.rect(surface, fill, r, border_radius=S(9))
    pygame.draw.rect(surface, line, r, 1, border_radius=S(9))
    f = UI.font(max(11, S(size)), bold=True)
    x = r.x + S(12)
    w = r.w - S(24)
    if num:
        d = min(S(34), r.h - S(12))
        c = pygame.Rect(x, r.centery - d // 2, d, d)
        UI.alpha_rect(surface, (0, 0, 0, 80), c, radius=d // 2)
        n = UI.font(max(12, S(17)), bold=True).render(str(num), True, col)
        surface.blit(n, (c.centerx - n.get_width() // 2, c.centery - n.get_height() // 2))
        x, w = c.right + S(10), r.right - S(10) - (c.right + S(10))
    t = f.render(fit(f, label, w), True, col)
    if sub:
        sf = UI.font(max(10, S(11)))
        st = sf.render(fit(sf, sub, w), True, scol)
        y = r.centery - (t.get_height() + st.get_height() + 2) // 2
        surface.blit(st, (x if num else r.centerx - st.get_width() // 2, y + t.get_height() + 2))
    else:
        y = r.centery - t.get_height() // 2
    surface.blit(t, (x if num else r.centerx - t.get_width() // 2, y))
    if enabled:
        buttons.items.append((r, action))
    return r


def seat_map(lobby):
    """{(squadra, ruolo): giocatore | "bot" | None (posto scoperto)} e i ruoli mostrati."""
    size = max(1, lobby["max_slots"] // 2)
    roles = R.seats(size)
    out = {(p["team"], p["role"]): p for p in lobby["players"] if p["role"] is not None}
    mine = [[r for r in roles if (t, r) in out] for t in (0, 1)]
    for t in (0, 1):
        bots = R.fill_team(size, mine[t], mine[1 - t])
        full = len(mine[t]) >= size
        for r in roles:
            if (t, r) not in out:
                out[(t, r)] = "bot" if r in bots else ("full" if full else None)
    return out, roles


def draw_teams(surface, rect, lobby, my_slot, buttons, on_seat, S, mouse, on_kick=None):
    """Le due squadre affiancate con un posto grande per ruolo. Un clic su un posto
    libero chiama on_seat(squadra, ruolo); on_kick(slot) = la × dell'host."""
    seats, roles = seat_map(lobby)
    size = max(1, lobby["max_slots"] // 2)
    gap = S(20)
    pw = (rect.w - gap) // 2
    head = S(42)
    rowh = (rect.h - head - S(8)) // len(roles)
    big = UI.font(max(12, S(19)), bold=True)
    sm = UI.font(max(10, S(12)))
    tag = UI.font(max(10, S(11)), bold=True)
    my_team = next((p["team"] for p in lobby["players"] if p["slot"] == my_slot), None)
    for team in (0, 1):
        col = config.TEAM_COLORS[team]
        panel = pygame.Rect(rect.x + team * (pw + gap), rect.y, pw, rect.h)
        pygame.draw.rect(surface, UI.CARD, panel, border_radius=S(12))
        hr = pygame.Rect(panel.x, panel.y, panel.w, head)
        pygame.draw.rect(surface, tuple(c * 34 // 100 for c in col), hr,
                         border_top_left_radius=S(12), border_top_right_radius=S(12))
        pygame.draw.rect(surface, col, (hr.x, hr.bottom - 2, hr.w, 2))
        pygame.draw.rect(surface, tuple(c * 55 // 100 for c in col), panel, 1,
                         border_radius=S(12))
        t = UI.title_font(max(16, S(23))).render(TEAM_NAME[team], True, UI.TEXT)
        surface.blit(t, (hr.x + S(16), hr.centery - t.get_height() // 2 - 1))
        n = sum(1 for p in lobby["players"] if p["team"] == team)
        c = sm.render(f"{n} giocator{'e' if n == 1 else 'i'} · {size - n} bot", True, UI.SOFT)
        surface.blit(c, (hr.right - S(16) - c.get_width(), hr.centery - c.get_height() // 2))

        for i, role in enumerate(roles):
            who = seats[(team, role)]
            r = pygame.Rect(panel.x + S(8), hr.bottom + S(6) + i * rowh, panel.w - S(16),
                            rowh - S(5))
            human = isinstance(who, dict)
            mine = human and who["slot"] == my_slot
            # Posto libero = ci si puo' sedere (nella propria squadra anche se e' piena).
            can = not human and (who != "full" or my_team == team)
            hover = can and r.collidepoint(mouse)
            if can:
                buttons.items.append((r, lambda t=team, ro=role: on_seat(t, ro)))
            fill = UI.SEL if mine else ((30, 43, 36) if human else (24, 34, 28))
            pygame.draw.rect(surface, UI.PANEL_HI if hover else fill, r, border_radius=S(9))
            line = UI.GOLD if (mine or hover) else (tuple(c * 55 // 100 for c in col) if human
                                                    else UI.LINE)
            pygame.draw.rect(surface, line, r, 2 if mine else 1, border_radius=S(9))

            ic = icon(role, min(S(48), r.h - S(6)), dim=not human and not hover)
            surface.blit(ic, (r.x + S(8) + (S(48) - ic.get_width()) // 2,
                              r.centery - ic.get_height() // 2))
            tx = r.x + S(66)
            a = big.render(ROLE_LABEL[role], True,
                           UI.GOLD if mine or hover else (UI.TEXT if human else UI.SOFT))
            b = sm.render(ROLE_SUB[role], True, UI.DIM)
            y = r.centery - (a.get_height() + b.get_height()) // 2
            surface.blit(a, (tx, y))
            surface.blit(b, (tx, y + a.get_height()))

            ox = max(r.x + S(204), tx + max(sm.size(t)[0] for t in ROLE_SUB.values()) + S(22))
            pygame.draw.line(surface, UI.LINE, (ox - S(12), r.y + S(8)),
                             (ox - S(12), r.bottom - S(8)))
            av = min(S(46), r.h - S(10))
            ar = pygame.Rect(ox, r.centery - av // 2, av, av)
            nx, right = ar.right + S(12), r.right - S(10)
            if human:
                A.draw_avatar(surface, who.get("avatar", 0), ar, UI.GOLD if mine else col)
                if on_kick is not None and who["slot"] != my_slot:
                    k = pygame.Rect(0, 0, S(24), S(24))
                    k.midright = (right, r.centery)
                    kh = k.collidepoint(mouse)
                    kc = UI.RED if kh else UI.FAINT
                    pygame.draw.rect(surface, kc if kh else UI.LINE, k, 1, border_radius=S(6))
                    m = S(7)
                    pygame.draw.line(surface, kc, (k.x + m, k.y + m), (k.right - m - 1, k.bottom - m - 1), 2)
                    pygame.draw.line(surface, kc, (k.right - m - 1, k.y + m), (k.x + m, k.bottom - m - 1), 2)
                    buttons.items.append((k, lambda s=who["slot"]: on_kick(s)))
                    right = k.x - S(8)
                if who["conn"] == P.SLOT_DISCONNECTED:
                    st, sc = "CADUTO", UI.RED
                elif who["ready"]:
                    st, sc = "PRONTO", OK
                else:
                    st, sc = "ATTESA", UI.DIM
                right = pill(surface, st, sc, tag, right, r.centery) - S(8)
                a = big.render(fit(big, who["name"], right - nx), True, UI.TEXT)
                notes = [x for x, on in (("sei tu", mine), ("host", who["slot"] == 0)) if on]
                b = sm.render(" · ".join(notes) or "amico", True, UI.GOLD if mine else UI.DIM)
                y = r.centery - (a.get_height() + b.get_height()) // 2
                surface.blit(a, (nx, y))
                surface.blit(b, (nx, y + a.get_height()))
                continue
            if who == "bot":
                bi = icon("bot", max(av, S(48)), dim=not hover)
                surface.blit(bi, (ar.centerx - bi.get_width() // 2, ar.centery - bi.get_height() // 2))
                l1 = "Bot"
            else:
                l1 = "Scoperto"
            f1 = UI.font(max(11, S(17)), bold=True)
            if hover:
                a = f1.render("Clicca per metterti qui", True, UI.GOLD)
                surface.blit(a, (nx, r.centery - a.get_height() // 2))
            else:
                a = f1.render(l1, True, UI.SOFT if who == "bot" else UI.DIM)
                b = sm.render("posto libero" if who == "bot" else "nessun bot in questo ruolo",
                              True, UI.DIM)
                y = r.centery - (a.get_height() + b.get_height()) // 2
                surface.blit(a, (nx, y))
                surface.blit(b, (nx, y + a.get_height()))
