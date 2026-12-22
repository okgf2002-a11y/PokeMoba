"""Grafica di Mawile (engine/mawile.py): la mascella in volo col suo "collo" di
capelli, la presa sui nemici tirati o trascinati (game/world_fx.py), l'icona di
Falsa Innocenza sopra la testa (la vedono tutti), effetti istantanei (STYLES),
HUD della passiva e mirini.

Pixel art: mascella, anelli del collo e icone sono disegnati UNA volta a bassa
risoluzione (_CACHE), la stessa degli sprite del mondo; a ogni frame solo blit.
L'icona della HUD è ingrandita x2 nearest. Luce da in alto a sinistra.
"""
from __future__ import annotations

import math
import random

import pygame

import config

STEEL = ((34, 38, 52), (66, 74, 92), (104, 116, 134), (160, 172, 184))   # la mascella
GOLD = ((168, 118, 40), (240, 200, 104), (255, 240, 184))
GUM = ((120, 24, 40), (206, 58, 62), (240, 124, 112))
PINK = ((140, 38, 92), (230, 96, 150), (255, 170, 200))
TEAR = ((40, 44, 96), (96, 120, 214), (170, 200, 255))
DARK = ((30, 20, 44), (88, 62, 124), (156, 118, 198))
RAINBOW = ((255, 96, 96), (255, 200, 80), (120, 230, 120), (110, 190, 255), (200, 130, 255))
WHITE = (255, 255, 255)
OUT = (14, 14, 24)

MEGA_DEX = 10303                 # come engine/mawile.py
MEGA_DUR = 8.0
PULSE_T = 0.4
HALF_V = math.radians(15.0)      # Mega: apertura della V, per lato
PASSIVE_NAMES = {"falsainnocenza": "Falsa Innocenza"}

_CACHE: dict = {}


def _al(f, k=2.0):
    return max(0, min(255, int(255 * min(1.0, f * k))))


def _x2(lo):
    return pygame.transform.scale(lo, (lo.get_width() * 2, lo.get_height() * 2))


# --- sprite ---------------------------------------------------------------------------

def _jaw(ang, gap, mega=False) -> pygame.Surface:
    """La mascella che punta verso `ang`. gap: 0 chiusa, 1 mezza, 2 spalancata."""
    k = int(round(ang / (math.tau / 24))) % 24
    key = ("jaw", k, gap, mega)
    spr = _CACHE.get(key)
    if spr is not None:
        return spr
    a = k * math.tau / 24
    ca, sa = math.cos(a), math.sin(a)
    lo = pygame.Surface((35, 35), pygame.SRCALPHA)
    up = -1 if ca >= 0 else 1                       # fianco che guarda in alto
    op = (0.06, 0.34, 0.62)[gap]                    # apertura di ogni metà, in radianti

    def P(u, v, sg):
        """(u, v) nella metà `sg`, che ruota sul cardine (-7, 0)."""
        t = op * sg
        x, y = (u + 7) * math.cos(t) - v * sg * math.sin(t), (u + 7) * math.sin(t) + v * sg * math.cos(t)
        x -= 7
        return (17 + ca * x - sa * y, 17 + sa * x + ca * y)
    if gap:                                         # interno della bocca
        pygame.draw.polygon(lo, GUM[0], [P(-6, 0, 1), P(9, 1, 1), P(9, 1, -1), P(-6, 0, -1)])
        pygame.draw.polygon(lo, GUM[1], [P(-6, 0, up), P(8, 1, up), P(6, -2, up), P(-4, -1, up)])
    shell = [(-10, 0), (-9, 4), (-3, 7), (5, 7), (11, 4), (13, 0)]
    for sg in (-up, up):                            # prima la metà in ombra
        lit = sg == up
        pygame.draw.polygon(lo, OUT, [P(u + (1 if u > 0 else -1), v + 1 if v else -1, sg) for u, v in shell])
        pygame.draw.polygon(lo, STEEL[1 if lit else 0], [P(u, v, sg) for u, v in shell])
        if lit:
            pygame.draw.polygon(lo, STEEL[2], [P(-8, 4, sg), P(-3, 6, sg), P(5, 6, sg), P(9, 4, sg), P(4, 4, sg), P(-4, 4, sg)])
            pygame.draw.line(lo, STEEL[3], P(-3, 6, sg), P(4, 6, sg), 1)
            pygame.draw.polygon(lo, GOLD[1] if not mega else GOLD[2], [P(-7, 1, sg), P(-5, 4, sg), P(-1, 3, sg), P(-3, 1, sg)])
        for u in (1, 5, 9):                         # denti
            pygame.draw.polygon(lo, (236, 232, 218) if lit else (188, 184, 180),
                                [P(u - 1.6, 1, sg), P(u + 1.6, 1, sg), P(u + 0.4, -2.4 if gap else 2.2, sg)])
    if mega:                                        # le ciocche rosa di Mega Mawile
        pygame.draw.line(lo, PINK[1], P(-10, 1, up), P(-6, 5, up), 1)
        pygame.draw.line(lo, PINK[1], P(-10, 1, -up), P(-6, 5, -up), 1)
    _CACHE[key] = lo
    return lo


