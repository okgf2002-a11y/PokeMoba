"""Grafica della linea Dreepy (engine/dragapult.py): Dreepy dell'Equipaggio in volo e
a terra, bersaglio del Bombardamento, icone di chi è a bordo sopra la barra della
vita, effetti istantanei (STYLES), HUD della passiva e mirini.

I Dreepy sono i fotogrammi dello sprite 0885 (assets/pokemon), mai ridisegnati; qui
si disegnano solo scie, vento, anelli e lampi, alla bassa risoluzione del mondo.
Tutto ciò che è fisso sta in _CACHE: a ogni frame solo blit.
"""
from __future__ import annotations

import math
import random

import pygame

import config
from engine.dragapult import DRAG_PASSIVES, GROUND_TIME, crew_max
from engine.vec import direction_index

TEAL = ((22, 58, 72), (56, 140, 150), (120, 214, 206), (214, 255, 244))
GHOST = ((44, 28, 78), (104, 78, 170), (166, 140, 226), (228, 214, 255))
RED = ((110, 24, 48), (226, 70, 92), (255, 168, 160))
ICE = ((40, 74, 120), (110, 176, 226), (196, 236, 255))
ALLY, FOE = (110, 190, 255), (255, 110, 96)
WHITE = (255, 255, 255)
OUT = (12, 12, 22)
LIFT = 0.42                          # tile: i Dreepy volano all'altezza del busto
PASSIVE_NAMES = {k: "Equipaggio" for k in DRAG_PASSIVES}

_CACHE: dict = {}


def _al(f, k=2.0):
    return max(0, min(255, int(255 * min(1.0, f * k))))


# --- sprite forniti ---------------------------------------------------------------------

def _frame(anim, d, i):
    """Fotogramma dello sprite 0885, ritagliato (None se la cartella manca)."""
    fr = _CACHE.get(("fr", anim))
    if fr is None:
        from .sprites.spritesheet import load_pokemon_animations
        aset = load_pokemon_animations("assets/pokemon/0885")
        an = aset.anims.get(anim) if aset is not None else None
        fr = _CACHE[("fr", anim)] = an.frames if an is not None else []
    if not fr:
        return None
    i %= len(fr[d])
    key = ("cut", anim, d, i)
    if key not in _CACHE:
        spr = fr[d][i]
        _CACHE[key] = spr.subsurface(spr.get_bounding_rect())
    return _CACHE[key]


