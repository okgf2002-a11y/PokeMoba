"""Grafica della linea Larvesta > Volcarona (con Slither Wing e Iron Moth) e delle
aree di meteo locale (sole di Rocciacalda, campo elettrico di Elettroseme).

A terra, sotto le unità (draw_ground, dal renderer): ventagli che bruciano, Scia di
Cenere, nubi velenose di Iron Moth, sole e campo elettrico locali. Effetti istantanei
in STYLES, forme per FXSystem._draw_shapes, aloni sulle unità, HUD delle Braci, mirini
e scritte del negozio.

Pixel art: fondi e sprite disegnati UNA volta a bassa risoluzione (_CACHE), scala x2
nearest; a ogni frame solo blit. I bordi a terra sono quelli VERI: per i ventagli
azzurro i nostri, rosso i nemici.
"""
from __future__ import annotations

import math
import random

import pygame

import config

from .scy_fx import draw_blade

FIRE = ((92, 22, 16), (204, 58, 26), (248, 146, 44), (255, 230, 142))
BUZZ = ((44, 66, 22), (122, 164, 46), (194, 222, 92), (244, 252, 196))     # suono di Coleottero
SAP = ((20, 74, 34), (56, 158, 72), (132, 226, 122), (222, 255, 206))
ASH = ((38, 34, 36), (78, 70, 70), (126, 114, 110), (214, 120, 52))
ANCIENT = ((84, 24, 20), (196, 60, 34), (246, 158, 60), (255, 238, 190))   # Slither Wing
FUTURE = ((22, 56, 74), (62, 150, 172), (146, 232, 236), (240, 255, 255))  # Iron Moth
TOX = ((52, 22, 78), (118, 54, 168), (188, 112, 226), (236, 204, 255))
SUN = ((150, 84, 18), (244, 178, 56), (255, 224, 130), (255, 250, 214))
ELEC = ((120, 96, 14), (240, 206, 52), (255, 240, 130), (255, 255, 224))
WHITE = (255, 255, 255)
OUT = (20, 10, 14)
FOE = (240, 84, 88)
ALLY = (110, 206, 255)

PASSIVE_NAMES = {"braci": "Braci", "corpodifuoco": "Braci + Corpodifuoco",
                 "volcslither": "Slither Wing", "volcmoth": "Iron Moth"}
_FORM_PAL = {"volcslither": ANCIENT, "volcmoth": FUTURE}

_CACHE: dict = {}


def _al(f, k=2.0):
    return max(0, min(255, int(255 * min(1.0, f * k))))


def _x2(lo):
    return pygame.transform.scale(lo, (lo.get_width() * 2, lo.get_height() * 2))


def _sprite(key, rows, cmap):
    spr = _CACHE.get(key)
    if spr is None:
        lo = pygame.Surface((len(rows[0]), len(rows)), pygame.SRCALPHA)
        for y, row in enumerate(rows):
            for x, ch in enumerate(row):
                if ch in cmap:
                    lo.set_at((x, y), cmap[ch])
        spr = _CACHE[key] = _x2(lo)
    return spr


_FLAMES = (("...m....", "..mm....", "..mlm...", ".mlhlm..", ".mlhhlm.", "dmlhhlmd", ".dmllmd.", "..dddd.."),
           ("....m...", "...mm.m.", ".m.mlm..", ".mmlhlm.", "dmlhhlm.", "dmlhhlmd", ".dmllmd.", "..dddd.."),
           (".....m..", ".m..mm..", ".mm.lm..", "..mlhlm.", ".mlhhlmd", "dmlhhlmd", ".dmllmd.", "..dddd.."))


def _flame(i, pal=FIRE):
    return _sprite(("flame", i % 3, pal), _FLAMES[i % 3],
                   {"d": pal[0], "m": pal[1], "l": pal[2], "h": pal[3]})


def _retino(size, col, al):
    """Velo a scacchiera (un pixel sì e uno no) grande `size`, a bassa risoluzione."""
    key = ("ret", size, col, al)
    s = _CACHE.get(key)
    if s is None:
        s = pygame.Surface(size, pygame.SRCALPHA)
        tile = pygame.Surface((32, 32), pygame.SRCALPHA)
        for y in range(32):
            for x in range(y % 2, 32, 2):
                tile.set_at((x, y), (*col, al))
        for y in range(0, size[1], 32):
            for x in range(0, size[0], 32):
                s.blit(tile, (x, y))
        _CACHE[key] = s
    return s


def _masked(mask, col, al):
    """Retino ritagliato dentro `mask` (bianco pieno = dentro)."""
    out = _retino(mask.get_size(), col, al).copy()
    out.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    return out


# --- a terra ---------------------------------------------------------------------------