def _link(size, mega=False) -> pygame.Surface:
    """Un anello del collo: ciocca tonda con la luce in alto a sinistra."""
    key = ("link", size, mega)
    spr = _CACHE.get(key)
    if spr is None:
        n = 2 * size + 3
        lo = pygame.Surface((n, n), pygame.SRCALPHA)
        c = size + 1
        pygame.draw.circle(lo, OUT, (c, c), size + 1)
        pygame.draw.circle(lo, STEEL[0], (c, c), size)
        pygame.draw.circle(lo, STEEL[1], (c, c), max(1, size - 1))
        lo.fill(STEEL[2] if not mega else PINK[0], (c - 1, c - 1, max(1, size - 1), 1))
        spr = _CACHE[key] = lo
    return spr


def _neck(surface, x0, y0, x1, y1, now, mega=False, sag=0.0) -> None:
    """Il collo di capelli dalla nuca (x0, y0) alla mascella (x1, y1)."""
    L = math.hypot(x1 - x0, y1 - y0)
    if L < 6:
        return
    n = max(1, int(L / 4))
    nx, ny = -(y1 - y0) / L, (x1 - x0) / L
    for i in range(n):
        u = (i + 0.5) / n
        w = math.sin(u * math.pi) * (sag + 1.2 * math.sin(now * 22 + i * 0.9))
        spr = _link(3 if u < 0.3 or u > 0.85 else 2, mega)
        surface.blit(spr, spr.get_rect(center=(int(x0 + (x1 - x0) * u + nx * w),
                                               int(y0 + (y1 - y0) * u + ny * w))))


def _heart(on) -> pygame.Surface:
    """Falsa Innocenza: un cuore che sotto nasconde i denti."""
    key = ("heart", on)
    spr = _CACHE.get(key)
    if spr is None:
        rows = ("..oo...oo..",
                ".ohho.oppo.",
                "ohpppoppppo",
                "ohppppppppo",
                "ottttttttto",
                "ogtgtgtgtgo",
                ".ogggggggo.",
                "..otgtgto..",
                "...ottto...",
                "....ooo....")
        cols = {"o": OUT, "h": PINK[2], "p": PINK[1], "t": (240, 236, 224), "g": GUM[0]} if on else \
            {"o": OUT, "h": (120, 116, 124), "p": (92, 88, 96), "t": (120, 118, 116), "g": (48, 44, 50)}
        lo = pygame.Surface((11, 10), pygame.SRCALPHA)
        for y, row in enumerate(rows):
            for x, ch in enumerate(row):
                if ch != ".":
                    lo.set_at((x, y), cols[ch])
        spr = _CACHE[key] = lo
    return spr


def _drop(surface, x, y, big=False):
    q = 4 if big else 3
    pygame.draw.polygon(surface, OUT, [(x, y - 2 * q), (x + q + 1, y), (x - q - 1, y)])
    pygame.draw.circle(surface, OUT, (x, y), q + 1)
    pygame.draw.polygon(surface, TEAR[1], [(x, y - 2 * q + 2), (x + q - 1, y), (x - q + 1, y)])
    pygame.draw.circle(surface, TEAR[1], (x, y), q)
    surface.fill(WHITE, (x - 2, y - 1, 1, 2))


