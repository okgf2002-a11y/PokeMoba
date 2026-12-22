"""Grafica della linea Minccino > Cinccino: effetti istantanei (handler registrati
in FXSystem._FX_STYLES), forme per FXSystem._draw_shapes (frustata di coda, masso
di Cadutamassi, piumino del Solletico, spazzata), disegni sulle unità (pelo lucido
di Pelo Oleoso, coda che rotea di Grandi Pulizie, frecce del Solletico), semi di
Semitraglia e bersaglio di Punto Debole (game/world_fx.py), HUD e mirini.

Pixel art: la coda è una fila di bioccoli pieni a 3 toni (contorno, pelo, luce),
niente smoothscale; luce da in alto a sinistra, ombre in basso a destra. I bioccoli
e il masso sono pre-renderizzati una volta sola (_CACHE).
"""
from __future__ import annotations

import math
import random

import pygame

import config

from .incin_fx import draw_arrow

FUR = ((104, 88, 96), (214, 204, 200), (255, 250, 244))      # coda di Cinccino
FUR_IN = (182, 166, 168)                                     # pelo in ombra
GREY = ((70, 62, 72), (166, 156, 164), (216, 208, 212))      # coda di Minccino
PINK = (236, 128, 142)
GOLD = ((120, 84, 24), (240, 196, 84), (255, 244, 190))      # luccichio "pulito"
SEED = ((52, 66, 22), (150, 186, 62), (226, 240, 150))       # Semitraglia
ROCK = ((58, 46, 40), (134, 112, 92), (188, 168, 140))       # Cadutamassi
DUST = ((120, 108, 96), (168, 156, 140))
SHINE = (206, 236, 255)
WHITE = (255, 255, 255)
OUT = (20, 14, 20)

CINC_DEX = (572, 573)
PASSIVE_NAMES = {"puliziamaniacale": "Pulizia Maniacale", "abillegame": "Abillegame"}
CLEAN_HITS = 5

_CACHE: dict = {}


def _al(f, k=2.0):
    return max(0, min(255, int(255 * min(1.0, f * k))))


def _cols(u):
    return GREY if getattr(u, "dex", 573) == 572 else FUR


