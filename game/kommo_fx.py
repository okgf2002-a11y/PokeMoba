"""Grafica della linea Jangmo-o > Hakamo-o > Kommo-o: effetti istantanei
(handler registrati in FXSystem._FX_STYLES), forme nuove per
FXSystem._draw_shapes (onda di scaglie, anello), disegni sulle unità (icona del
Codice del Guerriero, aura di Anima Rimbombante, frecce della Difesa), muri
dell'Arena del Guerriero (ordinati in profondità con le unità dal renderer),
laccio di Sfida (game/world_fx.py), HUD della passiva e mirini.

Pixel art: tratti pieni a 2-3 strati (contorno scuro, colore, luce), niente
smoothscale; luce da in alto a sinistra, ombre in basso a destra.
"""
from __future__ import annotations

import math
import random

import pygame

import config

from .incin_fx import draw_arrow

SCALE = ((92, 64, 18), (222, 176, 60), (255, 238, 160))      # scaglie d'oro di Kommo-o
STEEL = ((40, 44, 56), (140, 148, 166), (226, 232, 242))     # corazza grigia
DRAGON = ((40, 22, 96), (110, 84, 236), (214, 206, 255))     # Drago
FIGHT = ((96, 20, 24), (214, 60, 52), (255, 178, 150))       # Lotta
HEAL = ((30, 80, 40), (90, 210, 110), (200, 255, 200))       # Assorbipugno
WHITE = (255, 255, 255)
OUT = (16, 12, 18)

KOMMO_DEX = (782, 783, 784)
PASSIVE_NAMES = {"codiceguerriero": "Codice del Guerriero"}
ST_DUEL, ST_CROWD, ST_ALONE = 1, 2, 4


def _al(f, k=2.0):
    return max(0, min(255, int(255 * min(1.0, f * k))))


def is_kommo(u) -> bool:
    return (getattr(u, "passive_id", "") in PASSIVE_NAMES
            or getattr(u, "dex", 0) in KOMMO_DEX)


def _scale_plate(surface, x, y, s, cols, alpha=255):
    """Scaglia a rombo (luce in alto a sinistra)."""
    s = max(2, int(s))
    pts = [(x, y - s), (x + s * 0.7, y), (x, y + s), (x - s * 0.7, y)]
    if alpha >= 255:
        pygame.draw.polygon(surface, cols[0], [(px + (1 if px > x else -1 if px < x else 0),
                                                py + (1 if py > y else -1 if py < y else 0))
                                               for px, py in pts])
        pygame.draw.polygon(surface, cols[1], pts)
        pygame.draw.line(surface, cols[2], pts[3], pts[0], 1)
    else:
        pygame.draw.polygon(surface, (*cols[1], alpha), pts)
        pygame.draw.line(surface, (*cols[2], alpha), pts[3], pts[0], 1)


# --- icone del Codice del Guerriero -----------------------------------------------------

def _icon_duel(surface, cx, cy, k=1):
    """Due spade incrociate (Duello)."""
    for sg in (1, -1):
        a = (cx - 4 * k * sg, cy + 4 * k)
        b = (cx + 4 * k * sg, cy - 4 * k)
        pygame.draw.line(surface, OUT, a, b, 3 * k)
        pygame.draw.line(surface, STEEL[2], a, b, k)
        hx, hy = cx - 2 * k * sg, cy + 2 * k   # elsa d'oro, perpendicolare alla lama
        pygame.draw.line(surface, SCALE[1], (hx - k * 2, hy - k * 2 * sg),
                         (hx + k * 2, hy + k * 2 * sg), k)
    pygame.draw.rect(surface, FIGHT[1], (cx - k, cy - k, 2 * k, 2 * k))


def _icon_crowd(surface, cx, cy, k=1):
    """Freccia doppia di corsa (in inferiorità: più veloce)."""
    for dx in (-3 * k, 1 * k):
        pts = [(cx + dx, cy - 3 * k), (cx + dx + 3 * k, cy), (cx + dx, cy + 3 * k)]
        pygame.draw.lines(surface, OUT, False, pts, 3 * k)
        pygame.draw.lines(surface, (150, 210, 255), False, pts, k)


