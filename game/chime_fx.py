"""Grafica della linea Chingling > Chimecho (e Mega Chimecho): solo disegno.

Tema: SUONO. Le onde sono archi a mezzaluna che avanzano (come le onde di un
campanello), gli scudi sono campane di luce, l'Eco e' un'onda sonora che parte
dall'alleato quando il bonus scatta. Palette: azzurro-cielo e crema di Chimecho,
rosa per le mosse Psico, oro per Rintocco Dolce, arcobaleno della Megapietra.

Luce da in alto a sinistra: ogni arco ha un'ombra scura di 1 px in basso a destra.
Pixel art: niente smoothscale; tutto disegnato con primitive a 1-2 px sulla
superficie a bassa risoluzione.

Agganci (game/fx_lines.py, game/world_fx.py, game/renderer.py, hud_passives):
  SHAPES / draw_shape / AA_TRAVEL / STYLES      effetti delle mosse
  draw_unit_overlay(surface, u, gx, gy, now, ts)  stati sulle unita'
  grow(u, now)                                    pulsazione della Mega (1-1,3-1)
  draw_wave_pending(surface, camera, w, now)      Echeggiavoce ripetuta in arrivo
  draw_hud(...)                                   usi ravvicinati della Q, pietra
  draw_aim(...)                                   mirini
"""
from __future__ import annotations

import math
import random

import pygame

import config

SKY = (128, 200, 244)          # Chimecho
SKY_HI = (226, 246, 255)
SKY_DK = (40, 84, 130)
CREAM = (255, 240, 196)
CREAM_DK = (150, 118, 60)
PSY = (246, 112, 196)          # mosse Psico
PSY_HI = (255, 214, 242)
PSY_DK = (98, 30, 84)
GOLD = (255, 214, 90)          # Rintocco Dolce
GOLD_HI = (255, 248, 200)
GOLD_DK = (128, 86, 20)
WHITE = (255, 255, 255)
SHADOW = (18, 22, 34)
RAINBOW = ((255, 96, 96), (255, 200, 80), (120, 230, 120), (110, 190, 255), (200, 130, 255))

CHIME_PASSIVES = ("levitazione", "eco")
MEGA_DEX = 10358
MEGA_DUR = 8.0
PULSE_T = 0.4


def _cols(style):
    if style in ("chimeextrasensory", "chimestun", "chimewish"):
        return PSY_DK, PSY, PSY_HI
    if style in ("chimehealbell", "chimecleanse"):
        return GOLD_DK, GOLD, GOLD_HI
    return SKY_DK, SKY, SKY_HI


def _bits(fx, c, n, cols, speed=2.0, life=(0.2, 0.45), size=1, up=0.0):
    for _ in range(n):
        a = random.uniform(0, math.tau)
        v = random.uniform(0.4, 1.0) * speed
        fx._add(c[0], c[1], math.cos(a) * v, math.sin(a) * v - up, random.uniform(*life),
                random.choice(cols), size)


def _ring_bits(fx, c, r, n, cols, speed=1.6, life=(0.35, 0.6)):
    """Anello di particelle che si allarga (trasformazione, Eco)."""
    for k in range(n):
        an = k / n * math.tau
        x, y = c[0] + math.cos(an) * r, c[1] + math.sin(an) * r * 0.6
        fx._add(x, y, math.cos(an) * speed, math.sin(an) * speed * 0.6,
                random.uniform(*life), cols[k % len(cols)], 1)


# --- campanella pixel art (pre-renderizzata una volta per tavolozza) --------------------

_BELL = ("...xxx...",
         "..xhhmx..",
         ".xhmmmmx.",
         ".xhmmmdx.",
         ".xhmmmdx.",
         "xhmmmmmdx",
         "xxxxxxxxx",
         "....c....")
_bell_cache: dict = {}


def bell_icon(cols):
    """Campanella 9x8 px (luce da in alto a sinistra): contorno scuro, lato
    sinistro chiaro, lato destro in ombra, battaglio sotto."""
    img = _bell_cache.get(cols)
    if img is None:
        dk, mid, hi = cols
        shade = tuple(max(0, int(c * 0.7)) for c in mid)
        pal = {"x": dk, "h": hi, "m": mid, "d": shade, "c": dk}
        img = pygame.Surface((9, 8), pygame.SRCALPHA)
        for y, row in enumerate(_BELL):
            for x, ch in enumerate(row):
                if ch in pal:
                    img.set_at((x, y), (*pal[ch], 255))
        _bell_cache[cols] = img
    return img