# --- disegni persistenti (game/world_fx.py) ------------------------------------------------

def draw_wind(surface, camera, w, now) -> None:
    """Di spalle, prima del lancio: un bagliore corre sui denti."""
    ts = config.TILE_SIZE
    d = w["dir"]
    x, y = camera.world_to_screen(w["c"].x * ts, w["c"].y * ts)
    t = max(0.0, min(1.0, (now - w["start"]) / max(0.01, w["end"] - w["start"])))
    x, y = x + d.x * 0.7 * ts, y + d.y * 0.7 * ts - 0.45 * ts
    k = int(2 + 4 * math.sin(math.pi * min(1.0, t * 1.2)))
    for q, col in ((k + 1, OUT), (k, GOLD[2])):
        th = 3 if col is OUT else 1
        pygame.draw.line(surface, col, (int(x - q), int(y)), (int(x + q), int(y)), th)
        pygame.draw.line(surface, col, (int(x), int(y - q)), (int(x), int(y + q)), th)
    surface.fill(WHITE, (int(x) - 1, int(y) - 1, 3, 3))


def draw_jaw(surface, camera, o, now, src=None) -> None:
    """Mascella in volo; `src` = dove sta adesso Mawile (se si vede)."""
    ts = config.TILE_SIZE
    p, d = o["pos"], o["dir"]
    a = src if src is not None else o["origin"]
    x, y = camera.world_to_screen(p.x * ts, p.y * ts)
    x0, y0 = camera.world_to_screen(a.x * ts, a.y * ts)
    pygame.draw.ellipse(surface, (12, 12, 20), (int(x) - 7, int(y) + 1, 15, 5))
    lift = 0.4 * ts
    _neck(surface, x0, y0 - lift, x - d.x * 8, y - lift - d.y * 8, now, o.get("mega", False))
    spr = _jaw(math.atan2(d.y, d.x), 2, o.get("mega", False))
    surface.blit(spr, spr.get_rect(center=(int(x), int(y - lift))))


def draw_grips(surface, camera, world, now, visible) -> None:
    """Nemici tirati dalla mascella o tenuti in bocca (Fauci Serrate)."""
    for u in world.entities.values():
        by = getattr(u, "maw_pull_by", -1)
        held = getattr(u, "maw_held_by", -1)
        if (by < 0 and held < 0) or not getattr(u, "alive", False):
            continue
        p = world.get(held if held >= 0 else by)
        if p is None or not getattr(p, "alive", False) or not visible(u) or not visible(p):
            continue
        ts = config.TILE_SIZE
        x, y = camera.world_to_screen(u.pos.x * ts, u.pos.y * ts)
        x0, y0 = camera.world_to_screen(p.pos.x * ts, p.pos.y * ts)
        an = math.atan2(y - y0, x - x0)
        lift, mega = 0.4 * ts, getattr(p, "dex", 0) == MEGA_DEX
        back = u.radius * ts * 0.75
        jx, jy = x - math.cos(an) * back, y - math.sin(an) * back
        if held >= 0:                               # stringe: trema
            jx += int(now * 24) % 2
        _neck(surface, x0, y0 - lift, jx - math.cos(an) * 7, jy - lift - math.sin(an) * 7, now, mega)
        spr = _jaw(an, 1, mega)
        surface.blit(spr, spr.get_rect(center=(int(jx), int(jy - lift))))


# --- forme disegnate da FXSystem._draw_shapes --------------------------------------------------

SHAPES = ("mawchomp", "mawretract", "mawcry", "mawvise")


def _teeth_arc(overlay, cx, cy, R, op, sg, al, n=5):
    """Mezza mascella vista di fronte: sg -1 sopra, +1 sotto; op 1 aperta, 0 chiusa."""
    y0 = cy + sg * (R * 0.85 * op + 1)
    back = [(cx - R + 2 * R * i / 8, y0 + sg * math.sin(math.pi * i / 8) * R * 0.75) for i in range(9)]
    pygame.draw.polygon(overlay, (*OUT, al), [(x + (1 if x > cx else -1) * 2, y + sg * 2) for x, y in back])
    pygame.draw.polygon(overlay, (*STEEL[2 if sg < 0 else 1], al), back)
    if sg < 0:
        pygame.draw.lines(overlay, (*STEEL[3], al), False, back[1:5], 2)
    w = 2 * R / n
    for i in range(n):
        x = cx - R + w * i
        pygame.draw.polygon(overlay, (*OUT, al), [(x, y0), (x + w, y0), (x + w / 2, y0 - sg * (w * 0.9 + 2))])
        pygame.draw.polygon(overlay, (244, 240, 228, al), [(x + 1, y0), (x + w - 1, y0), (x + w / 2, y0 - sg * w * 0.9)])