def _tuft(r: int, cols) -> pygame.Surface:
    """Bioccolo di pelo: disco a 3 toni, luce in alto a sinistra."""
    key = ("tuft", r, cols)
    spr = _CACHE.get(key)
    if spr is None:
        n = 2 * r + 3
        c = r + 1
        spr = pygame.Surface((n, n), pygame.SRCALPHA)
        pygame.draw.circle(spr, cols[0], (c, c), r + 1)
        pygame.draw.circle(spr, cols[1], (c, c), r)
        if r >= 3:
            pygame.draw.circle(spr, cols[2], (c - r // 3, c - r // 3), max(1, r // 2))
        _CACHE[key] = spr
    return spr


def _tail(surface, pts, r0, r1, cols, al=255):
    """Coda soffice lungo `pts`: sottile alla base, gonfia verso la punta. Il
    percorso si infittisce (un disco ogni ~2 px) e si disegna a strati: contorno,
    pelo in ombra (in basso a destra), pelo, e una fascia
    di luce continua in alto a sinistra."""
    if len(pts) < 2:
        return
    path = []
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        k = max(1, int(math.hypot(x1 - x0, y1 - y0) / 2.0))
        path.extend((x0 + (x1 - x0) * i / k, y0 + (y1 - y0) * i / k) for i in range(k))
    path.append(pts[-1])
    n = len(path)
    dots = []
    for i, (x, y) in enumerate(path):
        u = i / max(1, n - 1)
        if u < 0.8:
            r = r0 + (r1 - r0) * math.sin(u / 0.8 * math.pi / 2)
        else:
            r = r1 * math.sqrt(max(0.05, 1.0 - ((u - 0.8) / 0.2) ** 2 * 0.9))
        dots.append((x, y, max(1, int(round(r)))))
    shade = tuple((c0 + 2 * c1) // 3 for c0, c1 in zip(cols[0], cols[1]))
    for x, y, r in dots:
        pygame.draw.circle(surface, (*cols[0], al), (int(x), int(y)), r + 1)
    for x, y, r in dots:
        pygame.draw.circle(surface, (*shade, al), (int(x), int(y)), r)
    for x, y, r in dots:
        if r >= 2:
            pygame.draw.circle(surface, (*cols[1], al), (int(x) - 1, int(y) - 1), r - 1)
    for x, y, r in dots:
        if r >= 3:
            pygame.draw.circle(surface, (*cols[2], al), (int(x - r * 0.4), int(y - r * 0.4)),
                               max(1, r // 3))


def _rock_sprite(s: int) -> pygame.Surface:
    key = ("rock", s)
    spr = _CACHE.get(key)
    if spr is None:
        lo = pygame.Surface((12, 11), pygame.SRCALPHA)
        body = [(2, 3), (5, 1), (9, 2), (10, 6), (8, 9), (3, 9), (1, 6)]
        pygame.draw.polygon(lo, ROCK[1], body)
        pygame.draw.polygon(lo, ROCK[2], [(2, 3), (5, 1), (7, 2), (5, 5), (2, 6)])
        pygame.draw.polygon(lo, ROCK[0], [(8, 9), (10, 6), (9, 4), (7, 7), (5, 9)])
        pygame.draw.polygon(lo, OUT, body, 1)
        spr = _CACHE[key] = pygame.transform.scale(lo, (12 * s, 11 * s))
    return spr


# --- forme disegnate da FXSystem._draw_shapes ------------------------------------------

SHAPES = ("cinctail", "cincboulder", "cincduster", "cincsweep", "cincgloss")


def draw_shape(overlay, s, S, ts, f, a):
    kind = s["kind"]
    t = 1.0 - f
    if kind == "cinctail":
        # Frustata: la coda parte di lato, schiocca verso il bersaglio e rientra.
        ax, ay = S(*s["a"])
        bx, by = S(*s["b"])
        L = math.hypot(bx - ax, by - ay)
        if L < 2:
            return
        ux, uy = (bx - ax) / L, (by - ay) / L
        nx, ny = -uy * s.get("side", 1), ux * s.get("side", 1)
        reach = math.sin(min(1.0, t * 1.25) * math.pi * 0.72)   # va e torna un po'
        bend = (1.0 - min(1.0, t * 2.2)) * 0.75 + 0.12
        n = 13
        pts = []
        for i in range(n):
            u = i / (n - 1)
            d = L * reach * u
            sw = math.sin(u * math.pi * 0.9) * bend * L * 0.6
            pts.append((ax + ux * d + nx * sw, ay + uy * d + ny * sw * 0.8))
        _tail(overlay, pts, 0.05 * ts, s.get("w", 0.17) * ts, s.get("cols", FUR), _al(f, 3.5))
    elif kind == "cincboulder":
        # Cadutamassi: masso che piomba sul bersaglio con la sua ombra.
        cx, cy = S(*s["c"])
        k = min(1.0, t / 0.45)
        z = (1.0 - k * k) * 1.9 * ts
        al = _al(f, 3.0)
        sc = 2
        spr = _rock_sprite(sc)
        w = int((4 + 7 * k) * sc)
        pygame.draw.ellipse(overlay, (0, 0, 0, int(110 * k * al / 255)),
                            (int(cx - w // 2 + 2), int(cy - 2), w, max(3, w // 3)))
        if k < 1.0:
            overlay.blit(spr, (int(cx - spr.get_width() / 2),
                               int(cy - z - spr.get_height() + 2)))
        else:            # si spacca: schegge che schizzano
            u = (t - 0.45) / 0.55
            for i in range(6):
                an = i * math.tau / 6 + s.get("rot", 0.0)
                d = (0.2 + 0.6 * u) * s.get("r", 0.6) * ts
                x = cx + math.cos(an) * d
                y = cy - 5 + math.sin(an) * d * 0.55 - math.sin(u * math.pi) * 7
                q = 3 if i % 2 else 4
                pygame.draw.rect(overlay, (*ROCK[0], al), (int(x), int(y), q + 1, q + 1))
                pygame.draw.rect(overlay, (*ROCK[1 + i % 2], al), (int(x), int(y), q, q))
    elif kind == "cincduster":
        # Solletico: la punta della coda si agita sul bersaglio, trattini di risata.
        cx, cy = S(*s["c"])
        al = _al(f, 2.5)
        wob = math.sin(t * 26.0)
        pts = [(cx + ts * (0.75 - 0.6 * i / 8), cy - ts * (0.55 - 0.45 * i / 8)
                + wob * i * 0.9) for i in range(9)]
        _tail(overlay, pts, 0.04 * ts, 0.15 * ts, s.get("cols", FUR), al)
        for i, sg in enumerate((-1, 1, -1)):
            x = cx + sg * ts * (0.45 + 0.06 * i)
            y = cy - ts * (0.35 + 0.22 * i) + wob * 2 * sg
            p = [(x, y), (x + 3, y - 3), (x + 5, y), (x + 8, y - 3)]
            pygame.draw.lines(overlay, (*OUT, al), False, [(q + 1, r + 1) for q, r in p], 2)
            pygame.draw.lines(overlay, (*PINK, al), False, p, 1)
    elif kind == "cincgloss":
        # Pelo Oleoso: scia d'olio a terra, sottile all'inizio e larga come il
        # corpo all'arrivo, che si asciuga a chiazze.
        ax, ay = S(*s["a"])
        bx, by = S(*s["b"])
        L = math.hypot(bx - ax, by - ay)
        n = max(2, int(L / 5))
        for i in range(n):
            u = i / (n - 1)
            if u < t * 0.9:
                continue
            w = int((2 + 9 * u) * (1.0 - 0.4 * t)) + (i * 7) % 3
            x = ax + (bx - ax) * u
            y = ay + (by - ay) * u + math.sin(i * 1.3) * 1.5
            pygame.draw.ellipse(overlay, (60, 84, 104, _al(f, 1.6) // 2),
                                (int(x - w + 1), int(y - w // 3 + 1), 2 * w, max(2, w)))
            pygame.draw.ellipse(overlay, (*SHINE, _al(f, 1.6) // 3),
                                (int(x - w), int(y - w // 3), 2 * w, max(2, w)))
            if i % 2 == 0:
                pygame.draw.line(overlay, (255, 255, 255, _al(f, 1.6)),
                                 (int(x - w * 0.6), int(y - 1)), (int(x), int(y - 1)), 1)
    elif kind == "cincsweep":
        # Colpo di Scopa: la coda spazza un giro intero sollevando polvere.
        cx, cy = S(*s["c"])
        R = s.get("r", 3.0) * ts
        al = _al(f, 2.2)
        head = -math.pi * 0.75 + t * 1.25 * math.tau
        for i in range(26):           # polvere già spazzata, sfuma dietro
            an = head - i * 0.17
            if an < -math.pi * 0.75:
                break
            q = 4 if i % 3 else 5
            x, y = cx + math.cos(an) * R, cy + math.sin(an) * R * 0.8
            pygame.draw.rect(overlay, (*DUST[i % 2], int(al * (1 - i / 26) * 0.8)),
                             (int(x) - 2, int(y) - 2 - i % 4, q, q))
        pts = [(cx + math.cos(head - 0.5 * (1 - i / 15) ** 2) * R * i / 15,
                cy + math.sin(head - 0.5 * (1 - i / 15) ** 2) * R * 0.8 * i / 15)
               for i in range(16)]
        _tail(overlay, pts, 0.05 * ts, 0.24 * ts, s.get("cols", FUR), al)


# --- handler degli eventi (FXSystem._FX_STYLES) ----------------------------------------

def _ab(e):
    a, b = e.get("a"), e.get("b")
    if a is None or b is None:
        return None
    return a, b


def _bits(fx, c, n, cols, speed=1.6, life=(0.2, 0.4), up=0.4):
    for _ in range(n):
        an = random.uniform(0, math.tau)
        v = random.uniform(0.4, 1.0) * speed
        fx._add(c[0], c[1], math.cos(an) * v, math.sin(an) * v * 0.6 - up,
                random.uniform(*life), random.choice(cols), 1)


def _whip(fx, e, w=0.2, life=0.24, side=None, cols=FUR):
    ab = _ab(e)
    if ab is None:
        return None
    a, b = ab
    fx._shape(kind="cinctail", a=(a[0], a[1] - 0.25), b=(b[0], b[1] - 0.3), w=w, cols=cols,
              side=side if side is not None else random.choice((-1, 1)), col=cols[1], life=life)
    return b


def fx_cinctail(fx, e, col):
    """Attacco base: frustata di coda."""
    b = _whip(fx, e)
    if b is not None:
        _bits(fx, (b[0], b[1] - 0.3), 4, (FUR[2], FUR[1]), speed=1.5, life=(0.15, 0.3))


def fx_cinctail2(fx, e, col):
    """Coda Frenetica: secondo colpo, dal lato opposto, più sottile e rosato."""
    b = _whip(fx, e, w=0.16, life=0.18, cols=((120, 60, 78), (240, 176, 184), WHITE))
    if b is not None:
        fx._shape(kind="flash", c=(b[0], b[1] - 0.3), r=0.14, col=PINK, life=0.07, wait=0.06)


def fx_cincslap(fx, e, col):
    """Spazzasberla: schiaffi di coda alternati, stellina a ogni colpo."""
    n = int(e.get("n", 0))
    b = _whip(fx, e, w=0.23, life=0.2, side=1 if n % 2 else -1)
    if b is None:
        return
    c = (b[0] + (0.18 if n % 2 else -0.18), b[1] - 0.3 - 0.08 * (n % 3))
    fx._shape(kind="impactstar", c=c, r=0.3 + 0.03 * n, n=6, rot=random.uniform(0, 1),
              cols=GOLD, col=GOLD[1], life=0.16, wait=0.04)
    _bits(fx, c, 4, (WHITE, GOLD[2], FUR[1]), speed=2.0, life=(0.15, 0.3))


def fx_cincrock(fx, e, col):
    """Cadutamassi: un masso piomba sul bersaglio e si spacca su chi è vicino."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    n = int(e.get("n", 0))
    off = ((n * 37) % 5 - 2) * 0.09
    fx._shape(kind="cincboulder", c=(b[0] + off, b[1] + 0.05), r=1.0, rot=random.uniform(0, 1),
              col=ROCK[1], life=0.34)
    _bits(fx, b, 5, (ROCK[1], ROCK[2], ROCK[0]), speed=2.0, life=(0.25, 0.45), up=0.8)


def fx_cincseedhit(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    p = (c[0], c[1] - 0.3)
    fx._shape(kind="impactstar", c=p, r=0.26, n=5, rot=random.uniform(0, 1), cols=SEED,
              col=SEED[1], life=0.15)
    _bits(fx, p, 5, (SEED[1], SEED[2], SEED[0]), speed=1.9, life=(0.2, 0.35))


def fx_cinctickle(fx, e, col):
    ab = _ab(e)
    if ab is None:
        return
    b = ab[1]
    fx._shape(kind="cincduster", c=(b[0], b[1] - 0.45), col=FUR[1], life=0.6)
    _bits(fx, (b[0], b[1] - 0.6), 4, (PINK, FUR[2]), speed=0.8, life=(0.3, 0.5), up=0.7)


def fx_cincbroom(fx, e, col):
    """Colpo di Scopa: giro di coda a raggio pieno, polvere e luccichii."""
    c = e.get("c")
    if c is None:
        return
    r = e.get("radius", 3.0)
    fx._shape(kind="cincsweep", c=c, r=r, col=FUR[1], life=0.55)
    for i in range(18):
        an = i * math.tau / 18
        fx._add(c[0] + math.cos(an) * r * 0.7, c[1] + math.sin(an) * r * 0.55,
                math.cos(an) * 1.6, math.sin(an) * 1.0 - 0.3, random.uniform(0.35, 0.6),
                random.choice(DUST), 2)
    for k in range(3):
        an = k * 2.1 + 0.5
        fx._shape(kind="twinkle", c=(c[0] + math.cos(an) * 0.7, c[1] - 0.6 + math.sin(an) * 0.4),
                  r=0.24, rot=0.0, col=GOLD[1], life=0.4, wait=0.15 + 0.08 * k)


def fx_cincdash(fx, e, col):
    """Pelo Oleoso: scivola lasciando una scia lucida a goccioline."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    fx._shape(kind="cincgloss", a=a, b=b, col=SHINE, life=0.5)
    for i in range(9):
        u = i / 8
        fx._add(a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u - 0.05,
                random.uniform(-0.3, 0.3), random.uniform(-0.5, -0.1),
                random.uniform(0.25, 0.5), random.choice((SHINE, WHITE, (150, 190, 214))), 1)
    fx._shape(kind="twinkle", c=(b[0] - 0.2, b[1] - 0.8), r=0.26, rot=0.0, col=WHITE,
              life=0.35, wait=0.05)


def fx_cincslide(fx, e, col):
    """Scivolata: come Pelo Oleoso, con la coda distesa dietro."""
    fx_cincdash(fx, e, col)
    ab = _ab(e)
    if ab is not None and e.get("hit"):
        a, b = ab
        fx._shape(kind="cinctail", a=(b[0], b[1] - 0.25), b=(a[0], a[1] - 0.25), w=0.16,
                  cols=FUR, side=1, col=FUR[1], life=0.3)


def fx_cincclean(fx, e, col):
    """Pulizia Maniacale: il pelo torna lucido (tre luccichii)."""
    c = e.get("c")
    if c is None:
        return
    for k, (dx, dy) in enumerate(((-0.35, -0.9), (0.38, -0.65), (-0.1, -0.35))):
        fx._shape(kind="twinkle", c=(c[0] + dx, c[1] + dy), r=0.2, rot=0.0, col=GOLD[1],
                  life=0.32, wait=0.07 * k)


def fx_cincfrenzy(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="ring", c=c, r0=0.3, r1=1.4, col=PINK, life=0.35, wd=0.09)
    fx._shape(kind="ring", c=c, r0=0.2, r1=0.9, col=WHITE, life=0.28, wd=0.05, wait=0.08)
    _bits(fx, (c[0], c[1] - 0.4), 14, (PINK, FUR[2], FUR[1]), speed=2.4, life=(0.3, 0.55), up=0.8)


def fx_cincspin(fx, e, col):
    c = e.get("c")
    if c is not None:
        _bits(fx, c, 12, DUST, speed=2.4, life=(0.3, 0.5))


def fx_cincspinhit(fx, e, col):
    """Ogni colpo di Grandi Pulizie: polvere sollevata lungo il cerchio."""
    c = e.get("c")
    if c is None:
        return
    r = e.get("radius", 3.0)
    base = e.get("n", 0) * 0.7
    for i in range(12):
        an = base + i * math.tau / 12
        fx._add(c[0] + math.cos(an) * r * 0.9, c[1] + math.sin(an) * r * 0.75,
                -math.sin(an) * 1.6, math.cos(an) * 1.0 - 0.4, random.uniform(0.25, 0.45),
                random.choice(DUST), 2)


STYLES = {
    "cinctail": fx_cinctail, "cinctail2": fx_cinctail2, "cincslap": fx_cincslap,
    "cincrock": fx_cincrock, "cincseedhit": fx_cincseedhit, "cinctickle": fx_cinctickle,
    "cincbroom": fx_cincbroom, "cincdash": fx_cincdash, "cincslide": fx_cincslide,
    "cincclean": fx_cincclean, "cincfrenzy": fx_cincfrenzy, "cincspin": fx_cincspin,
    "cincspinhit": fx_cincspinhit,
}


# --- disegni sulle unità -------------------------------------------------------------

def draw_unit_overlay(surface, u, gx, gy, now, ts):
    r = int(getattr(u, "radius", 0.5) * ts)
    if getattr(u, "cinc_spin_until", -1.0) > now:
        # Grandi Pulizie: due code che ruotano a raggio pieno (3 tile).
        R = 3.0 * ts
        for k in range(2):
            head = now * 9.0 + k * math.pi
            pts = [(gx + math.cos(head - 0.9 * (1 - i / 17)) * R * i / 17 * -1,
                    gy - 6 + math.sin(head - 0.9 * (1 - i / 17)) * R * 0.8 * i / 17 * -1)
                   for i in range(18)]
            _tail(surface, pts, 0.06 * ts, 0.25 * ts, _cols(u))
    if getattr(u, "cinc_slick_until", -1.0) > now:
        # Pelo Oleoso: riflesso obliquo che scorre sul corpo, dall'alto a sinistra.
        ph = (now * 2.4) % 1.0
        x = gx - r + int(2 * r * ph)
        for dx, c in ((0, WHITE), (3, SHINE)):
            pygame.draw.line(surface, c, (x + dx + 3, gy - int(r * 2.0)), (x + dx - 3, gy - r // 2), 1)
        for k in range(2):
            q = (now * 1.8 + k * 0.5) % 1.0
            pygame.draw.rect(surface, SHINE, (gx + (r if k else -r), int(gy - r * 0.9 + q * 8), 2, 2))
    if getattr(u, "cinc_frenzy_until", -1.0) > now:
        # Coda Frenetica: ciuffi che turbinano attorno al corpo.
        for i in range(5):
            an = now * 11.0 - i * 0.32
            spr = _tuft(max(2, 5 - i), _cols(u) if i % 2 else ((120, 60, 78), (240, 176, 184), WHITE))
            surface.blit(spr, (gx + math.cos(an) * (r + 5) - spr.get_width() // 2,
                               gy - r * 0.8 + math.sin(an) * (r + 5) * 0.45 - spr.get_height() // 2))
    if getattr(u, "cinc_clean_until", -1.0) > now:
        # Pulizia Maniacale: scintille ai piedi (più veloce).
        for k in range(2):
            q = (now * 2.2 + k * 0.5) % 1.0
            x, y = gx + (-r if k else r), int(gy + 2 - q * 9)
            pygame.draw.line(surface, GOLD[1], (x - 2, y), (x + 2, y), 1)
            pygame.draw.line(surface, GOLD[2], (x, y - 2), (x, y + 2), 1)
    if getattr(u, "tickle_until", -1.0) > now:
        y = gy - r * 2 + 10 + int(math.sin(now * 7))
        draw_arrow(surface, gx - r - 7, y, False, PINK)
        draw_arrow(surface, gx - r - 14, y + 2, False, FUR[1])


# --- cose nel mondo (game/world_fx.py) --------------------------------------------------

def draw_seed(surface, camera, s, now):
    """Seme di Semitraglia in volo: grano a 2 toni con una scia corta."""
    ts = config.TILE_SIZE
    pos, d = s["pos"], s["dir"]
    x, y = camera.world_to_screen(pos.x * ts, pos.y * ts)
    pygame.draw.ellipse(surface, (18, 22, 14), (int(x) - 2, int(y) + 1, 7, 3))   # ombra a terra
    y -= int(0.35 * ts)
    pygame.draw.line(surface, SEED[0], (x - d.x * 13, y - d.y * 13), (x, y), 3)
    pygame.draw.line(surface, SEED[1], (x - d.x * 10, y - d.y * 10), (x, y), 1)
    pygame.draw.circle(surface, SEED[0], (int(x), int(y)), 4)
    pygame.draw.circle(surface, SEED[1], (int(x), int(y)), 3)
    pygame.draw.rect(surface, SEED[2], (int(x) - 2, int(y) - 2, 2, 2))


def draw_weak_mark(surface, camera, tgt, left, now):
    """Punto Debole: mirino rosa sul bersaglio con gli attacchi rapidi rimasti."""
    ts = config.TILE_SIZE
    x, y = camera.world_to_screen(tgt.pos.x * ts, tgt.pos.y * ts)
    r = int(getattr(tgt, "radius", 0.4) * ts)
    x, y = int(x), int(y - r)
    q = r + 4 + int(math.sin(now * 8) * 1.5)
    for sx in (-1, 1):
        for sy in (-1, 1):
            px, py = x + sx * q, y + sy * q
            for off, c in ((1, OUT), (0, PINK)):
                pygame.draw.lines(surface, c, False, [(px - sx * 5 + off, py + off), (px + off, py + off),
                                                      (px + off, py - sy * 5 + off)], 2 if off else 1)
    for i in range(3):
        c = PINK if i < left else (70, 58, 64)
        pygame.draw.rect(surface, OUT, (x - 8 + i * 6, y + q + 3, 5, 5))
        pygame.draw.rect(surface, c, (x - 7 + i * 6, y + q + 4, 3, 3))


# --- interfaccia ------------------------------------------------------------------------

def draw_hud(surface, font, p, bx, y0, bh, now):
    """Passiva: coda arricciata e 5 tacche dei colpi a segno (Pulizia Maniacale)."""
    on = getattr(p, "cinc_clean_until", -1.0) > now
    hits = CLEAN_HITS if on else int(getattr(p, "cinc_hits", 0))
    box = pygame.Rect(bx, y0, bh, bh)
    pygame.draw.rect(surface, (30, 25, 31), box)
    cx, cy, k = box.centerx, box.centery - 3, bh / 36.0
    pts = [(cx + math.cos(2.4 - i * 0.42) * k * (3 + i * 0.75) - 1,
            cy + math.sin(2.4 - i * 0.42) * k * (2 + i * 0.65)) for i in range(12)]
    _tail(surface, pts, 1.5 * k, 4.5 * k, _cols(p))
    w = max(3, (bh - 8) // CLEAN_HITS)
    for i in range(CLEAN_HITS):
        r = pygame.Rect(box.x + 4 + i * w, box.bottom - 8, w - 1, 4)
        pygame.draw.rect(surface, GOLD[1] if i < hits else (66, 58, 64), r)
        if i < hits:
            pygame.draw.line(surface, GOLD[2], r.topleft, (r.right - 1, r.top), 1)
    frame = GOLD[1] if on else FUR[1]
    pygame.draw.rect(surface, frame, box, 2)
    label = "+15% vel." if on else PASSIVE_NAMES.get(p.passive_id, "")
    surface.blit(font.render(label, True, frame), (bx - 4, y0 - 18))


# --- mirini ------------------------------------------------------------------------------

def draw_aim(surface, S, ts, ox, oy, nx, ny, dist, move) -> bool:
    """Mirino delle mosse della linea. Ritorna False se la forma non è sua."""
    shape, rng = move.shape, move.range
    if shape in ("cincslap", "cincseed", "cinctickle", "cincbroom"):
        cx, cy = S(ox, oy)
        col = {"cincseed": SEED[1]}.get(shape, ROCK[2] if move.fx == "cincrock" else FUR[1])
        pygame.draw.circle(surface, col, (int(cx), int(cy)), int(rng * ts), 1)
        if shape == "cincbroom":
            pygame.draw.circle(surface, GOLD[1], (int(cx), int(cy)), int(move.radius * ts), 1)
        d = min(dist, rng)
        mx, my = S(ox + nx * d, oy + ny * d)
        r = 1.0 if move.effects.get("splash") else 0.5
        pygame.draw.circle(surface, col, (int(mx), int(my)), int(r * ts), 1)
        pygame.draw.line(surface, col, (mx - 4, my), (mx + 4, my), 1)
        pygame.draw.line(surface, col, (mx, my - 4), (mx, my + 4), 1)
        return True
    if shape == "cincdash":
        d = min(dist, rng)
        ex, ey = ox + nx * d, oy + ny * d
        px, py = -ny * move.radius, nx * move.radius
        for sg in (1, -1):
            pygame.draw.line(surface, SHINE, S(ox + px * sg, oy + py * sg),
                             S(ex + px * sg, ey + py * sg), 1)
        x, y = S(ex, ey)
        pygame.draw.circle(surface, WHITE, (int(x), int(y)), int(0.4 * ts), 1)
        return True
    if shape in ("cincfrenzy", "cincspin"):
        cx, cy = S(ox, oy)
        r = move.radius if shape == "cincspin" else 0.9
        pygame.draw.circle(surface, FUR[1], (int(cx), int(cy)), int(r * ts), 1)
        return True
    return False
