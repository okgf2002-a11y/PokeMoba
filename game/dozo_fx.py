"""Grafica di Dondozo con Tatsugiri: Marea e pozza della Risacca a terra
(draw_ground, sotto le unità), onda di Surf e Tatsugiri in volo (game/world_fx.py),
effetti istantanei (handler registrati in FXSystem._FX_STYLES), disegni sulle unità
(Order Up, Maledizione, Inzuppata, Guscio Lucido, rientro), HUD della passiva,
popup della forma di Tatsugiri e mirini.

Pixel art: onda e acqua si disegnano UNA volta a bassa risoluzione (_CACHE) e si
ingrandiscono x2 nearest; a ogni frame solo blit. Luce da in alto a sinistra.
"""
from __future__ import annotations

import math
import random

import pygame

import config

SEA = ((12, 30, 58), (24, 66, 112), (44, 116, 168), (104, 186, 216))   # scuro .. luce
FOAM = (214, 240, 244)
OUT = (8, 14, 28)
CURSE = ((38, 18, 54), (104, 52, 138), (186, 120, 214))
ORDER = ((120, 40, 20), (232, 112, 48), (255, 206, 112))
FOE = (240, 84, 88)
ALLY = (110, 206, 255)
WHITE = (255, 255, 255)
HEAL = (126, 232, 128)

PASSIVE_NAMES = {"comandante": "Comandante"}
FORM_DIRS = ("assets/pokemon/0978", "assets/pokemon/0978/Afflosciato", "assets/pokemon/0978/Teso")
FORM_COL = ((244, 146, 84), (240, 132, 164), (246, 210, 92))   # arancio, rosa, giallo
FORM_NAMES = ("Arricciato", "Afflosciato", "Teso")
FORM_TEXT = ("+10% Attacco, campi +30% più in fretta",
             "+10% Difesa e Dif. Sp., Tatsugiri +50% HP",
             "+10% velocità, Tatsugiri torna in 20 s")
RETURN_TIME = (30.0, 30.0, 20.0)
MAX_BITES = 5

_CACHE: dict = {}


def _al(f, k=2.0):
    return max(0, min(255, int(255 * min(1.0, f * k))))


def _form_i(u) -> int:
    return max(0, min(2, int(getattr(u, "dozo_form", 0)) - 1))


def sprite_dir(u):
    """Cartella dello sprite di un Tatsugiri fuori dalla bocca, o None."""
    mt = getattr(u, "minion_type", "")
    if not mt.startswith("tatsugiri_"):
        return None
    return FORM_DIRS[{"arricciato": 0, "afflosciato": 1, "teso": 2}[mt.split("_", 1)[1]]]


def _frames(form: int, name: str):
    key = ("spr", form, name)
    if key not in _CACHE:
        from .sprites.spritesheet import load_pokemon_animations
        aset = load_pokemon_animations(FORM_DIRS[form])
        an = aset.get(name) or aset.get("Idle") if aset is not None else None
        _CACHE[key] = an.frames if an is not None else None
    return _CACHE[key]