def _sector(c, r, ang, half, n=18):
    return [c] + [(c[0] + math.cos(ang - half + 2 * half * i / n) * r,
                   c[1] + math.sin(ang - half + 2 * half * i / n) * r) for i in range(n + 1)]


def _fan_ground(ts, rng, half, ang, foe):
    """Ventaglio bruciato: terra annerita a retino, braci e bordo vero a tratti."""
    q = round(math.degrees(ang) / 3) % 120
    key = ("fan", ts, rng, round(half, 3), q, foe)
    spr = _CACHE.get(key)
    if spr is None:
        ang = math.radians(q * 3)
        r = rng * ts / 2.0
        n = int(2 * r) + 8
        c = (n / 2.0, n / 2.0)
        lo = pygame.Surface((n, n), pygame.SRCALPHA)
        for rr, col, al in ((r, FIRE[0], 170), (r * 0.94, FIRE[1], 70)):
            mask = pygame.Surface((n, n), pygame.SRCALPHA)
            pygame.draw.polygon(mask, WHITE, _sector(c, rr, ang, half))
            lo.blit(_masked(mask, col, al), (0, 1 if col is FIRE[1] else 0))
        rnd = random.Random(q)
        for _ in range(int(r * half * 0.9)):                 # braci accese sparse
            a, d = ang + rnd.uniform(-half, half) * 0.92, r * math.sqrt(rnd.uniform(0.04, 0.9))
            lo.fill(rnd.choice((FIRE[1], FIRE[2], FIRE[2])),
                    (int(c[0] + math.cos(a) * d), int(c[1] + math.sin(a) * d), 2, 1))
        edge = _sector(c, r - 1, ang, half, 40)
        edge.append(c)
        col, run = (*(FOE if foe else ALLY), 235), 0.0
        for (x0, y0), (x1, y1) in zip(edge, edge[1:]):       # tratti di 4 px
            L = math.hypot(x1 - x0, y1 - y0)
            for k in range(max(1, int(L * 1.4))):
                u = k / max(1, int(L * 1.4))
                if int((run + L * u) / 4) % 2 == 0:
                    lo.set_at((int(x0 + (x1 - x0) * u), int(y0 + (y1 - y0) * u)), col)
            run += L
        if len(_CACHE) > 400:                                # direzioni vecchie
            for k in [k for k in _CACHE if k[0] == "fan"]:
                del _CACHE[k]
        spr = _CACHE[key] = _x2(lo)
    return spr


def _blit(surface, spr, x, y, fade):
    if fade < 0.99:
        spr.set_alpha(int(255 * max(0.0, fade)))
        surface.blit(spr, spr.get_rect(center=(int(x), int(y))))
        spr.set_alpha(255)
    else:
        surface.blit(spr, spr.get_rect(center=(int(x), int(y))))


def _fade(z, now, fin=0.12, fout=0.4):
    return max(0.0, min(1.0, (now - z["start"]) / fin, (z["end"] - now) / fout))


def draw_fan(surface, camera, z, now, team):
    ts = config.TILE_SIZE
    x, y = camera.world_to_screen(z["c"].x * ts, z["c"].y * ts)
    ang = math.atan2(z["dir"].y, z["dir"].x)
    fade = _fade(z, now)
    _blit(surface, _fan_ground(ts, z["range"], z["half"], ang, z["team"] != team), x, y, fade)
    rnd = random.Random(int(z["c"].x * 97 + z["c"].y * 31 + ang * 50))
    pts = []
    for i in range(int(z["range"] * z["range"] * z["half"] * 0.85)):   # fiammelle
        a = ang + rnd.uniform(-1, 1) * z["half"] * 0.9
        d = z["range"] * ts * math.sqrt(rnd.uniform(0.05, 0.92))
        pts.append((y + math.sin(a) * d, x + math.cos(a) * d, i, rnd.random()))
    for fy, fx, i, ph in sorted(pts):
        k = (now * 1.3 + ph) % 1.0
        if k > 0.8 * fade:                                  # si spegne e si riaccende
            continue
        spr = _flame(i + int(now * 9 + ph * 7))
        surface.blit(spr, spr.get_rect(midbottom=(int(fx), int(fy + 3))))