def _icon_alone(surface, cx, cy, k=1):
    """Torretta (da solo: +danno a torri e minion)."""
    body = pygame.Rect(cx - 3 * k, cy - 2 * k, 6 * k, 6 * k)
    pygame.draw.rect(surface, OUT, body.inflate(2, 2))
    pygame.draw.rect(surface, SCALE[1], body)
    for i in range(3):   # merli
        m = pygame.Rect(cx - 3 * k + i * 2 * k + (k if i == 2 else 0), cy - 4 * k, k, 2 * k)
        pygame.draw.rect(surface, OUT, m.inflate(2, 0))
        pygame.draw.rect(surface, SCALE[2], m)
    pygame.draw.line(surface, SCALE[2], body.topleft, (body.left, body.bottom - 1), 1)
    pygame.draw.rect(surface, SCALE[0], (cx - k, cy + k, 2 * k, 3 * k))


ICONS = ((ST_DUEL, _icon_duel), (ST_CROWD, _icon_crowd), (ST_ALONE, _icon_alone))


def draw_state_icons(surface, state, x, y, k=1, gap=10):
    """Icone degli stati attivi in fila da (x, y); ritorna quante ne ha disegnate."""
    n = 0
    for bit, fn in ICONS:
        if state & bit:
            fn(surface, x + n * gap * k, y, k)
            n += 1
    return n


# --- forme disegnate da FXSystem._draw_shapes ------------------------------------------

SHAPES = ("kommowave", "kommoring")


def draw_shape(overlay, s, S, ts, f, a):
    kind = s["kind"]
    t = 1.0 - f
    if kind == "kommowave":
        # Scaglie Risonanti: tre archi d'onda sonora fatti di scaglie che escono nel cono.
        cx, cy = S(*s["o"])
        cy -= int(0.3 * ts)
        ang = s.get("ang", 0.0)
        half = s.get("half", 0.7)
        rng = s.get("rng", 3.0) * ts
        al = _al(f, 2.0)
        cols = s.get("cols", SCALE)
        for k in range(3):
            u = ((t * 1.5) + k / 3.0) % 1.0
            r = rng * (0.2 + 0.8 * u)
            aa = int(al * (1.0 - u * 0.8))
            if aa <= 0:
                continue
            pts = [(cx + math.cos(ang - half + 2 * half * i / 12) * r,
                    cy + math.sin(ang - half + 2 * half * i / 12) * r * 0.8) for i in range(13)]
            pygame.draw.lines(overlay, (*cols[0], aa), False, pts, 5)
            pygame.draw.lines(overlay, (*cols[1], aa), False, pts, 2)
            for i in range(1, 12, 2):   # scaglie sull'onda
                _scale_plate(overlay, pts[i][0], pts[i][1], 3 + 2 * (1 - u), cols, aa)
    elif kind == "kommoring":
        cx, cy = S(*s["c"])
        r0, r1 = s.get("r0", 0.2), s.get("r1", 1.5)
        r = (r0 + (r1 - r0) * min(1.0, t * s.get("speed", 2.5))) * ts
        al = _al(f, 2.0)
        cols = s.get("cols", SCALE)
        rect = pygame.Rect(int(cx - r), int(cy - r * 0.6), int(2 * r), int(1.2 * r))
        if rect.w < 4:
            return
        pygame.draw.ellipse(overlay, (*cols[0], al), rect.inflate(4, 4), 4)
        pygame.draw.ellipse(overlay, (*cols[1], al), rect, 2)
        pygame.draw.arc(overlay, (*cols[2], al), rect, math.pi * 0.55, math.pi * 1.05, 1)
        n = int(s.get("n", 0))
        for i in range(n):   # scaglie sul bordo che ruotano
            an = s.get("rot", 0.0) + t * 2.5 + i * math.tau / n
            _scale_plate(overlay, cx + math.cos(an) * r, cy + math.sin(an) * r * 0.6, 4, cols, al)


# --- handler degli eventi (FXSystem._FX_STYLES) ----------------------------------------

def _sh(fx, **kw):
    kw.setdefault("col", WHITE)
    fx._shape(**kw)