def draw_shape(overlay, s, S, ts, f, a):
    kind, t = s["kind"], 1.0 - f
    al = _al(f, 2.4)
    if kind == "mawchomp":
        # Morso: le due metà si chiudono di scatto sul bersaglio.
        cx, cy = S(*s["c"])
        op = max(0.0, 1.0 - t * 3.4)
        for sg in (1, -1):
            _teeth_arc(overlay, cx, cy, s["r"] * ts, op, sg, al)
    elif kind == "mawretract":
        # Torna a vuoto: mascella chiusa che rientra.
        (ax, ay), (bx, by) = S(*s["a"]), S(*s["b"])
        u = min(1.0, t * t * 1.05)
        lift = 0.4 * ts
        x, y = ax + (bx - ax) * u, ay + (by - ay) * u
        an = math.atan2(ay - by, ax - bx)
        _neck(overlay, bx, by - lift, x, y - lift, t * 3, s.get("mega", False), sag=4 * t)
        spr = _jaw(an, 0, s.get("mega", False))
        overlay.blit(spr, spr.get_rect(center=(int(x), int(y - lift))))
    elif kind == "mawcry":
        # Falselacrime: lacrime che volano ad arco sul bersaglio.
        (ax, ay), (bx, by) = S(*s["a"]), S(*s["b"])
        for i in range(5):
            u = t * 1.5 - i * 0.12
            if not 0.0 <= u <= 1.0:
                continue
            x = ax + (bx - ax) * u + (i % 3 - 1) * 5
            y = ay + (by - ay) * u - 0.5 * ts - math.sin(math.pi * u) * (18 + 4 * (i % 2))
            _drop(overlay, int(x), int(y), i == 0)
    elif kind == "mawvise":
        # Morsa: denti piantati a terra attorno ai piedi, per tutta la durata.
        cx, cy = S(*s["c"])
        R = s["r"] * ts
        grow = min(1.0, t * s["maxlife"] / 0.12)
        al = _al(f, 6.0)
        for i in range(8):
            an = i * math.tau / 8 + 0.2
            x, y = cx + math.cos(an) * R, cy + math.sin(an) * R * 0.55
            h = (5 if i % 2 else 7) * grow
            ix = -math.cos(an) * 3
            pygame.draw.polygon(overlay, (*OUT, al), [(x - 3, y + 1), (x + 3, y + 1), (x + ix, y - h - 2)])
            pygame.draw.polygon(overlay, (*STEEL[2], al), [(x - 2, y), (x + 2, y), (x + ix, y - h)])
            pygame.draw.polygon(overlay, (*STEEL[3], al), [(x - 2, y), (x - 1, y), (x + ix, y - h)])


# --- handler degli eventi --------------------------------------------------------------------------

def _bits(fx, c, n, cols, speed=1.8, life=(0.2, 0.45), up=0.5, size=(1, 2)):
    for _ in range(n):
        an = random.uniform(0, math.tau)
        v = random.uniform(0.4, 1.0) * speed
        fx._add(c[0], c[1], math.cos(an) * v, math.sin(an) * v * 0.7 - up,
                random.uniform(*life), random.choice(cols), random.choice(size))


def _up(c, h=0.4):
    return (c[0], c[1] - h)


def _chomp(r, life=0.24, n=6):
    def go(fx, e, col):
        c = e.get("b") or e.get("c")
        if c is None:
            return
        fx._shape(kind="mawchomp", c=_up(c), r=r, col=STEEL[2], life=life)
        _bits(fx, _up(c), n, (GOLD[1], GOLD[2], STEEL[3]), speed=2.2)
    return go


