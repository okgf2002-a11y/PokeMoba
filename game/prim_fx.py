"""Grafica della linea Popplio (engine/primarina.py): bolle in volo, sospese, richiamate
e in orbita, Strofe sopra la vittima, Canto, Bolla di Scena, Assolo, effetti istantanei
(STYLES), HUD dello Spartito e mirini.

Tutto è disegnato qui, alla bassa risoluzione del mondo; le bolle sono sprite in _CACHE
(uno per raggio, squadra e variante): a ogni frame solo blit e poche linee. Luce da in
alto a sinistra, ombra a terra in basso a destra.
"""
from __future__ import annotations

import math
import random

import pygame

import config
from engine.primarina import PRIM_PASSIVES, VERSE_MAX, VERSE_TIME, orbit_pos

from .noivern_fx import draw_soundarc

SEA = ((18, 44, 104), (76, 160, 236), (190, 236, 255))       # contorno, corpo, luce
PINK = ((104, 30, 84), (240, 128, 190), (255, 220, 240))     # note e Folletto
GOLD = ((112, 72, 20), (255, 206, 92), (255, 246, 200))      # tre Strofe, Finale
DENSE = ((14, 22, 84), (38, 84, 204), (150, 200, 255))      # Bolla Densa
GREY = ((40, 46, 62), (120, 132, 156), (196, 206, 222))
ALLY, FOE = (110, 190, 255), (255, 110, 96)
WHITE = (255, 255, 255)
OUT = (12, 14, 30)
LIFT = 0.45                          # tile: le bolle stanno all'altezza del busto
DEXES = (728, 729, 730)
PASSIVE_NAMES = {k: "Spartito" for k in PRIM_PASSIVES}

_CACHE: dict = {}


def is_line(u) -> bool:
    return getattr(u, "dex", 0) in DEXES


def staged(u, now) -> bool:
    return getattr(u, "prim_stage_until", -1.0) > now


def isolated(u, now) -> bool:
    """Isolato da Assolo: i suoi compagni non lo vedono (renderer, minimappa)."""
    return getattr(u, "prim_solo_until", -1.0) > now


# --- bolle -------------------------------------------------------------------------------

