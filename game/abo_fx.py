"""Grafica della linea Snover (engine/abomasnow.py): Bufera Personale (cerchio a terra
col raggio reale, fiocchi che girano, più fitti verso il bordo), Velaurora, Grande
Inverno (sprite +15% e bordo azzurro), semi della Q, scia di neve, effetti istantanei
(STYLES), HUD della passiva e mirini.

Tutto è disegnato qui, alla bassa risoluzione del mondo; ciò che è fisso sta in
_CACHE: a ogni frame solo blit. Luce da in alto a sinistra.
"""
from __future__ import annotations

import math
import random

import pygame

import config
from engine.abomasnow import ABO_PASSIVES, RADIUS, WINTER_CAP, STEP

ICE = ((40, 74, 120), (104, 164, 214), (180, 226, 250), (244, 252, 255))
LEAF = ((28, 66, 40), (64, 136, 62), (138, 204, 92), (226, 250, 170))
AURORA = ((70, 226, 170), (92, 200, 240), (170, 130, 240))
WOOD = (92, 62, 40)
OUTLINE = (166, 232, 255)
ALLY, FOE = (110, 190, 255), (255, 110, 96)
WHITE = (255, 255, 255)
OUT = (14, 18, 30)
GROW = 1.15
WINTER_DUR = 8.0
PASSIVE_NAMES = {k: "Bufera Personale" for k in ABO_PASSIVES}
CHILL_MAX = round(WINTER_CAP / STEP)

_CACHE: dict = {}


def _h01(i, k):
    v = math.sin(i * 127.1 + k * 311.7) * 43758.5453
    return v - math.floor(v)


def _flake(k):
    """Fiocco: 0 = granello, 1 = crocetta di 3 px, 2 = fiocco di 5 px."""
    key = ("flake", k)
    if key not in _CACHE:
        n = (2, 3, 5)[k]
        s = pygame.Surface((n + 1, n + 1), pygame.SRCALPHA)
        c = n // 2
        if k == 0:
            s.fill(ICE[2], (0, 0, 2, 2))
            s.set_at((0, 0), ICE[3])
        else:
            pygame.draw.line(s, (*ICE[1], 170), (c + 1, 1), (c + 1, n))    # ombra in basso a destra
            pygame.draw.line(s, (*ICE[1], 170), (1, c + 1), (n, c + 1))
            pygame.draw.line(s, ICE[3], (c, 0), (c, n - 1))
            pygame.draw.line(s, ICE[3], (0, c), (n - 1, c))
            if k == 2:
                for x, y in ((1, 1), (3, 1), (1, 3), (3, 3)):
                    s.set_at((x, y), ICE[2])
        _CACHE[key] = s
    return _CACHE[key]


