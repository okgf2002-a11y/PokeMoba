"""Grafica della linea Mareanie > Toxapex: cupole (base a terra in draw_ground, sotto
le unità; guscio in draw_dome, sopra), aculei in volo e Marea Tossica
(game/world_fx.py), effetti istantanei (STYLES), forme per FXSystem._draw_shapes,
tacche delle cariche di veleno sulle unità, HUD della passiva e mirini.

Pixel art: cupole e aculei sono disegnati UNA volta a bassa risoluzione (_CACHE) e
ingranditi x2 nearest; a ogni frame solo blit. Luce da in alto a sinistra. Il bordo a
terra è il raggio VERO della cupola: azzurro i nostri, rosso i nemici.
"""
from __future__ import annotations

import math
import random

import pygame

import config

TOX = ((58, 24, 96), (122, 60, 190), (198, 124, 246), (238, 206, 255))   # veleno
SHELL = ((16, 52, 96), (36, 122, 186), (92, 204, 236), (206, 248, 255))  # zampe di Toxapex
CORAL = ((96, 28, 66), (190, 66, 100), (236, 136, 126), (255, 214, 190))
WATER = ((14, 60, 116), (34, 126, 196), (108, 206, 240), (224, 250, 255))
WHITE = (255, 255, 255)
OUT = (12, 10, 28)
FOE = (240, 84, 88)
ALLY = (110, 206, 255)

PASSIVE_NAMES = {"spinetossiche": "Spine Tossiche", "spietatezza": "Spietatezza"}

_CACHE: dict = {}


def _al(f, k=2.0):
    return max(0, min(255, int(255 * min(1.0, f * k))))


def _x2(lo):
    return pygame.transform.scale(lo, (lo.get_width() * 2, lo.get_height() * 2))


# --- cupole --------------------------------------------------------------------------