# --- forme proprie ---------------------------------------------------------------------

SHAPES = ("chimewave", "chimenote", "chimebell")
AA_TRAVEL = {"chimenote": 0.85}


def _arc_pts(hx, hy, nx, ny, half, bulge, n=7):
    """Mezzaluna perpendicolare alla direzione (nx, ny), convessa in avanti."""
    px, py = -ny, nx
    pts = []
    for i in range(n):
        s = -1.0 + 2.0 * i / (n - 1)
        f = (1.0 - s * s) * bulge
        pts.append((hx + px * s * half + nx * f, hy + py * s * half + ny * f))
    return pts


def _arc(overlay, pts, col, al, w=2):
    if al <= 0 or len(pts) < 2:
        return
    pygame.draw.lines(overlay, (*SHADOW, al // 2), False, [(x + 1, y + 1) for x, y in pts], w)
    pygame.draw.lines(overlay, (*col, al), False, pts, w)


def draw_shape(overlay, s, S, ts, f, a):
    kind = s["kind"]
    t = 1.0 - f
    if kind in ("chimewave", "chimenote"):
        ax, ay = S(*s["a"])
        bx, by = S(*s["b"])
        lift = s.get("lift", 0.35) * ts
        ay -= lift
        by -= lift
        dx, dy = bx - ax, by - ay
        d = math.hypot(dx, dy) or 1.0
        nx, ny = dx / d, dy / d
        fly = 0.85 if kind == "chimenote" else 0.7
        u = min(1.0, t / fly)
        if kind == "chimenote" and u >= 1.0:
            return
        dk, mid, hi = s.get("cols", (SKY_DK, SKY, SKY_HI))
        half = max(2.0, s.get("w", 0.5) * ts)
        n = int(s.get("n", 3))
        al = 255 if "hom" in s else int(255 * min(1.0, f * 2.2))
        for k in range(n):
            uk = u - 0.09 * k
            if uk < 0.0:
                break
            hx, hy = ax + dx * uk, ay + dy * uk
            grow_k = 0.55 + 0.45 * min(1.0, uk * 3.0)   # l'arco si apre partendo
            pts = _arc_pts(hx, hy, nx, ny, half * grow_k, half * 0.45 * grow_k)
            _arc(overlay, pts, hi if k == 0 else mid, max(0, al - 70 * k), 2 if k == 0 else 1)
        if kind == "chimewave" and u < 1.0:
            # nota musicale che segue la testa dell'onda
            hx, hy = ax + dx * u, ay + dy * u
            pygame.draw.circle(overlay, (*dk, al), (int(hx - ny * 3), int(hy + nx * 3)), 2)
            pygame.draw.circle(overlay, (*hi, al), (int(hx - ny * 3) - 1, int(hy + nx * 3) - 1), 1)
    elif kind == "chimebell":
        # Salvaguardia: campanella che sale dal Pokemon protetto, oscillando,
        # e svanisce; ai piedi un'ellisse che si stringe.
        cx, cy = S(*s["c"])
        cols = s.get("cols", (SKY_DK, SKY, SKY_HI))
        t = 1.0 - f
        al = int(255 * min(1.0, f * 2.5))
        img = bell_icon(cols)
        sway = int(round(math.sin(t * math.tau * 2.0) * 1.5))
        x = int(cx - 4 + sway)
        y = int(cy - s.get("h", 1.3) * ts - t * 8)
        if al < 255:
            img = img.copy()
            img.fill((255, 255, 255, al), None, pygame.BLEND_RGBA_MULT)
        overlay.blit(img, (x, y))
        rw = int((0.7 - 0.25 * t) * ts)
        rect = pygame.Rect(int(cx - rw), int(cy - rw * 0.45), 2 * rw, max(2, int(rw * 0.9)))
        pygame.draw.ellipse(overlay, (*cols[2], al), rect, 1)


# --- handler degli eventi ---------------------------------------------------------------


def _ab(e):
    a, b = e.get("a"), e.get("b")
    return (a, b) if a is not None and b is not None else None


def fx_chimeshot(fx, e, col):
    """Attacco base: piccolo arco sonoro che vola verso il bersaglio."""
    ab = _ab(e)
    if ab is None:
        return
    fx._shape(kind="chimenote", a=ab[0], b=ab[1], w=0.16, n=2, lift=0.4,
              cols=(SKY_DK, SKY, SKY_HI), col=SKY, life=0.28)


def fx_chimeecho(fx, e, col):
    """Echeggiavoce (e varianti): archi che attraversano tutta la linea; piu'
    archi con gli usi ravvicinati, larghi il doppio in forma Mega."""
    ab = _ab(e)
    if ab is None:
        return
    style = e.get("fx", "chimeecho")
    cols = _cols(style)
    n = 3 + int(e.get("stacks", 0))
    fx._shape(kind="chimewave", a=ab[0], b=ab[1], w=float(e.get("w", 0.6)), n=n,
              cols=cols, col=cols[1], life=0.5, lift=0.3)
    a = ab[0]
    fx._shape(kind="ring", c=a, r0=0.2, r1=0.8, col=cols[2], life=0.2, wd=0.06)
    if e.get("mega"):
        _bits(fx, a, 8, RAINBOW, speed=1.6)


def fx_chimestun(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    top = (c[0], c[1] - 0.6)
    fx._shape(kind="impactstar", c=top, r=0.45, rot=random.uniform(0, 1), n=5, col=PSY,
              life=0.25, cols=(PSY_DK, PSY, PSY_HI))
    fx._shape(kind="ring", c=top, r0=0.1, r1=0.6, col=PSY_HI, life=0.25, wd=0.05)


def fx_chimecleanse(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="ring", c=c, r0=0.6, r1=0.15, col=GOLD_HI, life=0.3, wd=0.06)
    _bits(fx, (c[0], c[1] - 0.4), 8, (GOLD, GOLD_HI, WHITE), speed=1.2, up=1.4)


def fx_chimeguard(fx, e, col):
    """Salvaguardia / Scudo Corale / Risonanza: una campana su ogni bersaglio."""
    style = e.get("fx", "chimeguard")
    cols = (CREAM_DK, GOLD, GOLD_HI) if style == "chimeresonance" else (SKY_DK, SKY, SKY_HI)
    pts = e.get("pts") or ([e["c"]] if e.get("c") else [])
    for i, p in enumerate(pts):
        fx._shape(kind="chimebell", c=p, r=0.55, cols=cols, col=cols[1], life=0.7,
                  wait=0.05 * i)
        fx._shape(kind="ring", c=p, r0=0.3, r1=0.9, col=cols[2], life=0.3, wd=0.05,
                  wait=0.05 * i)
    if style == "chimechorus" and e.get("c") is not None:
        fx._shape(kind="ring", c=e["c"], r0=0.4, r1=float(e.get("radius", 3.0)), col=SKY,
                  life=0.45, wd=0.05)
    if style == "chimeresonance" and pts:
        _bits(fx, (pts[0][0], pts[0][1] - 0.5), 10, (GOLD, GOLD_HI, CREAM), speed=1.6, up=1.0)


def fx_chimedash(fx, e, col):
    """Vento Sonoro: scia di anelli lungo lo scatto; sul nemico una spira
    (Avvolgibotta) o una bolla di sonno (Sbadiglio)."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    style = e.get("fx", "chimedash")
    for k in range(5):
        u = k / 4
        p = (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u)
        fx._shape(kind="ring", c=p, r0=0.15, r1=0.5, col=SKY_HI if k % 2 else SKY,
                  life=0.28, wd=0.05, wait=0.03 * k)
    fx._shape(kind="chimewave", a=a, b=b, w=0.35, n=2, cols=(SKY_DK, SKY, SKY_HI),
              col=SKY, life=0.25, lift=0.2)
    t = e.get("t")
    if t is not None and e.get("foe"):
        if style == "chimewrap":
            for k in range(3):
                fx._shape(kind="ring", c=(t[0], t[1] - 0.15 * k), r0=0.75, r1=0.45,
                          col=CREAM, life=0.5, wd=0.07, wait=0.06 * k)
        elif style == "chimeyawn":
            _bits(fx, (t[0], t[1] - 0.6), 6, (SKY_HI, WHITE), speed=0.6, up=1.0,
                  life=(0.6, 1.0))


def fx_chimesleep(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    _bits(fx, (c[0], c[1] - 0.7), 8, (SKY_HI, WHITE, SKY), speed=0.5, up=1.2, life=(0.6, 1.1))


def fx_chimemega(fx, e, col):
    """Megaevoluzione: lampo bianco, anello di particelle arcobaleno (la
    pulsazione di scala la fa grow() sullo sprite)."""
    c = e.get("c")
    if c is None:
        return
    top = (c[0], c[1] - 0.6)
    fx._shape(kind="flash", c=top, r=1.5, col=WHITE, life=0.22)
    fx._shape(kind="ring", c=c, r0=0.3, r1=2.2, col=WHITE, life=0.5, wd=0.08)
    _ring_bits(fx, top, 0.5, 24, RAINBOW, speed=2.2)
    _ring_bits(fx, top, 0.3, 12, (WHITE, SKY_HI), speed=1.2)


def fx_chimemegaend(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="ring", c=c, r0=1.2, r1=0.3, col=SKY_HI, life=0.35, wd=0.06)
    _bits(fx, (c[0], c[1] - 0.5), 10, RAINBOW, speed=1.0, up=0.8)


def fx_chimewish(fx, e, col):
    """Desiderio Curativo: stella che vola dall'evocatore all'alleato."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    fx._shape(kind="energy", a=a, b=b, col=PSY_HI, life=0.35, sz=0.16, lift_a=0.5,
              lift_b=0.5, trail=5)
    top = (b[0], b[1] - 0.5)
    fx._shape(kind="flash", c=top, r=1.0, col=WHITE, life=0.25, wait=0.25)
    fx._shape(kind="impactstar", c=top, r=0.8, rot=0.0, n=5, col=PSY, life=0.5,
              cols=(PSY_DK, PSY, PSY_HI), wait=0.25)
    fx._shape(kind="ring", c=b, r0=0.2, r1=1.4, col=PSY_HI, life=0.45, wd=0.07, wait=0.25)


def fx_chimeecho_on(fx, e, col):
    """Eco ricevuto: piccolo anello sonoro sull'alleato."""
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="ring", c=(c[0], c[1] - 0.4), r0=0.2, r1=0.6, col=SKY_HI, life=0.25,
              wd=0.05)


def fx_chimeecho_burst(fx, e, col):
    """Eco consumato: onda sonora dall'alleato al nemico colpito (+15%)."""
    c = e.get("c")
    if c is None:
        return
    a = e.get("a")
    if a is not None:
        fx._shape(kind="chimewave", a=a, b=c, w=0.45, n=3, cols=(SKY_DK, SKY_HI, WHITE),
                  col=SKY_HI, life=0.3, lift=0.4)
    for k in range(3):
        fx._shape(kind="ring", c=(c[0], c[1] - 0.4), r0=0.2, r1=0.9 + 0.3 * k, col=SKY_HI,
                  life=0.3, wd=0.05, wait=0.07 * k)


def fx_chimestonefail(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    _bits(fx, (c[0], c[1] - 0.4), 6, ((120, 120, 130), (180, 180, 190)), speed=1.0)


def fx_chimearmed(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    top = (c[0], c[1] - 0.6)
    fx._shape(kind="flash", c=top, r=0.8, col=WHITE, life=0.15)
    _ring_bits(fx, top, 0.4, 16, RAINBOW, speed=1.8)


STYLES = {
    "chimeshot": fx_chimeshot, "chimeecho": fx_chimeecho, "chimeextrasensory": fx_chimeecho,
    "chimehealbell": fx_chimeecho, "chimestun": fx_chimestun, "chimecleanse": fx_chimecleanse,
    "chimeguard": fx_chimeguard, "chimechorus": fx_chimeguard,
    "chimeresonance": fx_chimeguard, "chimedash": fx_chimedash, "chimewrap": fx_chimedash,
    "chimeyawn": fx_chimedash, "chimesleep": fx_chimesleep, "chimemega": fx_chimemega,
    "chimemegaend": fx_chimemegaend, "chimewish": fx_chimewish,
    "chimeecho_on": fx_chimeecho_on, "chimeecho_burst": fx_chimeecho_burst,
    "chimestonefail": fx_chimestonefail, "chimearmed": fx_chimearmed,
}


# --- sprite: pulsazione della Mega -------------------------------------------------------


def grow(u, now) -> float:
    """Trasformazione in Mega: scala 1,0 -> 1,3 -> 1,0 in 0,4 s."""
    if getattr(u, "dex", 0) != MEGA_DEX:
        return 1.0
    start = getattr(u, "chime_mega_until", -1.0) - MEGA_DUR
    t = now - start
    if t < 0.0 or t > PULSE_T:
        return 1.0
    return 1.0 + 0.3 * math.sin(math.pi * t / PULSE_T)


def hp_lift(u) -> int:
    """Px in piu' sopra la barra della vita: lo sprite di Mega Chimecho e' alto
    46 px (contro i ~20 di Chimecho) e la barra, messa in base al raggio, gli
    finirebbe sul corpo."""
    return 18 if getattr(u, "dex", 0) == MEGA_DEX else 0


# --- disegni persistenti --------------------------------------------------------------------


def draw_wave_pending(surface, camera, w, now):
    """Mega: Echeggiavoce che si ripetera' tra poco (corsia tratteggiata)."""
    ts = config.TILE_SIZE
    pos, d = w["pos"], w["dir"]
    mv = w.get("mv")
    rng = getattr(mv, "range", 8.0)
    frac = max(0.0, min(1.0, (now - w.get("start", now)) / max(1e-3, w["at"] - w.get("start", now))))
    ax, ay = camera.world_to_screen(pos.x * ts, pos.y * ts)
    for i in range(0, int(rng * 2)):
        if i % 2:
            continue
        u0, u1 = i / (rng * 2), (i + 0.6) / (rng * 2)
        p0 = (ax + d.x * rng * ts * u0, ay + d.y * rng * ts * u0 - 6)
        p1 = (ax + d.x * rng * ts * u1, ay + d.y * rng * ts * u1 - 6)
        col = SKY_HI if u0 <= frac else SKY_DK
        pygame.draw.line(surface, col, p0, p1, 1)


def _note(surface, x, y, col):
    """Nota musicale 3x5 px."""
    pygame.draw.rect(surface, SHADOW, pygame.Rect(x, y + 3, 3, 2))
    pygame.draw.rect(surface, col, pygame.Rect(x - 1, y + 2, 3, 2))
    pygame.draw.line(surface, col, (x + 1, y - 2), (x + 1, y + 2), 1)
    pygame.draw.line(surface, col, (x + 1, y - 2), (x + 3, y - 1), 1)


def draw_unit_overlay(surface, u, gx, gy, now, ts):
    r = int(getattr(u, "radius", 0.4) * ts)
    # Salvaguardia (qualsiasi alleato protetto): anello azzurro ai piedi (a
    # tratti, gira) e campanella accanto al corpo; nell'ultimo mezzo secondo lampeggia.
    if getattr(u, "chime_guard_until", -1.0) > now:
        left = u.chime_guard_until - now
        if left > 0.5 or int(now * 10) % 2 == 0:
            w = r + 4
            rect = pygame.Rect(gx - w, gy - w // 2 - 1, 2 * w, w + 2)
            spin = now * 2.0
            for k in range(6):
                a0 = spin + k * math.tau / 6
                pygame.draw.arc(surface, SKY_DK, rect.move(1, 1), a0, a0 + 0.6, 1)
                pygame.draw.arc(surface, SKY_HI, rect, a0, a0 + 0.6, 1)
            bob = int(round(math.sin(now * 4.0)))
            surface.blit(bell_icon((SKY_DK, SKY, SKY_HI)), (gx - r - 12, gy - r - 6 + bob))
    # Eco in carica (alleato): archi sonori accanto alla testa.
    if getattr(u, "chime_echo_until", -1.0) > now:
        ph = (now * 2.5) % 1.0
        hx, hy = gx + r + 2, gy - 2 * r - 2
        for k in range(2):
            rr = 2 + int((ph + k * 0.5) % 1.0 * 4)
            rect = pygame.Rect(hx - rr, hy - rr, rr * 2, rr * 2)
            pygame.draw.arc(surface, SHADOW, rect.move(1, 1), -0.9, 0.9, 1)
            pygame.draw.arc(surface, SKY_HI, rect, -0.9, 0.9, 1)
    # Risonanza: note dorate che girano.
    if getattr(u, "chime_reso_until", -1.0) > now:
        for k in range(2):
            an = now * 3.0 + k * math.pi
            _note(surface, int(gx + math.cos(an) * (r + 4)), int(gy - r + math.sin(an) * 3) - 4,
                  GOLD)
    # Sbadiglio in arrivo: bolla "z" sopra la testa.
    if getattr(u, "chime_yawn_until", -1.0) > now:
        z = int(now * 3) % 3
        x, y = gx + r, gy - 2 * r - 6 - z
        pygame.draw.lines(surface, WHITE, False, [(x, y), (x + 3, y), (x, y + 3), (x + 3, y + 3)], 1)
    # Megapietra premuta (Chimechite, Mawilite): arco arcobaleno ai piedi che si consuma nei 10 s.
    until = getattr(u, "chime_stone_until", -1.0)
    if until > now:
        frac = max(0.0, min(1.0, (until - now) / 10.0))
        rect = pygame.Rect(gx - r - 4, gy - (r + 4) // 2 - 1, 2 * r + 8, r + 6)
        pygame.draw.ellipse(surface, SHADOW, rect.move(1, 1), 1)
        n = 30
        for i in range(int(n * frac)):
            a0 = math.pi / 2 + math.tau * i / n
            c = RAINBOW[i * len(RAINBOW) // n]
            pygame.draw.arc(surface, c, rect, a0, a0 + math.tau / n + 0.05, 2)
    # Finestra della pietra: simbolo della Megaevoluzione sopra la testa.
    if getattr(u, "chime_armed", False):
        x, y = gx, gy - 2 * r - 12 - int(math.sin(now * 4.0) * 1.5)
        pygame.draw.circle(surface, SHADOW, (x + 1, y + 1), 4)
        pygame.draw.circle(surface, WHITE, (x, y), 4)
        pygame.draw.circle(surface, RAINBOW[int(now * 6) % len(RAINBOW)], (x, y), 3)
        pygame.draw.line(surface, WHITE, (x - 1, y - 2), (x + 1, y + 2), 1)
    # Forma Mega: scintille arcobaleno che salgono attorno.
    if getattr(u, "dex", 0) == MEGA_DEX:
        rnd = random.Random(int(now * 10) + getattr(u, "id", 0))
        for _ in range(2):
            an = rnd.uniform(0, math.tau)
            x = int(gx + math.cos(an) * (r + 3))
            y = int(gy - r - rnd.uniform(0, 2 * r) - (now * 20) % 6)
            surface.fill(rnd.choice(RAINBOW), pygame.Rect(x, y, 1, 1))


# --- interfaccia ------------------------------------------------------------------------------

STONE_WINDOW = 10.0            # come engine/chimecho.py


def mega_window(p, now) -> float:
    """Parte rimasta (1 -> 0) della finestra in cui la R e' la Megaevoluzione."""
    if p is None or not getattr(p, "chime_armed", False):
        return 0.0
    return max(0.0, min(1.0, (getattr(p, "chime_stone_until", -1.0) - now) / STONE_WINDOW))


def _perimeter(r):
    """Punti (passo 2 px, angoli smussati) in senso orario dal centro del lato alto."""
    c = 3
    v = [(r.centerx, r.y), (r.right - c, r.y), (r.right, r.y + c), (r.right, r.bottom - c),
         (r.right - c, r.bottom), (r.x + c, r.bottom), (r.x, r.bottom - c), (r.x, r.y + c),
         (r.x + c, r.y), (r.centerx, r.y)]
    out = []
    for (x0, y0), (x1, y1) in zip(v, v[1:]):
        n = max(1, int(max(abs(x1 - x0), abs(y1 - y0)) // 2))
        out += [(x0 + (x1 - x0) * i // n, y0 + (y1 - y0) * i // n) for i in range(n)]
    return out


def draw_fuse(surface, r, frac, now):
    """Miccia arcobaleno sul bordo della casella R: si brucia in senso orario
    dall'alto; dietro la scintilla il bordo e' gia' quello normale."""
    pts = _perimeter(r.inflate(2, 2))
    n = len(pts)
    burnt = min(n - 1, int(n * (1.0 - frac)))
    for x, y in pts[burnt:]:
        surface.fill((12, 10, 16), (x - 2, y - 2, 6, 6))
    for i in range(burnt, n):                       # i colori scorrono verso la scintilla
        x, y = pts[i]
        surface.fill(RAINBOW[int(i / 9 + now * 4) % len(RAINBOW)], (x - 1, y - 1, 4, 4))
        surface.fill(WHITE, (x - 1, y - 1, 1, 1))
    x, y = pts[burnt]
    rnd = random.Random(int(now * 20))
    for _ in range(6):                              # faville
        an, d = rnd.uniform(0, math.tau), rnd.uniform(5, 11)
        surface.fill(rnd.choice((GOLD, GOLD_HI, (255, 140, 60))),
                     (int(x + math.cos(an) * d), int(y + math.sin(an) * d), 2, 2))
    k = 5 + int(now * 12) % 2
    pygame.draw.circle(surface, (255, 140, 60), (x + 1, y + 1), k)
    pygame.draw.circle(surface, GOLD_HI, (x + 1, y + 1), k - 2)
    surface.fill(WHITE, (x, y, 3, 3))


def draw_hud(surface, font, p, bx, y0, bh, now):
    """Accanto alla barra delle mosse: usi ravvicinati di Echeggiavoce (3 tacche)
    e, con la Chimechite premuta, i secondi rimasti per la Megaevoluzione."""
    n = int(getattr(p, "chime_q_stacks", 0))
    x, y = bx, y0 + 4
    for i in range(3):
        rect = pygame.Rect(x + i * 9, y, 7, 7)
        pygame.draw.rect(surface, (30, 34, 48), rect)
        if i < n:
            pygame.draw.rect(surface, SKY if i < 2 else SKY_HI, rect.inflate(-2, -2))
        pygame.draw.rect(surface, SKY_DK, rect, 1)
    until = getattr(p, "chime_stone_until", -1.0)
    if getattr(p, "chime_armed", False) and until > now:
        # Chimechite: al posto della scritta "Eco", secondi per la Mega (R) + barra.
        txt = "R Mega %ds" % max(1, math.ceil(until - now))
        surface.blit(font.render(txt, True, WHITE), (x, y + 10))
        frac = max(0.0, min(1.0, (until - now) / 10.0))
        box = pygame.Rect(x, y + 25, 60, 3)
        pygame.draw.rect(surface, (30, 34, 48), box)
        pygame.draw.rect(surface, RAINBOW[int(now * 6) % len(RAINBOW)],
                         pygame.Rect(box.x, box.y, int(box.w * frac), box.h))
        return
    label = font.render("Eco x%d" % n if n else "Eco", True, SKY_HI if n else (150, 160, 180))
    surface.blit(label, (x, y + 10))


def draw_aim(surface, S, ts, ox, oy, nx, ny, dist, move, lane, mega=False) -> bool:
    shape = move.shape
    if not shape.startswith("chime"):
        return False
    if mega and move.slot == "R":
        shape = "chimemega"   # Chimechite attiva: la R e' la Megaevoluzione
    col = PSY if move.type == "Psychic" else SKY
    rng = move.range
    if shape == "chimeecho":
        lane(surface, S, ts, ox, oy, ox + nx * rng, oy + ny * rng, move.radius, col, cap=False)
        return True
    if shape in ("chimeguard", "chimedash", "chimewish"):
        d = min(dist, rng)
        pygame.draw.circle(surface, (90, 90, 90), S(ox, oy), int(rng * ts), 1)
        cx, cy = S(ox + nx * d, oy + ny * d)
        pygame.draw.circle(surface, col, (cx, cy), int(max(move.radius, 1.0) * ts), 1)
        cr = float(move.effects.get("chorus_radius", 0.0))
        if cr:
            pygame.draw.circle(surface, SKY_DK, (cx, cy), int(cr * ts), 1)
        if shape == "chimedash":
            pygame.draw.line(surface, col, S(ox, oy), (cx, cy), 1)
        return True
    if shape == "chimemega":
        pygame.draw.circle(surface, WHITE, S(ox, oy), int(1.2 * ts), 1)
        return True
    return False