def _blob(kind, var, pal):
    """Macchia tonda irregolare a retino (cenere, nube velenosa)."""
    key = ("blob", kind, var, pal)
    spr = _CACHE.get(key)
    if spr is None:
        n = 20 if kind == "ash" else 24
        lo = pygame.Surface((n, n), pygame.SRCALPHA)
        rnd = random.Random(var * 13 + 5)
        for lay, (col, al, k) in enumerate(((pal[0], 150, 1.0), (pal[1], 170, 0.78), (pal[2], 150, 0.42))):
            mask = pygame.Surface((n, n), pygame.SRCALPHA)
            for _ in range(5):
                a, d = rnd.uniform(0, math.tau), rnd.uniform(0.1, 0.42) * n / 2 * k
                pygame.draw.circle(mask, WHITE, (n / 2 + math.cos(a) * d - lay, n / 2 + math.sin(a) * d - lay),
                                   n * 0.30 * k)
            lo.blit(_masked(mask, col, al), (lay % 2, 0))
        for _ in range(4 if kind == "ash" else 3):          # tizzoni o bolle
            p = (int(n / 2 + rnd.uniform(-6, 6)), int(n / 2 + rnd.uniform(-6, 6)))
            lo.fill(pal[3], (*p, 1 if kind == "ash" else 2, 1 if kind == "ash" else 2))
        spr = _CACHE[key] = _x2(lo)
    return spr


def draw_ash(surface, camera, s, now):
    ts = config.TILE_SIZE
    ax, ay = camera.world_to_screen(s["a"].x * ts, s["a"].y * ts)
    bx, by = camera.world_to_screen(s["b"].x * ts, s["b"].y * ts)
    n = max(1, int(math.hypot(bx - ax, by - ay) / (0.55 * ts)))
    fade = _fade(s, now, 0.1, 0.8)
    for i in range(n + 1):
        u = i / n
        _blit(surface, _blob("ash", i % 4, ASH), ax + (bx - ax) * u, ay + (by - ay) * u, fade)
        if i % 2 == 0:                                      # fumo che sale piano
            k = (now * 0.7 + i * 0.37) % 1.0
            sx, sy = ax + (bx - ax) * u + math.sin(i + now * 2) * 3, ay + (by - ay) * u - k * 16
            if fade * (1 - k) > 0.35:
                surface.fill(ASH[2], (int(sx), int(sy), 2, 2))


def draw_trail(surface, camera, t, now):
    ts = config.TILE_SIZE
    x, y = camera.world_to_screen(t["c"].x * ts, t["c"].y * ts)
    fade = _fade(t, now, 0.15, 0.9)
    _blit(surface, _blob("tox", t.get("seed", 0) % 4, TOX), x, y, fade)
    k = (now * 0.9 + t.get("seed", 0) * 0.13) % 1.0
    if fade > 0.5 and k < 0.7:                              # bolla che sale
        bx, by = int(x + (t.get("seed", 0) % 7 - 3) * 2), int(y - k * 12)
        pygame.draw.circle(surface, TOX[0], (bx, by), 3)
        pygame.draw.circle(surface, TOX[2], (bx, by), 2)


