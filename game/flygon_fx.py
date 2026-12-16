"""Grafica della linea Trapinch > Vibrava > Flygon: effetti istantanei (handler
registrati in FXSystem._FX_STYLES), forme nuove per FXSystem._draw_shapes
(mandibole, onde dell'Ultrasuono, eruzione, anello di sabbia), cose a terra
disegnate da game/world_fx.py (fosse di sabbia, Geoforza in arrivo, Tempesta di
Sabbia, sabbia di Fossa Trappola, cumulo di chi scava), disegni sulle unità,
HUD della passiva e mirini.

Pixel art: le fosse e il velo della tempesta sono pre-renderizzati UNA volta a
metà risoluzione e ingranditi con pygame.transform.scale (nearest); a ogni
frame solo blit e pochi granelli. Luce da in alto a sinistra: in una buca il
pendio in alto a sinistra è in OMBRA, quello in basso a destra in luce.
"""
from __future__ import annotations

import math
import random

import pygame

import config

from engine.flygon import pit_visible
from .roggen_fx import _h01, _sand_grains

SAND = ((112, 82, 44), (206, 168, 104), (240, 214, 160))     # sabbia: ombra, base, luce
DEEP = (70, 50, 28)                                          # fondo della buca
# fosse: fondo, ombra, pendio, luce, orlo (toni smorzati, la giungla è cupa)
PIT = ((44, 32, 20), (84, 62, 38), (122, 94, 60), (156, 124, 82), (184, 152, 104))
DRAGON = ((34, 92, 44), (110, 196, 90), (214, 250, 170))     # verde di Flygon
JAW = ((96, 48, 36), (236, 144, 96), (255, 214, 176))        # mandibole di Trapinch
DARK = ((34, 26, 44), (92, 70, 120), (196, 176, 230))        # Buio (Morso)
SONIC = ((70, 60, 110), (190, 180, 240), (250, 248, 255))    # Ultrasuono
RED = (232, 72, 56)
WHITE = (255, 255, 255)

PASSIVE_NAMES = {"trappoarena": "Trappoarena", "trappoarena_lev": "Trappoarena",
                 "spiritodeserto": "Spirito del Deserto"}
FLYGON_DEX = (328, 329, 330)


def _al(f, k=2.0):
    return max(0, min(255, int(255 * min(1.0, f * k))))


def _xy(c):
    return (c.x, c.y) if hasattr(c, "x") else (c[0], c[1])


# --- sprite pre-renderizzati ---------------------------------------------------------------

_CACHE: dict = {}