def _dome_ground(ts, r_tiles, reef, foe) -> pygame.Surface:
    """Base a terra: velo a retino e bordo a tratti sul raggio vero."""
    key = ("base", ts, r_tiles, reef, foe)
    spr = _CACHE.get(key)
    if spr is None:
        r = r_tiles * ts / 2.0
        n = int(2 * r) + 5
        c = n / 2.0
        pal = WATER if reef else TOX
        lo = pygame.Surface((n, n), pygame.SRCALPHA)
        for y in range(n):
            for x in range(n):
                d = math.hypot(x + 0.5 - c, y + 0.5 - c) / r
                if d >= 1.0:
                    continue
                if d > 0.86:
                    lo.set_at((x, y), (*pal[0], 120))
                elif (x + y) % 2 == 0:
                    lo.set_at((x, y), (*pal[0], 74))
        steps = int(math.tau * r * 1.5)
        dash = 40 if reef else 24
        for i in range(steps):
            an = i * math.tau / steps
            if (i * dash // steps) % 2 == 0:
                for k in (0.0, 1.0):
                    lo.set_at((int(c + math.cos(an) * (r - k)), int(c + math.sin(an) * (r - k))),
                              (*(FOE if foe else ALLY), 235))
        spr = _CACHE[key] = _x2(lo)
    return spr


def _dome_shell(ts, r_tiles) -> pygame.Surface:
    """Guscio del Fortino: dodici zampe ad arco dal centro (alzato: è una cupola vista
    dall'alto) fino al bordo, con l'aculeo che sporge. Il mezzo resta trasparente."""
    key = ("shell", ts, r_tiles)
    spr = _CACHE.get(key)
    if spr is None:
        r = r_tiles * ts / 2.0
        pad = 7
        n = int(2 * r) + 2 * pad
        c = n / 2.0
        lo = pygame.Surface((n, n), pygame.SRCALPHA)
        # velo del guscio: spicchio in luce in alto a sinistra, ombra in basso a destra
        for y in range(n):
            for x in range(n):
                dx, dy = (x + 0.5 - c) / r, (y + 0.5 - c) / r
                d = math.hypot(dx, dy)
                if d >= 1.0:
                    continue
                lit = -(dx + dy) / 1.414
                if d > 0.72 and lit > 0.45 and (x + y) % 2 == 0:
                    lo.set_at((x, y), (*SHELL[3], 130))
                elif d > 0.80 and lit < -0.35 and (x + y) % 2 == 0:
                    lo.set_at((x, y), (*SHELL[0], 130))
        top = (c, c - r * 0.30)
        for i in range(12):
            an = (i + 0.5) * math.tau / 12
            ca, sa = math.cos(an), math.sin(an)
            lit = ca + sa < 0.25
            col = SHELL[2] if lit else SHELL[1]
            # zampa: curva dalla cima al bordo, solo il terzo esterno (il centro è libero)
            pts = []
            for k in range(33):
                u = 0.66 + 0.34 * k / 32
                pts.append((top[0] + (c + ca * r - top[0]) * u,
                            top[1] + (c + sa * r - top[1]) * u - r * 0.10 * math.sin(math.pi * u),
                            0.4 + 1.5 * k / 32))
            for x, y, w in pts:
                pygame.draw.circle(lo, OUT, (x, y), w + 1.1)
            for x, y, w in pts:
                pygame.draw.circle(lo, col, (x, y), w)
            for x, y, w in pts[4:]:            # filo di luce sul lato in alto a sinistra
                lo.set_at((int(x - w * 0.6), int(y - w * 0.6)), SHELL[3] if lit else SHELL[2])
            bx, by = c + ca * r, c + sa * r          # aculeo sul bordo
            for g, cc in ((1, OUT), (0, TOX[2] if lit else TOX[1])):
                pygame.draw.polygon(lo, cc, [
                    (bx + ca * (5 + g), by + sa * (5 + g)),
                    (bx - sa * (2 + g) - ca * g, by + ca * (2 + g) - sa * g),
                    (bx + sa * (2 + g) - ca * g, by - ca * (2 + g) - sa * g)])
            lo.set_at((int(bx + ca * 3), int(by + sa * 3)), TOX[3])
        spr = _CACHE[key] = _x2(lo)
    return spr


def _coral(var) -> pygame.Surface:
    """Un ciuffo di corallo del bordo della Barriera."""
    key = ("coral", var)
    spr = _CACHE.get(key)
    if spr is None:
        lo = pygame.Surface((15, 17), pygame.SRCALPHA)
        pal = (CORAL, ((92, 44, 130), (170, 96, 214), (222, 164, 250), (248, 224, 255)),
               ((122, 62, 30), (200, 120, 56), (238, 180, 98), (255, 230, 176)))[var % 3]
        arms = (((7, 15, 7, 4), (7, 11, 3, 7), (7, 9, 11, 5), (3, 7, 3, 4), (11, 5, 11, 3)),
                ((6, 15, 5, 5), (6, 12, 10, 8), (10, 8, 10, 4), (5, 8, 2, 5)),
                ((7, 15, 8, 6), (7, 12, 3, 9), (3, 9, 3, 6), (8, 9, 12, 7), (12, 7, 12, 5)))[var % 3]
        for g, col in ((2, OUT), (1, pal[1])):
            for x0, y0, x1, y1 in arms:
                pygame.draw.line(lo, col, (x0, y0), (x1, y1), 1 + g)
                pygame.draw.circle(lo, col, (x1, y1), g)
        for x0, y0, x1, y1 in arms:                   # luce a sinistra, ombra a destra
            pygame.draw.line(lo, pal[2], (x0 - 1, y0 - 1), (x1 - 1, y1), 1)
            lo.set_at((x1 - 1, y1 - 1), pal[3])
        spr = _CACHE[key] = _x2(lo)
    return spr


def _reef_shell(ts, r_tiles) -> pygame.Surface:
    """Velo d'acqua della Barriera: solo due riflessi ad arco vicino al bordo."""
    key = ("reef", ts, r_tiles)
    spr = _CACHE.get(key)
    if spr is None:
        r = r_tiles * ts / 2.0
        n = int(2 * r) + 4
        c = n / 2.0
        lo = pygame.Surface((n, n), pygame.SRCALPHA)
        for rad, a0, a1, col, al in ((0.93, 3.35, 4.55, WATER[3], 220), (0.90, 3.55, 4.25, WATER[2], 190),
                                     (0.93, 4.70, 4.85, WATER[3], 220), (0.93, 0.35, 1.25, WATER[0], 190)):
            steps = int(r * (a1 - a0) * 2)
            for i in range(steps):
                an = a0 + (a1 - a0) * i / steps
                pygame.draw.circle(lo, (*col, al), (c + math.cos(an) * r * rad, c + math.sin(an) * r * rad), 1)
        spr = _CACHE[key] = _x2(lo)
    return spr


def _grow(z, now) -> float:
    return max(0.2, min(1.0, (now - z["start"]) / 0.16))


def _center(camera, z, ts):
    x, y = camera.world_to_screen(z["c"].x * ts, z["c"].y * ts)
    return int(x), int(y)


def _reef_corals(z, ts):
    r = z["r"] * ts
    n = 22
    for i in range(n):
        an = i * math.tau / n + 0.11 * math.sin(i * 2.7)
        yield i, math.cos(an) * r, math.sin(an) * r


def draw_ground(surface, camera, m, now, team) -> None:
    """Base delle cupole, sotto le unità (le vedono tutte e due le squadre)."""
    ts = config.TILE_SIZE
    for z in getattr(m, "tox_domes", ()):
        x, y = _center(camera, z, ts)
        reef = z["kind"] == "reef"
        img = _dome_ground(ts, z["r"], reef, z["team"] != team)
        g = _grow(z, now)
        if g < 1.0:
            w = max(2, int(img.get_width() * g))
            img = pygame.transform.scale(img, (w, w))
        surface.blit(img, img.get_rect(center=(x, y)))
        if reef:                          # coralli del lato alto: dietro alle unità
            for i, dx, dy in _reef_corals(z, ts):
                if dy < 0:
                    spr = _coral(i)
                    surface.blit(spr, (x + dx * g - 15, y + dy * g - 28))


def draw_dome(surface, camera, z, now, team) -> None:
    """Guscio sopra le unità; lampeggia nell'ultimo mezzo secondo."""
    ts = config.TILE_SIZE
    x, y = _center(camera, z, ts)
    left, g = z["end"] - now, _grow(z, now)
    dim = left < 0.5 and int(now * 12) % 2
    if z["kind"] == "reef":
        for i, dx, dy in _reef_corals(z, ts):
            if dy >= 0:
                spr = _coral(i)
                surface.blit(spr, (x + dx * g - 15, y + dy * g - 28))
        if g >= 1.0 and not dim:
            spr = _reef_shell(ts, z["r"])
            surface.blit(spr, spr.get_rect(center=(x, y)))
            r = z["r"] * ts
            for i in range(9):            # bolle che salgono dentro la barriera
                u = (now * 0.45 + i * 0.37) % 1.0
                an = i * 2.4
                bx = x + math.cos(an) * r * 0.75 + math.sin(now * 3 + i) * 3
                by = y + math.sin(an) * r * 0.7 - u * 30
                q = 2 + i % 3
                pygame.draw.circle(surface, WATER[2], (int(bx), int(by)), q, 1)
                surface.fill(WHITE, (int(bx) - 1, int(by) - 1, 1, 1))
        return
    if dim:
        return
    spr = _dome_shell(ts, z["r"])
    if g < 1.0:
        w = max(2, int(spr.get_width() * g))
        spr = pygame.transform.scale(spr, (w, w))
    surface.blit(spr, spr.get_rect(center=(x, y)))


# --- colpi in volo -----------------------------------------------------------------------

_SHOT_PAL = {"toxspike": TOX, "toxshock": ((92, 20, 92), (196, 48, 176), (255, 140, 224), WHITE),
             "toxclamp": WATER}


def _spike_sprite(ang, fx) -> pygame.Surface:
    k = int(round(ang / (math.tau / 16))) % 16
    key = ("spike", k, fx)
    spr = _CACHE.get(key)
    if spr is None:
        a = k * math.tau / 16
        ca, sa = math.cos(a), math.sin(a)
        pal = _SHOT_PAL.get(fx, TOX)
        lo = pygame.Surface((21, 21), pygame.SRCALPHA)

        def P(u, v):
            return (10 + ca * u - sa * v, 10 + sa * u + ca * v)
        up = 1 if -sa + ca < 0 else -1               # fianco in alto a sinistra
        if fx == "toxclamp":                         # due chele che si chiudono
            for g, cols in ((1, (OUT, OUT)), (0, (pal[1], pal[2]))):
                for sg in (1, -1):
                    c = cols[1] if sg == up else cols[0]
                    pygame.draw.polygon(lo, c, [P(8 + g, sg * 1), P(3, sg * (6 + g)), P(-5 - g, sg * (5 + g)),
                                                P(-2, sg * (2 - g)), P(4, sg * (2.5 - g))])
            pygame.draw.line(lo, pal[3], P(5, up * 4), P(-2, up * 4.5), 1)
        else:                                        # aculeo: lungo, col fianco in ombra
            for g, c in ((1, OUT), (0, pal[1])):
                pygame.draw.polygon(lo, c, [P(9 + g, 0), P(-4, 3 + g), P(-7 - g, 0), P(-4, -3 - g)])
            pygame.draw.polygon(lo, pal[2], [P(9, 0), P(-4, 3 * up), P(-6, 0)])
            pygame.draw.line(lo, pal[3], P(6, 0), P(-3, up), 1)
        spr = _CACHE[key] = _x2(lo)
    return spr


def draw_shot(surface, camera, sh, now) -> None:
    ts = config.TILE_SIZE
    p, d = sh["pos"], sh["dir"]
    x, y = camera.world_to_screen(p.x * ts, p.y * ts)
    pal = _SHOT_PAL.get(sh.get("fx"), TOX)
    pygame.draw.ellipse(surface, (12, 12, 20), (int(x) - 5, int(y) + 1, 12, 4))
    y -= int(0.4 * ts)
    for i in range(1, 6):                            # gocce della scia
        q = 5 - i * 0.7
        wob = math.sin(now * 34 + i * 2.1) * 2.5
        surface.fill(pal[2 if i < 3 else 1], (int(x - d.x * 7 * i - d.y * wob - q / 2),
                                              int(y - d.y * 7 * i + d.x * wob - q / 2), int(q), int(q)))
    spr = _spike_sprite(math.atan2(d.y, d.x), sh.get("fx"))
    surface.blit(spr, spr.get_rect(center=(int(x), int(y))))


def draw_tide(surface, camera, w, now) -> None:
    """Marea Tossica: cresta d'acqua viola che si allarga. Bassa risoluzione x2."""
    ts = config.TILE_SIZE
    x, y = camera.world_to_screen(w["c"].x * ts, w["c"].y * ts)
    r = w["r"] * ts / 2.0
    n = int(2 * r) + 20
    c = n / 2.0
    lo = pygame.Surface((n, n), pygame.SRCALPHA)
    pygame.draw.circle(lo, (*TOX[0], 60), (c, c), r)
    lobes = max(12, int(math.tau * r / 4.5))
    ring = []
    for i in range(lobes):                           # cresta: lobi che si toccano
        an = i * math.tau / lobes + w["r"] * 0.25
        k = r - 2 + 1.6 * math.sin(i * 1.9 + now * 16)
        ca, sa = math.cos(an), math.sin(an)
        ring.append((c + ca * k, c + sa * k, ca, sa))
    for rad, back, col in ((5, 5, (*TOX[0], 200)), (5, 0, OUT), (4, 0, TOX[1])):
        for px, py, ca, sa in ring:
            pygame.draw.circle(lo, col, (px - ca * back, py - sa * back), rad)
    for i, (px, py, ca, sa) in enumerate(ring):      # schiuma sul fronte, più viva in luce
        lit = ca + sa < 0.3
        pygame.draw.circle(lo, TOX[2] if lit else (150, 84, 212), (px + ca * 1.5 - 0.5, py + sa * 1.5 - 0.5), 2)
        if lit or i % 3 == 0:
            lo.fill(TOX[3], (int(px + ca * 3), int(py + sa * 3), 1, 1))
    spr = _x2(lo)
    surface.blit(spr, spr.get_rect(center=(int(x), int(y))))


# --- forme disegnate da FXSystem._draw_shapes ------------------------------------------------

SHAPES = ("toxjab", "toxsplat", "toxclampbite", "toxshards", "toxflow")


def draw_shape(overlay, s, S, ts, f, a):
    kind, t = s["kind"], 1.0 - f
    al = _al(f, 2.4)
    if kind == "toxjab":
        # Attacco base: una zampa aguzza che affonda verso il bersaglio.
        ax, ay = S(*s["a"])
        bx, by = S(*s["b"])
        L = math.hypot(bx - ax, by - ay) or 1.0
        ux, uy = (bx - ax) / L, (by - ay) / L
        ax, ay, by = ax, ay - 0.3 * ts, by - 0.3 * ts
        reach = L * min(1.0, 0.45 + t * 2.4)
        tip = (ax + ux * reach, ay + uy * reach)
        base = (ax + ux * L * 0.2, ay + uy * L * 0.2)
        for g, c in ((2, OUT), (0, SHELL[1])):
            w = 4 + g
            pygame.draw.polygon(overlay, (*c, al), [
                (tip[0] + ux * g, tip[1] + uy * g), (base[0] - uy * w, base[1] + ux * w),
                (base[0] + uy * w, base[1] - ux * w)])
        sg = 1 if -uy + ux < 0 else -1
        pygame.draw.polygon(overlay, (*SHELL[2], al), [tip, (base[0] - uy * 4 * sg, base[1] + ux * 4 * sg), base])
        pygame.draw.circle(overlay, (*TOX[2], al), (int(tip[0]), int(tip[1])), 3)
    elif kind == "toxsplat":
        # Schizzo di veleno: gocce tonde che volano fuori e ricadono.
        cx, cy = S(*s["c"])
        R, pal, rnd = s["r"] * ts, s["pal"], random.Random(s["seed"])
        for i in range(s.get("n", 9)):
            an = i * math.tau / s.get("n", 9) + rnd.uniform(-0.3, 0.3)
            d = R * rnd.uniform(0.6, 1.0) * min(1.0, t * 2.2)
            x, y = cx + math.cos(an) * d, cy + math.sin(an) * d * 0.8 - math.sin(math.pi * t) * 7
            q = max(1, int(rnd.uniform(2.5, 5.0) * (0.4 + 0.6 * f)))
            pygame.draw.circle(overlay, (*OUT, al), (int(x), int(y)), q + 1)
            pygame.draw.circle(overlay, (*pal[1 + i % 2], al), (int(x), int(y)), q)
            overlay.fill((*pal[3], al), (int(x) - q // 2 - 1, int(y) - q // 2 - 1, 2, 2))
    elif kind == "toxclampbite":
        # Tenaglia: due valve che si chiudono sul bersaglio.
        cx, cy = S(*s["c"])
        op = max(0.0, 1.0 - t * 3.2)
        for sg in (-1, 1):                          # mezza luna con tre denti all'interno
            x = cx + sg * (2 + 13 * op)
            back = [(x + sg * 15 * math.sin(k * math.pi / 8), cy - 14 + 28 * k / 8) for k in range(9)]
            teeth = [(x + sg * (7 if k % 2 else 1), cy + 14 - 28 * k / 6) for k in range(1, 6)]
            pygame.draw.polygon(overlay, (*(WATER[2] if sg < 0 else WATER[1]), al), back + teeth)
            pygame.draw.polygon(overlay, (*OUT, al), back + teeth, 2)
            if sg < 0:
                pygame.draw.lines(overlay, (*WATER[3], al), False, [(px + 3, py) for px, py in back[2:5]], 2)
    elif kind == "toxshards":
        # Cupola che finisce: pezzi del bordo che si staccano.
        cx, cy = S(*s["c"])
        R, pal = s["r"] * ts * (1.0 + 0.14 * t), s["pal"]
        n = int(s["r"] * 7)
        for i in range(n):
            an = i * math.tau / n
            x, y = cx + math.cos(an) * R, cy + math.sin(an) * R + 10 * t * t
            q = 2 + (i * 7) % 4
            overlay.fill((*OUT, al), (int(x) - q // 2 + 1, int(y) - q // 2 + 1, q, q))
            overlay.fill((*pal[1 + i % 2], al), (int(x) - q // 2, int(y) - q // 2, q, q))
    elif kind == "toxflow":
        # Riparo: scia d'acqua dal punto di partenza a quello d'arrivo.
        ax, ay = S(*s["a"])
        bx, by = S(*s["b"])
        L = math.hypot(bx - ax, by - ay)
        n = max(2, int(L / 7))
        for i in range(n + 1):
            u = i / n
            if u < t * 1.2 - 0.2:
                continue
            x = ax + (bx - ax) * u - (by - ay) / max(1.0, L) * math.sin(i * 1.3) * 4
            y = ay + (by - ay) * u + (bx - ax) / max(1.0, L) * math.sin(i * 1.3) * 4
            q = 3 + int(5 * u)
            pygame.draw.circle(overlay, (*WATER[0], al), (int(x) + 1, int(y) + 1), q)
            pygame.draw.circle(overlay, (*WATER[1], al), (int(x), int(y)), q)
            pygame.draw.circle(overlay, (*WATER[2], al), (int(x) - 1, int(y) - 1), max(1, q - 3))


# --- handler degli eventi -----------------------------------------------------------------------

def _bits(fx, c, n, cols, speed=1.8, life=(0.2, 0.45), up=0.5, size=(1, 2)):
    for _ in range(n):
        an = random.uniform(0, math.tau)
        v = random.uniform(0.4, 1.0) * speed
        fx._add(c[0], c[1], math.cos(an) * v, math.sin(an) * v * 0.7 - up,
                random.uniform(*life), random.choice(cols), random.choice(size))


def _splat(fx, c, r, pal, n=9, life=0.36):
    fx._shape(kind="toxsplat", c=(c[0], c[1] - 0.35), r=r, pal=pal, col=pal[1], life=life, n=n,
              seed=random.randrange(9999))


def fx_toxjab(fx, e, col):
    a, b = e.get("a"), e.get("b")
    if a is not None and b is not None:
        fx._shape(kind="toxjab", a=a, b=b, col=SHELL[1], life=0.2)
        _bits(fx, (b[0], b[1] - 0.3), 5, TOX[1:])


def fx_toxlaunch(fx, e, col):
    c = e.get("c") or e.get("a")
    if c is not None:
        _bits(fx, (c[0], c[1] - 0.4), 6, TOX[1:])


def fx_toxspikehit(fx, e, col):
    if e.get("c") is not None:
        _splat(fx, e["c"], 0.75, TOX)


def fx_toxshockhit(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    n = int(e.get("n", 0))                 # più cariche consumate, più grande
    pal = _SHOT_PAL["toxshock"]
    _splat(fx, c, 0.8 + 0.3 * n, pal, n=8 + 4 * n, life=0.4)
    if n:
        fx._shape(kind="ring", c=(c[0], c[1] - 0.3), r0=0.2, r1=0.7 + 0.3 * n, col=pal[2],
                  life=0.28, wd=0.1)


def fx_toxclamphit(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._shape(kind="toxclampbite", c=(c[0], c[1] - 0.35), col=WATER[1], life=0.45)
        _bits(fx, (c[0], c[1] - 0.35), 10, WATER[1:], speed=2.2)


def fx_toxfizz(fx, e, col):
    if e.get("c") is not None:
        _splat(fx, e["c"], 0.4, TOX, n=5, life=0.25)


def fx_toxstack(fx, e, col):
    c = e.get("c")
    if c is not None:
        _bits(fx, (c[0], c[1] - 0.5), 4 + 2 * int(e.get("n", 1)), TOX[1:], speed=0.9, up=1.1,
              life=(0.3, 0.55), size=(2, 2))


def fx_toxshelter(fx, e, col):
    a, b = e.get("a"), e.get("b")
    if a is None or b is None:
        return
    fx._shape(kind="toxflow", a=a, b=b, col=WATER[1], life=0.4)
    for c in (b, e.get("t")):
        if c is not None:
            fx._shape(kind="ring", c=(c[0], c[1] - 0.2), r0=0.9, r1=0.5, col=WATER[2], life=0.3, wd=0.1)


def fx_toxcalm(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._shape(kind="ring", c=c, r0=0.2, r1=1.0, col=WATER[3], life=0.5, wd=0.08)
        _bits(fx, c, 16, WATER[1:], speed=1.0, up=1.8, life=(0.4, 0.7), size=(2, 2))


def fx_toxrise(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._dust(c, 0.6, n=8)


def fx_toxblock(fx, e, col):
    """Proiettile fermato: lampo e schegge sul bordo."""
    c = e.get("c")
    if c is None:
        return
    pal = CORAL if e.get("reef") else SHELL
    fx._shape(kind="flash", c=c, r=0.45, col=pal[3], life=0.12)
    fx._shape(kind="ring", c=c, r0=0.1, r1=0.75, col=pal[2], life=0.28, wd=0.12)
    _bits(fx, c, 12, pal[1:], speed=3.0, life=(0.2, 0.4), size=(2, 2))


def fx_toxdomeend(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._shape(kind="toxshards", c=c, r=e.get("radius", 2.5), pal=CORAL if e.get("reef") else SHELL,
                  col=SHELL[1], life=0.4)


def fx_toxpush(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._shape(kind="ring", c=(c[0], c[1] - 0.3), r0=0.2, r1=0.9, col=TOX[2], life=0.25, wd=0.12)
        _bits(fx, (c[0], c[1] - 0.3), 10, (*TOX[1:], SHELL[2]), speed=2.8)


def fx_toxtide(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._shape(kind="flash", c=c, r=1.0, col=TOX[2], life=0.14)
        _bits(fx, c, 20, TOX[1:], speed=5.0, life=(0.3, 0.55), size=(2, 2))


STYLES = {
    "toxjab": fx_toxjab, "toxspike": fx_toxlaunch, "toxshock": fx_toxlaunch, "toxclamp": fx_toxlaunch,
    "toxspikehit": fx_toxspikehit, "toxshockhit": fx_toxshockhit, "toxclamphit": fx_toxclamphit,
    "toxfizz": fx_toxfizz, "toxstack": fx_toxstack, "toxshelter": fx_toxshelter, "toxcalm": fx_toxcalm,
    "toxbunker": fx_toxrise, "toxreef": fx_toxrise, "toxblock": fx_toxblock,
    "toxdomeend": fx_toxdomeend, "toxpush": fx_toxpush, "toxtide": fx_toxtide,
}


# --- disegni sulle unità ------------------------------------------------------------------------------

def _drop(surface, x, y, on=True):
    """Goccia di veleno 7x9 (una per carica)."""
    pygame.draw.polygon(surface, OUT, [(x, y - 6), (x + 4, y), (x, y + 4), (x - 4, y)])
    pygame.draw.circle(surface, OUT, (x, y + 1), 4)
    pygame.draw.polygon(surface, TOX[2] if on else TOX[0], [(x, y - 4), (x + 2, y), (x - 2, y)])
    pygame.draw.circle(surface, TOX[2] if on else TOX[0], (x, y + 1), 3)
    if on:
        surface.fill(WHITE, (x - 2, y, 1, 2))


def draw_unit_overlay(surface, u, gx, gy, now, ts):
    r = int(getattr(u, "radius", 0.5) * ts)
    n = int(getattr(u, "tox_stacks", 0))
    if n > 0:                                 # cariche: gocce ai piedi, a destra
        for i in range(n):
            _drop(surface, gx + r + 6 + i * 9, gy - 2)
    if getattr(u, "tox_share_until", -1.0) > now:
        # Corazza Condivisa: tre piastre che girano attorno all'alleato.
        cy = gy - int(r * 0.7)
        for i in range(3):
            an = now * 2.2 + i * math.tau / 3
            x, y = int(gx + math.cos(an) * (r + 8)), int(cy + math.sin(an) * (r + 3))
            pygame.draw.polygon(surface, OUT, [(x - 5, y - 6), (x + 5, y - 6), (x + 5, y + 1), (x, y + 7), (x - 5, y + 1)])
            pygame.draw.polygon(surface, SHELL[1], [(x - 3, y - 4), (x + 3, y - 4), (x + 3, y), (x, y + 5), (x - 3, y)])
            pygame.draw.polygon(surface, SHELL[2], [(x - 3, y - 4), (x, y - 4), (x, y + 5), (x - 3, y)])


# --- interfaccia -----------------------------------------------------------------------------------------

def draw_hud(surface, font, p, bx, y0, bh, now):
    """Passiva: aculeo (Mareanie) o corona di aculei (Toxapex)."""
    box = pygame.Rect(bx, y0, bh, bh)
    pygame.draw.rect(surface, (24, 18, 38), box)
    c = box.center
    if p.passive_id == "spietatezza":
        for i in range(8):
            an = i * math.tau / 8 + 0.2
            ca, sa = math.cos(an), math.sin(an)
            R = bh * 0.42
            pygame.draw.polygon(surface, SHELL[2] if ca + sa < 0.2 else SHELL[1], [
                (c[0] + ca * R, c[1] + sa * R), (c[0] - sa * 4 + ca * 5, c[1] + ca * 4 + sa * 5),
                (c[0] + sa * 4 + ca * 5, c[1] - ca * 4 + sa * 5)])
    _drop(surface, c[0], c[1])
    pygame.draw.rect(surface, TOX[2], box, 2)
    surface.blit(font.render(PASSIVE_NAMES.get(p.passive_id, ""), True, TOX[2]), (bx - 4, y0 - 18))


# --- mirini --------------------------------------------------------------------------------------------------

def draw_aim(surface, S, ts, ox, oy, nx, ny, dist, move) -> bool:
    """Mirino delle mosse della linea. Ritorna False se la forma non è sua."""
    shape, rng = move.shape, move.range
    if not shape.startswith("tox"):
        return False
    cx, cy = S(ox, oy)
    if shape == "toxspike":
        col = _SHOT_PAL.get(move.fx, TOX)[2]
        ex, ey = ox + nx * rng, oy + ny * rng
        px, py = -ny * move.radius, nx * move.radius
        for sg in (1, -1):
            pygame.draw.line(surface, col, S(ox + px * sg, oy + py * sg), S(ex + px * sg, ey + py * sg), 1)
        pygame.draw.line(surface, col, S(ex + px, ey + py), S(ex - px, ey - py), 1)
    elif shape == "toxshelter":              # portata e punto: va dall'alleato più vicino
        pygame.draw.circle(surface, WATER[2], (int(cx), int(cy)), int(rng * ts), 1)
        d = min(dist, rng)
        x, y = S(ox + nx * d, oy + ny * d)
        pygame.draw.circle(surface, WATER[3], (int(x), int(y)), int(0.6 * ts), 1)
    else:                                    # cupole e Marea: attorno a sé
        col = WATER[2] if shape == "toxreef" else TOX[2]
        pygame.draw.circle(surface, col, (int(cx), int(cy)), int(move.radius * ts), 1)
        if shape == "toxreef":               # oltre questo cerchio la barriera cade
            pygame.draw.circle(surface, CORAL[2], (int(cx), int(cy)),
                               int(float(move.effects.get("leash", 3.0)) * ts), 1)
    return True
