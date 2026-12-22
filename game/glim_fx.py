"""Grafica della linea Glimmet > Glimmora: cristalli a terra (draw_ground, sotto le
unità), schegge in volo e carica di Raggiometeora (game/world_fx.py), effetti
istantanei (handler registrati in FXSystem._FX_STYLES), forme per
FXSystem._draw_shapes, disegni sulle unità (scudo di Agodifesa, Raggiometeora),
HUD della passiva e mirini.

Pixel art: i cristalli sono disegnati UNA volta a bassa risoluzione (_CACHE) e
ingranditi x2 nearest; a ogni frame solo blit. Luce da in alto a sinistra (faccia
sinistra chiara), ombra in basso a destra. Il cerchio a terra è il raggio VERO del
contatto (1 tile): azzurro i propri/alleati, rosso quelli nemici.
"""
from __future__ import annotations

import math
import random

import pygame

import config

GEM = ((14, 26, 84), (22, 70, 190), (54, 142, 246), (150, 226, 255))   # scuro .. luce
TOX = ((62, 22, 92), (138, 58, 184), (206, 130, 240))                 # veleno
METEOR = ((92, 40, 20), (226, 120, 48), (255, 212, 130))              # Raggiometeora
ROCK = ((52, 46, 58), (112, 102, 120))
ACID = ((58, 72, 18), (150, 196, 50), (226, 246, 140))
WHITE = (255, 255, 255)
OUT = (10, 10, 28)
FOE = (240, 84, 88)
ALLY = (110, 206, 255)

PASSIVE_NAMES = {"mantossina": "Mantossina", "fiorituraminerale": "Fioritura Min."}
DEBRIS_CD = {"mantossina": 5.0, "fiorituraminerale": 3.0}
ARM = 0.5

_CACHE: dict = {}


def _al(f, k=2.0):
    return max(0, min(255, int(255 * min(1.0, f * k))))