def _pit_sprite(ts: int, r: float, big: bool) -> pygame.Surface:
    """Buca a imbuto vista dall'alto (ellisse 2r x 1.2r), disegnata a metà
    risoluzione e ingrandita x2 (nearest). Ombreggiatura a fasce quantizzate
    (niente rumore): orlo di sabbia smossa, pendio interno in alto a sinistra in
    OMBRA e in basso a destra in LUCE (luce da alto-sinistra), fondo scuro;
    dithering ordinato solo sul confine tra due fasce, qualche sassolino."""
    key = ("pit", ts, round(r, 2), big)
    spr = _CACHE.get(key)
    if spr is not None:
        return spr
    w = max(8, int(r * 2 * ts) // 2)
    h = max(5, int(r * 1.2 * ts) // 2)
    lo = pygame.Surface((w + 2, h + 2), pygame.SRCALPHA)
    cx, cy = (w + 2) / 2, (h + 2) / 2
    rx, ry = w / 2, h / 2
    # tavolozza cupa (giungla): dal fondo all'orlo in luce
    pal = (PIT[0], PIT[1], PIT[2], PIT[3], PIT[4])
    for y in range(h + 2):
        for x in range(w + 2):
            dx, dy = (x + 0.5 - cx) / rx, (y + 0.5 - cy) / ry
            d = math.hypot(dx, dy)
            if d > 1.0:
                continue
            if d > 0.84:   # orlo: in luce verso alto-sinistra (fuori dalla buca)
                lvl = 4 if (dx + dy) < 0.1 else 3
                a = 150 if d > 0.95 else 225
            else:
                # pendio interno: profondità + luce (alto-sinistra in ombra)
                lit = (dx + dy) / max(0.2, d) * 0.5        # -0.7..0.7
                v = 0.35 + d * 0.9 + lit * 0.55 * d       # fondo ~0.35, orlo ~1.3
                if (x + y) % 2:                            # dithering ordinato
                    v += 0.08
                lvl = 0 if v < 0.55 else 1 if v < 0.85 else 2 if v < 1.15 else 3
                a = 240
            lo.set_at((x, y), (*pal[lvl], a))
    # solchi a spirale (il risucchio), un tono più scuro del pendio
    for k in range(3):
        a0 = k * math.tau / 3 + 0.4
        for i in range(18):
            u = i / 17
            an = a0 + u * 2.4
            rr = 0.78 - 0.55 * u
            px, py = cx + math.cos(an) * rx * rr, cy + math.sin(an) * ry * rr
            if 0 <= px < w + 2 and 0 <= py < h + 2:
                c = lo.get_at((int(px), int(py)))
                if c.a:
                    lo.set_at((int(px), int(py)), (max(0, c.r - 26), max(0, c.g - 22), max(0, c.b - 14), c.a))
    # sassolini sull'orlo: luce in alto a sinistra, ombra in basso a destra
    rnd = random.Random(int(r * 100) + (7 if big else 0))
    for i in range(int(5 * r) + 3):
        an = rnd.uniform(0, math.tau)
        px = int(cx + math.cos(an) * rx * 0.9)
        py = int(cy + math.sin(an) * ry * 0.9)
        for ox, oy, c in ((1, 1, PIT[0]), (0, 0, PIT[4])):
            if 0 <= px + ox < w + 2 and 0 <= py + oy < h + 2:
                lo.set_at((px + ox, py + oy), (*c, 255))
    spr = pygame.transform.scale(lo, ((w + 2) * 2, (h + 2) * 2))
    _CACHE[key] = spr
    return spr


def _veil_sprite(ts: int, r: float) -> pygame.Surface:
    """Velo della Tempesta di Sabbia (statico): disco sabbioso a puntini
    (dithering) con bordo più denso. Metà risoluzione, scala x2."""
    key = ("veil", ts, round(r, 2))
    spr = _CACHE.get(key)
    if spr is not None:
        return spr
    R = int(r * ts) // 2
    size = 2 * R + 2
    lo = pygame.Surface((size, size), pygame.SRCALPHA)
    rnd = random.Random(99)
    for y in range(size):
        for x in range(size):
            d = math.hypot(x + 0.5 - size / 2, y + 0.5 - size / 2) / R
            if d > 1.0:
                continue
            edge = max(0.0, (d - 0.8) / 0.2)
            a = int(30 + 50 * edge * edge)
            col = SAND[1]
            n = rnd.random()
            if n < 0.07:                 # granelli chiari sparsi (niente retino regolare)
                col, a = SAND[2], a + 40
            elif n < 0.12:
                col, a = SAND[0], a + 30
            lo.set_at((x, y), (*col, min(255, a)))
    spr = pygame.transform.scale(lo, (size * 2, size * 2))
    _CACHE[key] = spr
    return spr


# --- forme (FXSystem._draw_shapes) ------------------------------------------------------------

SHAPES = ("fgjaw", "fgsonic", "fgerupt", "fgsandring", "fgplume")


def _jaw(overlay, cx, cy, ang, r, gap, al, cols):
    """Due mandibole a falce che si chiudono (luce in alto a sinistra)."""
    for sg in (1, -1):
        pts = []
        for i in range(9):
            u = i / 8
            a = ang + sg * (0.9 - 0.75 * u)
            rr = r * (0.35 + 0.65 * math.sin(u * math.pi * 0.9))
            pts.append((cx + math.cos(a) * rr + math.cos(ang + sg * math.pi / 2) * gap,
                        cy + math.sin(a) * rr * 0.8 + math.sin(ang + sg * math.pi / 2) * gap))
        pygame.draw.lines(overlay, (*cols[0], al), False, [(x + 1, y + 1) for x, y in pts], 5)
        pygame.draw.lines(overlay, (*cols[1], al), False, pts, 3)
        pygame.draw.lines(overlay, (*cols[2], al), False, pts[:4], 1)


def draw_shape(overlay, s, S, ts, f, a):
    kind = s["kind"]
    t = 1.0 - f
    if kind == "fgjaw":
        cx, cy = S(*s["c"])
        cy -= int(0.35 * ts)
        snap = min(1.0, t / 0.18)
        gap = (1.0 - snap) * 0.3 * ts
        al = _al(f, 2.5)
        if snap >= 1.0 and s.get("flash"):
            pygame.draw.circle(overlay, (*s["flash"], al // 2), (int(cx), int(cy)), int(0.32 * ts))
        _jaw(overlay, cx, cy, s.get("ang", 0.0), s.get("r", 0.5) * ts, gap, al, s.get("cols", JAW))
    elif kind == "fgsonic":
        cx, cy = S(*s["o"])
        cy -= int(0.3 * ts)
        ang, half = s.get("ang", 0.0), s.get("half", 0.5)
        rng = s.get("rng", 4.0) * ts
        al = _al(f, 2.0)
        for k in range(4):
            u = ((t * 1.8) + k / 4.0) % 1.0
            r = rng * (0.15 + 0.85 * u)
            aa = int(al * (1.0 - u * 0.85))
            if aa <= 0:
                continue
            pts = [(cx + math.cos(ang - half + 2 * half * i / 10) * r,
                    cy + math.sin(ang - half + 2 * half * i / 10) * r * 0.8) for i in range(11)]
            pygame.draw.lines(overlay, (*SONIC[0], aa), False, pts, 4)
            pygame.draw.lines(overlay, (*SONIC[1], aa), False, pts, 2)
            pygame.draw.lines(overlay, (*SONIC[2], aa), False, pts[3:8], 1)
    elif kind == "fgerupt":
        # Geoforza: crepe a raggiera che si aprono, poi spuntoni di roccia e lava di sabbia.
        cx, cy = S(*s["c"])
        R = s.get("r", 1.0) * ts
        al = _al(f, 2.0)
        u = min(1.0, t / 0.15)
        rnd = random.Random(s.get("seed", 3))
        for i in range(7):
            an = i * math.tau / 7 + rnd.uniform(-0.3, 0.3)
            L = R * (0.6 + 0.4 * rnd.random()) * u
            mx, my = cx + math.cos(an) * L * 0.5, cy + math.sin(an) * L * 0.3 + rnd.uniform(-2, 2)
            ex, ey = cx + math.cos(an) * L, cy + math.sin(an) * L * 0.6
            pygame.draw.lines(overlay, (*DEEP, al), False, [(cx, cy), (mx, my), (ex, ey)], 3)
            pygame.draw.lines(overlay, (255, 190, 90, al), False, [(cx, cy), (mx, my), (ex, ey)], 1)
        if t > 0.08:
            rise = min(1.0, (t - 0.08) / 0.12)
            for i in range(5):
                an = i * math.tau / 5 + 0.4
                bx = cx + math.cos(an) * R * 0.45
                by = cy + math.sin(an) * R * 0.27
                hgt = (0.35 + 0.2 * (i % 2)) * ts * rise
                w = 0.16 * ts
                tip = (bx - w * 0.2, by - hgt)
                # spuntone di terra a due facce: sinistra in luce, destra in ombra
                pygame.draw.polygon(overlay, (*PIT[0], al), [(bx - w + 1, by + 1), (tip[0] + 1, tip[1]),
                                                             (bx + w + 1, by + 1)])
                pygame.draw.polygon(overlay, (*PIT[3], al), [(bx - w, by), tip, (bx - w * 0.1, by)])
                pygame.draw.polygon(overlay, (*PIT[1], al), [(bx - w * 0.1, by), tip, (bx + w, by)])
                pygame.draw.line(overlay, (*PIT[4], al), (bx - w, by), tip, 1)
    elif kind == "fgsandring":
        cx, cy = S(*s["c"])
        r0, r1 = s.get("r0", 0.2), s.get("r1", 1.2)
        r = (r0 + (r1 - r0) * min(1.0, t * s.get("speed", 2.5))) * ts
        al = _al(f, 2.0)
        cols = s.get("cols", SAND)
        rect = pygame.Rect(int(cx - r), int(cy - r * 0.6), int(2 * r), int(1.2 * r))
        if rect.w < 4:
            return
        pygame.draw.ellipse(overlay, (*cols[0], al), rect.inflate(4, 4), 4)
        pygame.draw.ellipse(overlay, (*cols[1], al), rect, 2)
        pygame.draw.arc(overlay, (*cols[2], al), rect, math.pi * 0.55, math.pi * 1.05, 1)
    elif kind == "fgplume":
        # Pennacchio di sabbia che sale (uscita da sotto terra, atterraggio).
        cx, cy = S(*s["c"])
        al = _al(f, 1.6)
        H = s.get("h", 1.0) * ts * min(1.0, t / 0.25)
        for i in range(6):
            k = i / 5
            rr = (0.18 + 0.25 * k) * ts * (0.6 + 0.4 * t)
            yy = cy - H * k
            pygame.draw.circle(overlay, (*SAND[0], al // 2), (int(cx + 2), int(yy + 2)), int(rr))
            pygame.draw.circle(overlay, (*SAND[1], al // 2), (int(cx), int(yy)), int(rr))
            pygame.draw.circle(overlay, (*SAND[2], al // 3), (int(cx - rr * 0.3), int(yy - rr * 0.3)),
                               max(1, int(rr * 0.4)))


# --- handler degli eventi (FXSystem._FX_STYLES) ----------------------------------------

def _sh(fx, **kw):
    kw.setdefault("col", WHITE)
    fx._shape(**kw)


def _grains(fx, c, n, speed=2.0, life=(0.25, 0.5), up=0.5, cols=None):
    cols = cols or (SAND[1], SAND[2], SAND[0])
    for _ in range(n):
        an = random.uniform(0, math.tau)
        v = random.uniform(0.4, 1.0) * speed
        fx._add(c[0], c[1], math.cos(an) * v, math.sin(an) * v * 0.5 - up,
                random.uniform(*life), random.choice(cols), 1)


def _ab(e):
    a, b = e.get("a"), e.get("b")
    if a is None or b is None:
        return None
    return a, b


def fx_trapbite(fx, e, col):
    """Attacco base di Trapinch: grandi mandibole che si chiudono."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    _sh(fx, kind="fgjaw", c=b, ang=ang + math.pi, r=0.42, cols=JAW, life=0.26)
    _grains(fx, (b[0], b[1] - 0.3), 3, speed=1.0, life=(0.15, 0.3))


def fx_flygonclaw(fx, e, col):
    """Attacco base di Vibrava/Flygon: artigliata verde con polvere."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    _sh(fx, kind="claw3", c=(b[0], b[1] - 0.35), r=0.34, half=0.7, ang=ang + math.pi / 2,
        cols=DRAGON, col=DRAGON[1], life=0.24)
    _grains(fx, (b[0], b[1] - 0.3), 3, speed=1.2, life=(0.12, 0.25), cols=(DRAGON[1], SAND[2]))


def fx_flygonbite(fx, e, col, crunch=False):
    """Morso / Sgranocchio: mandibole scure; contro chi è in una fossa (bonus)
    lampo rosso e stelline di stordimento."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    pit = bool(e.get("pit"))
    _sh(fx, kind="fgjaw", c=b, ang=ang + math.pi, r=0.55 if pit else 0.46, cols=DARK,
        flash=RED if pit else (DARK[2] if crunch else None), life=0.32)
    if not e.get("hit"):
        return
    top = (b[0], b[1] - 0.4)
    _sh(fx, kind="impactstar", c=top, r=0.45 if pit else 0.32, n=7 if pit else 5,
        rot=random.uniform(0, 1), cols=DARK if not pit else ((90, 20, 20), RED, WHITE),
        col=DARK[1], life=0.24, wait=0.1)
    if crunch:   # schegge della Difesa che si incrina
        for _ in range(6):
            fx._add(top[0], top[1], random.uniform(-1.6, 1.6), random.uniform(-1.6, -0.2),
                    random.uniform(0.25, 0.4), random.choice((DARK[2], (200, 200, 210))), 1)
    if pit:
        _grains(fx, (b[0], b[1]), 8, speed=1.6, up=0.8)


def fx_flygoncrunch(fx, e, col):
    fx_flygonbite(fx, e, col, crunch=True)


def fx_flygonsonic(fx, e, col):
    o, d = e.get("o"), e.get("dir")
    if o is None or d is None:
        return
    _sh(fx, kind="fgsonic", o=o, ang=math.atan2(d[1], d[0]), half=math.radians(e.get("angle", 50)),
        rng=e.get("range", 4.0), life=0.6)
    _sh(fx, kind="fgsandring", c=o, r0=0.3, r1=0.8, cols=SONIC, life=0.25)


def fx_flygonpit(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    _sh(fx, kind="fgsandring", c=c, r0=e.get("radius", 1.0) * 1.4, r1=e.get("radius", 1.0) * 0.6,
        life=0.4, speed=2.2)
    _grains(fx, c, 10, speed=1.4, up=0.2)


def fx_flygonpittrig(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    r = e.get("radius", 1.0)
    _sh(fx, kind="fgsandring", c=c, r0=r * 1.2, r1=r * 0.3, life=0.5, speed=2.0)
    _sh(fx, kind="fgsandring", c=c, r0=r * 0.9, r1=0.2, life=0.45, speed=2.4, wait=0.08)
    _grains(fx, c, 14, speed=2.2, up=0.6)


def fx_flygonpitgone(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    _grains(fx, c, 8, speed=1.0, up=0.3, life=(0.3, 0.6))


def fx_flygonquake(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    r = e.get("radius", 1.0)
    _sh(fx, kind="fgerupt", c=c, r=r, seed=int(c[0] * 7 + c[1] * 13), life=0.55)
    _sh(fx, kind="fgplume", c=c, h=1.3, life=0.55, wait=0.06)
    _grains(fx, c, 16, speed=2.6, up=1.6, life=(0.3, 0.6))


def fx_flygondigin(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    _sh(fx, kind="fgsandring", c=c, r0=0.2, r1=0.9, life=0.35)
    _grains(fx, c, 10, speed=1.6, up=1.0)


def fx_flygondigout(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    r = e.get("radius", 1.3)
    _sh(fx, kind="fgplume", c=c, h=1.4, life=0.5)
    _sh(fx, kind="fgsandring", c=c, r0=0.3, r1=r, life=0.4)
    _grains(fx, c, 18, speed=2.6, up=1.8, life=(0.3, 0.6))


def fx_flygonwing(fx, e, col):
    """Decollo di Battito d'Ali: soffio d'aria a terra."""
    c = e.get("c")
    if c is None:
        return
    _sh(fx, kind="fgsandring", c=c, r0=0.3, r1=1.1, cols=DRAGON, life=0.3)
    _grains(fx, c, 10, speed=2.4, up=0.2)


def fx_flygonwingland(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    r = e.get("radius", 1.3)
    _sh(fx, kind="fgsandring", c=c, r0=0.3, r1=r, cols=DRAGON, life=0.4)
    _sh(fx, kind="claw3", c=(c[0], c[1] - 0.3), r=0.7, half=1.0, ang=-math.pi / 2,
        cols=DRAGON, col=DRAGON[1], life=0.28)
    _grains(fx, c, 12, speed=2.2, up=0.8)


def fx_flygonstorm(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    _sh(fx, kind="fgsandring", c=c, r0=0.5, r1=e.get("radius", 6.0), life=0.6, speed=1.8)
    _grains(fx, c, 24, speed=4.0, up=0.6, life=(0.4, 0.8))


def fx_flygontomb(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    r = e.get("radius", 4.0)
    _sh(fx, kind="fgsandring", c=c, r0=r * 1.2, r1=r * 0.5, life=0.6, speed=1.6)
    _sh(fx, kind="fgplume", c=c, h=1.6, life=0.6)
    _grains(fx, c, 30, speed=3.5, up=1.0, life=(0.4, 0.7))


def fx_flygonambush(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    _sh(fx, kind="impactstar", c=(c[0], c[1] - 0.4), r=0.55, n=8, rot=random.uniform(0, 1),
        cols=DRAGON, col=DRAGON[1], life=0.3)
    _sh(fx, kind="fgsandring", c=c, r0=1.0, r1=0.2, cols=DRAGON, life=0.3)


STYLES = {
    "trapbite": fx_trapbite, "flygonclaw": fx_flygonclaw, "flygonbite": fx_flygonbite,
    "flygoncrunch": fx_flygoncrunch, "flygonsonic": fx_flygonsonic, "flygonpit": fx_flygonpit,
    "flygonpittrig": fx_flygonpittrig, "flygonpitgone": fx_flygonpitgone,
    "flygonquake": fx_flygonquake, "flygondig": fx_flygondigin, "flygondigin": fx_flygondigin,
    "flygondigout": fx_flygondigout, "flygonwing": fx_flygonwing,
    "flygonwingland": fx_flygonwingland, "flygonstorm": fx_flygonstorm,
    "flygontomb": fx_flygontomb, "flygonambush": fx_flygonambush,
}


# --- cose a terra (game/world_fx.py) ----------------------------------------------------------

def _clipped_pit(ts, pit, grid):
    """Sprite della fossa senza i tile non camminabili (una fossa grande non
    deve coprire il fronte dei muri). In cache per posizione/raggio/griglia."""
    x, y = _xy(pit["c"])
    r = float(pit.get("r", 1.0))
    big = bool(pit.get("big"))
    img = _pit_sprite(ts, r, big)
    if grid is None:
        return img
    key = ("clip", ts, round(x, 2), round(y, 2), round(r, 2), big, getattr(grid, "_ver", None))
    spr = _CACHE.get(key)
    if spr is not None:
        return spr
    out = img.copy()
    w, h = out.get_size()
    ox, oy = x * ts - w / 2, y * ts - h / 2   # angolo dello sprite in pixel del mondo
    for ty in range(int(oy // ts), int((oy + h) // ts) + 1):
        for tx in range(int(ox // ts), int((ox + w) // ts) + 1):
            if grid.is_walkable(tx, ty):
                continue
            out.fill((0, 0, 0, 0), pygame.Rect(int(tx * ts - ox), int(ty * ts - oy), ts, ts))
    if len(_CACHE) > 400:   # le fosse cambiano: non far crescere la cache all'infinito
        for k in [k for k in _CACHE if k[0] == "clip"]:
            del _CACHE[k]
    _CACHE[key] = out
    return out


def draw_pit(surface, camera, pit, now, team, grid=None):
    """Fossa di sabbia. Nemica e non attiva: sabbia smossa poco evidente. Propria
    nascosta in un cespuglio: più trasparente, con l'orlo tratteggiato. Attiva:
    vortice che gira e granelli risucchiati verso il centro."""
    ts = config.TILE_SIZE
    x, y = _xy(pit["c"])
    sx, sy = camera.world_to_screen(x * ts, y * ts)
    r = float(pit.get("r", 1.0))
    W, H = surface.get_size()
    if sx + r * ts < 0 or sx - r * ts > W or sy + r * ts < 0 or sy - r * ts > H:
        return
    big = bool(pit.get("big"))
    born = pit.get("born", now)
    active = pit.get("active_until", -1.0) >= now
    armed = now >= pit.get("armed_at", now)
    own = pit.get("team") == team
    fade = min(1.0, (now - born) / 0.35)
    if active and big:
        fade = min(fade, max(0.0, pit["active_until"] - now) / 0.4 + 0.0)
    img = _clipped_pit(ts, pit, grid)
    alpha = 255
    if not active:
        if not own:
            alpha = 150                  # sabbia smossa: si nota ma non salta all'occhio
        elif pit.get("hid"):
            alpha = 120                  # nascosta nel cespuglio (solo noi la vediamo)
        if not armed:
            alpha = int(alpha * 0.6)
    alpha = int(alpha * fade)
    if alpha <= 0:
        return
    img = img.copy() if alpha < 255 else img
    if alpha < 255:
        img.set_alpha(alpha)
    surface.blit(img, img.get_rect(center=(int(sx), int(sy))))
    rx, ry = r * ts, r * ts * 0.6
    if own and not active and not armed:
        # si sta armando: orlo che si chiude come un orologio
        u = (now - born) / max(0.05, pit.get("armed_at", now) - born)
        rect = pygame.Rect(int(sx - rx), int(sy - ry), int(2 * rx), int(2 * ry))
        pygame.draw.arc(surface, SAND[2], rect, math.pi / 2, math.pi / 2 + math.tau * u, 1)
    if own and pit.get("hid") and not active:
        # tratteggio sull'orlo: "solo la tua squadra la vede"
        for i in range(0, 16, 2):
            a0 = i * math.tau / 16 + now * 0.3
            p0 = (sx + math.cos(a0) * rx, sy + math.sin(a0) * ry)
            p1 = (sx + math.cos(a0 + 0.25) * rx, sy + math.sin(a0 + 0.25) * ry)
            pygame.draw.line(surface, (190, 245, 120), p0, p1, 1)
    if active:
        # vortice: tre bracci a spirale che girano verso il centro
        for k in range(3):
            pts = []
            for i in range(10):
                u = i / 9
                an = now * 4.0 + k * math.tau / 3 + u * 2.6
                rr = (1.0 - u) * 0.95
                pts.append((sx + math.cos(an) * rx * rr, sy + math.sin(an) * ry * rr))
            pygame.draw.lines(surface, SAND[0], False, [(px + 1, py + 1) for px, py in pts], 2)
            pygame.draw.lines(surface, SAND[2], False, pts, 1)
        seed = int(pit.get("seed", 0))
        for i in range(int(10 * r)):
            ph = (now * 0.9 + _h01(i, seed)) % 1.0
            an = _h01(i, seed + 1) * math.tau + now * 2.0
            rr = 1.0 - ph
            gx = sx + math.cos(an) * rx * rr
            gy = sy + math.sin(an) * ry * rr
            surface.fill(SAND[2] if i % 3 else SAND[1], pygame.Rect(int(gx), int(gy), 2, 2))


def draw_quake(surface, camera, q, now):
    """Geoforza in arrivo: cerchio d'avviso che si riempie e crepe che pulsano."""
    ts = config.TILE_SIZE
    x, y = _xy(q["c"])
    sx, sy = camera.world_to_screen(x * ts, y * ts)
    r = float(q.get("r", 1.0)) * ts
    start, at = q.get("start", now), q.get("at", now + 0.5)
    u = max(0.0, min(1.0, (now - start) / max(0.05, at - start)))
    rect = pygame.Rect(0, 0, int(2 * r), int(1.2 * r))
    rect.center = (int(sx), int(sy))
    s = pygame.Surface(rect.size, pygame.SRCALPHA)
    pygame.draw.ellipse(s, (*SAND[0], int(40 + 60 * u)), s.get_rect())
    inner = s.get_rect().inflate(-int(rect.w * (1 - u)), -int(rect.h * (1 - u)))
    if inner.w > 2 and inner.h > 2:
        pygame.draw.ellipse(s, (255, 170, 80, int(70 + 60 * u)), inner)
    surface.blit(s, rect)
    pygame.draw.ellipse(surface, (255, 190, 100), rect, 1)
    for i in range(5):   # crepe
        an = i * math.tau / 5 + 0.3
        L = r * 0.8 * u
        pygame.draw.line(surface, DEEP, (sx, sy), (sx + math.cos(an) * L, sy + math.sin(an) * L * 0.6), 2)


def draw_storm(surface, camera, st, now):
    """Tempesta di Sabbia di Flygon: velo statico pre-renderizzato + raffiche e
    granelli che turbinano (pochi, a ogni frame)."""
    ts = config.TILE_SIZE
    x, y = _xy(st["c"])
    sx, sy = camera.world_to_screen(x * ts, y * ts)
    R = float(st.get("r", 6.0))
    r = R * ts
    W, H = surface.get_size()
    if sx + r < 0 or sx - r > W or sy + r < 0 or sy - r > H:
        return
    start, end = st.get("start", now), st.get("end", now + 7.0)
    fade = min(1.0, (now - start) / 0.5, max(0.0, end - now) / 0.6)
    if fade <= 0:
        return
    veil = _veil_sprite(ts, R)
    if fade < 1.0:
        veil = veil.copy()
        veil.set_alpha(int(255 * fade))
    surface.blit(veil, veil.get_rect(center=(int(sx), int(sy))))
    al = int(150 * fade)
    for k in range(14):   # raffiche ad arco
        rr = r * (0.3 + 0.7 * _h01(k, 17))
        a0 = _h01(k, 18) * math.tau + now * (1.8 + _h01(k, 19))
        pts = [(sx + math.cos(a0 + j * 0.1) * rr, sy + math.sin(a0 + j * 0.1) * rr) for j in range(6)]
        pygame.draw.lines(surface, (240, 220, 170) if al > 100 else SAND[1], False, pts, 1)
    for rad, ang, w, col, sz in _sand_grains(int(R * R * 6)):
        a = ang + now * w * 1.4
        gx = sx + math.cos(a) * rad * r
        gy = sy + math.sin(a) * rad * r
        surface.fill(col, pygame.Rect(int(gx), int(gy), sz, sz))


def draw_sand(surface, camera, sd, now):
    """Sabbia di Fossa Trappola (Flygon): chiazza sabbiosa che sbiadisce."""
    ts = config.TILE_SIZE
    x, y = _xy(sd["c"])
    sx, sy = camera.world_to_screen(x * ts, y * ts)
    r = float(sd.get("r", 1.3))
    fade = min(1.0, max(0.0, sd.get("end", now + 1) - now) / 0.5)
    img = _pit_sprite(ts, r * 0.8, False)
    img = img.copy()
    img.set_alpha(int(110 * fade))
    surface.blit(img, img.get_rect(center=(int(sx), int(sy))))
    for i in range(6):
        ph = (now * 1.5 + i / 6) % 1.0
        an = i * 1.1 + now
        surface.fill(SAND[2], pygame.Rect(int(sx + math.cos(an) * r * ts * 0.6),
                                          int(sy + math.sin(an) * r * ts * 0.35 - ph * 6), 2, 2))


def draw_dig_mound(surface, u, gx, gy, now, ts):
    """Chi è sotto terra (Fossa): cumulo di zolle scure che tremano al posto
    dello sprite (luce in alto a sinistra, ombra in basso a destra)."""
    r = max(4, int(getattr(u, "radius", 0.4) * ts))
    sh = pygame.Rect(gx - r + 2, gy - r // 2 + 1, 2 * r + 2, r)
    pygame.draw.ellipse(surface, (22, 18, 12), sh)   # ombra a terra
    jit = int(now * 14) % 2   # tremolio di 1 px
    for k, (ox, oy, rw, rh) in enumerate(((-0.45, 0.0, 0.75, 0.55), (0.35, 0.05, 0.7, 0.5),
                                          (-0.05, -0.25, 0.8, 0.6))):
        cx = gx + int(ox * r) + (jit if k == 2 else 0)
        cy = gy + int(oy * r) - 2
        w, h = max(3, int(rw * r * 1.3)), max(2, int(rh * r))
        body = pygame.Rect(cx - w // 2, cy - h // 2, w, h)
        pygame.draw.ellipse(surface, PIT[0], body.inflate(2, 2))
        pygame.draw.ellipse(surface, PIT[1], body)
        pygame.draw.ellipse(surface, PIT[2], pygame.Rect(body.x + 1, body.y, w * 2 // 3, h * 2 // 3))
        surface.fill(PIT[4], pygame.Rect(body.x + 2, body.y + 1, max(1, w // 4), 1))
    for i in range(3):   # sassolini che saltano
        ph = (now * 3.0 + i / 3) % 1.0
        x = gx + int((i - 1) * r * 0.7)
        y = gy - r // 2 - int(math.sin(ph * math.pi) * 6) - 3
        surface.fill(PIT[3] if i % 2 else PIT[2], pygame.Rect(x, y, 2, 2))


def draw_ground(surface, camera, m, now, team, tile_seen, box, grid=None):
    """Strato a terra (dal renderer, prima delle unità): fosse visibili alla
    squadra (stessa regola dell'host, net/visual.py) e sabbia di Fossa Trappola."""
    x0, y0, x1, y1 = box

    def inside(c):
        x, y = _xy(c)
        return x0 <= x <= x1 and y0 <= y <= y1

    def seen(c):
        return tile_seen(_P(c))

    for pit in getattr(m, "sand_pits", ()):
        if inside(pit["c"]) and pit_visible(pit, team, seen):
            draw_pit(surface, camera, pit, now, team, grid)
    for sd in getattr(m, "flygon_sands", ()):
        if inside(sd["c"]):
            draw_sand(surface, camera, sd, now)


class _P:
    """Adattatore: le funzioni di visibilità vogliono un oggetto con .x/.y."""
    __slots__ = ("x", "y")

    def __init__(self, c):
        self.x, self.y = _xy(c)


# --- disegni sulle unità ---------------------------------------------------------------------

def draw_unit_overlay(surface, u, gx, gy, now, ts):
    """Nel risucchio di una fossa: granelli che girano attorno ai piedi. Flygon
    con il colpo a sorpresa pronto (+40%): scintille verdi."""
    r = int(getattr(u, "radius", 0.5) * ts)
    if getattr(u, "flygon_pitted_until", -1.0) > now:
        for i in range(8):
            an = now * 6.0 + i * math.tau / 8
            x = gx + math.cos(an) * (r + 3)
            y = gy + math.sin(an) * (r + 3) * 0.4
            surface.fill(SAND[2] if i % 2 else SAND[1], pygame.Rect(int(x), int(y), 2, 2))
    if getattr(u, "flygon_ambush", False):
        ph = (now * 2.5) % 1.0
        for k in range(2):
            y = gy - r * 2 - int(((ph + k * 0.5) % 1.0) * 10)
            x = gx + (r // 2 if k else -r // 2)
            surface.fill(DRAGON[2], pygame.Rect(x, y, 2, 2))
            surface.fill(DRAGON[1], pygame.Rect(x + 1, y + 2, 1, 2))


# --- HUD della passiva -----------------------------------------------------------------------

def draw_hud(surface, font, p, bx, y0, bh, now):
    pid = getattr(p, "passive_id", "")
    box = pygame.Rect(bx, y0, bh, bh)
    pygame.draw.rect(surface, (30, 24, 18), box)
    img = _pit_sprite(config.TILE_SIZE, 0.5, False)
    surface.blit(img, img.get_rect(center=box.center))
    if pid == "spiritodeserto":
        hidden = getattr(p, "desert_hide", None) is not None
        amb = getattr(p, "flygon_ambush", False)
        frame = DRAGON[1] if hidden else SAND[1]
        label = "Nascosto" + (" +40%" if amb else "") if hidden else PASSIVE_NAMES[pid]
        if hidden:   # occhio chiuso
            cx, cy = box.center
            pygame.draw.line(surface, DRAGON[2], (cx - 6, cy - 6), (cx + 6, cy - 6), 2)
    else:
        frame = SAND[2]
        label = PASSIVE_NAMES.get(pid, "")
    pygame.draw.rect(surface, frame, box, 2)
    surface.blit(font.render(label, True, frame), (bx - 4, y0 - 18))


# --- mirini ----------------------------------------------------------------------------------

def _cone_pts(S, o, d, rng, half, n=12):
    base = math.atan2(d[1], d[0])
    pts = [S(o[0], o[1])]
    for i in range(n + 1):
        an = base - half + 2 * half * i / n
        pts.append(S(o[0] + math.cos(an) * rng, o[1] + math.sin(an) * rng))
    return pts


def _ell(surface, col, S, ts, x, y, r, w=1):
    cx, cy = S(x, y)
    rect = pygame.Rect(0, 0, int(2 * r * ts), int(1.2 * r * ts))
    rect.center = (int(cx), int(cy))
    if rect.w > 2 and rect.h > 2:
        pygame.draw.ellipse(surface, col, rect, w)


def draw_aim(surface, S, ts, ox, oy, nx, ny, dist, move) -> bool:
    """Mirino delle mosse della linea. Ritorna False se la forma non è sua."""
    shape = move.shape
    rng = move.range
    if shape in ("flygonbite", "flygonsonic"):
        col = SONIC[2] if shape == "flygonsonic" else DARK[2]
        pygame.draw.lines(surface, col, True,
                          _cone_pts(S, (ox, oy), (nx, ny), rng, math.radians(move.angle)), 1)
        return True
    if shape in ("flygonpit", "flygonquake", "flygonstorm", "flygontomb", "flygondig", "flygonwing"):
        cx, cy = S(ox, oy)
        pygame.draw.circle(surface, (120, 100, 70), (int(cx), int(cy)), int(rng * ts), 1)
        d = min(dist, rng)
        tx, ty = ox + nx * d, oy + ny * d
        if shape in ("flygondig", "flygonwing"):
            col = DRAGON[2] if shape == "flygonwing" else SAND[2]
            steps = 12
            for i in range(0, steps, 2):   # tratteggio (sotto terra / in volo)
                a = S(ox + nx * d * i / steps, oy + ny * d * i / steps)
                b = S(ox + nx * d * (i + 1) / steps, oy + ny * d * (i + 1) / steps)
                pygame.draw.line(surface, col, a, b, 1)
        col = {"flygonquake": (255, 190, 100), "flygonstorm": SAND[2],
               "flygontomb": SAND[1]}.get(shape, SAND[2])
        _ell(surface, col, S, ts, tx, ty, move.radius, 2 if shape in ("flygonstorm", "flygontomb") else 1)
        return True
    return False
