"""Grafica della linea Whismur (engine/exploud.py): barra del Volume sopra la testa
(la vedono tutti), avviso da 85 e Senza Voce, onde della Q, cariche a terra, Tubi
Aperti, Gran Concerto, effetti istantanei (STYLES), HUD della passiva e mirini.

Tutto è disegnato qui, alla bassa risoluzione del mondo; ciò che è fisso sta in
_CACHE: a ogni frame solo blit e poche linee. Luce da in alto a sinistra.
"""
from __future__ import annotations

import math
import random

import pygame

import config
from engine.exploud import EXPL_PASSIVES, VOL_PIERCE, VOL_WARN

from .abo_fx import _dither
from .noivern_fx import draw_soundarc

WAVE = ((54, 40, 96), (150, 134, 232), (238, 234, 255))
HOT = ((112, 54, 22), (255, 184, 62), (255, 244, 190))
RED = ((96, 20, 30), (236, 70, 62), (255, 176, 150))
MUTE = ((34, 36, 46), (112, 116, 132), (190, 194, 208))
STEEL = ((48, 48, 62), (104, 106, 128), (176, 180, 204))
ALLY, FOE = (110, 190, 255), (255, 110, 96)
WHITE = (255, 255, 255)
OUT = (14, 12, 24)
LIFT = 0.42                          # tile: la voce esce all'altezza della bocca
DEXES = (293, 294, 295)              # online la passiva degli altri non arriva
PASSIVE_NAMES = {k: "Volume" for k in EXPL_PASSIVES}

_CACHE: dict = {}


def is_line(u) -> bool:
    return getattr(u, "dex", 0) in DEXES


def _muted(u, now) -> bool:
    return getattr(u, "expl_mute_until", -1.0) > now


def _pal(vol):
    """Tavolozza della voce: viola, dorata da 70, rossa da 85."""
    return RED if vol >= VOL_WARN else HOT if vol >= VOL_PIERCE else WAVE


def _warns(u, now) -> bool:
    """Sta per restare senza voce (mai durante Gran Concerto, che si ferma a 99)."""
    return (float(getattr(u, "expl_volume", 0.0)) >= VOL_WARN and not _muted(u, now)
            and getattr(u, "expl_show_until", -1.0) <= now)


def voiceless(u, mv, now) -> bool:
    """Casella della mossa bloccata da Senza Voce (scene, barra delle mosse)."""
    return u is not None and _muted(u, now) and bool(mv.d.get("sound"))


# --- icone in pixel art ----------------------------------------------------------------

_SPEAKER = ("....o...", "...oo...", "oooow...", "owwww...", "owwww...", "oooow...", "...oo...", "....o...")
_NOTE = ("..ooo", "..o.o", "..o.o", ".oo.o", "oo.oo", "...oo")


def _icon(kind, col, k=1):
    key = ("icon", kind, col, k)
    if key not in _CACHE:
        if kind == "note":
            rows, w = _NOTE, 5
        else:
            rows, w = _SPEAKER, 12
        s = pygame.Surface((w + 1, len(rows) + 1), pygame.SRCALPHA)
        for dx, c in ((1, OUT), (0, col)):               # ombra in basso a destra
            for y, r in enumerate(rows):
                for x, ch in enumerate(r):
                    if ch != ".":
                        s.set_at((x + dx, y + dx), WHITE if ch == "w" and dx == 0 else c)
        if kind == "mute":                               # croce rossa accanto
            for i in range(5):
                s.set_at((7 + i, 2 + i), RED[1])
                s.set_at((11 - i, 2 + i), RED[1])
        elif kind == "loud":                             # onde accanto
            for x, y0, y1 in ((7, 3, 4), (9, 1, 6)):
                pygame.draw.line(s, col, (x, y0), (x, y1))
        _CACHE[key] = pygame.transform.scale(s, (s.get_width() * k, s.get_height() * k))
    return _CACHE[key]


# --- barra del Volume -------------------------------------------------------------------