def _prism(s, x, base, w, h, lean=0):
    """Un cristallo: prisma appuntito a 3 facce (luce, piena, ombra), base in (x, base)."""
    tip = (x + lean, base - h)
    sh = base - int(h * 0.62)
    L, R = x - w, x + w
    pygame.draw.polygon(s, GEM[1], [(L, base), (L + lean // 2, sh), tip, (R + lean // 2, sh), (R, base)])
    pygame.draw.polygon(s, GEM[2], [(L, base), (L + lean // 2, sh), tip, (x, base)])
    pygame.draw.polygon(s, GEM[0], [(x + max(1, w // 2), base), (x + max(1, w // 2) + lean // 2, sh),
                                    (R + lean // 2, sh), (R, base)])
    pygame.draw.line(s, GEM[3], (L + 1, base - 2), (L + 1 + lean // 2, sh), 1)
    s.set_at(tip, WHITE)


def _outlined(s):
    """Contorno scuro di 1 px attorno alla sagoma."""
    m = pygame.mask.from_surface(s)
    o = pygame.Surface(s.get_size(), pygame.SRCALPHA)
    sil = m.to_surface(setcolor=OUT, unsetcolor=(0, 0, 0, 0))
    for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        o.blit(sil, d)
    o.blit(s, (0, 0))
    return o


def crystal_sprite(var: int, grow: int, flash: bool = False) -> pygame.Surface:
    """Gruppo di cristalli: `var` 0-2, `grow` 0-3 (spunta dal terreno)."""
    key = ("cr", var, grow, flash)
    spr = _CACHE.get(key)
    if spr is None:
        k = (0.3, 0.55, 0.8, 1.0)[grow]
        lo = pygame.Surface((16, 16), pygame.SRCALPHA)
        sets = (((4, 12, 1, 6, -2), (12, 12, 1, 7, 2), (8, 13, 2, 11, 0)),
                ((11, 12, 1, 6, 2), (6, 12, 2, 10, -1)),
                ((4, 12, 1, 7, -1), (9, 12, 2, 10, 1), (12, 13, 1, 4, 2)))[var]
        for x, b, w, h, lean in sets:
            _prism(lo, x, b, w, max(3, int(h * k)), lean if grow > 1 else 0)
        for x, y, c in ((3, 13, 0), (6, 13, 1), (10, 13, 0), (12, 12, 1)):   # zolle alla base
            lo.fill(ROCK[c], (x, y, 2, 1))
        lo = _outlined(lo)
        if flash:
            lo.fill((110, 100, 70, 0), special_flags=pygame.BLEND_RGBA_ADD)   # si accende
        spr = _CACHE[key] = pygame.transform.scale(lo, (32, 32))
    return spr


def _decal(ts: int, foe: bool, seed: int) -> pygame.Surface:
    """Terreno avvelenato: vene viola che escono dal cristallo e bordo a tratti sul
    raggio vero del contatto (1 tile). Bassa risoluzione x2."""
    key = ("dec", ts, foe, seed % 3)
    spr = _CACHE.get(key)
    if spr is None:
        r = max(4, ts // 2)
        n = 2 * r + 3
        c = r + 1
        lo = pygame.Surface((n, n), pygame.SRCALPHA)
        for y in range(n):
            for x in range(n):
                d = math.hypot(x - c, y - c) / r
                if d < 0.97 and (d < 0.55 or (x + y) % 2 == 0):
                    lo.set_at((x, y), (*TOX[0], 96 if d < 0.55 else 70))
        rnd = random.Random(seed % 3)
        for i in range(6):
            an = i * math.tau / 6 + rnd.uniform(-0.3, 0.3)
            x, y = float(c), float(c)
            for _ in range(int(r * 0.8)):
                an += rnd.uniform(-0.35, 0.35)
                x, y = x + math.cos(an), y + math.sin(an)
                if 0 <= int(x) < n and 0 <= int(y) < n:
                    lo.set_at((int(x), int(y)), (*TOX[1], 210))
        col = FOE if foe else ALLY
        steps = int(math.tau * r * 1.4)
        for i in range(steps):
            if (i * 16 // steps) % 2 == 0:
                an = i * math.tau / steps
                lo.set_at((int(round(c + math.cos(an) * r)), int(round(c + math.sin(an) * r))),
                          (*col, 215))
        spr = _CACHE[key] = pygame.transform.scale(lo, (2 * n, 2 * n))
    return spr


def _shadow() -> pygame.Surface:
    spr = _CACHE.get("shadow")
    if spr is None:
        lo = pygame.Surface((12, 5), pygame.SRCALPHA)
        pygame.draw.ellipse(lo, (6, 8, 14, 130), lo.get_rect())
        spr = _CACHE["shadow"] = pygame.transform.scale(lo, (24, 10))
    return spr


def _shard_sprite(ang: float, pal) -> pygame.Surface:
    """Scheggia in volo ruotata a 16 direzioni (in cache)."""
    k = int(round(ang / (math.tau / 16))) % 16
    key = ("shard", k, pal)
    spr = _CACHE.get(key)
    if spr is None:
        a = k * math.tau / 16
        ca, sa = math.cos(a), math.sin(a)
        lo = pygame.Surface((17, 17), pygame.SRCALPHA)

        def P(u, v):
            return (8 + ca * u - sa * v, 8 + sa * u + ca * v)
        # il lato in luce è quello rivolto in alto a sinistra
        up = -1 if (-sa * -1 + ca * -1) < 0 else 1
        pygame.draw.polygon(lo, pal[1], [P(7, 0), P(1, 3), P(-6, 0), P(1, -3)])
        pygame.draw.polygon(lo, pal[2], [P(7, 0), P(1, 3 * -up), P(-6, 0)])
        pygame.draw.line(lo, pal[3], P(5, 0), P(-3, 0), 1)
        spr = _CACHE[key] = pygame.transform.scale(_outlined(lo), (34, 34))
    return spr


ACID_PAL = (ACID[0], ACID[1], ACID[2], WHITE)
METEOR_PAL = (METEOR[0], METEOR[1], METEOR[2], WHITE)


# --- strato a terra (dal renderer, prima delle unità) -----------------------------------------

def draw_ground(surface, camera, m, now, team, box) -> None:
    """Cristalli di tutte e due le squadre: si vedono sempre, anche nella nebbia."""
    crs = getattr(m, "glim_crystals", ())
    if not crs:
        return
    ts = config.TILE_SIZE
    x0, y0, x1, y1 = box
    seen = [k for k in crs if x0 <= k["c"].x <= x1 and y0 <= k["c"].y <= y1]
    seen.sort(key=lambda k: k["c"].y)
    pos = {id(k): camera.world_to_screen(k["c"].x * ts, k["c"].y * ts) for k in seen}
    for k in seen:
        img = _decal(ts, k["team"] != team, k.get("seed", 0))
        armed = now >= k["armed_at"]
        if not armed:   # si allarga mentre il cristallo cresce
            u = max(0.15, 1.0 - (k["armed_at"] - now) / ARM)
            w = max(2, int(img.get_width() * u))
            img = pygame.transform.scale(img, (w, w))
        surface.blit(img, img.get_rect(center=pos[id(k)]))
    for k in seen:
        x, y = pos[id(k)]
        x, y = int(x), int(y)
        left = k["end"] - now
        boom = k.get("boom_at", -1.0) >= 0.0
        if not boom and not k["garden"] and left < 3.0 and int(now * 6) % 2:
            continue   # sta per svanire: lampeggia
        g = min(3, int(max(0.0, 1.0 - (k["armed_at"] - now) / ARM) * 4))
        flash = boom and int(now * 24) % 2 == 0
        if k["garden"]:
            t = k.get("bloom_at", now) - now
            if 0.0 < t < 0.8 and int(now * 14) % 2 == 0:
                flash = True
            r = int(ts * (0.55 + 0.45 * max(0.0, min(1.0, t / 3.0))))   # anello che si stringe
            pygame.draw.circle(surface, TOX[2] if t > 0.8 else WHITE, (x, y), r, 1)
        sh = _shadow()
        surface.blit(sh, (x - 7, y - 1))
        spr = crystal_sprite(k.get("seed", 0) % 3, g, flash)
        surface.blit(spr, (x - 16, y - 23))
        if g == 3 and not flash:   # luccichio che passa ogni tanto
            ph = (now * 0.7 + k.get("seed", 0) * 0.37) % 1.0
            if ph < 0.14:
                q = 2 if ph < 0.04 or ph > 0.1 else 4
                cx, cy = x - 3, y - 15
                pygame.draw.line(surface, WHITE, (cx - q, cy), (cx + q, cy), 1)
                pygame.draw.line(surface, WHITE, (cx, cy - q), (cx, cy + q), 1)


# --- cose nel mondo (game/world_fx.py) -----------------------------------------------------------

def draw_shot(surface, camera, sh, now) -> None:
    """Scheggia in volo: ombra a terra, scia di frammenti, prisma orientato."""
    ts = config.TILE_SIZE
    p, d = sh["pos"], sh["dir"]
    x, y = camera.world_to_screen(p.x * ts, p.y * ts)
    pal = ACID_PAL if sh.get("fx") == "glimacid" else GEM
    pygame.draw.ellipse(surface, (12, 12, 20), (int(x) - 5, int(y) + 1, 12, 4))
    y -= int(0.4 * ts)
    for i in range(1, 5):
        q = 4 - i * 0.7
        wob = math.sin(now * 40 + i * 2.1) * 2
        surface.fill(pal[2 if i < 3 else 1], (int(x - d.x * 7 * i - d.y * wob - q / 2),
                                              int(y - d.y * 7 * i + d.x * wob - q / 2), int(q), int(q)))
    spr = _shard_sprite(math.atan2(d.y, d.x), pal)
    surface.blit(spr, spr.get_rect(center=(int(x), int(y))))
    if sh.get("fx") == "glimgem":   # Gemmoforza: alone di luce
        r = 9 + int(math.sin(now * 30) * 2)
        pygame.draw.circle(surface, GEM[3], (int(x), int(y)), r, 1)


def draw_beam_charge(surface, camera, b, now) -> None:
    """Raggiometeora in carica (la vedono tutti): corsia della larghezza vera che si
    riempie verso il fondo, polvere stellare risucchiata verso Glimmora."""
    ts = config.TILE_SIZE
    p, d = b["pos"], b["dir"]
    u = max(0.0, min(1.0, (now - b["start"]) / max(1e-6, b["at"] - b["start"])))
    ax, ay = camera.world_to_screen(p.x * ts, p.y * ts)
    L, w = b["len"] * ts, b["w"] * ts
    px, py = -d.y, d.x

    def P(a, s):
        return (ax + d.x * a + px * s, ay + d.y * a + py * s)
    g = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
    pygame.draw.polygon(g, (*METEOR[1], 34), [P(0, -w), P(L, -w), P(L, w), P(0, w)])
    pygame.draw.polygon(g, (*METEOR[1], 70), [P(0, -w), P(L * u, -w), P(L * u, w), P(0, w)])
    for s in (-w, w):
        pygame.draw.line(g, (*METEOR[2], 210), P(0, s), P(L, s), 1)
    pygame.draw.line(g, (*METEOR[2], 210), P(L, -w), P(L, w), 1)
    surface.blit(g, (0, 0))
    hx, hy = ax + d.x * 0.75 * ts, ay + d.y * 0.75 * ts - 0.35 * ts   # davanti al muso
    rnd = random.Random(int(b["start"] * 30))
    for i in range(12):
        ph = (now * 1.8 + rnd.random()) % 1.0
        an = rnd.uniform(0, math.tau)
        dd = (1.0 - ph) * 1.9 * ts
        q = 3 if ph < 0.6 else 2
        surface.fill(METEOR[1 + i % 2], (int(hx + math.cos(an) * dd), int(hy + math.sin(an) * dd), q, q))
    r = max(2, int((0.08 + 0.17 * u) * ts))
    pygame.draw.circle(surface, METEOR[0], (int(hx), int(hy)), r + 2)
    pygame.draw.circle(surface, METEOR[1], (int(hx), int(hy)), r)
    pygame.draw.circle(surface, METEOR[2], (int(hx - r * 0.3), int(hy - r * 0.3)), max(1, r // 2))


# --- forme disegnate da FXSystem._draw_shapes ----------------------------------------------------

SHAPES = ("glimbolt", "glimburst", "glimray", "glimspikes")
AA_TRAVEL = {"glimbolt": 0.85}


def draw_shape(overlay, s, S, ts, f, a):
    kind = s["kind"]
    t = 1.0 - f
    if kind == "glimbolt":
        # Attacco base: scheggia piccola che vola sul bersaglio.
        ax, ay = S(*s["a"])
        bx, by = S(*s["b"])
        u = min(1.0, t / 0.85)
        x, y = ax + (bx - ax) * u, ay + (by - ay) * u - 0.35 * ts
        an = math.atan2(by - ay, bx - ax)
        ca, sa = math.cos(an), math.sin(an)
        for i in (1, 2, 3):
            overlay.fill((*TOX[2 if i == 1 else 1], 230 - 55 * i),
                         (int(x - ca * 5 * i) - 1, int(y - sa * 5 * i) - 1, 3 if i < 3 else 2, 3 if i < 3 else 2))
        for r, c in ((6, OUT), (5, GEM[2])):
            pygame.draw.polygon(overlay, (*c, 255), [
                (x + ca * r, y + sa * r), (x - sa * r * 0.55, y + ca * r * 0.55),
                (x - ca * r, y - sa * r), (x + sa * r * 0.55, y - ca * r * 0.55)])
        pygame.draw.line(overlay, (*GEM[3], 255), (x - ca * 2, y - sa * 2), (x + ca * 3, y + sa * 3), 1)
    elif kind == "glimburst":
        # Detonazione: punte di cristallo che esplodono fino al raggio vero.
        cx, cy = S(*s["c"])
        R = s["r"] * ts
        grow = min(1.0, t / 0.35)
        al = _al(f, 2.2)
        n = s.get("n", 11)
        if t < 0.22:
            pygame.draw.circle(overlay, (*GEM[3], 150), (int(cx), int(cy)), int(R * (0.35 + 1.6 * t)))
        pygame.draw.circle(overlay, (*TOX[1], al // 7), (int(cx), int(cy)), int(R * grow))
        pygame.draw.circle(overlay, (*GEM[3], al), (int(cx), int(cy)), int(R * grow), 2)
        for i in range(n):
            an = i * math.tau / n + s.get("rot", 0.0)
            ca, sa = math.cos(an), math.sin(an)
            tip = R * grow * (0.98 if i % 2 else 0.74)
            back = R * grow * (0.2 + 0.45 * t)
            w = (0.17 if i % 2 else 0.13) * ts * (0.5 + 0.5 * f) * 1.3
            P = lambda d, k: (cx + ca * d - sa * k, cy + sa * d + ca * k)
            body = [P(tip, 0), P(back + (tip - back) * 0.35, w), P(back, 0), P(back + (tip - back) * 0.35, -w)]
            # faccia in luce: quella rivolta in alto a sinistra
            lit = body[1] if (body[1][0] + body[1][1]) < (body[3][0] + body[3][1]) else body[3]
            pygame.draw.polygon(overlay, (*GEM[1], al), body)
            pygame.draw.polygon(overlay, (*GEM[2], al), [body[0], lit, body[2]])
            pygame.draw.polygon(overlay, (*OUT, al), body, 1)
            pygame.draw.line(overlay, (*GEM[3], al), body[0], lit, 1)
    elif kind == "glimray":
        # Raggiometeora: colonna arancio-bianca con meteore che corrono lungo il raggio.
        ax, ay = S(*s["a"])
        bx, by = S(*s["b"])
        L = math.hypot(bx - ax, by - ay)
        if L < 2:
            return
        ux, uy = (bx - ax) / L, (by - ay) / L
        ax, ay = ax + ux * 0.8 * ts, ay + uy * 0.8 * ts   # esce davanti a Glimmora
        L = max(2.0, L - 0.8 * ts)
        head = L * min(1.0, t / 0.12)
        ex, ey = ax + ux * head, ay + uy * head
        w = s["w"] * ts * (0.3 + 0.7 * min(1.0, f * 1.6))
        al = _al(f, 2.2)
        for k, c, aa in ((2.0, METEOR[0], 0.55), (1.6, METEOR[1], 1.0), (0.95, METEOR[2], 1.0),
                         (0.4, WHITE, 1.0)):
            q = w * k / 2
            pygame.draw.polygon(overlay, (*c, int(al * aa)), [
                (ax - uy * q, ay + ux * q), (ex - uy * q, ey + ux * q),
                (ex + uy * q, ey - ux * q), (ax + uy * q, ay - ux * q),
                (ax + uy * q * 0.7 - ux * q * 0.45, ay - ux * q * 0.7 - uy * q * 0.45),   # testa tonda
                (ax - ux * q * 0.65, ay - uy * q * 0.65),
                (ax - uy * q * 0.7 - ux * q * 0.45, ay + ux * q * 0.7 - uy * q * 0.45)])
        rnd = random.Random(s.get("seed", 0))
        for i in range(16):
            d = (rnd.random() * L + t * L * 1.5) % L
            if d > head:
                continue
            o = rnd.uniform(-0.85, 0.85) * w
            x, y = ax + ux * d - uy * o, ay + uy * d + ux * o
            q = rnd.choice((3, 4, 6))
            overlay.fill((*OUT, al), (int(x) - q // 2, int(y) - q // 2, q + 2, q + 2))
            overlay.fill((*METEOR[1 if i % 2 else 2], al), (int(x) - q // 2, int(y) - q // 2, q, q))
    elif kind == "glimspikes":
        # Rotazione Tossica: anello di aculei che si allarga ruotando.
        cx, cy = S(*s["c"])
        R = s["r"] * ts * (0.25 + 0.75 * min(1.0, t / 0.6))
        al = _al(f, 2.2)
        pygame.draw.circle(overlay, (*TOX[1], al), (int(cx), int(cy)), int(R), 2)
        for i in range(12):   # aculei pieni, piegati nel verso della rotazione
            an = i * math.tau / 12 + t * 3.0
            ca, sa = math.cos(an), math.sin(an)
            for g, c in ((2, OUT), (0, TOX[2] if i % 2 else GEM[2])):
                tip, base, w = R + 3 + g, R - 15 - g, 5 + g
                pygame.draw.polygon(overlay, (*c, al), [
                    (cx + ca * tip - sa * 6, cy + sa * tip + ca * 6),
                    (cx + ca * base - sa * w, cy + sa * base + ca * w),
                    (cx + ca * base + sa * w, cy + sa * base - ca * w)])


# --- handler degli eventi ---------------------------------------------------------------------------

def _bits(fx, c, n, cols, speed=1.8, life=(0.2, 0.45), up=0.5, size=(1, 2)):
    for _ in range(n):
        an = random.uniform(0, math.tau)
        v = random.uniform(0.4, 1.0) * speed
        fx._add(c[0], c[1], math.cos(an) * v, math.sin(an) * v * 0.7 - up,
                random.uniform(*life), random.choice(cols), random.choice(size))


def fx_glimshot(fx, e, col):
    a, b = e.get("a"), e.get("b")
    if a is None or b is None:
        return
    fx._shape(kind="glimbolt", a=a, b=b, col=GEM[2], life=0.24)


def fx_glimlaunch(fx, e, col):
    c = e.get("c") or e.get("a")
    if c is not None:
        _bits(fx, (c[0], c[1] - 0.4), 5, (GEM[2], GEM[3]))


def _hit(cols):
    def handler(fx, e, col):
        c = e.get("c")
        if c is None:
            return
        c = (c[0], c[1] - 0.35)
        fx._shape(kind="flash", c=c, r=0.4, col=cols[2], life=0.12)
        _bits(fx, c, 12, cols, speed=2.6)
    return handler


def fx_glimacidhit(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="ring", c=c, r0=0.15, r1=0.7, col=ACID[1], life=0.3, wd=0.08)
    _bits(fx, (c[0], c[1] - 0.35), 16, ACID[1:], speed=2.2, life=(0.3, 0.55))


def fx_glimseed(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    fx._dust(c, 0.4, n=5)
    _bits(fx, c, 10, (GEM[2], TOX[1], TOX[2]), speed=1.4, up=1.0, life=(0.3, 0.5))


def fx_glimdebris(fx, e, col):
    """Mantossina: spruzzo viola ai piedi di chi ha colpito."""
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="ring", c=c, r0=0.2, r1=1.0, col=TOX[1], life=0.35, wd=0.08)
    _bits(fx, c, 14, TOX[1:], speed=2.0, up=1.0, life=(0.3, 0.5))


def fx_glimtouch(fx, e, col):
    c = e.get("c")
    if c is not None:
        _bits(fx, (c[0], c[1] - 0.1), 9, TOX[1:], speed=0.9, up=1.2, life=(0.35, 0.6))


def fx_glimboom(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="glimburst", c=c, r=e.get("radius", 2.0), col=GEM[2], life=0.42,
              rot=random.uniform(0, 0.5), n=13 if e.get("garden") else 11)
    _bits(fx, c, 12, (GEM[2], GEM[3], TOX[2]), speed=4.0, life=(0.3, 0.6), size=(2, 2))
    if e.get("garden"):
        fx._shape(kind="ring", c=c, r0=0.4, r1=2.0, col=WHITE, life=0.3, wd=0.06)


def fx_glimgone(fx, e, col):
    """Cristallo tolto senza detonare: si sbriciola."""
    c = e.get("c")
    if c is not None:
        _bits(fx, (c[0], c[1] - 0.3), 9, (GEM[1], GEM[2], ROCK[1]), speed=1.0, up=0.2, life=(0.3, 0.5))


def fx_glimfizz(fx, e, col):
    c = e.get("c")
    if c is not None:
        _bits(fx, (c[0], c[1] - 0.35), 7, (GEM[1], GEM[2], GEM[3]), speed=1.4)


def fx_glimguard(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._shape(kind="ring", c=(c[0], c[1] - 0.3), r0=1.2, r1=0.7, col=GEM[3], life=0.2, wd=0.08)


def fx_glimblock(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="ring", c=(c[0], c[1] - 0.3), r0=0.6, r1=1.0, col=WHITE, life=0.16, wd=0.06)
    _bits(fx, (c[0], c[1] - 0.4), 9, (GEM[3], WHITE, TOX[2]), speed=3.0, life=(0.15, 0.3))


def fx_glimspin(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="glimspikes", c=c, r=e.get("radius", 3.0), col=TOX[1], life=0.4)
    _bits(fx, c, 18, TOX[1:], speed=4.0, life=(0.3, 0.5))


def fx_glimswap(fx, e, col):
    for k in ("a", "b"):
        c = e.get(k)
        if c is not None:
            fx._shape(kind="glimburst", c=(c[0], c[1] - 0.2), r=0.8, col=GEM[2], life=0.3, n=7)
            _bits(fx, c, 10, (GEM[2], GEM[3], WHITE), speed=1.6, up=1.4)


def fx_glimbeam(fx, e, col):
    a, b = e.get("a"), e.get("b")
    if a is None or b is None:
        return
    fx._shape(kind="glimray", a=a, b=b, w=float(e.get("radius", 1.0)), col=METEOR[1], life=0.55,
              seed=random.randrange(999))
    fx._shape(kind="flash", c=a, r=0.9, col=METEOR[2], life=0.14)
    for _ in range(14):
        u = random.random()
        _bits(fx, (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u), 2, METEOR[1:], speed=3.0,
              life=(0.25, 0.55), size=(2, 2))


def fx_glimgarden(fx, e, col):
    c = e.get("c")
    if c is not None:
        r = e.get("radius", 4.0)
        fx._shape(kind="ring", c=c, r0=0.5, r1=r, col=TOX[2], life=0.45, wd=0.08)


STYLES = {
    "glimshot": fx_glimshot, "glimshard": fx_glimlaunch, "glimgem": fx_glimlaunch,
    "glimacid": fx_glimlaunch, "glimshardhit": _hit((GEM[1], GEM[2], GEM[3])),
    "glimgemhit": _hit((GEM[2], GEM[3], WHITE)), "glimacidhit": fx_glimacidhit,
    "glimseed": fx_glimseed, "glimdebris": fx_glimdebris, "glimtouch": fx_glimtouch,
    "glimboom": fx_glimboom, "glimgone": fx_glimgone, "glimfizz": fx_glimfizz,
    "glimguard": fx_glimguard, "glimblock": fx_glimblock, "glimspin": fx_glimspin,
    "glimswap": fx_glimswap, "glimbeam": fx_glimbeam, "glimgarden": fx_glimgarden,
}


# --- disegni sulle unità ---------------------------------------------------------------------------------

def draw_unit_overlay(surface, u, gx, gy, now, ts):
    r = int(getattr(u, "radius", 0.5) * ts)
    if getattr(u, "glim_guard_until", -1.0) > now:
        # Agodifesa: corona di aculei che ruota attorno al corpo.
        cx, cy, R = gx, gy - int(r * 0.7), r + 9
        pygame.draw.circle(surface, GEM[3], (cx, cy), R - 3, 1)
        for i in range(10):
            an = i * math.tau / 10 + now * 2.5
            ca, sa = math.cos(an), math.sin(an)
            lit = ca + sa < 0.2   # in luce quelli in alto a sinistra
            for g, c in ((1, OUT), (0, GEM[2] if lit else GEM[1])):
                tip, base, w = R + 9 + g, R - 4 - g, 4 + g
                pygame.draw.polygon(surface, c, [
                    (cx + ca * tip, cy + sa * tip), (cx + ca * base - sa * w, cy + sa * base + ca * w),
                    (cx + ca * base + sa * w, cy + sa * base - ca * w)])
            if lit:
                pygame.draw.line(surface, GEM[3], (cx + ca * (R - 2), cy + sa * (R - 2)),
                                 (cx + ca * (R + 6), cy + sa * (R + 6)), 1)
    if getattr(u, "glim_spa_until", -1.0) > now and getattr(u, "glim_beam_until", -1.0) <= now:
        for k in range(3):   # +20% Att. Sp.: braci stellari che salgono
            q = (now * 1.3 + k / 3) % 1.0
            x = gx + int(math.sin(now * 3 + k * 2.1) * r)
            y = int(gy - r * 0.3 - q * r * 2)
            surface.fill(METEOR[0], (x + 1, y + 1, 3, 3))
            surface.fill(METEOR[2 if q < 0.5 else 1], (x, y, 3, 3))
    if getattr(u, "glim_swap_until", -1.0) > now:
        # Scambio Minerale pronto: rombo che si svuota sopra la testa.
        cx, cy = gx, gy - r * 2 - 14
        pygame.draw.polygon(surface, OUT, [(cx, cy - 6), (cx + 5, cy), (cx, cy + 6), (cx - 5, cy)])
        pygame.draw.polygon(surface, GEM[3] if int(now * 6) % 2 else GEM[2],
                            [(cx, cy - 4), (cx + 3, cy), (cx, cy + 4), (cx - 3, cy)])


# --- interfaccia --------------------------------------------------------------------------------------------

def draw_hud(surface, font, p, bx, y0, bh, now):
    """Passiva: cristallo con la ricarica di Mantossina; con Glimmora 4 tacche di
    Fioritura Minerale (propri cristalli entro 5 tile)."""
    box = pygame.Rect(bx, y0, bh, bh)
    pygame.draw.rect(surface, (22, 20, 34), box)
    spr = crystal_sprite(0, 3)
    clip = surface.get_clip()
    surface.set_clip(box)
    surface.blit(spr, (box.centerx - 16, box.centery - 18))
    left = max(0.0, getattr(p, "glim_debris_ready_at", -1.0) - now)
    if left > 0.0:   # ricarica: velo che scende
        h = int(bh * min(1.0, left / DEBRIS_CD.get(p.passive_id, 5.0)))
        veil = pygame.Surface((bh, h), pygame.SRCALPHA)
        veil.fill((8, 8, 18, 170))
        surface.blit(veil, box.topleft)
    surface.set_clip(clip)
    n = int(getattr(p, "glim_bloom", 0))
    if p.passive_id == "fiorituraminerale":
        w = max(4, (bh - 6) // 4)
        for i in range(4):
            r = pygame.Rect(box.x + 3 + i * w, box.bottom - 8, w - 1, 4)
            pygame.draw.rect(surface, GEM[2] if i < n else (52, 48, 70), r)
            if i < n:
                pygame.draw.line(surface, GEM[3], r.topleft, (r.right - 1, r.top), 1)
    frame = GEM[3] if left <= 0.0 else TOX[2]
    pygame.draw.rect(surface, frame, box, 2)
    label = f"+{5 * n}% difese" if n else PASSIVE_NAMES.get(p.passive_id, "")
    surface.blit(font.render(label, True, frame), (bx - 4, y0 - 18))


# --- mirini -----------------------------------------------------------------------------------------------------

def draw_aim(surface, S, ts, ox, oy, nx, ny, dist, move) -> bool:
    """Mirino delle mosse della linea. Ritorna False se la forma non è sua."""
    shape, rng = move.shape, move.range
    if not shape.startswith("glim"):
        return False
    cx, cy = S(ox, oy)
    if shape in ("glimshard", "glimgem", "glimbeam"):
        col = (METEOR[2] if shape == "glimbeam" else ACID[1] if move.fx == "glimacid" else GEM[3])
        ex, ey = ox + nx * rng, oy + ny * rng
        px, py = -ny * move.radius, nx * move.radius
        for sg in (1, -1):
            pygame.draw.line(surface, col, S(ox + px * sg, oy + py * sg), S(ex + px * sg, ey + py * sg), 1)
        pygame.draw.line(surface, col, S(ex + px, ey + py), S(ex - px, ey - py), 1)
        return True
    if shape == "glimguard":
        r = move.radius if move.effects.get("spin") else 1.0
        pygame.draw.circle(surface, GEM[3], (int(cx), int(cy)), int(r * ts), 1)
        return True
    pygame.draw.circle(surface, (84, 104, 160), (int(cx), int(cy)), int(rng * ts), 1)
    d = min(dist, rng)
    tx, ty = ox + nx * d, oy + ny * d
    if shape == "glimseed":
        n, gap = int(move.effects.get("count", 1)), float(move.effects.get("spread", 1.8))
        for i in range(n):
            off = (i - (n - 1) / 2.0) * gap
            x, y = S(tx - ny * off, ty + nx * off)
            pygame.draw.circle(surface, TOX[2], (int(x), int(y)), int(move.radius * ts), 1)
            pygame.draw.circle(surface, GEM[3], (int(x), int(y)), 3)
    elif shape == "glimgarden":
        x, y = S(tx, ty)
        pygame.draw.circle(surface, TOX[2], (int(x), int(y)), int(move.radius * ts), 1)
        for i in range(8):
            an = i * math.tau / 8 + math.pi / 8
            q = S(tx + math.cos(an) * move.radius, ty + math.sin(an) * move.radius)
            pygame.draw.circle(surface, GEM[3], (int(q[0]), int(q[1])), 4, 1)
    else:   # Scambio Minerale
        x, y = S(tx, ty)
        pygame.draw.circle(surface, GEM[3], (int(x), int(y)), int(0.5 * ts), 1)
    return True