def bubble(r: int, pal=SEA, rim=None, veil=52, squash=0):
    """Bolla in pixel art: velo, bordo scuro, bordo chiaro più acceso in alto a sinistra,
    riflesso a L e luce di rimbalzo rosa in basso a destra."""
    key = ("bub", r, pal, rim, veil, squash)
    if key not in _CACHE:
        w, h = 2 * r + 5, 2 * r + 5
        s = pygame.Surface((w, h), pygame.SRCALPHA)
        c = r + 2
        pygame.draw.circle(s, (*pal[1], veil), (c, c), r)
        for y in range(h):                                # ombra interna in basso a destra
            for x in range(w):
                dx, dy = x - c, y - c
                d = math.hypot(dx, dy)
                if d <= r - 1 and dx + dy > r * 0.75:
                    s.set_at((x, y), (*pal[0], min(255, veil + 40)))
        pygame.draw.circle(s, (*pal[0], 255), (c, c), r + 1, 1)
        pygame.draw.circle(s, (*(rim or pal[1]), 255), (c, c), r, 1)
        for y in range(h):                                # bordo illuminato
            for x in range(w):
                dx, dy = x - c, y - c
                if r - 1.0 <= math.hypot(dx, dy) <= r + 0.4 and dx + dy < -r * 0.55:
                    s.set_at((x, y), (*pal[2], 255))
        if r >= 4:
            k = min(3, max(1, r // 4))
            hx, hy = c - r // 2 - k // 2, c - r // 2 - k // 2
            s.fill((*WHITE, 255), (hx, hy, k + 1, k))
            s.fill((*WHITE, 255), (hx, hy, k, k + 1))
            s.fill((*PINK[2], 220), (c + r // 2 - 1, c + r // 2 - 1, max(1, k - 1), max(1, k - 1)))
        if squash:
            s = pygame.transform.scale(s, (w + squash, h - squash))
        _CACHE[key] = s
    return _CACHE[key]


def _put(surface, spr, x, y):
    surface.blit(spr, (int(x) - spr.get_width() // 2, int(y) - spr.get_height() // 2))


def _shadow(surface, x, y, r):
    key = ("shadow", r)
    if key not in _CACHE:
        s = pygame.Surface((2 * r + 2, r + 2), pygame.SRCALPHA)
        pygame.draw.ellipse(s, (0, 0, 0, 84), s.get_rect())
        _CACHE[key] = s
    s = _CACHE[key]
    surface.blit(s, (int(x) - r + 2, int(y) - r // 2 + 2))


def _team_rim(o, team):
    return ALLY if o["team"] == team else FOE


def draw_bubble(surface, camera, o, now, team) -> None:
    """Bolla della Q: in volo con la scia, sospesa dondola e, negli ultimi 2 s, lampeggia."""
    ts = config.TILE_SIZE
    x, y = camera.world_to_screen(o["pos"].x * ts, o["pos"].y * ts)
    r = max(4, int(o["radius"] * ts * (0.8 if o.get("twin") else 0.98)))
    pal = DENSE if o.get("thick") else SEA
    if o["speed"] > 0.0:
        d = o["dir"]
        for k in (3, 2, 1):
            _put(surface, bubble(max(2, r - 2 - k), pal, None, 30),
                 x - d.x * 7 * k, y - LIFT * ts - d.y * 7 * k)
        _put(surface, bubble(r, pal, _team_rim(o, team), 150 if o.get("thick") else 70),
             x, y - LIFT * ts)
        return
    left = o.get("until", now) - now
    if left < 2.0 and int(left * 8) % 3 == 0:
        return
    ph = now * 2.4 + o["pos"].x * 3.1
    _shadow(surface, x, y, r - 1)
    _put(surface, bubble(r, pal, _team_rim(o, team), 150 if o.get("thick") else 60,
                         (0, 1, 2, 1)[int(ph * 1.4) % 4]), x, y - LIFT * ts + 2.0 * math.sin(ph))


def hit_rect(w, gx, gy, ts) -> pygame.Rect:
    """Dove si clicca una bolla sospesa (è sollevata di LIFT)."""
    r = int(w.radius * ts) + 3
    return pygame.Rect(int(gx) - r, int(gy - LIFT * ts) - r, 2 * r, 2 * r)


def draw_homing(surface, camera, o, now, team) -> None:
    """Bolla richiamata dal Canto: filo di note rosa dietro di sé."""
    if o.get("start", 0.0) > now:
        return draw_bubble(surface, camera, {**o, "speed": 0.0, "until": now + 9.0}, now, team)
    ts = config.TILE_SIZE
    x, y = camera.world_to_screen(o["pos"].x * ts, o["pos"].y * ts)
    d, r = o["dir"], max(4, int(o["radius"] * ts * 0.9))
    for k in range(5, 0, -1):
        w = 3.0 * math.sin(now * 18 + k)
        px, py = x - d.x * (6 + 6 * k) - d.y * w, y - LIFT * ts - d.y * (6 + 6 * k) + d.x * w
        s = max(1, 4 - k // 2)
        surface.fill(PINK[2 if k < 3 else 1], (int(px), int(py), s, s))
    _put(surface, bubble(r, SEA, PINK[1], 90), x, y - LIFT * ts)


# --- note in pixel art ----------------------------------------------------------------------

_NOTES = {
    "one": ("..ooo", "..oxo", "..oxx", "..o.x", "oxo..", "xxo..", "xx..."),
    "two": (".xxxxxx", ".xxxxxx", ".x....x", ".x....x", "xx...xx", "xx...xx"),
}
_ONE = ("..x..", "..xx.", "..x.x", "..x..", "xxx..", "xxx..", ".x...")


def note(col, dark, two=False, k=1):
    """Notina con contorno scuro (ombra in basso a destra)."""
    key = ("note", col, dark, two, k)
    if key not in _CACHE:
        rows = _NOTES["two"] if two else _ONE
        w, h = len(rows[0]) + 2, len(rows) + 2
        s = pygame.Surface((w, h), pygame.SRCALPHA)
        cells = [(x + 1, y + 1) for y, row in enumerate(rows) for x, ch in enumerate(row) if ch == "x"]
        for x, y in cells:
            for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1), (1, 1)):
                if 0 <= x + dx < w and 0 <= y + dy < h:
                    s.set_at((x + dx, y + dy), dark)
        for x, y in cells:
            s.set_at((x, y), col)
        _CACHE[key] = pygame.transform.scale(s, (w * k, h * k))
    return _CACHE[key]


# --- sulle unità --------------------------------------------------------------------------------

def draw_unit_under(surface, u, gx, gy, now, ts) -> None:
    """Metà posteriore: bolle in orbita dietro di lei, alone di Assolo a terra."""
    n = getattr(u, "prim_orbit_n", 0)
    if n and is_line(u):
        _orbit(surface, u, gx, gy, now, ts, n, back=True)
    if isolated(u, now):
        r = int(u.radius * ts) + 14
        pygame.draw.ellipse(surface, PINK[0], (gx - r, gy - r // 2 + 2, 2 * r, r), 2)
        pygame.draw.ellipse(surface, PINK[1], (gx - r + 1, gy - r // 2 + 1, 2 * r - 2, r - 1), 1)


def _orbit(surface, u, gx, gy, now, ts, n, back):
    left = getattr(u, "prim_orbit_until", now) - now
    if left < 1.0 and int(left * 10) % 3 == 0:
        return
    for i in range(n):
        x, y = orbit_pos(u, i, n, now)
        dy = y - u.pos.y
        if (dy < 0.0) != back:
            continue
        px, py = gx + (x - u.pos.x) * ts, gy + dy * ts
        _shadow(surface, px, py, 6)
        _put(surface, bubble(8 if not back else 7, SEA, PINK[1], 80), px, py - LIFT * ts)


def draw_unit_overlay(surface, u, gx, gy, now, ts) -> None:
    r = int(getattr(u, "radius", 0.5) * ts)
    mid = gy - int(1.0 * r)
    if is_line(u):
        if getattr(u, "prim_orbit_n", 0):
            _orbit(surface, u, gx, gy, now, ts, u.prim_orbit_n, back=False)
        song = getattr(u, "prim_song_until", -1.0)
        if song > now:                                    # Canto: anello che si chiude, note
            f = max(0.0, min(1.0, (song - now) / 1.5))
            rr = int(r + 6 + 16 * f)
            pygame.draw.ellipse(surface, PINK[0], (gx - rr, gy - rr // 2 + 1, 2 * rr, rr), 2)
            pygame.draw.ellipse(surface, PINK[1], (gx - rr, gy - rr // 2, 2 * rr, rr), 1)
            for i in range(5):
                q = (now * 0.9 + i / 5) % 1.0
                a = i * 2.4 + now * 1.2
                spr = note((PINK[1], SEA[2], PINK[2])[i % 3], OUT, i % 2 == 0)
                surface.blit(spr, (int(gx + math.cos(a) * (r + 5) - 3), int(mid + 4 - q * (r + 22))))
        if staged(u, now):                                # Bolla di Scena: la contiene
            left = u.prim_stage_until - now
            if left > 0.6 or int(left * 12) % 3:
                k = (0, 1, 2, 1)[int(now * 5) % 4]
                _put(surface, bubble(int(r * 1.15) + 11, SEA, SEA[2], 40, k), gx, mid - 1)
    if isolated(u, now):                                  # Assolo: sfera rosa a spicchi
        rr = int(r * 1.1) + 14
        _put(surface, bubble(rr, PINK, PINK[2], 44, (0, 1, 2, 1)[int(now * 4) % 4]), gx, mid - 1)
        for i in range(6):
            a = now * 1.6 + i * math.tau / 6
            surface.fill(PINK[2] if i % 2 else WHITE,
                         (int(gx + math.cos(a) * rr), int(mid - 1 + math.sin(a) * rr), 2, 2))
    n = getattr(u, "prim_mark", 0)
    if n > 0:
        _verses(surface, u, gx, gy, now, r, n)


def _verses(surface, u, gx, gy, now, r, n) -> None:
    """Strofe sopra la vittima (le vedono tutti): tre note, spente o accese; a 3 d'oro."""
    left = getattr(u, "prim_mark_until", now) - now
    if left < 1.5 and int(left * 8) % 3 == 0:
        return
    full = n >= VERSE_MAX
    y, x0 = gy - 2 * r - 21, gx - 13
    for i in range(VERSE_MAX):
        x = x0 + i * 9
        if i < n:
            hop = int(2.2 * abs(math.sin(now * 6 + i * 0.9))) if full else 0
            surface.blit(note(GOLD[1] if full else PINK[1], OUT), (x, y - hop))
        else:                                             # posto vuoto: pallino scuro
            surface.fill(OUT, (x + 1, y + 4, 4, 4))
            surface.fill(GREY[1], (x + 2, y + 5, 2, 2))


# --- forme disegnate da FXSystem._draw_shapes ---------------------------------------------------

SHAPES = ("primbolt", "primpops", "primstaff")
AA_TRAVEL = {"primbolt": 0.85}


def draw_shape(overlay, s, S, ts, f, a):
    kind, t = s["kind"], 1.0 - f
    if kind == "primbolt":                                # attacco base: bollicina con scia
        (ax, ay), (bx, by) = S(*s["a"]), S(*s["b"])
        u = min(1.0, t / 0.85)
        if u >= 1.0:
            return
        L = math.hypot(bx - ax, by - ay) or 1.0
        nx, ny = (bx - ax) / L, (by - ay) / L
        x, y = ax + (bx - ax) * u, ay + (by - ay) * u - LIFT * ts
        for k, rr in ((3, 1), (2, 2), (1, 3)):
            px = x - nx * 6 * k - ny * 2 * math.sin(k + t * 30)
            py = y - ny * 6 * k + nx * 2 * math.sin(k + t * 30)
            pygame.draw.circle(overlay, (*SEA[1 + k % 2], 210), (int(px), int(py)), rr)
        _put(overlay, bubble(5, SEA, SEA[2], 150), x, y)
    elif kind == "primpops":                              # scoppio: spicchi del bordo che si aprono
        x, y = S(*s["c"])
        pal, R = s["cols"], s["r"] * ts
        q = min(1.0, t * 1.4)
        al = int(255 * min(1.0, f * 2.2))
        for i in range(8):
            an = s["rot"] + i * math.tau / 8
            r0, r1 = R * (0.35 + 0.55 * q), R * (0.5 + 0.55 * q)
            p0 = (x + math.cos(an) * r0, y + math.sin(an) * r0 * 0.85)
            p1 = (x + math.cos(an) * r1, y + math.sin(an) * r1 * 0.85)
            pygame.draw.line(overlay, (*pal[0], al), (p0[0] + 1, p0[1] + 1), (p1[0] + 1, p1[1] + 1), 3)
            pygame.draw.line(overlay, (*(pal[2] if i % 2 else pal[1]), al), p0, p1, 2)
    elif kind == "primstaff":                             # Finale / accordo: pentagramma ondulato
        x, y = S(*s["c"])
        pal, W = s["cols"], s["r"] * ts
        al = int(255 * min(1.0, f * 2.0))
        grow = min(1.0, t * 4.0)
        for k in range(4):
            pts = [(x + W * grow * (i / 7 - 1.0), y + (k - 1.5) * 5 + 3.5 * math.sin(i * 0.8 + t * 9 + k * 0.3))
                   for i in range(15)]
            pygame.draw.lines(overlay, (*pal[0], al), False, [(px + 1, py + 1) for px, py in pts], 1)
            pygame.draw.lines(overlay, (*pal[1], al), False, pts, 1)
        for i in range(s.get("n", 3)):
            px = x + W * grow * (-0.6 + 1.2 * i / max(1, s.get("n", 3) - 1))
            spr = note(pal[2], pal[0], i % 2 == 1, 2 if s.get("big") else 1)
            overlay.blit(spr, (int(px) - spr.get_width() // 2,
                               int(y - 8 - 14 * t + 3 * math.sin(t * 12 + i)) - spr.get_height() // 2))


# --- handler degli eventi ---------------------------------------------------------------------------

def _bits(fx, c, n, cols, speed=1.8, life=(0.2, 0.45), up=0.4, size=(1, 2)):
    for _ in range(n):
        an, v = random.uniform(0, math.tau), random.uniform(0.4, 1.0) * speed
        fx._add(c[0], c[1], math.cos(an) * v, math.sin(an) * v * 0.7 - up,
                random.uniform(*life), random.choice(cols), random.choice(size))


def _up(c, h=LIFT):
    return (c[0], c[1] - h)


def fx_shot(fx, e, col):
    fx._shape(kind="primbolt", a=e["a"], b=e["b"], col=SEA[1], life=0.3)


def _pop(pal, r, n, speed=2.2):
    def go(fx, e, col):
        c = e.get("c")
        if c is None:
            return
        big = 1.45 if e.get("big") else 1.0
        cols = GOLD if e.get("big") else pal
        fx._shape(kind="primpops", c=_up(c), r=r * big, rot=random.uniform(0, 1), col=cols[1],
                  cols=cols, life=0.3)
        fx._shape(kind="flash", c=_up(c), r=0.35 * big, col=cols[2], life=0.07)
        _bits(fx, _up(c), int(n * big), cols[1:], speed=speed * big)
    return go


def _staff(pal, w, n, big=False, bits=16):
    def go(fx, e, col):
        c = e.get("c")
        if c is not None:
            fx._shape(kind="primstaff", c=_up(c, 0.7), r=w, n=n, big=big, col=pal[1], cols=pal, life=0.6)
            fx._shape(kind="ring", c=_up(c, 0.3), r0=0.3, r1=w * 0.8, col=pal[1], life=0.3, wd=0.1)
            _bits(fx, _up(c), bits, pal[1:], speed=2.6)
    return go


def _ring(pal, r0, r1, n, up=0.6):
    def go(fx, e, col):
        c = e.get("c")
        if c is not None:
            fx._shape(kind="ring", c=_up(c, 0.35), r0=r0, r1=r1, col=pal[1], life=0.34, wd=0.09)
            _bits(fx, _up(c), n, pal[1:], speed=1.7, up=up)
    return go


def fx_none(fx, e, col):
    """Si vede già dallo stato (note sopra la vittima, bolla in volo)."""


STYLES = {
    "primshot": fx_shot, "primburst": _pop(SEA, 0.62, 12), "primpop": _pop(SEA, 0.8, 16),
    "primfade": _pop(GREY, 0.4, 4, 0.8), "primverse": _ring(PINK, 0.2, 0.55, 5, 1.0),
    "primfinale": _staff(GOLD, 1.7, 3, True, 34), "primchord": _staff(PINK, 1.2, 3),
    "primsing": _ring(PINK, 1.2, 0.4, 10), "primhush": _ring(GREY, 0.3, 0.8, 8),
    "primsleep": _ring(PINK, 0.3, 1.0, 14, 0.9), "primenter": _ring(SEA, 1.3, 0.6, 16),
    "primexit": _pop(SEA, 0.9, 14), "primencore": _ring(GOLD, 0.4, 1.2, 14, 1.0),
    "primsolo": _ring(PINK, 1.8, 0.7, 22), "primgrand": _ring(PINK, 0.4, 1.8, 26),
    "primbubble": fx_none, "primsong": fx_none, "primstage": fx_none,
}


# --- interfaccia -----------------------------------------------------------------------------------------

def draw_hud(surface, font, p, bx, y0, bh, now):
    """Tre note che si accendono; bordo = secondi rimasti; a 3 diventa d'oro (Finale)."""
    until = getattr(p, "prim_strofe_until", -1.0)
    n = int(getattr(p, "prim_strofe", 0)) if until > now else 0
    full = n >= VERSE_MAX
    pal = GOLD if full else PINK if n else GREY
    box = pygame.Rect(bx, y0, bh, bh)
    pygame.draw.rect(surface, OUT, box)
    pygame.draw.rect(surface, pal[0] if n else (26, 32, 52), box.inflate(-4, -4))
    for k in range(4):
        y = box.y + int(bh * (0.28 + 0.15 * k))
        pygame.draw.line(surface, pal[1] if full else (74, 92, 140), (box.x + 3, y), (box.right - 4, y))
    k = max(1, bh // 24)
    for i in range(VERSE_MAX):
        on = i < n
        spr = note(pal[2] if on else (66, 78, 112), OUT, False, k)
        hop = int(2 * abs(math.sin(now * 7 + i))) if full else 0
        surface.blit(spr, spr.get_rect(center=(box.x + int(bh * (0.22 + 0.28 * i)),
                                               box.centery + (1 - i) * bh // 12 - hop)))
    if n:
        f = max(0.0, min(1.0, (until - now) / VERSE_TIME))
        pygame.draw.rect(surface, pal[1], (box.x + 2, box.bottom - 5, int((bh - 4) * f), 3))
    pygame.draw.rect(surface, pal[1], box, 2)
    surface.blit(font.render("Finale pronto" if full else "Strofe %d/%d" % (n, VERSE_MAX), True, pal[2]),
                 (bx - 4, y0 - 18))


# --- mirini --------------------------------------------------------------------------------------------------

def draw_aim(surface, S, ts, ox, oy, nx, ny, dist, move) -> bool:
    shape, rng = move.shape, move.range
    if not shape.startswith("prim"):
        return False
    c = tuple(int(v) for v in S(ox, oy))
    if shape == "primbubble":
        d, n = min(rng, dist), int(move.effects.get("count", 1))
        pygame.draw.circle(surface, SEA[1], c, int(rng * ts), 1)
        for i in range(n):
            k = 0.75 * (2 * i - (n - 1))
            pygame.draw.circle(surface, SEA[2], tuple(int(v) for v in S(ox + nx * d - ny * k, oy + ny * d + nx * k)),
                               int(move.radius * ts), 1)
    elif shape in ("primsong", "primsolo"):
        pygame.draw.circle(surface, PINK[1], c, int(rng * ts), 1)
        x, y = S(ox + nx * min(rng, dist), oy + ny * min(rng, dist))
        spr = note(PINK[2], OUT, shape == "primsolo")
        surface.blit(spr, (int(x) - 3, int(y) - 4))
    else:
        pygame.draw.circle(surface, SEA[2] if shape == "primstage" else PINK[1], c, int(1.2 * ts), 1)
    return True