def _bar(surface, x, y, w, h, vol, now, warn, left=None):
    """Tacche a 70 (trapassa) e 85 (avviso); da 85 lampeggia; muta = grigia e si svuota."""
    pygame.draw.rect(surface, OUT, (x - 1, y - 1, w + 2, h + 2))
    pygame.draw.rect(surface, MUTE[0], (x, y, w, h))
    if left is not None:
        n = int(round(w * left))
        pygame.draw.rect(surface, MUTE[1], (x, y, n, h))
        if int(now * 6) % 2:
            pygame.draw.rect(surface, RED[1], (x - 1, y - 1, w + 2, h + 2), 1)
        return
    pal = RED if warn else HOT if vol >= VOL_PIERCE else WAVE
    n = int(round(w * min(1.0, vol / 100.0)))
    if n > 0:
        hot = warn and int(now * 10) % 2
        pygame.draw.rect(surface, WHITE if hot else pal[1], (x, y, n, h))
    for v in (VOL_PIERCE, VOL_WARN):
        tx = x + int(w * v / 100.0)
        pygame.draw.line(surface, OUT, (tx, y), (tx, y + h - 1))


def draw_volume(surface, u, gx, top, w, now) -> int:
    """Sotto la barra della vita. Ritorna 1 se occupa una riga."""
    if not is_line(u):
        return 0
    left = None
    if _muted(u, now):
        left = max(0.0, min(1.0, (u.expl_mute_until - now) / 2.0))
    _bar(surface, gx - w // 2, top + 5, w, 2, float(getattr(u, "expl_volume", 0.0)), now,
         _warns(u, now), left)
    return 1


# --- onde della Q e cariche ------------------------------------------------------------------