def _bits(fx, c, n, cols, speed=2.0, life=(0.2, 0.4), size=1, up=0.0):
    for _ in range(n):
        an = random.uniform(0, math.tau)
        v = random.uniform(0.4, 1.0) * speed
        fx._add(c[0], c[1], math.cos(an) * v, math.sin(an) * v * 0.5 - up,
                random.uniform(*life), random.choice(cols), size)


def _ab(e):
    a, b = e.get("a"), e.get("b")
    if a is None or b is None:
        return None
    return a, b


def fx_kommoclaw(fx, e, col):
    """Dragartigli (cono) e attacco base di Jangmo-o/Hakamo-o (graffi d'oro)."""
    o, d = e.get("o"), e.get("dir")
    if o is not None and d is not None:
        rng = e.get("range", 2.0)
        ang = math.atan2(d[1], d[0])
        c = (o[0] + d[0] * rng * 0.5, o[1] + d[1] * rng * 0.5 - 0.3)
        _sh(fx, kind="claw3", c=c, r=0.85, half=math.radians(e.get("angle", 60)) * 0.9,
            ang=ang, cols=DRAGON, col=DRAGON[1], life=0.3)
        _sh(fx, kind="claw3", c=(c[0] + d[0] * 0.15, c[1] + d[1] * 0.15), r=0.6, half=0.5,
            ang=ang, cols=SCALE, col=SCALE[1], life=0.22, wait=0.05)
        if e.get("n", 0):
            _sh(fx, kind="impactstar", c=c, r=0.4, n=6, rot=random.uniform(0, 1), cols=DRAGON,
                col=DRAGON[1], life=0.18, wait=0.1)
        _bits(fx, c, 6, (SCALE[1], SCALE[2], DRAGON[2]), speed=1.6, life=(0.15, 0.3))
        return
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    _sh(fx, kind="claw3", c=(b[0], b[1] - 0.35), r=0.32, half=0.7, ang=ang + math.pi / 2,
        cols=SCALE, life=0.24)
    _bits(fx, (b[0], b[1] - 0.4), 3, (SCALE[1], SCALE[2]), speed=1.2, life=(0.1, 0.25))


def fx_kommopunch(fx, e, col):
    """Attacco base di Kommo-o: pugno corazzato con scaglie che saltano."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    _sh(fx, kind="scyfist", a=a, b=b, sz=0.18, cols=STEEL, col=STEEL[1], life=0.3)
    top = (b[0], b[1] - 0.35)
    _sh(fx, kind="impactstar", c=top, r=0.3, n=6, rot=random.uniform(0, 1), cols=SCALE,
        col=SCALE[1], life=0.2, wait=0.08)
    _bits(fx, top, 4, (SCALE[1], SCALE[2]), speed=1.5, life=(0.1, 0.25))


def fx_kommouppercut(fx, e, col):
    """Stramontante: pugno che sale con la scia rossa; abbattere chi vola = anello."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    _sh(fx, kind="scyfist", a=a, b=b, sz=0.2, cols=FIGHT, col=FIGHT[1], life=0.28)
    if e.get("hit"):
        _sh(fx, kind="incinstreak", a=(b[0], b[1] + 0.2), b=(b[0], b[1] - 1.6), lift=0.3,
            cols=FIGHT, col=FIGHT[1], life=0.35, wait=0.06)
        _sh(fx, kind="impactstar", c=(b[0], b[1] - 0.5), r=0.45, n=7, rot=random.uniform(0, 1),
            cols=FIGHT, col=FIGHT[1], life=0.25, wait=0.06)
        _bits(fx, (b[0], b[1] - 0.6), 8, (FIGHT[1], FIGHT[2], WHITE), speed=2.0,
              life=(0.2, 0.4), up=1.5)
    if e.get("air"):
        _sh(fx, kind="kommoring", c=(b[0], b[1] - 1.0), r0=1.4, r1=0.3, cols=FIGHT,
            col=FIGHT[1], life=0.4)