def _icon(on, k=1):
    """Testa del Dreepy visto di fronte (metà alta dello sprite), accesa o spenta."""
    key = ("icon", on, k)
    if key not in _CACHE:
        spr = _frame("Idle", 0, 0)
        if spr is not None:
            w, h = spr.get_size()                         # solo il muso, senza le corna
            cw = min(w, 11)
            spr = spr.subsurface(((w - cw) // 2, 0, cw, max(1, h * 3 // 5))).copy()
            if not on:
                spr.fill((70, 70, 84), special_flags=pygame.BLEND_RGB_MULT)
            spr = pygame.transform.scale(spr, (spr.get_width() * k, spr.get_height() * k))
        _CACHE[key] = spr
    return _CACHE[key]


def _shadow(surface, x, y, w=13):
    key = ("sh", w)
    if key not in _CACHE:
        s = pygame.Surface((w, 5), pygame.SRCALPHA)
        pygame.draw.ellipse(s, (0, 0, 0, 90), s.get_rect())
        _CACHE[key] = s
    surface.blit(_CACHE[key], (int(x) - w // 2, int(y) - 1))


def _wisp(surface, x, y, r, pal):
    """Sbuffo spettrale: due cerchi a gradini, luce in alto a sinistra."""
    if r < 1:
        return
    pygame.draw.circle(surface, pal[1], (int(x), int(y)), r)
    if r > 1:
        pygame.draw.circle(surface, pal[2], (int(x) - 1, int(y) - 1), r - 1)


# --- disegni persistenti (game/world_fx.py) -----------------------------------------------

def draw_shot(surface, camera, o, now) -> None:
    ts = config.TILE_SIZE
    p, d = o["pos"], o["dir"]
    x, y = camera.world_to_screen(p.x * ts, p.y * ts)
    _shadow(surface, x + 2, y + 2)
    pal = GHOST if o.get("free") or o.get("back") else TEAL
    y -= LIFT * ts
    for k in range(6, 0, -1):
        w = math.sin(now * 30 + k * 1.1) * 2
        _wisp(surface, x - d.x * k * 5 - d.y * w, y - d.y * k * 5 + d.x * w, 4 - k // 2, pal)
    spr = _frame("Walk", direction_index(d.x, d.y), int(now * 16))
    if spr is not None:
        surface.blit(spr, spr.get_rect(center=(int(x), int(y))))


def draw_ground(surface, camera, g, now, team) -> None:
    """Dreepy che aspetta a terra: anello della squadra che si consuma in 6 s."""
    ts = config.TILE_SIZE
    x, y = camera.world_to_screen(g["c"].x * ts, g["c"].y * ts)
    left = max(0.0, min(1.0, (g["end"] - now) / GROUND_TIME))
    col = ALLY if g["team"] == team else FOE
    for i in range(16):
        a = -math.pi / 2 + i * math.tau / 16
        on = i / 16 < left
        surface.fill(col if on else (46, 46, 58),
                     (int(x + math.cos(a) * 11), int(y + math.sin(a) * 6), 2, 1))
    if left < 0.17 and int(now * 8) % 2:                  # sta per tornare: lampeggia
        return
    bob = int(1.5 * math.sin(now * 4 + g.get("seed", 0)))
    _shadow(surface, x + 1, y + 1, 11)
    spr = _frame("Idle", direction_index(g["dir"].x, g["dir"].y), int(now * 5))
    if spr is not None:
        surface.blit(spr, spr.get_rect(midbottom=(int(x), int(y) - 1 + bob)))


def _zone(r, foe):
    """Area del Bombardamento: velo a scacchiera e bordo a tratti."""
    key = ("zone", r, foe)
    if key not in _CACHE:
        n = 2 * r + 4
        s = pygame.Surface((n, n), pygame.SRCALPHA)
        col = FOE if foe else ALLY
        for py in range(n):
            for px in range(n):
                q = math.hypot(px - r - 2, py - r - 2)
                if q <= r and (px + py) % 2 == 0:
                    s.set_at((px, py), (*GHOST[0], 120))
                if abs(q - r) < 1.0 and int(math.atan2(py - r - 2, px - r - 2) * 14) % 3:
                    s.set_at((px, py), (*col, 240))
        _CACHE[key] = s
    return _CACHE[key]


def draw_bomb_zone(surface, camera, b, now, team) -> None:
    ts = config.TILE_SIZE
    x, y = (int(v) for v in camera.world_to_screen(b["c"].x * ts, b["c"].y * ts))
    r = int(b["r"] * ts)
    spr = _zone(r, b["team"] != team)
    surface.blit(spr, spr.get_rect(center=(x, y)))
    t = (now - b["start"]) / b["step"]
    u = t - int(t)                                        # caduta del prossimo
    pygame.draw.circle(surface, RED[1], (x, y), max(2, int(r * (1.0 - u))), 1)


def draw_bomb_fall(surface, camera, b, now) -> None:
    """Il Dreepy in caduta, sopra le unità."""
    ts = config.TILE_SIZE
    x, y = camera.world_to_screen(b["c"].x * ts, b["c"].y * ts)
    t = (now - b["start"]) / b["step"]
    i, u = int(t), t - int(t)
    if i >= b["n"] or u < 0.35:
        return
    h = (1.0 - (u - 0.35) / 0.65) * 5.0 * ts
    sx = (0.7, -0.7, 0.35, -0.35)[i % 4] * ts * (h / (5.0 * ts))
    for k in range(7, 0, -1):
        _wisp(surface, x + sx * (1 + k * 0.15), y - h - k * 6, 5 - k // 2, TEAL)
    spr = _frame("Walk", 0, int(now * 16))
    if spr is not None:
        surface.blit(spr, spr.get_rect(center=(int(x + sx), int(y - h))))


# --- forme disegnate da FXSystem._draw_shapes -------------------------------------------------

SHAPES = ("dragbolt", "draggust", "draghome")
AA_TRAVEL = {"dragbolt": 0.85}


def draw_shape(overlay, s, S, ts, f, a):
    kind, t = s["kind"], 1.0 - f
    if kind == "dragbolt":
        # Attacco base: scheggia spettrale con una scia corta.
        (ax, ay), (bx, by) = S(*s["a"]), S(*s["b"])
        u = min(1.0, t / 0.85)
        if u >= 1.0:
            return
        L = math.hypot(bx - ax, by - ay) or 1.0
        nx, ny = (bx - ax) / L, (by - ay) / L
        x, y = ax + (bx - ax) * u, ay + (by - ay) * u - LIFT * ts
        for k in range(4, 0, -1):
            pygame.draw.circle(overlay, (*TEAL[1], 210 - 40 * k),
                               (int(x - nx * k * 4), int(y - ny * k * 4)), max(1, 3 - k // 2))
        pts = [(x + nx * 6, y + ny * 6), (x - ny * 3, y + nx * 3), (x - nx * 5, y - ny * 5),
               (x + ny * 3, y - nx * 3)]
        pygame.draw.polygon(overlay, (*TEAL[0], 255), pts)
        pygame.draw.line(overlay, (*TEAL[3], 255), (x - nx * 2, y - ny * 2), (x + nx * 4, y + ny * 4), 2)
    elif kind == "draggust":
        # Spettrovento: archi di vento che si allargano nel cono.
        cx, cy = S(*s["c"])
        an, half, R, pal = s["ang"], s["half"], s["r"] * ts, s["pal"]
        for k in range(4):
            u = t * 1.45 - k * 0.14
            if not 0.0 < u < 1.0:
                continue
            al = int(230 * min(1.0, (1.0 - u) * 2.2))
            for part in (-1, 0, 1):                       # tre tratti, non un arco pieno
                m = an + part * half * 0.64
                pts = [(cx + math.cos(m + half * 0.26 * j / 3) * R * (0.2 + 0.8 * u) * (1 - 0.005 * j * j),
                        cy + math.sin(m + half * 0.26 * j / 3) * R * (0.2 + 0.8 * u) * (1 - 0.005 * j * j)
                        - 0.25 * ts) for j in range(-3, 4)]
                pygame.draw.lines(overlay, (*pal[0], al // 2), False, [(x + 1, y + 2) for x, y in pts], 3)
                pygame.draw.lines(overlay, (*pal[1 + (k + part) % 2], al), False, pts, 2)
    elif kind == "draghome":
        # Il Dreepy risale a bordo: si alza e sfuma verso Dragapult.
        (ax, ay), (bx, by) = S(*s["a"]), S(*s["b"])
        u = t * t
        x, y = ax + (bx - ax) * u, ay + (by - ay) * u - math.sin(math.pi * t) * 0.7 * ts - 6
        for k in range(1, 4):
            v = max(0.0, u - 0.07 * k)
            pygame.draw.circle(overlay, (*GHOST[2], 170 - 40 * k),
                               (int(ax + (bx - ax) * v), int(ay + (by - ay) * v - 6)), 4 - k)
        spr = _frame("Walk", direction_index(bx - ax, by - ay), int(t * 8))
        if spr is not None:
            overlay.blit(spr, spr.get_rect(center=(int(x), int(y))))


# --- handler degli eventi --------------------------------------------------------------------------

def _bits(fx, c, n, cols, speed=1.8, life=(0.2, 0.45), up=0.4, size=(1, 2)):
    for _ in range(n):
        an, v = random.uniform(0, math.tau), random.uniform(0.4, 1.0) * speed
        fx._add(c[0], c[1], math.cos(an) * v, math.sin(an) * v * 0.7 - up,
                random.uniform(*life), random.choice(cols), random.choice(size))


def _up(c, h=LIFT):
    return (c[0], c[1] - h)


def fx_shot(fx, e, col):
    fx._shape(kind="dragbolt", a=e["a"], b=e["b"], col=TEAL[2], life=0.3)


def _burst(pal, r, n):
    def go(fx, e, col):
        c = e.get("c")
        if c is None:
            return
        fx._shape(kind="impactstar", c=_up(c), r=r, rot=random.uniform(0, 1), n=6, col=pal[1],
                  life=0.28, cols=pal[:3])
        _bits(fx, _up(c), n, pal[1:], speed=2.4)
    return go


def fx_wind(fx, e, col):
    o, d = e.get("o"), e.get("dir")
    if o is None or d is None:
        return
    pal = ICE if e.get("cold") else GHOST[:3]
    ang, half, r = math.atan2(d[1], d[0]), math.radians(e.get("angle", 35)), e.get("range", 4.0)
    fx._shape(kind="draggust", c=o, ang=ang, half=half, r=r, pal=pal, col=pal[1], life=0.5)
    for _ in range(26):
        a, q = ang + random.uniform(-half, half), random.uniform(0.3, r * 0.7)
        v = random.uniform(3.0, 6.0)
        fx._add(o[0] + math.cos(a) * q, o[1] + math.sin(a) * q - 0.25, math.cos(a) * v,
                math.sin(a) * v, random.uniform(0.2, 0.4), random.choice(pal[1:]), random.choice((1, 2)))


def fx_board(fx, e, col):
    a, b = e.get("c"), e.get("to")
    if a is not None and b is not None:
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        fx._shape(kind="draghome", a=a, b=b, col=GHOST[2], life=min(0.5, 0.15 + 0.05 * d))
        _bits(fx, _up(a, 0.2), 6, GHOST[1:], speed=0.9)


def _ring(pal, r0, r1, n, up=0.8):
    def go(fx, e, col):
        c = e.get("c")
        if c is not None:
            fx._shape(kind="ring", c=_up(c, 0.2), r0=r0, r1=r1, col=pal[2], life=0.38, wd=0.08)
            _bits(fx, _up(c), n, pal[1:], speed=1.6, up=up)
    return go


def fx_boom(fx, e, col):
    c, r = e.get("c"), float(e.get("radius", 3.0))
    if c is None:
        return
    fx._shape(kind="flash", c=_up(c, 0.2), r=r * 0.4, col=WHITE, life=0.1)
    fx._shape(kind="impactstar", c=_up(c, 0.3), r=1.5, rot=random.uniform(0, 1), n=9, col=TEAL[2],
              life=0.35, cols=(TEAL[0], TEAL[2], TEAL[3]))
    fx._shape(kind="ring", c=c, r0=0.4, r1=r, col=TEAL[2], life=0.36, wd=0.16)
    fx._dust(c, r * 0.55, n=14)
    _bits(fx, _up(c, 0.2), 26, (*TEAL[1:], RED[1]), speed=5.0, size=(2, 2))


def fx_none(fx, e, col):
    """Il lancio si vede già dai Dreepy in volo o dall'area."""


STYLES = {
    "dragshot": fx_shot, "dragdarts": fx_none, "dragdarthit": _burst(TEAL, 0.62, 12),
    "draggraze": _burst(GHOST, 0.5, 8), "dragwind": fx_wind, "dragboard": fx_board,
    "dragphase": _ring(GHOST, 1.0, 0.3, 16), "dragswarm": _ring(TEAL, 0.3, 1.5, 26, 1.4),
    "dragbomb": _ring(TEAL, 0.8, 0.3, 10), "dragboom": fx_boom,
    "dragfizz": _ring(GHOST, 0.3, 0.8, 10),
}


# --- disegni sulle unità ----------------------------------------------------------------------------------

def phasing(u, now) -> bool:
    return getattr(u, "drag_phase_until", -1.0) > now


def draw_unit_overlay(surface, u, gx, gy, now, ts):
    if getattr(u, "passive_id", "") not in PASSIVE_NAMES and getattr(u, "dex", 0) not in (885, 886, 887):
        return
    r = int(getattr(u, "radius", 0.5) * ts)
    n, top = int(getattr(u, "drag_aboard", 0)), crew_max(getattr(u, "level", 1))
    ic = _icon(True)
    if ic is not None:                                    # Equipaggio, sopra la barra
        step = ic.get_width() + 1
        x0 = gx - (top * step - 1) // 2
        for i in range(top):
            surface.blit(_icon(i < n), (x0 + i * step, gy - 2 * r - 17 - ic.get_height()))
    if getattr(u, "drag_clear_until", -1.0) > now:        # Corpochiaro: velo che sale
        for i in range(3):
            q = (now * 1.6 + i / 3) % 1.0
            w = int(r * (1.1 - 0.4 * q))
            pygame.draw.ellipse(surface, TEAL[2 + (i == 0)], (gx - w, int(gy - 4 - q * 2 * r), 2 * w, 5), 1)
    for i in range(int(getattr(u, "drag_hunt_n", 0))):    # Caccia Spettrale: colpi rimasti
        a = now * 3 + i * math.tau / 3
        _wisp(surface, gx + math.cos(a) * (r + 6), gy - r + math.sin(a) * 6, 3, GHOST)
    if getattr(u, "drag_swarm_until", -1.0) > now:        # Stormo: vortice attorno
        for i in range(8):
            a = now * 7 + i * math.tau / 8
            _wisp(surface, gx + math.cos(a) * (r + 7), gy - 4 - i * 2 * r // 8 + math.sin(a) * 4,
                  2 + i % 2, TEAL)


# --- interfaccia ---------------------------------------------------------------------------------------------

def draw_hud(surface, font, p, bx, y0, bh, now):
    """Equipaggio: un Dreepy per posto, accesi quelli a bordo."""
    n, top = int(getattr(p, "drag_aboard", 0)), crew_max(getattr(p, "level", 1))
    box = pygame.Rect(bx, y0, bh, bh)
    pygame.draw.rect(surface, TEAL[0], box)
    k = 3 if top == 1 else 2
    for i in range(top):
        ic = _icon(i < n, k)
        if ic is not None:
            cx = box.centerx if top == 1 else box.x + bh * (1 + 2 * (i % 2)) // 4
            cy = box.centery if top <= 2 else box.y + bh * (1 + 2 * (i // 2)) // 4
            surface.blit(ic, ic.get_rect(center=(cx, cy)))
    pygame.draw.rect(surface, TEAL[2] if n else (110, 110, 122), box, 2)
    surface.blit(font.render("Equipaggio %d/%d" % (n, top), True, TEAL[2]), (bx - 4, y0 - 18))


# --- mirini ------------------------------------------------------------------------------------------------------

def draw_aim(surface, S, ts, ox, oy, nx, ny, dist, move) -> bool:
    shape, rng = move.shape, move.range
    if not shape.startswith("drag"):
        return False
    c = tuple(int(v) for v in S(ox, oy))
    if shape == "dragdarts":
        w = move.radius
        ex, ey = ox + nx * rng, oy + ny * rng
        pygame.draw.polygon(surface, TEAL[2], [S(ox - ny * w, oy + nx * w), S(ex - ny * w, ey + nx * w),
                                               S(ex + ny * w, ey - nx * w), S(ox + ny * w, oy - nx * w)], 1)
    elif shape == "dragwind":
        a, h = math.atan2(ny, nx), math.radians(move.angle)
        pts = [c] + [S(ox + math.cos(a - h + 2 * h * i / 14) * rng,
                       oy + math.sin(a - h + 2 * h * i / 14) * rng) for i in range(15)]
        pygame.draw.polygon(surface, GHOST[2], pts, 1)
    elif shape == "dragbomb":
        d = min(dist, rng)
        e = S(ox + nx * d, oy + ny * d)
        pygame.draw.circle(surface, (90, 90, 90), c, int(rng * ts), 1)
        pygame.draw.circle(surface, TEAL[2], (int(e[0]), int(e[1])), int(move.radius * ts), 1)
    else:
        pygame.draw.circle(surface, TEAL[2], c, int(0.9 * ts), 1)
    return True