def draw_wave(surface, camera, o, now) -> None:
    """Fronte d'onda largo quanto la corsia, seguito da due più sottili."""
    ts = config.TILE_SIZE
    x, y = camera.world_to_screen(o["pos"].x * ts, o["pos"].y * ts)
    d, w = o["dir"], o["radius"] * ts
    ang, R, pal = math.atan2(d.y, d.x), w * 1.35, _pal(o.get("vol", 0))
    y -= 0.3 * ts
    for k in range(3, -1, -1):
        s = 1.0 - 0.17 * k
        px, py = x - d.x * (R * s + k * 9), y - d.y * (R * s + k * 9)
        cols = pal if k < 2 else (pal[0], tuple(c * 2 // 3 for c in pal[1]), pal[1])
        draw_soundarc(surface, px, py, ang, R * s, 0.82, (3, 2, 1, 1)[k], 255, cols,
                      1.2 * math.sin(now * 50 + k) if o.get("back") else 0.0)


def _boom_zone(r, inner, foe):
    key = ("zone", r, inner, foe)
    if key not in _CACHE:
        s = _dither(r, WAVE[1], 46)
        c = s.get_width() // 2
        s.blit(_dither(inner, HOT[1], 60), (c - inner - 2, c - inner - 2))
        pygame.draw.circle(s, (*(FOE if foe else ALLY), 235), (c, c), r, 2)
        pygame.draw.circle(s, (*HOT[1], 230), (c, c), inner, 1)
        _CACHE[key] = s
    return _CACHE[key]


def draw_charge(surface, camera, c, now, team) -> None:
    """Carica a terra: corsia della Q o cerchio di Ondaboato (dentro 4 tile: pieno)."""
    ts = config.TILE_SIZE
    x, y = camera.world_to_screen(c["c"].x * ts, c["c"].y * ts)
    u = max(0.0, min(1.0, (now - c["start"]) / max(0.05, c["at"] - c["start"])))
    foe = c["team"] != team
    if c["kind"] == "r":
        r = int(c["r"] * ts)
        spr = _boom_zone(r, int(c["inner"] * ts), foe)
        surface.blit(spr, spr.get_rect(center=(int(x), int(y))))
        for k in range(3):                               # onde risucchiate verso di lui
            q = 1.0 - (u * 2.2 + k / 3) % 1.0
            pygame.draw.circle(surface, WAVE[1 + (k == 0)], (int(x), int(y)), max(3, int(r * q)), 1)
        return
    d, w, L = c["dir"], c["r"] * ts, c["len"] * ts
    col = FOE if foe else ALLY
    for s in (-1, 1):
        ox, oy = x - d.y * w * s, y + d.x * w * s
        for i in range(0, int(L), 12):                   # bordi a tratti
            pygame.draw.line(surface, col, (ox + d.x * i, oy + d.y * i),
                             (ox + d.x * (i + 6), oy + d.y * (i + 6)))
    ang = math.atan2(d.y, d.x)
    for k in range(3):                                   # fronti che corrono nella corsia
        q = (u * 1.4 + k / 3) % 1.0
        draw_soundarc(surface, x + d.x * (L * q - w), y + d.y * (L * q - w), ang, w * 1.2, 0.7,
                      1, 255, (WAVE[0], WAVE[1], WAVE[2]))


def draw_mouth(surface, camera, c, now) -> None:
    """Sopra le unità: archi che si stringono sulla bocca mentre carica."""
    ts = config.TILE_SIZE
    x, y = camera.world_to_screen(c["c"].x * ts, c["c"].y * ts)
    u = max(0.0, min(1.0, (now - c["start"]) / max(0.05, c["at"] - c["start"])))
    big, d = c["kind"] == "r", c["dir"]
    y -= LIFT * ts
    for k in range(3):
        q = 1.0 - (u * 2.0 + k / 3) % 1.0
        r = (0.35 + q * (1.5 if big else 0.9)) * ts
        if big:
            pygame.draw.circle(surface, HOT[1 + k % 2], (int(x), int(y)), int(r), 1)
        else:
            draw_soundarc(surface, x + d.x * 5, y + d.y * 5, math.atan2(d.y, d.x), r, 0.6, 1, 255, WAVE)


# --- forme disegnate da FXSystem._draw_shapes -------------------------------------------------

SHAPES = ("explbolt", "explcone", "expltrail")
AA_TRAVEL = {"explbolt": 0.85}


def draw_shape(overlay, s, S, ts, f, a):
    kind, t = s["kind"], 1.0 - f
    al = int(255 * min(1.0, f * 2.4))
    if kind == "explbolt":                               # attacco base: tre archetti ")))"
        (ax, ay), (bx, by) = S(*s["a"]), S(*s["b"])
        u = min(1.0, t / 0.85)
        if u >= 1.0:
            return
        L = math.hypot(bx - ax, by - ay) or 1.0
        nx, ny = (bx - ax) / L, (by - ay) / L
        x, y = ax + (bx - ax) * u, ay + (by - ay) * u - LIFT * ts
        for k in range(2, -1, -1):
            draw_soundarc(overlay, x - nx * (6 + k * 6), y - ny * (6 + k * 6), math.atan2(ny, nx),
                          10 - 2 * k, 0.95, 2 if k == 0 else 1, 255 - 55 * k, WAVE)
    elif kind == "explcone":                             # Urlo: fronti che riempiono il cono
        cx, cy = S(*s["c"])
        for k in range(4):
            u = t * 1.5 - k * 0.15
            if 0.0 < u < 1.0:
                draw_soundarc(overlay, cx, cy - 0.2 * ts, s["ang"], s["r"] * ts * (0.12 + 0.88 * u),
                              s["half"] * 0.97, 3 if k == 0 else 2,
                              int(255 * min(1.0, (1.0 - u) * 2.5)), s["pal"], 1.5 * (k % 2))
    elif kind == "expltrail":                            # da 70: l'onda prosegue dietro
        (ax, ay), (bx, by) = S(*s["a"]), S(*s["b"])
        an = math.atan2(by - ay, bx - ax)
        for k in range(3):
            u = min(1.0, t * 1.5) - k * 0.14
            if u > 0.0:
                draw_soundarc(overlay, ax + (bx - ax) * u, ay + (by - ay) * u - 0.3 * ts, an,
                              9 + 5 * u, 0.9, 2 if k == 0 else 1, max(0, al - 60 * k), HOT)


# --- handler degli eventi --------------------------------------------------------------------------

def _bits(fx, c, n, cols, speed=1.8, life=(0.2, 0.45), up=0.4, size=(1, 2)):
    for _ in range(n):
        an, v = random.uniform(0, math.tau), random.uniform(0.4, 1.0) * speed
        fx._add(c[0], c[1], math.cos(an) * v, math.sin(an) * v * 0.7 - up,
                random.uniform(*life), random.choice(cols), random.choice(size))


def _up(c, h=LIFT):
    return (c[0], c[1] - h)


def fx_shot(fx, e, col):
    fx._shape(kind="explbolt", a=e["a"], b=e["b"], col=WAVE[1], life=0.3)


def fx_pierce(fx, e, col):
    a, b = e.get("a"), e.get("b")
    if a is not None and b is not None:
        fx._shape(kind="expltrail", a=a, b=b, col=HOT[1], life=0.34)


def fx_hit(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._shape(kind="impactstar", c=_up(c), r=0.62, rot=random.uniform(0, 1), n=6, col=WAVE[1],
                  life=0.26, cols=WAVE)
        _bits(fx, _up(c), 9, WAVE[1:], speed=2.4)


def fx_shout(fx, e, col):
    c, d = e.get("c"), e.get("dir")
    if c is None:
        return
    pal = _pal(e.get("n", 0))
    fx._shape(kind="flash", c=_up(c), r=0.5, col=pal[2], life=0.08)
    fx._shape(kind="ring", c=_up(c), r0=0.3, r1=1.2, col=pal[1], life=0.28, wd=0.1)
    if d is not None:
        an = math.atan2(d[1], d[0])
        for _ in range(16):
            q, v = an + random.uniform(-0.6, 0.6), random.uniform(3.0, 7.0)
            fx._add(c[0] + d[0] * 0.5, c[1] + d[1] * 0.5 - LIFT, math.cos(q) * v, math.sin(q) * v,
                    random.uniform(0.15, 0.35), random.choice(pal[1:]), random.choice((1, 2)))


def fx_cone(fx, e, col):
    o, d = e.get("o"), e.get("dir")
    if o is None or d is None:
        return
    pal = HOT if e.get("deaf") else WAVE
    ang, half, r = math.atan2(d[1], d[0]), math.radians(e.get("angle", 35)), e.get("range", 4.0)
    fx._shape(kind="explcone", c=o, ang=ang, half=half, r=r, pal=pal, col=pal[1], life=0.46)
    for _ in range(22):
        a, q, v = ang + random.uniform(-half, half), random.uniform(0.3, r * 0.6), random.uniform(3.0, 6.0)
        fx._add(o[0] + math.cos(a) * q, o[1] + math.sin(a) * q - 0.2, math.cos(a) * v, math.sin(a) * v,
                random.uniform(0.2, 0.4), random.choice(pal[1:]), random.choice((1, 2)))


def fx_blast(fx, e, col):
    c, r, inner = e.get("c"), float(e.get("radius", 7.0)), float(e.get("inner", 4.0))
    if c is None:
        return
    pal = _pal(e.get("n", 0))
    fx._shape(kind="flash", c=_up(c), r=1.6, col=WHITE, life=0.12)
    fx._shape(kind="ring", c=c, r0=0.5, r1=inner, col=HOT[1], life=0.3, wd=0.3)
    for k in range(3):
        fx._shape(kind="soundarc", c=c, ang=0.0, r0=0.4, r1=r * (1.0 - 0.1 * k), half=math.pi,
                  w=0.2 - 0.05 * k, col=pal[1], life=0.55, wait=0.07 * k, cols=pal, jag=0.05)
    fx._dust(c, inner * 0.6, n=20)
    _bits(fx, _up(c), 46, (*pal[1:], *WAVE[1:]), speed=8.0, life=(0.3, 0.6), size=(2, 2, 3))


def _ring(pal, r0, r1, n, up=0.8):
    def go(fx, e, col):
        c = e.get("c")
        if c is not None:
            fx._shape(kind="ring", c=_up(c, 0.2), r0=r0, r1=r1, col=pal[1], life=0.36, wd=0.09)
            _bits(fx, _up(c), n, pal[1:], speed=1.8, up=up)
    return go


def fx_none(fx, e, col):
    """Il lancio si vede già dalla carica a terra."""


STYLES = {
    "explshot": fx_shot, "explpierce": fx_pierce, "explhit": fx_hit, "explshout": fx_shout,
    "explw": fx_cone, "explblast": fx_blast, "explq": fx_none, "explboom": fx_none,
    "explplant": _ring(HOT, 1.1, 0.4, 14, 0.2), "explshow": _ring(HOT, 0.4, 2.2, 34, 1.6),
    "explwarn": _ring(RED, 0.5, 1.0, 6), "explmute": _ring(MUTE, 1.2, 0.3, 12, 0.2),
    "explfizz": _ring(MUTE, 0.3, 0.8, 10),
}


# --- disegni sulle unità ----------------------------------------------------------------------------------

def draw_unit_under(surface, u, gx, gy, now, ts) -> None:
    """Tubi Aperti: base con quattro artigli piantati; si aprono mentre esce."""
    if not is_line(u) or getattr(u, "expl_plant_until", -1.0) <= now:
        return
    r = int(u.radius * ts) + 2
    leaving = getattr(u, "expl_exit_until", -1.0) > now
    pygame.draw.ellipse(surface, OUT, (gx - r - 3, gy - r // 2, 2 * r + 6, r + 4))
    pygame.draw.ellipse(surface, STEEL[0], (gx - r - 3, gy - r // 2 - 2, 2 * r + 6, r + 4))
    pygame.draw.ellipse(surface, STEEL[1], (gx - r - 3, gy - r // 2 - 2, 2 * r + 6, r + 4), 1)
    for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):   # artigli piantati ai lati
        x = gx + sx * (r + (5 if leaving else 1))
        y = gy + (5 if sy > 0 else -4) - (2 if leaving else 0)
        pygame.draw.line(surface, OUT, (gx + sx * (r - 6) + 1, gy + 1), (x + 1, y + 2), 4)
        pygame.draw.line(surface, STEEL[1], (gx + sx * (r - 6), gy), (x, y), 3)
        pygame.draw.line(surface, STEEL[2], (gx + sx * (r - 6), gy - 1), (x, y - 1), 1)
        surface.fill(OUT, (x - 1, y, 4, 4))
        surface.fill(HOT[1], (x - 2, y - 1, 4, 4))
        surface.fill(HOT[2], (x - 2, y - 1, 2, 1))


def draw_unit_overlay(surface, u, gx, gy, now, ts):
    if not is_line(u):
        return
    r = int(getattr(u, "radius", 0.5) * ts)
    top = gy - 2 * r - 12
    if getattr(u, "expl_plant_until", -1.0) > now and getattr(u, "expl_exit_until", -1.0) <= now:
        for i in range(4):                                # sbuffi dai tubi
            q = (now * 1.8 + i / 4) % 1.0
            sx = -1 if i % 2 else 1
            pygame.draw.circle(surface, WAVE[2 if q < 0.5 else 1],
                               (int(gx + sx * (r * 0.8 + q * 9)), int(gy - 1.3 * r - q * 10)),
                               max(1, int(3 * (1.0 - q))))
    if getattr(u, "expl_show_until", -1.0) > now:         # Gran Concerto: note e battito
        beat = (now * 2.2) % 1.0
        pygame.draw.ellipse(surface, HOT[1 if beat < 0.5 else 0],
                            (gx - r - int(beat * 14), gy - r // 2 - int(beat * 7),
                             2 * (r + int(beat * 14)), r + int(beat * 14)), 1)
        for i in range(5):
            a = now * 2.0 + i * math.tau / 5
            spr = _icon("note", (HOT[1], WAVE[1], HOT[2])[i % 3])
            surface.blit(spr, (int(gx + math.cos(a) * (r + 11)) - 3,
                               int(gy - r + math.sin(a) * 8 - 3 * abs(math.sin(now * 7 + i)))))
    if _muted(u, now):
        spr = _icon("mute", MUTE[2])
        surface.blit(spr, (gx - 6, top - 10 - int(1.5 * math.sin(now * 5))))
    elif _warns(u, now) and int(now * 8) % 3:            # sta per restare senza voce
        spr = _icon("loud", RED[1])
        surface.blit(spr, (gx - 6 + int(now * 24) % 2, top - 10))


# --- interfaccia ---------------------------------------------------------------------------------------------

def draw_hud(surface, font, p, bx, y0, bh, now):
    """Volume: numero grande, riempimento dal basso e tacche a 70 e 85."""
    vol, muted = float(getattr(p, "expl_volume", 0.0)), _muted(p, now)
    warn = _warns(p, now)
    pal = MUTE if muted else RED if warn else HOT if vol >= VOL_PIERCE else WAVE
    box = pygame.Rect(bx, y0, bh, bh)
    pygame.draw.rect(surface, OUT, box)
    f = max(0.0, min(1.0, (p.expl_mute_until - now) / 2.0)) if muted else min(1.0, vol / 100.0)
    h = int((bh - 4) * f)
    if h > 0:
        blink = warn and int(now * 8) % 2
        pygame.draw.rect(surface, pal[1] if blink else pal[0], (box.x + 2, box.bottom - 2 - h, bh - 4, h))
        pygame.draw.line(surface, pal[2], (box.x + 2, box.bottom - 2 - h), (box.right - 3, box.bottom - 2 - h))
    for v, c in ((VOL_PIERCE, HOT[1]), (VOL_WARN, RED[1])):
        y = box.bottom - 2 - int((bh - 4) * v / 100.0)
        pygame.draw.line(surface, c, (box.x + 2, y), (box.x + 6, y))
        pygame.draw.line(surface, c, (box.right - 7, y), (box.right - 3, y))
    if muted:
        spr = _icon("mute", MUTE[2], 3)
        surface.blit(spr, spr.get_rect(center=box.center))
    else:
        img, sh = (font.render(str(int(vol)), True, c) for c in (WHITE, OUT))
        surface.blit(sh, sh.get_rect(center=(box.centerx + 1, box.centery + 1)))
        surface.blit(img, img.get_rect(center=box.center))
    pygame.draw.rect(surface, pal[1], box, 2)
    if muted:
        lab = "Senza Voce %.1f s" % (p.expl_mute_until - now)
    else:
        lab = "Volume" + ("  attento!" if warn else "")
    surface.blit(font.render(lab, True, pal[2]), (bx - 4, y0 - 18))


# --- mirini ------------------------------------------------------------------------------------------------------

def draw_aim(surface, S, ts, ox, oy, nx, ny, dist, move) -> bool:
    shape, rng = move.shape, move.range
    if not shape.startswith("expl"):
        return False
    c = tuple(int(v) for v in S(ox, oy))
    if shape == "explq":
        w = move.radius
        ex, ey = ox + nx * rng, oy + ny * rng
        pygame.draw.polygon(surface, WAVE[2], [S(ox - ny * w, oy + nx * w), S(ex - ny * w, ey + nx * w),
                                               S(ex + ny * w, ey - nx * w), S(ox + ny * w, oy - nx * w)], 1)
    elif shape == "explw":
        a, h = math.atan2(ny, nx), math.radians(move.angle)
        pts = [c] + [S(ox + math.cos(a - h + 2 * h * i / 14) * rng,
                       oy + math.sin(a - h + 2 * h * i / 14) * rng) for i in range(15)]
        pygame.draw.polygon(surface, WAVE[2], pts, 1)
    elif shape == "explboom":
        pygame.draw.circle(surface, WAVE[2], c, int(move.radius * ts), 1)
        pygame.draw.circle(surface, HOT[1], c, int(float(move.effects.get("inner", 4.0)) * ts), 1)
    else:
        pygame.draw.circle(surface, HOT[1], c, int(0.9 * ts), 1)
    return True