def fx_kommodrain(fx, e, col):
    """Assorbipugno: pugno rosso e lucine verdi che tornano a Kommo-o."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    _sh(fx, kind="scyfist", a=a, b=b, sz=0.19, cols=FIGHT, col=FIGHT[1], life=0.28)
    if not e.get("hit"):
        return
    _sh(fx, kind="impactstar", c=(b[0], b[1] - 0.35), r=0.35, n=6, rot=random.uniform(0, 1),
        cols=FIGHT, col=FIGHT[1], life=0.2, wait=0.06)
    dx, dy = a[0] - b[0], a[1] - b[1]
    for _ in range(9 if e.get("heal", 0) > 0 else 4):
        k = random.uniform(1.4, 2.4)
        fx._add(b[0] + random.uniform(-0.2, 0.2), b[1] - 0.4 + random.uniform(-0.2, 0.2),
                dx * k, dy * k - 0.4, random.uniform(0.35, 0.5),
                random.choice((HEAL[1], HEAL[2])), 1)


def fx_kommoscales(fx, e, col, bulk=False):
    """Scaglie Risonanti: onde d'oro a scaglie nel cono, le scaglie di Kommo-o
    tremano (cerchietto attorno a lui)."""
    o, d = e.get("o"), e.get("dir")
    if o is None or d is None:
        return
    rng = e.get("range", 3.5)
    _sh(fx, kind="kommowave", o=o, ang=math.atan2(d[1], d[0]),
        half=math.radians(e.get("angle", 50)), rng=rng, cols=SCALE, col=SCALE[1], life=0.55)
    _sh(fx, kind="kommoring", c=o, r0=0.4, r1=0.9, cols=SCALE, col=SCALE[1], life=0.3, n=6)
    tip = (o[0] + d[0] * rng * 0.6, o[1] + d[1] * rng * 0.6)
    _bits(fx, tip, 8, (SCALE[1], SCALE[2], STEEL[2]), speed=2.2, life=(0.2, 0.4))
    if bulk or e.get("bulk"):   # Granfisico: muscoli che si gonfiano (anello rosso che si stringe)
        _sh(fx, kind="kommoring", c=o, r0=1.3, r1=0.4, cols=FIGHT, col=FIGHT[1], life=0.45,
            speed=2.2)
        _bits(fx, (o[0], o[1] - 0.5), 8, (FIGHT[1], FIGHT[2]), speed=1.2, life=(0.3, 0.5), up=1.0)


def fx_kommobulkup(fx, e, col):
    fx_kommoscales(fx, e, col, bulk=True)


def fx_kommochallenge(fx, e, col):
    """Sfida: colpo-richiamo rosso sul bersaglio (il laccio lo disegna world_fx)."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    _sh(fx, kind="incinstreak", a=a, b=b, lift=0.4, cols=FIGHT, col=FIGHT[1], life=0.3)
    _sh(fx, kind="impactstar", c=(b[0], b[1] - 0.4), r=0.45, n=6, rot=random.uniform(0, 1),
        cols=FIGHT, col=FIGHT[1], life=0.25, wait=0.05)
    _sh(fx, kind="kommoring", c=b, r0=1.2, r1=0.5, cols=FIGHT, col=FIGHT[1], life=0.35)


def fx_kommorush(fx, e, col):
    """Carica Draconica: scia viola-oro dietro Kommo-o."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    _sh(fx, kind="incinstreak", a=a, b=b, lift=0.3, cols=DRAGON, col=DRAGON[1], life=0.25)
    fx._add(b[0] + random.uniform(-0.3, 0.3), b[1] + random.uniform(-0.2, 0.2), 0.0, -0.3,
            random.uniform(0.2, 0.35), random.choice((SCALE[1], DRAGON[2])), 1)


def fx_kommorushhit(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    top = (c[0], c[1] - 0.35)
    _sh(fx, kind="impactstar", c=top, r=0.55, n=7, rot=random.uniform(0, 1), cols=DRAGON,
        col=DRAGON[1], life=0.25)
    _bits(fx, top, 10, (DRAGON[1], DRAGON[2], SCALE[2]), speed=2.4, life=(0.2, 0.4))


def fx_kommotail(fx, e, col):
    """Codadrago: il nemico vola via con una scia (sollevata come lui)."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    z = float(e.get("z", 0.0))
    _sh(fx, kind="incinstreak", a=a, b=b, lift=0.3 + z, cols=DRAGON, col=DRAGON[1], life=0.22)