def _weather_ground(ts, r_tiles, pal, sun):
    key = ("meteo", ts, r_tiles, sun)
    spr = _CACHE.get(key)
    if spr is None:
        r = r_tiles * ts / 2.0
        n = int(2 * r) + 8
        c = (n / 2.0, n / 2.0)
        lo = pygame.Surface((n, n), pygame.SRCALPHA)
        for k, al in ((1.0, 52), (0.72, 46)) if sun else ((1.0, 48),):   # sole: più caldo al centro
            mask = pygame.Surface((n, n), pygame.SRCALPHA)
            pygame.draw.circle(mask, WHITE, c, r * k)
            lo.blit(_masked(mask, pal[1], al), (0, 0 if k == 1.0 else 1))
        steps = int(math.tau * r * 1.5)
        for i in range(steps):
            a = i * math.tau / steps
            if (i * 32 // steps) % 4 != 3:
                for k in (0.0, 1.0):
                    lo.set_at((int(c[0] + math.cos(a) * (r - k)), int(c[1] + math.sin(a) * (r - k))),
                              (*(pal[2] if k else pal[1]), 220))
        if sun:                                             # raggi corti fuori dal bordo interno
            for i in range(16):
                a = i * math.tau / 16
                for d in range(3, 7):
                    lo.set_at((int(c[0] + math.cos(a) * (r - d)), int(c[1] + math.sin(a) * (r - d))),
                              (*pal[2], 200))
        spr = _CACHE[key] = _x2(lo)
    return spr


def draw_weather(surface, camera, z, now, sun):
    """Sole locale (Rocciacalda) o campo elettrico locale (Elettroseme)."""
    ts = config.TILE_SIZE
    pal = SUN if sun else ELEC
    x, y = camera.world_to_screen(z["c"].x * ts, z["c"].y * ts)
    fade = _fade(z, now, 0.25, 0.5)
    R = z["radius"] * ts
    _blit(surface, _weather_ground(ts, z["radius"], pal, sun), x, y, fade)
    if fade < 0.4:
        return
    if sun:                                                 # pulviscolo dorato che sale
        for i in range(12):
            a, d = i * 2.399, R * math.sqrt((i + 0.5) / 12) * 0.95
            k = (now * 0.5 + i * 0.31) % 1.0
            surface.fill(pal[2] if k < 0.6 else pal[1],
                         (int(x + math.cos(a) * d), int(y + math.sin(a) * d - k * 16), 2, 2))
        return
    rnd = random.Random(int(now * 14) + int(z["c"].x * 7))  # saette che corrono a terra
    for i in range(6):
        a = rnd.uniform(0, math.tau)
        d = R * (rnd.uniform(0.2, 0.8) if i < 3 else 0.97)
        dr = rnd.uniform(0, math.tau) if i < 3 else a + math.pi / 2
        px, py = x + math.cos(a) * d, y + math.sin(a) * d
        pts = [(px, py)]
        for _ in range(4):
            px, py = px + math.cos(dr) * 6 + rnd.uniform(-4, 4), py + math.sin(dr) * 6 + rnd.uniform(-4, 4)
            if math.hypot(px - x, py - y) > R:
                break
            pts.append((px, py))
        if len(pts) > 1:
            pygame.draw.lines(surface, pal[0], False, [(p + 1, q + 1) for p, q in pts], 2)
            pygame.draw.lines(surface, pal[2], False, pts, 2)


def draw_ground(surface, camera, m, now, team, seen) -> None:
    for z in getattr(m, "sun_zones", ()):
        if z["team"] == team or seen(z["c"]):
            draw_weather(surface, camera, z, now, True)
    for z in getattr(m, "elec_zones", ()):
        if z["team"] == team or seen(z["c"]):
            draw_weather(surface, camera, z, now, False)
    for s in getattr(m, "volc_ash", ()):
        if s["team"] == team or seen(s["c"]):
            draw_ash(surface, camera, s, now)
    for t in getattr(m, "volc_trails", ()):
        if t["team"] == team or seen(t["c"]):
            draw_trail(surface, camera, t, now)
    for z in getattr(m, "volc_zones", ()):                  # le vedono tutti
        draw_fan(surface, camera, z, now, team)


# --- forme disegnate da FXSystem._draw_shapes ------------------------------------------------

SHAPES = ("volcshot", "volcscales", "volcwave", "volcblade", "volcbeam", "volcburst", "volcslurp")
AA_TRAVEL = {"volcshot": 0.85}


def draw_shape(overlay, s, S, ts, f, a):
    kind, t = s["kind"], 1.0 - f
    al = _al(f, 2.4)
    if kind == "volcshot":
        # Attacco base a distanza: brace con la coda (o dardo di plasma di Iron Moth).
        ax, ay = S(*s["a"])
        bx, by = S(*s["b"])
        u = min(1.0, t / 0.85)
        if u >= 1.0:
            return
        L = math.hypot(bx - ax, by - ay) or 1.0
        ux, uy = (bx - ax) / L, (by - ay) / L
        x, y = ax + (bx - ax) * u, ay + (by - ay) * u - s.get("lift", 0.4) * ts
        pal = s["pal"]
        for k, (r, c) in enumerate(((2, pal[1]), (3, pal[1]), (3, pal[2]))):
            d = (3 - k) * 5
            if d < L * u:
                wob = math.sin(t * 40 + k * 2) * 1.5
                pygame.draw.circle(overlay, (*c, 150 + 30 * k),
                                   (int(x - ux * d - uy * wob), int(y - uy * d + ux * wob)), r)
        pygame.draw.circle(overlay, OUT, (int(x) + 1, int(y) + 1), 5)
        pygame.draw.circle(overlay, pal[2], (int(x), int(y)), 4)
        overlay.fill(pal[3], (int(x) - 2, int(y) - 2, 3, 3))
    elif kind == "volcscales":
        # Scaglie Ardenti: scaglie infuocate che si aprono a ventaglio.
        ox, oy = S(*s["o"])
        rnd = random.Random(s["seed"])
        R = s["rng"] * ts
        for i in range(s["n"]):
            an = s["ang"] + rnd.uniform(-1, 1) * s["half"] * 0.95
            d = R * rnd.uniform(0.45, 1.0) * min(1.0, 1.0 - (1.0 - t) ** 2.2)
            x, y = ox + math.cos(an) * d, oy + math.sin(an) * d - 0.35 * ts * (1 - t)
            spin = an + math.sin(t * 9 + i) * 0.8
            ca, sa = math.cos(spin), math.sin(spin)
            w, h = 5, 2.6
            for g, c in ((1.3, OUT), (0, FIRE[2] if i % 3 else FIRE[1])):
                pygame.draw.polygon(overlay, (*c, al), [
                    (x + ca * (w + g), y + sa * (w + g)), (x - sa * (h + g), y + ca * (h + g)),
                    (x - ca * (w + g), y - sa * (w + g)), (x + sa * (h + g), y - ca * (h + g))])
            overlay.fill((*FIRE[3], al), (int(x) - 1, int(y) - 1, 2, 2))
    elif kind == "volcwave":
        # Ronzio: archi di suono seghettati che avanzano nel cono.
        ox, oy = S(*s["o"])
        R, pal = s["rng"] * ts, s["pal"]
        for k in range(4):
            u = t * 1.35 - k * 0.13
            if not 0.04 < u <= 1.0:
                continue
            r = R * u
            n = max(8, int(r * s["half"] / 3))
            arc, saw = [], []
            for i in range(n + 1):                          # arco liscio + vibrazione fitta dietro
                an = s["ang"] - s["half"] + 2 * s["half"] * i / n
                ca, sa = math.cos(an), math.sin(an)
                arc.append((ox + ca * r, oy + sa * r - 0.2 * ts))
                rr = r - 5 + (2 if i % 2 else -2)
                saw.append((ox + ca * rr, oy + sa * rr - 0.2 * ts))
            ak = int(al * (1.0 - 0.35 * u))
            pygame.draw.lines(overlay, (*pal[1], ak // 2), False, saw, 1)
            pygame.draw.lines(overlay, (*pal[0], ak), False, [(x - 1, y + 1) for x, y in arc], 3)
            pygame.draw.lines(overlay, (*pal[2 + (k == 0)], ak), False, arc, 2)
    elif kind == "volcblade":
        # Tripla Ala di Slither Wing: un colpo d'ala ad arco (l'ultimo più grande).
        ox, oy = S(*s["o"])
        sg, big = (1 if s["n"] % 2 else -1), s["n"] >= 3
        half = s["half"] * (1.15 if big else 0.95)
        head = s["ang"] - sg * half + sg * 2 * half * min(1.0, t * 2.2)
        tail = s["ang"] - sg * half + sg * 2 * half * max(0.0, t * 2.2 - 0.75)
        lo, hi = min(head, tail), max(head, tail)
        if hi - lo > 0.05:
            draw_blade(overlay, ox, oy - 0.3 * ts, lo, hi, s["rng"] * ts * 0.86,
                       (0.62 if big else 0.46) * ts, (ANCIENT[0], ANCIENT[2] if big else ANCIENT[1], ANCIENT[3]), al)
    elif kind == "volcbeam":
        # Raggio Termico: fascio dritto con onde di calore che corrono verso la punta.
        ax, ay = S(*s["a"])
        bx, by = S(*s["b"])
        L = math.hypot(bx - ax, by - ay) or 1.0
        ux, uy = (bx - ax) / L, (by - ay) / L
        ay, by = ay - 0.3 * ts, by - 0.3 * ts
        L *= min(1.0, t / 0.15)
        w = s["w"] * ts * min(1.0, 0.35 + f * 1.2)
        for k, c, aa in ((1.0, FIRE[0], 0.55), (0.78, FIRE[1], 0.95), (0.48, FIRE[2], 1.0), (0.2, WHITE, 1.0)):
            h = max(1.0, w * k)
            tip = max(0.0, L - h * 0.8)
            pygame.draw.polygon(overlay, (*c, int(al * aa)), [
                (ax - uy * h, ay + ux * h), (ax + ux * tip - uy * h, ay + uy * tip + ux * h),
                (ax + ux * L, ay + uy * L),
                (ax + ux * tip + uy * h, ay + uy * tip - ux * h), (ax + uy * h, ay - ux * h)])
        step = 0.9 * ts
        d = (t * 260) % step + step * 0.5
        while d < L - 4:                                    # frecce di plasma
            x, y = ax + ux * d, ay + uy * d
            pygame.draw.lines(overlay, (*FUTURE[2], al), False, [
                (x - ux * 6 - uy * w * 0.8, y - uy * 6 + ux * w * 0.8), (x, y),
                (x - ux * 6 + uy * w * 0.8, y - uy * 6 - ux * w * 0.8)], 2)
            d += step
    elif kind == "volcburst":
        # Anello pieno che si apre fino al raggio vero (Fangonda, trasformazioni).
        cx, cy = S(*s["c"])
        R, pal = s["r"] * ts * (1.0 - (1.0 - t) ** 2.5), s["pal"]
        rnd = random.Random(s["seed"])
        n = int(8 + s["r"] * 7)
        for i in range(n):
            an = i * math.tau / n + rnd.uniform(-0.15, 0.15)
            q = max(1, int((3 + rnd.random() * 4) * (0.35 + 0.65 * f)))
            x, y = cx + math.cos(an) * max(0, R - q), cy + math.sin(an) * max(0, R - q)
            pygame.draw.circle(overlay, (*pal[0], al), (int(x) + 1, int(y) + 1), q + 1)
            pygame.draw.circle(overlay, (*pal[1 + i % 2], al), (int(x), int(y)), q)
            overlay.fill((*pal[3], al), (int(x) - q // 2, int(y) - q // 2, 1 + q // 3, 1 + q // 3))
    elif kind == "volcslurp":
        # Sanguisuga, Assorbilinfa: gocce che tornano a chi le ha rubate.
        ax, ay = S(*s["a"])
        bx, by = S(*s["b"])
        pal = s["pal"]
        for i in range(s.get("n", 6)):
            u = t * 1.5 - i * 0.08
            if not 0.0 < u < 1.0:
                continue
            side = (i % 3 - 1) * 9 * math.sin(math.pi * u)
            L = math.hypot(bx - ax, by - ay) or 1.0
            x = ax + (bx - ax) * u - (by - ay) / L * side
            y = ay + (by - ay) * u + (bx - ax) / L * side - 0.4 * ts
            pygame.draw.circle(overlay, OUT, (int(x) + 1, int(y) + 1), 4)
            pygame.draw.circle(overlay, pal[1 + i % 2], (int(x), int(y)), 3)
            overlay.fill(pal[3], (int(x) - 1, int(y) - 1, 1, 1))


# --- handler degli eventi -----------------------------------------------------------------------

def _bits(fx, c, n, cols, speed=1.8, life=(0.2, 0.45), up=0.5, size=(1, 2)):
    for _ in range(n):
        an, v = random.uniform(0, math.tau), random.uniform(0.4, 1.0) * speed
        fx._add(c[0], c[1], math.cos(an) * v, math.sin(an) * v * 0.7 - up,
                random.uniform(*life), random.choice(cols), random.choice(size))


def _burst(fx, c, r, pal, life=0.4):
    fx._shape(kind="volcburst", c=tuple(c), r=r, pal=pal, col=pal[1], life=life,
              seed=random.randrange(9999))


def _shot(pal):
    def handler(fx, e, col):
        a, b = e.get("a"), e.get("b")
        if a is not None and b is not None:
            fx._shape(kind="volcshot", a=tuple(a), b=tuple(b), pal=pal, col=pal[1],
                      life=0.2 + math.hypot(b[0] - a[0], b[1] - a[1]) / 30.0)
    return handler


def fx_slam(fx, e, col):
    """Attacco base di Slither Wing: una sola ala, corta."""
    a, b = e.get("a"), e.get("b")
    if a is None or b is None:
        return
    fx._shape(kind="volcblade", o=tuple(a), ang=math.atan2(b[1] - a[1], b[0] - a[0]), half=0.8,
              rng=1.7, n=random.choice((1, 2)), col=ANCIENT[1], life=0.22)


def _cone(e):
    d = e["dir"]
    return {"o": tuple(e["o"]), "ang": math.atan2(d[1], d[0]), "rng": e["range"],
            "half": math.radians(e["angle"])}


def fx_fan(fx, e, col):
    if e.get("o") is not None:
        fx._shape(kind="volcscales", **_cone(e), n=int(10 + 4 * e["range"]), col=FIRE[2],
                  life=0.45, seed=random.randrange(9999))


def _buzz(pal):
    def handler(fx, e, col):
        if e.get("o") is None:
            return
        fx._shape(kind="volcwave", **_cone(e), pal=pal, col=pal[1], life=0.42)
        hits = e.get("hits") or ()
        for x, y in zip(hits[::2], hits[1::2]):
            _bits(fx, (x, y - 0.4), 6, pal[1:])
            if pal is SAP:
                fx._shape(kind="volcslurp", a=(x, y), b=tuple(e["o"]), pal=SAP, col=SAP[1],
                          life=0.5, wait=0.15)
    return handler


def fx_dash(fx, e, col):
    a, b = e.get("a"), e.get("b")
    if a is None or b is None:
        return
    pal = FUTURE if e.get("fx") == "volcthrust" else FIRE
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    for i in range(int(L * 5) + 1):
        u = i / max(1, int(L * 5))
        _bits(fx, (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u - 0.35), 2, pal[1:],
              speed=0.8, life=(0.2, 0.3 + 0.3 * u), size=(2, 3))
    fx._shape(kind="ring", c=(b[0], b[1]), r0=0.2, r1=0.8, col=pal[2], life=0.25, wd=0.1)


def fx_dance(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._shape(kind="ring", c=tuple(c), r0=0.2, r1=1.1, col=BUZZ[2], life=0.35, wd=0.1)
        _bits(fx, (c[0], c[1] - 0.3), 18, (*FIRE[1:], *BUZZ[2:]), speed=2.0, up=1.2, size=(2, 2))


def fx_gain(fx, e, col):
    c = e.get("c")
    if c is not None:
        _bits(fx, (c[0], c[1] - 0.3), 8 + 2 * int(e.get("n", 1)), FIRE[1:], speed=0.9, up=1.8,
              life=(0.4, 0.7), size=(2, 2))


def _change(pal):
    def handler(fx, e, col):
        c = e.get("c")
        if c is None:
            return
        fx._shape(kind="flash", c=(c[0], c[1] - 0.4), r=0.9, col=pal[3], life=0.22)
        _burst(fx, c, 1.4, pal, 0.5)
        _bits(fx, (c[0], c[1] - 0.4), 24, pal[1:], speed=3.0, up=1.0, life=(0.3, 0.6), size=(2, 2))
    return handler


def fx_boost(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    pal = SUN if e.get("sun") else ELEC
    fx._shape(kind="flash", c=(c[0], c[1] - 0.4), r=1.0, col=pal[2], life=0.2)
    for i in range(2):
        fx._shape(kind="ring", c=(c[0], c[1] - 0.2), r0=0.3, r1=1.5, col=pal[1 + i], life=0.4,
                  wd=0.12, wait=0.12 * i)


def fx_wing(fx, e, col):
    if e.get("o") is None:
        return
    n = int(e.get("n", 1))
    fx._shape(kind="volcblade", **_cone(e), n=n, col=ANCIENT[1], life=0.26 if n >= 3 else 0.2)
    if n >= 3:
        d = e["dir"]
        fx._dust((e["o"][0] + d[0] * 1.6, e["o"][1] + d[1] * 1.6), 0.8, n=10)


def fx_leech(fx, e, col):
    c, o = e.get("c"), e.get("o")
    if c is None:
        return
    _bits(fx, (c[0], c[1] - 0.4), 10, SAP[1:], speed=2.2)
    if o is not None:
        fx._shape(kind="volcslurp", a=tuple(c), b=tuple(o), pal=SAP, col=SAP[1], n=8, life=0.55)


def fx_land(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._dust(c, 0.7, n=12)
        _burst(fx, c, 1.0, ANCIENT, 0.28)


def fx_beam(fx, e, col):
    a, b = e.get("a"), e.get("b")
    if a is None or b is None:
        return
    fx._shape(kind="volcbeam", a=tuple(a), b=tuple(b), w=0.45, col=FIRE[2], life=0.38)
    _bits(fx, (b[0], b[1] - 0.3), 12, FIRE[1:], speed=2.6)


def fx_sludge(fx, e, col):
    c = e.get("c")
    if c is not None:
        _burst(fx, c, float(e.get("radius", 2.0)), TOX, 0.5)
        _burst(fx, c, float(e.get("radius", 2.0)) * 0.6, TOX, 0.4)


STYLES = {
    "volcember": _shot(FIRE), "volcplasma": _shot(FUTURE), "volcslam": fx_slam,
    "volcfan": fx_fan, "volcbuzz": _buzz(BUZZ), "volcsap": _buzz(SAP),
    "volcdash": fx_dash, "volcthrust": fx_dash, "volcdance": fx_dance, "volcgain": fx_gain,
    "volcancient": _change(ANCIENT), "volcfuture": _change(FUTURE), "volcback": _change(FIRE),
    "volcboost": fx_boost, "volcwing": fx_wing, "volcleechhit": fx_leech, "volcland": fx_land,
    "volcbeam": fx_beam, "volcsludge": fx_sludge,
}


# --- disegni sulle unità ------------------------------------------------------------------------------

def draw_unit_overlay(surface, u, gx, gy, now, ts):
    r = int(getattr(u, "radius", 0.5) * ts)
    if getattr(u, "volc_dance_until", -1.0) > now:
        # Eledanza: scaglie che salgono a spirale attorno a Volcarona.
        for i in range(7):
            k = (now * 0.9 + i / 7) % 1.0
            an = now * 5.0 + i * 2.4
            x, y = gx + math.cos(an) * (r + 5), gy + 4 - k * (r * 2 + 14) + math.sin(an) * 3
            col = FIRE[2] if i % 2 else BUZZ[2]
            surface.fill(OUT, (int(x) + 1, int(y) + 1, 3, 3))
            surface.fill(col, (int(x), int(y), 3, 3))
    if getattr(u, "quark_active", False) and getattr(u, "dex", 0) == 988:
        # Slither Wing acceso dal Sole: lingue di luce che salgono dai piedi.
        for i in range(6):
            k = (now * 1.4 + i / 6) % 1.0
            x = gx + math.cos(i * 2.1) * (r + 3)
            y = gy + math.sin(i * 2.1) * r * 0.4 - k * (r * 1.8)
            h = max(2, int(6 * (1 - k)))
            surface.fill(SUN[1], (int(x), int(y), 3, h))
            surface.fill(SUN[3], (int(x), int(y), 1, max(1, h - 2)))


# --- interfaccia -----------------------------------------------------------------------------------------

def draw_hud(surface, font, p, bx, y0, bh, now):
    """Braci: fiamma, cinque tacche e secondi alla prossima che si spegne. Nelle forme:
    secondi rimasti (cornice accesa col bonus)."""
    box = pygame.Rect(bx, y0, bh, bh)
    pal = _FORM_PAL.get(p.passive_id)
    n = int(getattr(p, "volc_braci", 0) or 0)
    pygame.draw.rect(surface, (pal or FIRE)[0], box)
    spr = _flame(int(now * 6) if n or pal else 0, pal or FIRE)
    k = max(1, (bh - 8) // spr.get_height())
    spr = pygame.transform.scale(spr, (spr.get_width() * k, spr.get_height() * k))
    if not n and not pal:
        spr.fill((90, 90, 90), special_flags=pygame.BLEND_RGB_MULT)
    surface.blit(spr, spr.get_rect(center=box.center))
    name, frame = PASSIVE_NAMES.get(p.passive_id, ""), (pal or FIRE)[2]
    left = 0.0
    if pal:
        left = getattr(p, "volc_form_until", -1.0) - now
        if getattr(p, "quark_active", False):
            frame = SUN[2] if p.passive_id == "volcslither" else ELEC[2]
            name += " +30%"
    elif n:
        left = getattr(p, "volc_braci_until", -1.0) - now
    if left > 0.0:
        t = font.render("%d" % math.ceil(left), True, WHITE)
        r = t.get_rect(bottomright=(box.right - 3, box.bottom - 1))
        surface.blit(font.render("%d" % math.ceil(left), True, OUT), r.move(1, 1))
        surface.blit(t, r)
    pygame.draw.rect(surface, frame, box, 2)
    h = max(3, (bh - 8) // 5)
    for i in range(5):                                      # tacche in colonna, verso la Q
        r = pygame.Rect(box.right + 4, box.bottom - (i + 1) * (h + 2), 7, h)
        pygame.draw.rect(surface, OUT, r.inflate(2, 2))
        pygame.draw.rect(surface, FIRE[2] if i < n else (62, 50, 48), r)
        if i < n:
            surface.fill(FIRE[3], (r.x, r.y, r.w, 1))
    surface.blit(font.render(name, True, frame), (bx - 4, y0 - 18))


def shop_hints(p) -> dict:
    """Scritte del negozio per la linea Larvesta: oggetto -> quale R potenzia."""
    if getattr(p, "dex", 0) in (636, 637, 988, 994):
        return {"heat_rock": "potenzia il Passato", "electric_seed": "potenzia il Futuro"}
    return {}


# --- mirini --------------------------------------------------------------------------------------------------

def draw_aim(surface, S, ts, ox, oy, nx, ny, dist, move) -> bool:
    """Mirino delle mosse della linea. Ritorna False se la forma non è sua."""
    shape, rng = move.shape, move.range
    if not shape.startswith("volc"):
        return False
    c = S(ox, oy)
    if shape in ("volcfan", "volcbuzz", "volcwings"):
        col = BUZZ[2] if shape == "volcbuzz" else FIRE[2]
        pts = _sector(c, rng * ts, math.atan2(ny, nx), math.radians(move.angle))
        pygame.draw.polygon(surface, col, pts, 1)
    elif shape == "volcbeam":
        ex, ey = ox + nx * rng, oy + ny * rng
        px, py = -ny * move.radius, nx * move.radius
        pygame.draw.polygon(surface, FIRE[2], [S(ox + px, oy + py), S(ex + px, ey + py),
                                               S(ex - px, ey - py), S(ox - px, oy - py)], 1)
    elif shape == "volcdash":
        d = min(dist, rng)
        e = S(ox + nx * d, oy + ny * d)
        col = FUTURE[2] if move.fx == "volcthrust" else FIRE[2]
        pygame.draw.circle(surface, (96, 90, 88), (int(c[0]), int(c[1])), int(rng * ts), 1)
        pygame.draw.line(surface, col, c, e, 1)
        pygame.draw.circle(surface, col, (int(e[0]), int(e[1])), int(0.45 * ts), 1)
    elif shape in ("volcleech", "volcleap"):                # portata e punto: il nemico più vicino
        col = SAP[2] if shape == "volcleech" else ANCIENT[2]
        pygame.draw.circle(surface, col, (int(c[0]), int(c[1])), int(rng * ts), 1)
        d = min(dist, rng)
        e = S(ox + nx * d, oy + ny * d)
        pygame.draw.circle(surface, WHITE, (int(e[0]), int(e[1])), int(0.5 * ts), 1)
    else:                                                   # attorno a sé
        pal = TOX if shape == "volcsludge" else ANCIENT if move.fx == "volcancient" else FUTURE
        r = move.radius if shape == "volcsludge" else 0.9
        pygame.draw.circle(surface, pal[2], (int(c[0]), int(c[1])), int(r * ts), 1)
    return True