def tatsu_icon(form: int, size: int):
    """Tatsugiri di fronte ritagliato e ingrandito nearest per l'interfaccia."""
    key = ("icon", form, size)
    if key not in _CACHE:
        fr = _frames(form, "Idle")
        img = None
        if fr:
            spr = fr[0][0]
            spr = spr.subsurface(spr.get_bounding_rect())
            k = max(1, min((size - 2) // max(1, spr.get_width()), (size - 2) // max(1, spr.get_height())))
            img = pygame.transform.scale(spr, (spr.get_width() * k, spr.get_height() * k))
        _CACHE[key] = img
    return _CACHE[key]


# --- acqua a terra ---------------------------------------------------------------------------
def _water_disc(r_px: int, frame: int, foe: bool) -> pygame.Surface:
    """Acqua bassa di Marea: disco traslucido con bordo irregolare di schiuma e
    increspature orizzontali che scorrono (4 fotogrammi)."""
    key = ("tide", r_px, frame, foe)
    s = _CACHE.get(key)
    if s is not None:
        return s
    R = r_px // 2
    S = R * 2 + 8
    lo = pygame.Surface((S, S), pygame.SRCALPHA)
    c = S // 2

    def edge(k, off):
        pts = []
        for i in range(96):
            a = i * math.tau / 96
            w = 1.6 * math.sin(a * 9 + frame * math.tau / 4) + 1.2 * math.sin(a * 14 - frame * math.tau / 4)
            pts.append((c + math.cos(a) * (R * k + w + off), c + math.sin(a) * (R * k + w + off)))
        return pts
    pygame.draw.polygon(lo, (*SEA[1], 150), edge(1.0, 0))
    pygame.draw.polygon(lo, (*(32, 104, 170), 132), edge(0.93, 0))
    pygame.draw.polygon(lo, (*(20, 74, 136), 140), edge(0.80, 0))
    rng = random.Random(977)
    for i in range(int(R * 1.5)):   # increspature: tratti chiari con l'ombra sotto
        a, d = rng.uniform(0, math.tau), R * 0.92 * math.sqrt(rng.random())
        ph = (rng.randrange(4) + frame) % 4
        if ph == 3:
            continue
        ln = (3, 6, 4)[ph]
        x, y = int(c + math.cos(a) * d) + ph - 1, int(c + math.sin(a) * d)
        lo.fill((*SEA[0], 110), (x + 1, y + 1, ln, 1))
        lo.fill((*(FOAM if i % 5 == 0 else SEA[3]), 170 if ph == 1 else 120), (x, y, ln, 1))
    rim = edge(0.985, 0)
    pygame.draw.lines(lo, (*(FOE if foe else ALLY), 150), True, edge(1.0, 0), 1)
    for i in range(0, 96, 1):       # schiuma a tratti
        if (i * 7 + frame * 5) % 11 < 6:
            pygame.draw.line(lo, (*FOAM, 200), rim[i], rim[(i + 1) % 96], 1)
    s = pygame.transform.scale(lo, (S * 2, S * 2))
    _CACHE[key] = s
    return s


def draw_ground(surface, camera, m, now, team, terrain) -> None:
    ts = config.TILE_SIZE
    for z in getattr(m, "dozo_tides", ()):
        x, y = camera.world_to_screen(z["c"].x * ts, z["c"].y * ts)
        grow = max(0.1, min(1.0, (now - z["start"]) / 0.35, (z["end"] - now) / 0.45))
        img = _water_disc(int(z["radius"] * ts), int(now * 5) % 4, z["team"] != team)
        if grow < 1.0:
            w = max(2, int(img.get_width() * grow))
            img = pygame.transform.scale(img, (w, w))
        r = img.get_rect(center=(int(x), int(y)))
        surface.blit(img, r)
        terrain.redraw_walls(surface, camera, r)


# --- onda di Surf -----------------------------------------------------------------------------
_DIRS = 32


def _wave_sprite(di: int, frame: int, half_px: int, back: bool) -> tuple:
    """Muro d'acqua largo quanto l'onda, per direzione: colonne che salgono da
    terra lungo un fronte curvo, disegnate da dietro in avanti. Ritorna
    (immagine x2, origine)."""
    key = ("wave", di, frame, half_px, back)
    got = _CACHE.get(key)
    if got is not None:
        return got
    an = di * math.tau / _DIRS
    dx, dy = math.cos(an), math.sin(an)
    H = half_px // 2                      # semilarghezza in pixel bassi
    S = H * 2 + 56
    lo = pygame.Surface((S, S), pygame.SRCALPHA)
    c = S // 2
    # Acqua che scorre a terra dietro al fronte.
    for k in range(5):
        d = 3 + k * 3
        pts = []
        for i in range(-H, H + 1, 2):
            u = i / H
            f = -d - 7 * u * u + 1.5 * math.sin(i * 0.5 + frame * 2.1 + k)
            pts.append((c + dx * f - dy * i * 0.96, c + dy * f + dx * i * 0.96))
        pygame.draw.lines(lo, (*(SEA[2] if k % 2 else SEA[1]), 170 - k * 28), False, pts, 3)
        if k in (1, 3):
            pygame.draw.lines(lo, (*FOAM, 130 - k * 25), False, pts, 1)
    # Sezione dell'onda lungo la direzione: cresta di schiuma davanti, dorso che
    # scende all'indietro. Il colore dipende dalla fila, non dalla colonna, così
    # la cresta resta sottile anche quando l'onda avanza di lato.
    cols = []
    for i in range(-H, H + 1):
        u = i / H
        f = 5 - 8 * u * u                 # il centro è più avanti dei lati
        for row in range(10, -1, -1):
            cols.append((c + dx * (f - row) - dy * i, c + dy * (f - row) + dx * i, u, i, row))
    cols.sort(key=lambda q: (q[1], -q[4]))
    tall = 9 if back else 13
    lit = dx + dy < 0                     # la faccia davanti guarda in alto a sinistra
    for x, y, u, i, row in cols:
        h = tall * (1 - 0.55 * u * u) * (1 - 0.075 * row) + 1.3 * math.sin(i * 0.55 + frame * 2.1)
        h = max(2, int(h))
        x, y = int(round(x)), int(round(y))
        wob = (i + 2 * frame) % 6 < 3
        if row <= 1:
            top = FOAM
        elif row <= 3:
            top = SEA[3] if wob or row == 2 else SEA[2]
        elif row in (6, 7) and (i + row * 3 + frame * 2) % 9 < 4:
            top = SEA[3]                  # increspature sul dorso
        else:
            top = SEA[2] if row < 8 or wob else SEA[1]
        face = SEA[2] if lit else SEA[1]
        lo.fill((*SEA[0], 255), (x, y - 1, 1, 2))
        lo.fill((*face, 255), (x, y - h, 1, h - 1))
        if row == 0 and (i + frame * 2) % 6 == 0:   # striature verticali sulla faccia
            lo.fill((*SEA[2 if not lit else 3], 255), (x, y - h + 2, 1, max(1, h - 5)))
        lo.fill((*top, 255), (x, y - h, 1, 2 if row == 0 and wob else 1))
        if row == 0 and (i * 5 + frame * 3) % 13 == 0:     # spruzzi sulla cresta
            lo.fill((*WHITE, 255), (x + int(dx * 3), y - h - 3, 1, 1))
    got = (pygame.transform.scale(lo, (S * 2, S * 2)), S)
    _CACHE[key] = got
    return got


def draw_wave(surface, camera, w, now) -> None:
    ts = config.TILE_SIZE
    d = w["dir"]
    di = int(round(math.atan2(d.y, d.x) / math.tau * _DIRS)) % _DIRS
    img, o = _wave_sprite(di, int(now * 9) % 3, int(w["w"] * ts), bool(w.get("back")))
    x, y = camera.world_to_screen(w["pos"].x * ts, w["pos"].y * ts)
    surface.blit(img, (int(x) - o, int(y) - o))


def draw_spit(surface, camera, s, now) -> None:
    """Comanda: Tatsugiri vola ad arco e gira su se stesso."""
    ts = config.TILE_SIZE
    u = max(0.0, min(1.0, (now - s["start"]) / max(0.01, s["end"] - s["start"])))
    x = s["origin"].x + (s["b"].x - s["origin"].x) * u
    y = s["origin"].y + (s["b"].y - s["origin"].y) * u
    gx, gy = camera.world_to_screen(x * ts, y * ts)
    lift = math.sin(math.pi * u) * 26 + 10
    sh = pygame.Surface((16, 6), pygame.SRCALPHA)
    pygame.draw.ellipse(sh, (0, 0, 0, 90), sh.get_rect())
    surface.blit(sh, (int(gx) - 6, int(gy) - 2))
    fr = _frames(max(0, min(2, int(s.get("form", 1)) - 1)), "Idle")
    if fr:
        spr = fr[int(now * 22) % len(fr)][0]
        surface.blit(spr, spr.get_rect(center=(int(gx), int(gy - lift))))
    for k in (1, 2, 3):
        q = max(0.0, u - 0.07 * k)
        px, py = camera.world_to_screen((s["origin"].x + (s["b"].x - s["origin"].x) * q) * ts,
                                        (s["origin"].y + (s["b"].y - s["origin"].y) * q) * ts)
        surface.fill(SEA[3] if k < 3 else SEA[2],
                     (int(px) - 1, int(py - math.sin(math.pi * q) * 26 - 10), 4 - k, 4 - k))


# --- forme per FXSystem._draw_shapes -------------------------------------------------------------
SHAPES = ("dozobite", "dozoshot", "dozocrown", "dozocursering", "dozopuddle")
AA_TRAVEL = {}


def draw_shape(overlay, s, S, ts, f, a):
    kind = s["kind"]
    t = 1.0 - f
    if kind == "dozobite":
        # Order Up: due file di denti che si chiudono nella direzione del colpo.
        cx, cy = S(*s["c"])
        an, half, R = s["an"], s["half"], s["r"] * ts
        close = min(1.0, t / 0.4)
        al = _al(f, 2.4)
        ca, sa = math.cos(an), math.sin(an)
        pygame.draw.polygon(overlay, (*ORDER[1], al // 5), [(cx, cy)] + [
            (cx + math.cos(an + half * k / 6) * R, cy + math.sin(an + half * k / 6) * R)
            for k in range(-6, 7)])
        n = 4
        for sg in (-1, 1):
            spread = half * (1.0 - 0.78 * close) * sg
            for i in range(n):
                d = R * (0.38 + 0.6 * i / (n - 1))
                x, y = cx + math.cos(an + spread) * d, cy + math.sin(an + spread) * d
                ln, w = 9 - i, 4
                tx, ty = sa * sg * ln, -ca * sg * ln   # punta verso l'altra fila
                for g, c in ((1, OUT), (0, (250, 244, 226))):
                    pygame.draw.polygon(overlay, (*c, al), [
                        (x + ca * (w + g), y + sa * (w + g)), (x - ca * (w + g), y - sa * (w + g)),
                        (x + tx * (1 + g * 0.18), y + ty * (1 + g * 0.18))])
        if close >= 1.0:
            for k in range(-2, 3):
                q = an + k * half * 0.3
                r0, r1 = R * (0.7 + 0.3 * t), R * (0.85 + 0.35 * t)
                pygame.draw.line(overlay, (*ORDER[2], al), (cx + math.cos(q) * r0, cy + math.sin(q) * r0),
                                 (cx + math.cos(q) * r1, cy + math.sin(q) * r1), 2)
    elif kind == "dozoshot":
        # Tatsugiri: goccia d'acqua col colore della sua forma.
        ax, ay = S(*s["a"])
        bx, by = S(*s["b"])
        u = min(1.0, t / 0.85)
        x = ax + (bx - ax) * u
        y = ay + (by - ay) * u - 8 - math.sin(math.pi * u) * 5
        L = max(1.0, math.hypot(bx - ax, by - ay))
        ca, sa = (bx - ax) / L, (by - ay) / L
        for i in (3, 2, 1):
            overlay.fill((*(SEA[3] if i == 1 else SEA[2]), 240 - 60 * i),
                         (int(x - ca * 4 * i) - 1, int(y - sa * 4 * i) - 1, 4 - i, 4 - i))
        pygame.draw.circle(overlay, (*OUT, 255), (int(x), int(y)), 4)
        pygame.draw.circle(overlay, (*s["col"], 255), (int(x), int(y)), 3)
        overlay.fill((*WHITE, 255), (int(x) - 2, int(y) - 2, 2, 1))
    elif kind == "dozocrown":
        # Spruzzo d'acqua: lingue tonde che si alzano dall'anello e gocce che volano via.
        cx, cy = S(*s["c"])
        g = min(1.0, t / 0.4)
        R = s["r"] * ts * (0.45 + 0.55 * g)
        up = math.sin(math.pi * min(1.0, t * 1.15)) * s.get("h", 14)
        al = _al(f, 2.2)
        n = s.get("n", 12)
        box = pygame.Rect(int(cx - R), int(cy - R * 0.62), int(2 * R), int(1.24 * R))
        pygame.draw.ellipse(overlay, (*SEA[2], al), box, 3)
        pygame.draw.ellipse(overlay, (*FOAM, al), box, 1)
        for i in sorted(range(n), key=lambda q: math.sin(q * math.tau / n + 0.2)):
            q = i * math.tau / n + 0.2
            ca, sa = math.cos(q), math.sin(q)
            x, y = int(cx + ca * R), int(cy + sa * R * 0.62)
            h = int(up * (0.7 if i % 2 else 0.42))
            if h > 1:
                pygame.draw.ellipse(overlay, (*SEA[1], al), (x - 4, y - h, 8, h + 3))
                pygame.draw.ellipse(overlay, (*SEA[2], al), (x - 3, y - h, 5, h + 1))
                overlay.fill((*FOAM, al), (x - 2, y - h, 3, 2))
            dr = R * (0.25 + 0.75 * t) + 5       # goccia in volo
            gx, gy = int(cx + ca * dr * 1.15), int(cy + sa * dr * 0.75 - up * (1.15 if i % 2 else 1.5))
            z = 3 if i % 2 else 4
            overlay.fill((*SEA[1], al), (gx, gy + 1, z, z))
            overlay.fill((*SEA[3], al), (gx, gy, z, z - 1))
            overlay.fill((*WHITE, al), (gx, gy, 1, 1))
    elif kind == "dozocursering":
        # Maledizione: anello a terra che si stringe e scie che cadono addosso.
        cx, cy = S(*s["c"])
        R = s["r"] * ts * (1.35 - 0.55 * min(1.0, t / 0.5))
        al = _al(f, 2.0)
        for g, c, w in ((2, OUT, 5), (0, CURSE[1], 4), (0, CURSE[2], 1)):
            pygame.draw.ellipse(overlay, (*c, al), pygame.Rect(int(cx - R - g / 2), int(cy - R * 0.5 - g / 2),
                                                               int(2 * R + g), int(R + g)), w)
        for i in range(9):
            x = int(cx + (i - 4) * R * 0.23)
            y = int(cy - 62 + 52 * min(1.0, t * 1.6) + (i * 7) % 11)
            h = 9 + (i * 5) % 8
            overlay.fill((*OUT, al), (x - 1, y - 1, 4, h + 2))
            overlay.fill((*CURSE[1], al), (x, y, 2, h))
            overlay.fill((*CURSE[2], al), (x, y + h - 4, 2, 4))
    elif kind == "dozopuddle":
        # Risacca: l'acqua resta lì un attimo prima di tornare.
        cx, cy = S(*s["c"])
        dx, dy = s["d"]
        w, al = s["r"] * ts, int(150 * min(1.0, 4 * min(f, t + 0.05)))
        for k, col in ((0, SEA[1]), (1, SEA[2]), (2, FOAM)):
            pts = []
            for i in range(-8, 9):
                u = i / 8
                q = -6 * u * u - k * 5 * (0.6 + 0.4 * math.sin(t * 9 + i))
                pts.append((cx + dx * q - dy * u * w, cy + dy * q + dx * u * w))
            pygame.draw.lines(overlay, (*col, al), False, pts, 8 if k == 0 else 4 if k == 1 else 1)


# --- effetti istantanei ------------------------------------------------------------------------------
def _bits(fx, c, n, cols, speed=1.8, life=(0.2, 0.45), up=0.5, size=(1, 2)):
    for _ in range(n):
        an = random.uniform(0, math.tau)
        v = random.uniform(0.4, 1.0) * speed
        fx._add(c[0], c[1], math.cos(an) * v, math.sin(an) * v * 0.7 - up,
                random.uniform(*life), random.choice(cols), random.choice(size))


_DROPS = (SEA[2], SEA[3], FOAM)


def _crown(r, h, n=12, life=0.45, bits=12):
    def handler(fx, e, col):
        c = e.get("c")
        if c is None:
            return
        fx._shape(kind="dozocrown", c=c, r=r or e.get("radius", 1.0), h=h, n=n, col=SEA[2], life=life)
        _bits(fx, c, bits, _DROPS, speed=2.4, up=1.4, life=(0.3, 0.6), size=(2, 2))
    return handler


def fx_dozoorder(fx, e, col):
    o, d = e.get("o"), e.get("dir")
    if o is None or d is None:
        return
    r = e.get("range", 2.2)
    fx._shape(kind="dozobite", c=o, an=math.atan2(d[1], d[0]), half=math.radians(e.get("angle", 50)),
              r=r, col=ORDER[1], life=0.36)
    if not e.get("miss"):
        _bits(fx, (o[0] + d[0] * r * 0.8, o[1] + d[1] * r * 0.8 - 0.3), 10, ORDER, speed=2.6,
              size=(2, 2))


def fx_dozobreak(fx, e, col):
    c, d, w = e.get("c"), e.get("dir"), e.get("radius", 2.0)
    if c is None or d is None:
        return
    for k in (-0.75, -0.25, 0.25, 0.75):
        q = (c[0] - d[1] * w * k, c[1] + d[0] * w * k)
        fx._shape(kind="dozocrown", c=q, r=0.4, h=5, n=6, col=SEA[2], life=0.4)
        _bits(fx, q, 5, _DROPS, speed=2.4, up=1.6, life=(0.3, 0.6), size=(2, 2))


def fx_dozopool(fx, e, col):
    if e.get("c") is not None and e.get("dir") is not None:
        fx._shape(kind="dozopuddle", c=e["c"], d=e["dir"], r=e.get("radius", 2.0), col=SEA[2],
                  life=e.get("dur", 1.0))


def fx_dozoserve(fx, e, col):
    """Bonus di Order Up: scintille calde che salgono da Dondozo."""
    c = e.get("c")
    if c is None:
        return
    cols = {"def": ((240, 132, 164), WHITE), "spd": ((246, 210, 92), WHITE)}.get(
        e.get("stat"), (ORDER[1], ORDER[2]))
    fx._shape(kind="ring", c=c, r0=0.3, r1=1.2, col=cols[0], life=0.35, wd=0.08)
    _bits(fx, (c[0], c[1] - 0.4), 14, cols, speed=1.4, up=2.0, life=(0.35, 0.6), size=(2, 2))


def fx_dozohome(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    c = (c[0], c[1] - 0.5)
    fx._shape(kind="ring", c=c, r0=0.9, r1=0.2, col=ALLY, life=0.3, wd=0.08)
    _bits(fx, c, 10, _DROPS, speed=1.4, up=1.2, size=(2, 2))
    if e.get("heal"):
        _bits(fx, c, 14, (HEAL, WHITE), speed=1.0, up=1.8, life=(0.4, 0.7), size=(2, 2))


def fx_dozocall(fx, e, col):
    c = e.get("c")
    if c is not None:
        fx._shape(kind="ring", c=c, r0=0.2, r1=0.9, col=ALLY, life=0.35, wd=0.07)


def fx_dozodown(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="flash", c=(c[0], c[1] - 0.3), r=0.4, col=WHITE, life=0.12)
    fx._dust(c, 0.4, n=6)
    _bits(fx, c, 12, _DROPS, speed=2.2, up=1.2, size=(2, 2))


def fx_dozogulp(fx, e, col):
    """Gran Boccone: gocce che convergono e lampo verde (HP massimi in più)."""
    c = e.get("c")
    if c is None:
        return
    for r0, life in ((1.8, 0.45), (1.2, 0.3)):
        fx._shape(kind="ring", c=c, r0=r0, r1=0.2, col=HEAL, life=life, wd=0.1)
    _bits(fx, (c[0], c[1] - 0.5), 22, (HEAL, FOAM, SEA[3]), speed=1.6, up=2.2,
          life=(0.45, 0.8), size=(2, 2))


def fx_dozoshellbreak(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="ring", c=c, r0=0.3, r1=0.9, col=FOAM, life=0.25, wd=0.08)
    _bits(fx, (c[0], c[1] - 0.3), 14, (FOAM, SEA[3], (250, 214, 236)), speed=2.8, size=(2, 2))


def fx_dozocurse(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="dozocursering", c=c, r=e.get("radius", 1.4), col=CURSE[1], life=0.55)
    _bits(fx, c, 16, CURSE[1:], speed=1.4, up=1.6, life=(0.4, 0.7), size=(2, 2))


def fx_tatsushot(fx, e, col):
    a, b = e.get("a"), e.get("b")
    if a is None or b is None:
        return
    fx._shape(kind="dozoshot", a=a, b=b, col=FORM_COL[max(0, min(2, int(e.get("form", 0))))],
              life=0.22)


def _none(fx, e, col):
    pass


STYLES = {
    "dozosurf": _none, "dozoorder": fx_dozoorder, "dozospit": _none, "dozotide": _none,
    "dozobreak": fx_dozobreak, "dozopool": fx_dozopool, "dozosplash": _crown(0.6, 11, 8, 0.35, 6),
    "dozoserve": fx_dozoserve, "dozoland": _crown(0, 15), "dozoleave": _crown(0.5, 10, 8, 0.35, 6),
    "dozohome": fx_dozohome, "dozocall": fx_dozocall, "dozodown": fx_dozodown,
    "dozogulp": fx_dozogulp, "dozoshellbreak": fx_dozoshellbreak, "dozoflood": _crown(3.2, 24, 20, 0.6, 26),
    "dozocurse": fx_dozocurse, "tatsushot": fx_tatsushot,
}


# --- sulle unità ------------------------------------------------------------------------------------------
def draw_unit_overlay(surface, u, gx, gy, now, ts):
    r = int(getattr(u, "radius", 0.5) * ts)
    if getattr(u, "dozo_curse_until", -1.0) > now:
        # Maledizione: fiamme viola pesanti che colano verso il basso.
        for k in range(7):
            q = (now * 0.9 + k * 0.37) % 1.0
            x = gx + int(math.cos(k * 2.4) * (r + 5))
            y = int(gy - r * 1.6 + q * r * 1.9)
            h = 5 if q < 0.5 else 3
            surface.fill(OUT, (x - 1, y - 1, 5, h + 2))
            surface.fill(CURSE[2] if k % 3 == 0 else CURSE[1], (x, y, 3, h))
        pygame.draw.ellipse(surface, CURSE[1], pygame.Rect(gx - r - 7, gy - 5, 2 * r + 14, 13), 2)
    if getattr(u, "dozo_order_until", -1.0) > now:
        # Order Up: frecce che salgono nel colore della statistica.
        stat = getattr(u, "dozo_order_stat", "")
        col = {"def": (240, 132, 164), "spd": (246, 210, 92)}.get(stat, ORDER[1])
        for k in range(3):
            q = (now * 1.4 + k / 3) % 1.0
            x, y = gx + (k - 1) * r, int(gy - r * 0.4 - q * r * 1.6)
            for g, c in ((1, OUT), (0, col)):
                pygame.draw.polygon(surface, c, [(x - 3 - g, y + 2 + g), (x, y - 2 - g), (x + 3 + g, y + 2 + g)])
    if getattr(u, "soak_until", -1.0) > now:
        for k in range(4):   # Inzuppata: gocce che cadono
            q = (now * 1.5 + k * 0.29) % 1.0
            x = gx + int(math.sin(k * 2.2) * r)
            y = int(gy - r * 1.6 + q * r * 1.7)
            surface.fill(SEA[1], (x, y + 1, 3, 3))
            surface.fill(SEA[3], (x, y, 2, 3))
    if not sprite_dir(u):
        return
    if getattr(u, "dozo_shell_pct", 0) > 0:   # Guscio Lucido: bolla
        c, R = (gx, gy - r), r + 7
        pygame.draw.circle(surface, SEA[3], c, R, 1)
        pygame.draw.arc(surface, WHITE, pygame.Rect(c[0] - R + 3, c[1] - R + 3, 2 * R - 6, 2 * R - 6),
                        math.pi * 0.55, math.pi * 0.95, 2)
    end = getattr(u, "dozo_recall_until", -1.0)
    if end > now:   # rientro: anello che si stringe con le gocce attorno
        q = max(0.0, min(1.0, (end - now) / 1.5))
        for i in range(8):
            an = i * math.tau / 8 + now * 5
            surface.fill(FOAM if i % 2 else SEA[3],
                         (gx + int(math.cos(an) * (6 + 14 * q)), gy - r + int(math.sin(an) * (4 + 9 * q)), 3, 3))


def hp_lift(u) -> int:
    """Lo sprite di Dondozo è più alto del suo raggio: la barra sta sopra la schiena."""
    return 4 if getattr(u, "passive_id", "") in PASSIVE_NAMES else 0


def draw_status_tag(surface, u, gx, top, w) -> None:
    """Scudo di Guscio Lucido: tratto chiaro sulla barra della vita di Tatsugiri."""
    pct = getattr(u, "dozo_shell_pct", 0)
    if pct > 0:
        pygame.draw.rect(surface, FOAM, pygame.Rect(gx - w // 2, top - 2, max(2, int(w * min(1.0, pct / 40.0))), 2))


# --- interfaccia --------------------------------------------------------------------------------------------
def draw_hud(surface, font, p, bx, y0, bh, now):
    """Tatsugiri (in bocca, fuori, sconfitto col conto alla rovescia) e le 5 tacche
    di Gran Boccone."""
    box = pygame.Rect(bx, y0, bh, bh)
    state = int(getattr(p, "dozo_tatsu", 0))
    form = _form_i(p)
    pygame.draw.rect(surface, (18, 34, 58) if state == 0 else (26, 24, 30), box)
    ic = tatsu_icon(form, bh - 8)
    if ic is not None:
        surface.blit(ic, ic.get_rect(center=(box.centerx, box.centery - 3)))
    left = max(0.0, getattr(p, "dozo_tatsu_ready_at", -1.0) - now)
    frame, label = ALLY, "In bocca"
    if state == 1:
        frame, label = ORDER[2], "Fuori"
    elif state == 2:
        veil = pygame.Surface((bh, max(1, int(bh * min(1.0, left / RETURN_TIME[form])))), pygame.SRCALPHA)
        veil.fill((8, 8, 18, 185))
        surface.blit(veil, box.topleft)
        t = font.render(f"{math.ceil(left)}", True, WHITE)
        surface.blit(t, t.get_rect(center=(box.centerx, box.centery - 3)))
        frame, label = (150, 90, 96), "Sconfitto"
    n = int(getattr(p, "dozo_bites", 0))
    w = max(4, (bh - 4) // MAX_BITES)
    for i in range(MAX_BITES):
        r = pygame.Rect(box.x + 3 + i * w, box.bottom - 8, w - 1, 5)
        pygame.draw.rect(surface, HEAL if i < n else (48, 54, 66), r)
    pygame.draw.rect(surface, frame, box, 2)
    surface.blit(font.render(label, True, frame), (bx - 4, y0 - 18))
    t = font.render(f"{n}/{MAX_BITES}", True, HEAL if n else (120, 128, 140))   # Gran Boccone
    surface.blit(t, (box.right - t.get_width() - 3, box.y + 2))


CHOICE_SIZE = (372, 34 + 44 * 3)


def draw_form_choice(surface, rect, near_base, first, hud) -> list:
    """Popup della forma di Tatsugiri (livello 4, permanente). Rettangoli cliccabili."""
    hud.panel(surface, rect, trim=hud.TRIM_HI)
    title = "Forma di Tatsugiri" + (" - torna in BASE" if not near_base else
                                    " - clic o 1/2/3" if first else " - clic")
    hud.text(surface, title, (rect.x + 10, rect.y + 6), 14,
             hud.GOLD if near_base else (236, 170, 110), bold=True)
    mouse = pygame.mouse.get_pos()
    rows = []
    for i, name in enumerate(FORM_NAMES):
        r = pygame.Rect(rect.x + 6, rect.y + 28 + i * 44, rect.w - 12, 40)
        if near_base:
            pygame.draw.rect(surface, (64, 70, 90) if r.collidepoint(mouse) else (38, 42, 54), r,
                             border_radius=4)
            rows.append(r)
        ic = tatsu_icon(i, 38)
        if ic is not None:
            surface.blit(ic, ic.get_rect(center=(r.x + 24, r.centery)))
        hud.text(surface, f"{i + 1}. {name}", (r.x + 50, r.y + 4), 14, FORM_COL[i], bold=True)
        hud.text(surface, FORM_TEXT[i], (r.x + 50, r.y + 22), 12, hud.TEXT)
    return rows


# --- mirini -----------------------------------------------------------------------------------------------------
def draw_aim(surface, S, ts, ox, oy, nx, ny, dist, move) -> bool:
    """Mirino delle mosse di Dondozo. Ritorna False se la forma non è sua."""
    shape, rng = move.shape, move.range
    if not shape.startswith("dozo"):
        return False
    cx, cy = S(ox, oy)
    if shape == "dozosurf":
        ex, ey = ox + nx * rng, oy + ny * rng
        px, py = -ny * move.radius, nx * move.radius
        for sg in (1, -1):
            pygame.draw.line(surface, SEA[3], S(ox + px * sg, oy + py * sg), S(ex + px * sg, ey + py * sg), 1)
            for k in (0.35, 0.7):   # dove finisce chi è da quella parte
                mx, my = ox + nx * rng * k + px * sg, oy + ny * rng * k + py * sg
                q0, q1 = S(mx, my), S(mx - ny * sg * 0.8, my + nx * sg * 0.8)
                pygame.draw.line(surface, FOAM, q0, q1, 1)
        pygame.draw.line(surface, FOAM, S(ex + px, ey + py), S(ex - px, ey - py), 2)
        return True
    if shape in ("dozoorder", "dozoarc"):
        an, half = math.atan2(ny, nx), math.radians(move.angle)
        pts = [(cx, cy)] + [S(ox + math.cos(an + half * k / 8) * rng, oy + math.sin(an + half * k / 8) * rng)
                            for k in range(-8, 9)]
        pygame.draw.polygon(surface, ORDER[2], pts, 1)
        return True
    if shape == "dozospit":
        pygame.draw.circle(surface, (84, 104, 160), (int(cx), int(cy)), int(rng * ts), 1)
        d = min(dist, rng)
        x, y = S(ox + nx * d, oy + ny * d)
        pygame.draw.circle(surface, ORDER[2], (int(x), int(y)), int(move.radius * ts), 1)
        pygame.draw.circle(surface, (84, 150, 190), (int(x), int(y)), int(4.0 * ts), 1)   # zona di Tatsugiri
        return True
    r = move.radius if shape == "dozotide" else 1.2
    pygame.draw.circle(surface, SEA[3] if shape == "dozotide" else CURSE[2], (int(cx), int(cy)), int(r * ts), 1)
    return True