def fx_kommotailland(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    _bits(fx, c, 10, ((120, 104, 84), (160, 146, 120), (90, 80, 64)), speed=1.6,
          life=(0.25, 0.45))
    _sh(fx, kind="kommoring", c=c, r0=0.2, r1=0.9, cols=STEEL, col=STEEL[1], life=0.3)


def fx_kommopull(fx, e, col):
    """Sfida: il legato troppo lontano viene trascinato indietro."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    _sh(fx, kind="incinstreak", a=a, b=b, lift=0.35, cols=FIGHT, col=FIGHT[1], life=0.3)
    _bits(fx, b, 6, (FIGHT[1], FIGHT[2]), speed=1.4, life=(0.2, 0.35))


def fx_kommosoul(fx, e, col):
    """Anima Rimbombante: le scaglie suonano tutte insieme, onda d'oro e rossa."""
    c = e.get("c")
    if c is None:
        return
    _sh(fx, kind="kommoring", c=c, r0=0.3, r1=2.6, cols=SCALE, col=SCALE[1], life=0.6, n=10,
        speed=1.8)
    _sh(fx, kind="kommoring", c=c, r0=0.3, r1=1.8, cols=FIGHT, col=FIGHT[1], life=0.5,
        speed=2.2, wait=0.12)
    _sh(fx, kind="impactstar", c=(c[0], c[1] - 0.6), r=0.8, n=8, rot=0.0, cols=SCALE,
        col=SCALE[1], life=0.3)
    _bits(fx, (c[0], c[1] - 0.5), 20, (SCALE[1], SCALE[2], FIGHT[1]), speed=2.6,
          life=(0.3, 0.6), up=0.8)


def fx_kommoarena(fx, e, col):
    """Arena del Guerriero: l'anello di muri si alza con un'onda d'urto."""
    c = e.get("c")
    if c is None:
        return
    R = e.get("radius", 4.0)
    _sh(fx, kind="kommoring", c=c, r0=R * 0.3, r1=R, cols=FIGHT, col=FIGHT[1], life=0.45,
        speed=3.0)
    for i in range(24):   # polvere ai piedi dei muri
        an = i * math.tau / 24
        p = (c[0] + math.cos(an) * R, c[1] + math.sin(an) * R)
        fx._add(p[0], p[1], math.cos(an) * 0.6, math.sin(an) * 0.3 - 0.2,
                random.uniform(0.3, 0.5), random.choice(((120, 104, 84), (160, 146, 120))), 1)


def fx_kommoarenaend(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    R = e.get("radius", 4.0)
    for i in range(32):
        an = i * math.tau / 32
        p = (c[0] + math.cos(an) * R, c[1] + math.sin(an) * R - 0.4)
        fx._add(p[0], p[1], random.uniform(-0.3, 0.3), random.uniform(0.2, 0.8),
                random.uniform(0.3, 0.55), random.choice((SCALE[1], STEEL[1], STEEL[0])), 1)


def fx_kommoarenablock(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    _sh(fx, kind="impactstar", c=(c[0], c[1] - 0.4), r=0.35, n=5, rot=random.uniform(0, 1),
        cols=SCALE, col=SCALE[1], life=0.2)


def fx_kommogrounded(fx, e, col):
    """Chi volava viene riportato a terra (Stramontante)."""
    c = e.get("c")
    if c is None:
        return
    _sh(fx, kind="kommoring", c=c, r0=0.3, r1=1.1, cols=FIGHT, col=FIGHT[1], life=0.35)
    _bits(fx, c, 8, ((120, 104, 84), (160, 146, 120)), speed=1.4, life=(0.25, 0.4))


STYLES = {
    "kommoclaw": fx_kommoclaw, "kommopunch": fx_kommopunch, "kommouppercut": fx_kommouppercut,
    "kommodrain": fx_kommodrain, "kommoscales": fx_kommoscales, "kommobulkup": fx_kommobulkup,
    "kommochallenge": fx_kommochallenge, "kommorush": fx_kommorush,
    "kommorushhit": fx_kommorushhit, "kommotail": fx_kommotail,
    "kommotailland": fx_kommotailland, "kommopull": fx_kommopull, "kommosoul": fx_kommosoul,
    "kommoarena": fx_kommoarena, "kommoarenaend": fx_kommoarenaend,
    "kommoarenablock": fx_kommoarenablock, "kommogrounded": fx_kommogrounded,
}


# --- disegni sulle unità -------------------------------------------------------------

def draw_unit_overlay(surface, u, gx, gy, now, ts):
    """Aura di Anima Rimbombante, frecce della Difesa (Scaglie Risonanti) e
    icona dello stato del Codice del Guerriero (accanto alla barra della vita)."""
    r = int(getattr(u, "radius", 0.5) * ts)
    if getattr(u, "kommo_soul_until", -1.0) > now:
        # scaglie d'oro che ruotano attorno (davanti/dietro in prospettiva) + scintille
        for i in range(6):
            an = now * 3.0 + i * math.tau / 6
            x = gx + math.cos(an) * (r + 6)
            y = gy - r * 0.7 + math.sin(an) * (r + 6) * 0.35
            _scale_plate(surface, x, y, 3, SCALE)
        ph = (now * 3.0) % 1.0
        pygame.draw.circle(surface, SCALE[2], (gx - r // 2, int(gy - r * 2 - ph * 8)), 1)
        pygame.draw.circle(surface, FIGHT[2], (gx + r // 2, int(gy - r * 1.6 - ((ph + 0.5) % 1) * 8)), 1)
    down = (getattr(u, "kommo_scale_until", -1.0) > now
            or getattr(u, "kommo_self_until", -1.0) > now)
    if down:
        draw_arrow(surface, gx + r + 6, gy - r * 2 + 10 + int(math.sin(now * 6) * 1), False,
                   SCALE[1])
    st = int(getattr(u, "kommo_state", 0))
    if st and is_kommo(u):
        w = max(14, r * 2)
        top = gy - 2 * r - 8
        n = sum(1 for bit, _ in ICONS if st & bit)
        x0 = gx - w // 2 - 7 - (n - 1) * 10
        draw_state_icons(surface, st, x0, top + 1)


# --- muri dell'Arena (ordinati in profondità dal renderer) ------------------------------

class ArenaSeg:
    """Un tile dell'anello dell'Arena: il renderer lo ordina con le unità."""
    __slots__ = ("pos", "start", "end", "seed")

    def __init__(self, pos, start, end, seed):
        self.pos, self.start, self.end, self.seed = pos, start, end, seed


def arena_segments(arenas, x0, y0, x1, y1, vec):
    out = []
    for ar in arenas:
        for st in ar.get("tiles", ()):
            tx, ty = int(st[0]), int(st[1])
            if x0 - 2 <= tx <= x1 + 2 and y0 - 2 <= ty <= y1 + 2:
                out.append(ArenaSeg(vec(tx + 0.5, ty + 0.5), float(ar["start"]),
                                    float(ar["end"]), tx * 31 + ty * 17))
    return out


_seg_cache: dict = {}


def _seg_sprite(ts, seed):
    """Blocco di muro a scaglie (cache per variante): corazza scura con file di
    scaglie bronzate, faccia sinistra in luce e destra in ombra, bordo superiore
    chiaro con punte di scaglia, base scura. Niente contorno ai lati: i blocchi
    vicini si fondono in un muro unico."""
    var = seed % 3
    key = (ts, var)
    spr = _seg_cache.get(key)
    if spr is not None:
        return spr
    W, H = ts + 2, int(ts * 1.6)
    spr = pygame.Surface((W, H), pygame.SRCALPHA)
    rng = random.Random(11 + var)
    base = H - 2
    topy = 6 + var
    dark, mid, lit = (30, 30, 38), (58, 58, 70), (82, 82, 96)
    pygame.draw.rect(spr, mid, (0, topy, W, base - topy))
    split = int(W * 0.5)   # sinistra in luce, destra in ombra
    pygame.draw.rect(spr, lit, (0, topy, split, base - topy))
    pygame.draw.rect(spr, dark, (split + 4, topy, W - split - 4, base - topy))
    # file di scaglie sfalsate (bronzo spento; più chiare nella metà in luce)
    lit_sc = ((50, 36, 14), (146, 112, 44), (204, 170, 92))
    mid_sc = ((40, 30, 12), (112, 86, 36), (150, 122, 66))
    sh_sc = ((26, 20, 10), (78, 60, 26), (108, 88, 50))
    row = 0
    y = topy + 7
    while y < base - 6:
        off = 0 if row % 2 == 0 else 3
        for x in range(2 + off, W, 6):
            cols = lit_sc if x < split else mid_sc if x < split + 4 else sh_sc
            _scale_plate(spr, x, y, 3, cols)
        y += 6
        row += 1
    # fascia scura alla base (terra smossa) e bordo superiore
    pygame.draw.rect(spr, (22, 20, 24), (0, base - 4, W, 4))
    pygame.draw.line(spr, (120, 122, 136), (0, topy), (split, topy), 1)
    pygame.draw.line(spr, (70, 70, 84), (split, topy), (W, topy), 1)
    for x in range(1, W - 2, 5):
        h = rng.randint(3, 6)
        pygame.draw.polygon(spr, OUT, [(x - 1, topy + 1), (x + 2, topy - h - 1), (x + 5, topy + 1)])
        pygame.draw.polygon(spr, lit_sc[1] if x < split else sh_sc[1],
                            [(x, topy), (x + 2, topy - h), (x + 4, topy)])
    pygame.draw.line(spr, OUT, (0, base - 1), (W, base - 1), 1)
    _seg_cache[key] = spr
    return spr


def draw_arena_seg(surface, seg, gx, gy, now, ts):
    """Il muro spunta dal terreno (0,2 s) e si abbassa negli ultimi 0,3 s.
    Ombra di contatto in basso a destra."""
    spr = _seg_sprite(ts, seg.seed)
    W, H = spr.get_size()
    k = min(1.0, max(0.0, (now - seg.start) / 0.2))
    left = seg.end - now
    shake = 0
    if left < 0.3:
        k = min(k, max(0.0, left / 0.3))
        shake = random.choice((-1, 0, 1))
    foot = gy + int(ts * 0.5)
    sh = pygame.Surface((W + 4, 7), pygame.SRCALPHA)
    pygame.draw.ellipse(sh, (0, 0, 0, 90), sh.get_rect())
    surface.blit(sh, (gx - W // 2 + 3, foot - 3))
    vis = int(H * k)
    if vis <= 0:
        return
    surface.blit(spr, (gx - W // 2 + shake, foot - vis), pygame.Rect(0, 0, W, vis))


# --- laccio di Sfida (game/world_fx.py) -----------------------------------------------

def draw_tether(surface, camera, a, b, now, taut):
    """Catena rossa a maglie tra il legato e Kommo-o (più chiara se tesa)."""
    ts = config.TILE_SIZE
    ax, ay = camera.world_to_screen(a.x * ts, a.y * ts)
    bx, by = camera.world_to_screen(b.x * ts, b.y * ts)
    ay -= int(0.4 * ts)
    by -= int(0.4 * ts)
    L = math.hypot(bx - ax, by - ay)
    n = max(2, int(L / 5))
    sag = 0 if taut else min(10.0, L * 0.08)
    cols = (FIGHT[0], FIGHT[2] if taut else FIGHT[1])
    for i in range(n):
        u = (i + 0.5) / n
        x = ax + (bx - ax) * u
        y = ay + (by - ay) * u + math.sin(u * math.pi) * sag
        if i % 2:
            pygame.draw.rect(surface, cols[0], (int(x) - 2, int(y) - 1, 4, 3))
            pygame.draw.rect(surface, cols[1], (int(x) - 1, int(y) - 1, 2, 1))
        else:
            pygame.draw.rect(surface, cols[0], (int(x) - 1, int(y) - 2, 3, 4))
            pygame.draw.rect(surface, cols[1], (int(x), int(y) - 2, 1, 2))


# --- interfaccia ------------------------------------------------------------------------

def draw_hud(surface, font, p, bx, y0, bh, now):
    """Passiva: riquadro con le icone degli stati attivi del Codice del Guerriero
    e l'etichetta dei bonus."""
    st = int(getattr(p, "kommo_state", 0))
    box = pygame.Rect(bx, y0, bh, bh)
    pygame.draw.rect(surface, (28, 24, 30), box)
    k = 2 if bh >= 30 else 1
    n = sum(1 for bit, _ in ICONS if st & bit)
    if n:
        gap = 10
        x0 = box.centerx - (n - 1) * gap * k // 2
        draw_state_icons(surface, st, x0, box.centery, k, gap)
    else:
        _scale_plate(surface, box.centerx, box.centery, bh * 0.25, (STEEL[0], (70, 74, 88), STEEL[1]))
    duel = st & ST_DUEL
    frame = FIGHT[1] if duel else SCALE[1] if st else STEEL[1]
    pygame.draw.rect(surface, frame, box, 2)
    parts = []
    if st & ST_DUEL:
        parts.append("Duello")
    if st & ST_CROWD:
        parts.append("+15% vel.")
    if st & ST_ALONE:
        parts.append("+25% torri")
    label = " ".join(parts) if parts else PASSIVE_NAMES["codiceguerriero"]
    surface.blit(font.render(label, True, frame), (bx - 4, y0 - 18))


# --- mirini ------------------------------------------------------------------------------

def _cone_pts(S, o, d, rng, half, n=12):
    base = math.atan2(d[1], d[0])
    pts = [S(o[0], o[1])]
    for i in range(n + 1):
        an = base - half + 2 * half * i / n
        pts.append(S(o[0] + math.cos(an) * rng, o[1] + math.sin(an) * rng))
    return pts


def draw_aim(surface, S, ts, ox, oy, nx, ny, dist, move) -> bool:
    """Mirino delle mosse della linea. Ritorna False se la forma non è sua."""
    shape = move.shape
    rng = move.range
    if shape in ("kommoclaw", "kommoscales", "kommouppercut", "kommodrain"):
        col = {"kommoclaw": DRAGON[2], "kommoscales": SCALE[2]}.get(shape, FIGHT[2])
        pygame.draw.lines(surface, col, True,
                          _cone_pts(S, (ox, oy), (nx, ny), rng, math.radians(move.angle)), 1)
        return True
    if shape == "kommorush":
        ex, ey = ox + nx * rng, oy + ny * rng
        w = move.radius
        px, py = -ny * w, nx * w
        for sg in (1, -1):
            pygame.draw.line(surface, DRAGON[1], S(ox + px * sg, oy + py * sg),
                             S(ex + px * sg, ey + py * sg), 1)
        pygame.draw.line(surface, WHITE, S(ox, oy), S(ex, ey), 1)
        if move.effects.get("knockback"):   # Codadrago: freccia della respinta
            kb = float(move.effects["knockback"])
            fx_, fy_ = ex + nx * kb, ey + ny * kb
            pygame.draw.line(surface, SCALE[1], S(ex, ey), S(fx_, fy_), 1)
            tip = S(fx_, fy_)
            l = S(fx_ - nx * 0.4 - ny * 0.3, fy_ - ny * 0.4 + nx * 0.3)
            r = S(fx_ - nx * 0.4 + ny * 0.3, fy_ - ny * 0.4 - nx * 0.3)
            pygame.draw.polygon(surface, SCALE[1], [tip, l, r])
        return True
    if shape in ("kommochallenge", "kommoarena"):
        cx, cy = S(ox, oy)
        pygame.draw.circle(surface, FIGHT[2], (int(cx), int(cy)), int(rng * ts), 1)
        d = min(dist, rng)
        tx, ty = ox + nx * d, oy + ny * d
        pygame.draw.line(surface, FIGHT[1], S(ox, oy), S(tx, ty), 1)
        if shape == "kommoarena":   # anello previsto, a metà strada col bersaglio
            mx, my = S((ox + tx) * 0.5, (oy + ty) * 0.5)
            R = int(move.radius * ts)
            pygame.draw.circle(surface, SCALE[1], (int(mx), int(my)), R, 2)
        else:
            mx, my = S(tx, ty)
            pygame.draw.circle(surface, FIGHT[1], (int(mx), int(my)), int(0.5 * ts), 1)
        return True
    if shape == "kommosoul":
        cx, cy = S(ox, oy)
        pygame.draw.circle(surface, SCALE[1], (int(cx), int(cy)), int(0.8 * ts), 1)
        return True
    return False