def _star(fx, c, r, cols, life=0.35, n=6):
    fx._shape(kind="impactstar", c=_up(c), r=r, rot=random.uniform(0, 1), n=n, col=cols[1],
              life=life, cols=cols)


def fx_mawsnap(fx, e, col):
    c, d = e.get("c"), e.get("dir") or (1, 0)
    if c is not None:
        fx._dust((c[0] - d[0] * 0.4, c[1] - d[1] * 0.4), 0.5, n=8)


def fx_mawback(fx, e, col):
    a, b = e.get("a"), e.get("b")
    if a is None or b is None:
        return
    d = math.hypot(a[0] - b[0], a[1] - b[1])
    fx._shape(kind="mawretract", a=a, b=b, col=STEEL[1], life=max(0.12, 0.035 * d),
              mega=bool(e.get("mega")))
    if e.get("stop"):                       # contro un muro, una cupola o chi è immune
        fx._shape(kind="flash", c=_up(a), r=0.4, col=WHITE, life=0.1)
        _bits(fx, _up(a), 9, (GOLD[1], GOLD[2], WHITE), speed=3.0)


def fx_mawinnocent(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._shape(kind="ring", c=_up(c), r0=0.2, r1=0.9, col=PINK[1], life=0.35, wd=0.1)
        _bits(fx, _up(c), 14, PINK[1:], speed=2.0)


def fx_mawvise(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._shape(kind="mawvise", c=c, r=0.55, col=STEEL[2], life=float(e.get("dur", 0.75)))


def fx_mawclash(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="flash", c=_up(c), r=0.9, col=WHITE, life=0.12)
    _star(fx, c, 0.85, GOLD, 0.35, 8)
    fx._shape(kind="ring", c=c, r0=0.3, r1=1.5, col=GOLD[1], life=0.35, wd=0.14)
    _bits(fx, _up(c), 20, (*GOLD[1:], WHITE), speed=3.4, size=(2, 2))


def fx_mawtoss(fx, e, col):
    a, b = e.get("a"), e.get("b")
    if a is not None and b is not None:
        fx._dust(a, 0.6, n=8)
        for i in range(6):
            u = i / 6
            _bits(fx, _up((a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u), 0.5), 2, STEEL[2:], speed=0.5)


def fx_mawtears(fx, e, col):
    a, b = e.get("a"), e.get("b")
    if a is not None and b is not None:
        fx._shape(kind="mawcry", a=a, b=b, col=TEAR[1], life=0.45)
        if e.get("r"):                      # Pianto Contagioso: fin dove arriva
            fx._shape(kind="ring", c=b, r0=0.3, r1=float(e["r"]), col=TEAR[1], life=0.45, wd=0.1)


def fx_mawtearhit(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._shape(kind="ring", c=c, r0=0.7, r1=0.2, col=TEAR[2], life=0.4, wd=0.08)
        _bits(fx, _up(c, 0.7), 10, TEAR[1:], speed=1.0, up=-0.6, life=(0.4, 0.7), size=(2, 2))


def fx_mawtearpop(fx, e, col):
    c = e.get("c")
    if c is not None:
        _star(fx, c, 0.7, TEAR, 0.3)
        _bits(fx, _up(c), 10, (*TEAR[1:], WHITE), speed=2.4, size=(2, 2))


def _dash(cols):
    def go(fx, e, col):
        a, b = e.get("a"), e.get("b")
        if a is None or b is None:
            return
        fx._dust(a, 0.5, n=6)
        n = max(2, int(math.hypot(b[0] - a[0], b[1] - a[1]) * 4))
        for i in range(n):
            u = i / n
            _bits(fx, _up((a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u), 0.35), 2, cols,
                  speed=0.4, up=0.1, size=(2, 2))
    return go


def fx_mawbonk(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    dark = e.get("mtype") == "Dark"
    big = bool(e.get("big"))
    _star(fx, c, 1.1 if big else 0.75, DARK if dark else (STEEL[1], STEEL[3], WHITE), 0.32, 8 if big else 6)
    if big:
        fx._shape(kind="ring", c=c, r0=0.2, r1=1.2, col=DARK[2], life=0.3, wd=0.12)
    _bits(fx, _up(c), 16 if big else 9, (WHITE, DARK[2] if dark else STEEL[3], GOLD[2]), speed=2.8)


def fx_mawrescue(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._shape(kind="ring", c=_up(c, 0.2), r0=0.9, r1=0.5, col=PINK[2], life=0.35, wd=0.1)
        _bits(fx, c, 12, (*PINK[1:], WHITE), speed=0.9, up=1.6, life=(0.4, 0.7), size=(2, 2))


def fx_mawmega(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="flash", c=_up(c, 0.6), r=1.5, col=WHITE, life=0.22)
    fx._shape(kind="ring", c=c, r0=0.3, r1=2.2, col=PINK[2], life=0.5, wd=0.1)
    _bits(fx, _up(c, 0.6), 34, (*RAINBOW, WHITE), speed=2.6, size=(2, 2))


def fx_mawmegaend(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._shape(kind="ring", c=c, r0=1.2, r1=0.3, col=PINK[2], life=0.35, wd=0.06)
        _bits(fx, _up(c), 10, RAINBOW, speed=1.0, up=0.8)


def fx_mawrelease(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._dust(c, 0.6, n=8)


STYLES = {
    "mawbite": _chomp(0.32, 0.2, 4), "mawbitehit": _chomp(0.42), "mawclampbite": _chomp(0.45, 0.3, 14),
    "mawsnap": fx_mawsnap, "mawjaw": fx_mawsnap, "mawback": fx_mawback, "mawinnocent": fx_mawinnocent,
    "mawvise": fx_mawvise, "mawclash": fx_mawclash, "mawtoss": fx_mawtoss, "mawtears": fx_mawtears,
    "mawtearhit": fx_mawtearhit, "mawtearpop": fx_mawtearpop,
    "mawhead": _dash(STEEL[2:]), "mawsucker": _dash(DARK[1:]), "mawrescuedash": _dash(PINK[1:]),
    "mawbonk": fx_mawbonk, "mawrescue": fx_mawrescue, "mawmega": fx_mawmega,
    "mawmegaend": fx_mawmegaend, "mawrelease": fx_mawrelease,
}


# --- disegni sulle unità ----------------------------------------------------------------------------------

def grow(u, now) -> float:
    """Trasformazione in Mega: scala 1,0 -> 1,3 -> 1,0 in 0,4 s."""
    if getattr(u, "dex", 0) != MEGA_DEX:
        return 1.0
    t = now - (getattr(u, "maw_mega_until", -1.0) - MEGA_DUR)
    return 1.0 + 0.3 * math.sin(math.pi * t / PULSE_T) if 0.0 <= t <= PULSE_T else 1.0


def innocent_ready(u, now) -> bool:
    return getattr(u, "maw_innocent_ready_at", -1.0) <= now


def draw_unit_overlay(surface, u, gx, gy, now, ts):
    r = int(getattr(u, "radius", 0.5) * ts)
    if getattr(u, "passive_id", "") in PASSIVE_NAMES or getattr(u, "dex", 0) in (303, MEGA_DEX):
        if innocent_ready(u, now):           # la vedono anche i nemici
            spr = _heart(True)
            y = gy - 2 * r - 23 - int(math.sin(now * 3.5) * 1.5)
            surface.blit(spr, spr.get_rect(center=(gx, y)))
        if getattr(u, "dex", 0) == MEGA_DEX:  # scintille arcobaleno, come Mega Chimecho
            rnd = random.Random(int(now * 10) + getattr(u, "id", 0))
            for _ in range(2):
                an = rnd.uniform(0, math.tau)
                surface.fill(rnd.choice(RAINBOW), (int(gx + math.cos(an) * (r + 4)),
                                                   int(gy - r - rnd.uniform(0, 2 * r) + 6), 2, 2))
    if getattr(u, "maw_tear_until", -1.0) > now:   # Lacrime di Coccodrillo: colpo alleato +10%
        k = int(now * 4) % 3
        for sg in (-1, 1):
            _drop(surface, gx + sg * (r + 5), gy - r + k * 2)


# --- interfaccia ---------------------------------------------------------------------------------------------

def draw_hud(surface, font, p, bx, y0, bh, now):
    """Falsa Innocenza: cuore coi denti, acceso quando è pronta; da Mega i secondi."""
    box = pygame.Rect(bx, y0, bh, bh)
    on = innocent_ready(p, now)
    pygame.draw.rect(surface, (44, 20, 34) if on else (30, 28, 34), box)
    spr = _x2(_heart(on))
    surface.blit(spr, spr.get_rect(center=box.center))
    frame, name, left = PINK[1] if on else (120, 112, 122), "Falsa Innocenza", 0.0
    if not on:
        left = p.maw_innocent_ready_at - now
    mega = getattr(p, "maw_mega_until", -1.0) - now
    if mega > 0.0:
        name = "Mega: %ds" % math.ceil(mega)
        frame = RAINBOW[int(now * 6) % len(RAINBOW)]
    if left > 0.0:
        t = font.render("%d" % math.ceil(left), True, WHITE)
        rr = t.get_rect(bottomright=(box.right - 3, box.bottom - 1))
        surface.blit(font.render("%d" % math.ceil(left), True, OUT), rr.move(1, 1))
        surface.blit(t, rr)
    pygame.draw.rect(surface, frame, box, 2)
    surface.blit(font.render(name, True, frame if mega <= 0.0 else PINK[2]), (bx - 4, y0 - 18))


# --- mirini ------------------------------------------------------------------------------------------------------

AIM_ARMED, AIM_MEGA, AIM_TOSS = 1, 2, 3


def aim_state(p, now) -> int:
    """Cosa cambia nel mirino: Megapietra premuta, forma Mega, Lancio alle Spalle."""
    if getattr(p, "chime_armed", False):
        return AIM_ARMED
    if getattr(p, "maw_toss_until", -1.0) > now:
        return AIM_TOSS
    return AIM_MEGA if getattr(p, "dex", 0) == MEGA_DEX else 0


def _lane(surface, S, ox, oy, nx, ny, rng, w, col):
    ex, ey = ox + nx * rng, oy + ny * rng
    px, py = -ny * w, nx * w
    pygame.draw.polygon(surface, col, [S(ox + px, oy + py), S(ex + px, ey + py),
                                       S(ex - px, ey - py), S(ox - px, oy - py)], 1)


def draw_aim(surface, S, ts, ox, oy, nx, ny, dist, move, state=0) -> bool:
    """Mirino delle mosse della linea. Ritorna False se la forma non è sua."""
    shape, rng = move.shape, move.range
    if not shape.startswith("maw"):
        return False
    c = tuple(int(v) for v in S(ox, oy))
    if shape == "mawjaw":
        if state == AIM_TOSS:                # verso dove lo scaglia
            e = S(ox + nx * 3.0, oy + ny * 3.0)
            pygame.draw.line(surface, GOLD[1], c, e, 2)
            pygame.draw.circle(surface, GOLD[1], (int(e[0]), int(e[1])), int(0.45 * ts), 1)
        else:
            for a in ((-HALF_V, HALF_V) if state == AIM_MEGA else (0.0,)):
                ca, sa = math.cos(a), math.sin(a)
                _lane(surface, S, ox, oy, nx * ca - ny * sa, nx * sa + ny * ca, rng, move.radius, STEEL[3])
    elif shape == "mawclamp" and state == AIM_ARMED:   # Mawilite: la R è la Mega
        pygame.draw.circle(surface, PINK[1], c, int(0.9 * ts), 1)
    elif shape in ("mawtears", "mawclamp"):  # portata e punto: il nemico più vicino
        col = TEAR[2] if shape == "mawtears" else STEEL[3]
        pygame.draw.circle(surface, col, c, int(rng * ts), 1)
        d = min(dist, rng)
        e = S(ox + nx * d, oy + ny * d)
        pygame.draw.circle(surface, WHITE, (int(e[0]), int(e[1])),
                           int(max(0.5, move.radius if shape == "mawtears" else 0.5) * ts), 1)
    else:                                    # Metaltestata; Soccorso: anche la portata verso l'alleato
        dash = float(move.effects.get("dash", rng))
        if shape == "mawhelp":
            pygame.draw.circle(surface, PINK[1], c, int(rng * ts), 1)
        _lane(surface, S, ox, oy, nx, ny, dash, 0.45, DARK[2] if move.type == "Dark" else STEEL[3])
    return True