def _dither(r, col, al):
    """Velo a scacchiera tondo di raggio r."""
    n = 2 * r + 4
    chk = _CACHE.get("chk")
    if chk is None:
        tile = pygame.Surface((2, 2), pygame.SRCALPHA)
        tile.set_at((0, 0), WHITE)
        tile.set_at((1, 1), WHITE)
        chk = pygame.Surface((320, 320), pygame.SRCALPHA)
        for y in range(0, 320, 2):
            for x in range(0, 320, 2):
                chk.blit(tile, (x, y))
        _CACHE["chk"] = chk
    s = pygame.Surface((n, n), pygame.SRCALPHA)
    pygame.draw.circle(s, (*col, al), (n // 2, n // 2), r)
    s.blit(chk, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    return s


def _storm_disc(r, foe, winter):
    """Cerchio della bufera: velo di brina e bordo pieno, tacche del colore di squadra."""
    key = ("disc", r, foe, winter)
    if key not in _CACHE:
        s = _dither(r, ICE[2], 58 if winter else 42)
        c = s.get_width() // 2
        pygame.draw.circle(s, (*ICE[0], 120), (c + 1, c + 1), r, 1)
        pygame.draw.circle(s, (*ICE[2], 230), (c, c), r, 1)
        col = FOE if foe else ALLY
        n = max(12, r // 4)
        for i in range(n):
            a = i * math.tau / n
            s.fill((*col, 255), (int(c + math.cos(a) * (r - 1)) - 1,
                                 int(c + math.sin(a) * (r - 1)) - 1, 3, 2))
        _CACHE[key] = s
    return _CACHE[key]


def _storm_pos(z, world, seen_unit):
    p = world.get(z["caster_id"]) if world is not None else None
    return p.pos if p is not None and seen_unit(p) else z["c"]


def draw_storm_ground(surface, camera, z, pos, team) -> None:
    ts = config.TILE_SIZE
    x, y = (int(v) for v in camera.world_to_screen(pos.x * ts, pos.y * ts))
    spr = _storm_disc(int(z["r"] * ts), z["team"] != team, bool(z["winter"]))
    surface.blit(spr, spr.get_rect(center=(x, y)))


def draw_storm(surface, camera, z, pos, now) -> None:
    """Fiocchi che girano attorno ad Abomasnow, sopra le unità; più fitti al bordo."""
    ts = config.TILE_SIZE
    x, y = camera.world_to_screen(pos.x * ts, pos.y * ts)
    r = z["r"] * ts
    W, H = surface.get_size()
    if x + r < 0 or x - r > W or y + r < 0 or y - r > H:
        return
    n = int(z["r"] * z["r"] * (5.5 if z["winter"] else 6.5)) + 14
    spin = 1.5 if z["winter"] else 1.1
    for i in range(n):
        q = 1.0 - 0.85 * _h01(i, 1) ** 4.5                # quasi tutti vicino al bordo
        a = _h01(i, 2) * math.tau + now * spin * (0.8 + 0.5 * _h01(i, 3))
        bob = 3.0 * math.sin(now * 3.0 + i)
        k = 2 if i % 9 == 0 else 1 if i % 3 == 0 else 0
        surface.blit(_flake(k), (int(x + math.cos(a) * q * r) - k,
                                 int(y + math.sin(a) * q * r + bob * (1.0 - q)) - k))
    for i in range(10 if z["winter"] else 6):             # raffiche: archi sul bordo
        q = (0.78 + 0.2 * _h01(i, 7)) * r
        a = _h01(i, 8) * math.tau + now * spin * (1.6 + _h01(i, 9))
        pts = [(x + math.cos(a + j * 0.1) * q, y + math.sin(a + j * 0.1) * q) for j in range(5)]
        pygame.draw.lines(surface, ICE[2 + i % 2], False, pts, 1)
    if z["veil"]:
        _draw_veil(surface, x, y, r, now)


def _curtain(k):
    """Colonna di Velaurora: luce piena in basso, che si spegne salendo."""
    key = ("cur", k)
    if key not in _CACHE:
        s = pygame.Surface((3, 24), pygame.SRCALPHA)
        for y in range(24):
            f = (y // 4) / 5
            s.fill((*AURORA[k], int(20 + 170 * f)), (0, y, 3, 1))
        s.fill((*WHITE, 200), (0, 22, 2, 1))
        _CACHE[key] = s
    return _CACHE[key]


def _draw_veil(surface, x, y, r, now) -> None:
    n = max(24, int(math.tau * r / 5))
    for i in range(n):
        a = i * math.tau / n
        w = 0.5 + 0.5 * math.sin(a * 5 + now * 2.2)
        spr = _curtain(int((a * 3 / math.pi + now * 0.5) % 3))
        h = int(8 + 15 * w)
        surface.blit(spr, (int(x + math.cos(a) * r) - 1, int(y + math.sin(a) * r) - h),
                     (0, 24 - h, 3, h))


# --- semi e scia, a terra -------------------------------------------------------------------

def draw_seed_ground(surface, camera, s, now, team) -> None:
    """Area del seme, vista da tutti: cerchio che si riempie fino allo scoppio."""
    ts = config.TILE_SIZE
    x, y = (int(v) for v in camera.world_to_screen(s["c"].x * ts, s["c"].y * ts))
    r, foe = int(s["r"] * ts), s["team"] != team
    key = ("seedz", r, foe)
    if key not in _CACHE:
        spr = _dither(r, LEAF[1], 90)
        pygame.draw.circle(spr, (*(FOE if foe else ALLY), 240), (spr.get_width() // 2,) * 2, r, 1)
        _CACHE[key] = spr
    spr = _CACHE[key]
    surface.blit(spr, spr.get_rect(center=(x, y)))
    u = max(0.0, min(1.0, (now - s["start"]) / max(0.05, s["at"] - s["start"])))
    pygame.draw.circle(surface, LEAF[2], (x, y), max(2, int(r * u)), 1)
    if s["core"]:                                          # Radici Gelate: il centro
        pygame.draw.circle(surface, ICE[2], (x, y), int(s["core"] * ts), 1)


def _seed_sprite():
    if "seed" not in _CACHE:
        s = pygame.Surface((11, 11), pygame.SRCALPHA)
        pygame.draw.circle(s, OUT, (5, 5), 5)
        pygame.draw.circle(s, LEAF[1], (5, 5), 4)
        pygame.draw.circle(s, LEAF[2], (4, 4), 2)
        s.set_at((3, 3), LEAF[3])
        pygame.draw.line(s, WOOD, (5, 7), (7, 9))
        _CACHE["seed"] = s
    return _CACHE["seed"]


def draw_seed(surface, camera, s, now) -> None:
    ts = config.TILE_SIZE
    u = max(0.0, min(1.0, (now - s["start"]) / max(0.05, s["at"] - s["start"])))
    c, a = s["c"], s["a"]
    spr = _seed_sprite()
    if s["n"] == 0:                                        # in volo: arco
        px, py = a.x + (c.x - a.x) * u, a.y + (c.y - a.y) * u
        h = 4.0 * 1.6 * u * (1.0 - u) + 0.5 * (1.0 - u)
        x, y = camera.world_to_screen(px * ts, py * ts)
        pygame.draw.ellipse(surface, OUT, (int(x) - 3, int(y), 8, 3))
        for k in range(1, 4):
            pygame.draw.circle(surface, LEAF[1 + k % 2],
                               (int(x - (c.x - a.x) * k * 1.6), int(y - h * ts - (c.y - a.y) * k * 1.6 + k)),
                               max(1, 3 - k))
        surface.blit(spr, spr.get_rect(center=(int(x), int(y - h * ts))))
        return
    x, y = camera.world_to_screen(c.x * ts, c.y * ts)      # Seme Doppio: il secondo pulsa
    k = 1 + int(now * (4 + 8 * u)) % 2
    big = pygame.transform.scale(spr, (11 + 3 * k, 11 + 3 * k))
    surface.blit(big, big.get_rect(center=(int(x), int(y) - 4)))


def _snow(k, ally):
    """Chiazza di neve: ovale irregolare, chiara in alto a sinistra."""
    key = ("snow", k, ally)
    if key not in _CACHE:
        w, h = 36, 26
        s = pygame.Surface((w, h), pygame.SRCALPHA)
        for col, d, m in ((ICE[1], 1, 0), (ICE[2], 0, 0), (ICE[3], -1, 3)):
            for j in range(5):                             # mucchietti sparsi, non un ovale pieno
                ox, oy = int(_h01(k * 5 + j, 4) * 22), int(_h01(k * 5 + j, 5) * 15)
                bw, bh = 8 + int(_h01(k * 5 + j, 6) * 6) - m, 6 + int(_h01(k * 5 + j, 7) * 3) - m
                pygame.draw.ellipse(s, (*col, 255), (1 + ox + d, 1 + oy + d, bw, max(2, bh)))
        if ally:
            for j in range(4):
                s.fill(AURORA[0], (7 + j * 6, 6 + (j * 7) % 12, 2, 2))
        _CACHE[key] = s
    return _CACHE[key]


def draw_trail(surface, camera, t, now) -> None:
    ts = config.TILE_SIZE
    left = t["end"] - now
    if left < 0.6 and int(left * 14) % 2:                  # si scioglie: sfarfalla
        return
    seed = int(t["a"].x * 7 + t["a"].y * 13)
    n = max(1, int(t["a"].dist(t["b"]) / 0.7))
    for i in range(n):
        u = (i + 0.5) / n
        x, y = camera.world_to_screen((t["a"].x + (t["b"].x - t["a"].x) * u) * ts,
                                      (t["a"].y + (t["b"].y - t["a"].y) * u) * ts)
        spr = _snow((seed + i) % 4, bool(t.get("ally")))
        surface.blit(spr, spr.get_rect(center=(int(x), int(y))))


def draw_ground(surface, camera, m, world, now, team, seen, seen_unit) -> None:
    for t in getattr(m, "abo_trails", ()):
        if t["team"] == team or seen(t["c"]):
            draw_trail(surface, camera, t, now)
    for z in getattr(m, "abo_storms", ()):
        if z["team"] == team or seen(z["eye"]):
            draw_storm_ground(surface, camera, z, _storm_pos(z, world, seen_unit), team)
    for s in getattr(m, "abo_seeds", ()):                  # li vedono tutti
        draw_seed_ground(surface, camera, s, now, team)


def draw_air(surface, camera, m, world, now, team, seen, seen_unit) -> None:
    for z in getattr(m, "abo_storms", ()):
        if seen(z["eye"], z["team"]):
            draw_storm(surface, camera, z, _storm_pos(z, world, seen_unit), now)
    for s in getattr(m, "abo_seeds", ()):
        draw_seed(surface, camera, s, now)


# --- forme disegnate da FXSystem._draw_shapes -----------------------------------------------

SHAPES = ("aboclaw", "abosapline")


def draw_shape(overlay, s, S, ts, f, a):
    kind, t = s["kind"], 1.0 - f
    if kind == "aboclaw":                                  # attacco base: tre artigli gelati
        cx, cy = S(*s["c"])
        cy -= 0.4 * ts
        an = s["ang"] + math.pi / 2
        dx, dy = math.cos(an), math.sin(an)
        L = ts * 0.55 * min(1.0, t * 3.0)
        al = int(255 * min(1.0, f * 2.0))
        for k in (-1, 0, 1):
            ox, oy = cx + math.cos(s["ang"]) * k * 6, cy + math.sin(s["ang"]) * k * 6
            p0, p1 = (ox - dx * L, oy - dy * L), (ox + dx * L, oy + dy * L)
            pygame.draw.line(overlay, (*ICE[0], al), (p0[0] + 1, p0[1] + 1), (p1[0] + 1, p1[1] + 1), 3)
            pygame.draw.line(overlay, (*ICE[2 + (k == 0)], al), p0, p1, 2)
    elif kind == "abosapline":                             # linfa: gocce verso Abomasnow
        (ax, ay), (bx, by) = S(*s["a"]), S(*s["b"])
        for k in range(5):
            u = t * 1.5 - k * 0.1
            if not 0.0 < u < 1.0:
                continue
            x = ax + (bx - ax) * u
            y = ay + (by - ay) * u - math.sin(math.pi * u) * 0.5 * ts - 8
            r = 3 - k // 2
            pygame.draw.circle(overlay, (*LEAF[1], 255), (int(x) + 1, int(y) + 1), r)
            pygame.draw.circle(overlay, (*LEAF[2 + (k == 0)], 255), (int(x), int(y)), r)


# --- handler degli eventi -----------------------------------------------------------------------

def _bits(fx, c, n, cols, speed=1.8, life=(0.2, 0.45), up=0.4, size=(1, 2)):
    for _ in range(n):
        an, v = random.uniform(0, math.tau), random.uniform(0.4, 1.0) * speed
        fx._add(c[0], c[1], math.cos(an) * v, math.sin(an) * v * 0.7 - up,
                random.uniform(*life), random.choice(cols), random.choice(size))


def _up(c, h=0.4):
    return (c[0], c[1] - h)


def fx_claw(fx, e, col):
    a, b = e["a"], e["b"]
    fx._shape(kind="aboclaw", c=b, ang=math.atan2(b[1] - a[1], b[0] - a[0]), col=ICE[2], life=0.22)
    _bits(fx, _up(b), 7, ICE[1:], speed=2.0)


def fx_tick(fx, e, col):
    c = e.get("c")
    if c is not None:                                      # più schegge quando il bonus cresce
        _bits(fx, _up(c), 4 + min(CHILL_MAX, e.get("n", 0)), ICE[1:], speed=1.5)


def fx_boom(fx, e, col):
    c, r = e.get("c"), float(e.get("radius", 2.0))
    if c is None:
        return
    pal = ICE if e.get("cold") else LEAF
    small = 0.7 if e.get("n") else 1.0
    fx._shape(kind="impactstar", c=_up(c, 0.2), r=0.95 * small, rot=random.uniform(0, 1), n=8,
              col=pal[2], life=0.28, cols=pal[1:])
    fx._shape(kind="ring", c=c, r0=0.3, r1=r, col=LEAF[2], life=0.34, wd=0.1)
    fx._dust(c, r * 0.5, n=8)
    _bits(fx, _up(c, 0.2), int(26 * small), (*LEAF[1:], *pal[2:]), speed=4.2, size=(1, 2))


def fx_sap(fx, e, col):
    c, o = e.get("c"), e.get("o")
    if c is not None and o is not None:
        fx._shape(kind="abosapline", a=c, b=o, col=LEAF[2], life=0.5)
        _bits(fx, _up(c), 6, LEAF[1:], speed=1.6)


def fx_leech(fx, e, col):
    c, r = e.get("c"), float(e.get("radius", 3.0))
    if c is None:
        return
    fx._shape(kind="ring", c=c, r0=r, r1=0.4, col=LEAF[2], life=0.42, wd=0.08)
    if e.get("bark"):                                      # Corteccia: schegge di legno
        _bits(fx, _up(c, 0.5), 14, (WOOD, (140, 98, 62), LEAF[1]), speed=1.4, up=0.9, size=(2, 2))


def _ring(pal, r0, r1, n, up=0.8):
    def go(fx, e, col):
        c = e.get("c")
        if c is not None:
            fx._shape(kind="ring", c=_up(c, 0.2), r0=r0, r1=r1, col=pal[1], life=0.4, wd=0.08)
            _bits(fx, _up(c), n, pal, speed=1.8, up=up)
    return go


def fx_punch(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._shape(kind="impactstar", c=_up(c), r=0.8, rot=random.uniform(0, 1), n=7, col=ICE[2],
                  life=0.3, cols=ICE[1:])
        _bits(fx, _up(c), 14, ICE[1:], speed=2.6, size=(2, 2))


def fx_none(fx, e, col):
    """Il lancio si vede già dal seme in volo."""


STYLES = {
    "aboclaw": fx_claw, "abotick": fx_tick, "aboseed": fx_none, "aboboom": fx_boom,
    "abosap": fx_sap, "aboleech": fx_leech, "abopunch": fx_punch,
    "abotrail": _ring(ICE[1:], 0.3, 1.0, 14), "abowinter": _ring(ICE[1:], 0.4, 3.0, 34, 1.2),
    "aboaurora": _ring(AURORA, 0.4, RADIUS, 30, 1.2),
}


# --- disegni sulle unità --------------------------------------------------------------------------

def in_winter(u, now) -> bool:
    return getattr(u, "abo_winter_until", -1.0) > now


def grow(u, now) -> float:
    """Grande Inverno: cresce del 15% in 0,3 s, torna normale nell'ultimo quarto."""
    left = getattr(u, "abo_winter_until", -1.0) - now
    if left <= 0.0:
        return 1.0
    return 1.0 + (GROW - 1.0) * max(0.0, min(1.0, (WINTER_DUR - left) / 0.3, left / 0.25))


def draw_outline(surface, anim) -> None:
    """Bordo azzurro chiaro attorno al fotogramma appena disegnato."""
    for part in getattr(anim, "hit_parts", None) or ():
        frame, x, y = part[0], part[1], part[2]
        if frame is None:
            continue
        got = _CACHE.get(("out", id(frame)))
        if got is None:
            m = pygame.mask.from_surface(frame, 60)
            w, h = frame.get_size()
            one = m.to_surface(setcolor=(*OUTLINE, 255), unsetcolor=(0, 0, 0, 0))
            s = pygame.Surface((w + 2, h + 2), pygame.SRCALPHA)
            for dx, dy in ((0, 1), (2, 1), (1, 0), (1, 2)):
                s.blit(one, (dx, dy))
            hole = m.to_surface(setcolor=(0, 0, 0, 0), unsetcolor=(255, 255, 255, 255))
            full = pygame.Surface((w + 2, h + 2), pygame.SRCALPHA)
            full.fill((255, 255, 255, 255))
            full.fill((0, 0, 0, 0), (1, 1, w, h))
            full.blit(hole, (1, 1))
            s.blit(full, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            got = _CACHE[("out", id(frame))] = (frame, s)  # il riferimento tiene vivo l'id
        surface.blit(got[1], (x - 1, y - 1))


def draw_unit_overlay(surface, u, gx, gy, now, ts):
    r = int(getattr(u, "radius", 0.5) * ts)
    n = int(getattr(u, "abo_chill", 0))
    if n > 0:                                              # nella bufera: una tacca al secondo
        for i in range(CHILL_MAX):
            a = math.pi * (0.08 + 0.84 * i / (CHILL_MAX - 1))
            surface.fill(ICE[3] if i < n else ICE[0],
                         (int(gx + math.cos(a) * (r + 4)) - 1, int(gy + 1 + math.sin(a) * 6), 2, 2))
    if getattr(u, "abo_punch_until", -1.0) > now:          # Pugnogelo pronto
        for i in range(4):
            a = now * 5 + i * math.tau / 4
            surface.blit(_flake(2), (int(gx + math.cos(a) * (r + 5)) - 2,
                                     int(gy - r + math.sin(a) * 5) - 2))
    if getattr(u, "abo_path_until", -1.0) > now:           # Pista Comune: scatto sulla neve
        for i in range(3):
            q = (now * 3 + i / 3) % 1.0
            surface.fill(AURORA[0], (int(gx - r + i * r), int(gy + 2 - q * 6), 2, 1))


# --- interfaccia -------------------------------------------------------------------------------------

def draw_hud(surface, font, p, bx, y0, bh, now):
    """Bufera Personale: fiocco acceso o spento, raggio attuale."""
    r = float(getattr(p, "abo_radius", 0.0))
    box = pygame.Rect(bx, y0, bh, bh)
    pygame.draw.rect(surface, ICE[0], box)
    key = ("hud", r > 0.0, bh)
    if key not in _CACHE:
        ic = pygame.Surface((13, 13), pygame.SRCALPHA)
        col, sh = (ICE[3], ICE[1]) if r > 0.0 else ((112, 126, 146), (60, 72, 92))
        for off, c in ((1, sh), (0, col)):
            for x0, y0_, x1, y1 in ((6, 0, 6, 11), (1, 3, 11, 8), (1, 8, 11, 3)):
                pygame.draw.line(ic, c, (x0 + off, y0_ + off), (x1 + off, y1 + off))
            for x, y in ((5, 1), (7, 1), (5, 10), (7, 10), (1, 5), (11, 5), (1, 6), (11, 6)):
                ic.set_at((min(12, x + off), min(12, y + off)), c)
        k = max(1, (bh - 6) // 13)
        _CACHE[key] = pygame.transform.scale(ic, (13 * k, 13 * k))
    ic = _CACHE[key]
    surface.blit(ic, ic.get_rect(center=box.center))
    pygame.draw.rect(surface, OUTLINE if r > 0.0 else (110, 110, 122), box, 2)
    txt = "Bufera %s tile" % ("%.1f" % r).replace(".", ",").replace(",0", "") if r > 0.0 else "Bufera spenta"
    surface.blit(font.render(txt, True, ICE[2]), (bx - 4, y0 - 18))


# --- mirini ----------------------------------------------------------------------------------------------

def draw_aim(surface, S, ts, ox, oy, nx, ny, dist, move, radius=0.0) -> bool:
    shape = move.shape
    if not shape.startswith("abo"):
        return False
    c = tuple(int(v) for v in S(ox, oy))
    if shape == "aboseed":
        d = min(dist, move.range)
        e = tuple(int(v) for v in S(ox + nx * d, oy + ny * d))
        pygame.draw.circle(surface, (90, 90, 90), c, int(move.range * ts), 1)
        pygame.draw.circle(surface, LEAF[2], e, int(move.radius * ts), 1)
        core = float(move.effects.get("center", 0.0))
        if core:
            pygame.draw.circle(surface, ICE[2], e, int(core * ts), 1)
    elif shape == "aboleech":
        pygame.draw.circle(surface, LEAF[2], c, int((radius or RADIUS) * ts), 1)
    elif shape == "abowinter":
        pygame.draw.circle(surface, ICE[2], c, int(2 * RADIUS * ts), 1)
    elif shape == "aboaurora":
        pygame.draw.circle(surface, AURORA[0], c, int((radius or RADIUS) * ts), 1)
    else:
        pygame.draw.circle(surface, ICE[2], c, int(0.9 * ts), 1)
    return True
