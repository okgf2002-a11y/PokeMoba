"""Grafica della linea Pichu > Pikachu > Raichu / Raichu di Alola.

- handler degli eventi (STYLES, registrati in FXSystem._FX_STYLES tramite
  game/fx_lines.py): scintille dell'attacco base, Tuonoshock/Fulmine/Ondashock a
  segno, Tuononda, Tuono, Codacciaio, scatti di Rapidattacco/Agilità/Doppioteam,
  Locomovolt, Diecimilavolt, Scarica, Megavolt, Cavalcaonda, Psichico, Guance
  Elettriche scariche, Statico, Parafulmine, Pietratuono ed evoluzione;
- disegni persistenti letti dal Match (game/world_fx.py): colpi della Q in volo,
  Tuono/Psichico in arrivo, Diecimilavolt in carica;
- sulle unità (draw_unit_overlay): icona della forma durante la Pietratuono,
  aura di Scarica, Surfasfalto, Parafulmine carico, guance piene;
- interfaccia: contatore delle Guance Elettriche (draw_hud), mirini (draw_aim),
  scelta dello stile dell'ultimate con le tre forme (style_rows).

Usa le forme già registrate dalle altre linee elettriche (zigbolt, sparkring,
railbeam di arch_fx; energy/ziglink di mag_fx; flash/ring/impactstar generiche).
Pixel art: tratti pieni a 2-3 strati, luce da in alto a sinistra, niente smoothscale.
"""
from __future__ import annotations

import math
import random

import pygame

import config

from .arch_fx import _zigzag, draw_thunder_mark, fx_paralyzed, fx_thunderstrike

ELEC = (255, 222, 72)
ELEC_HI = (255, 255, 214)
ELEC_DK = (120, 84, 10)
CHEEK = (236, 64, 56)          # guance rosse
CHEEK_HI = (255, 160, 140)
PSY = (246, 112, 196)          # Psico (Raichu di Alola)
PSY_HI = (255, 214, 242)
PSY_DK = (96, 28, 84)
SURF = (110, 210, 255)         # tavola d'onda di Cavalcaonda
SURF_HI = (226, 248, 255)
STEEL = (196, 206, 222)
STEEL_HI = (255, 255, 255)
STEEL_DK = (54, 62, 84)
STONE = (110, 200, 96)         # Pietratuono (verde con la saetta)
STONE_DK = (30, 80, 40)
WHITE = (255, 255, 255)

PIKA_PASSIVES = ("elettricitaincontrollata", "guanceelettriche", "parafulmine", "surfasfalto")
PASSIVE_NAMES = {"elettricitaincontrollata": "Elettricità Incontrollata",
                 "guanceelettriche": "Guance Elettriche", "parafulmine": "Parafulmine",
                 "surfasfalto": "Surfasfalto"}
FORM_SPRITE = {"raichu": "assets/pokemon/0026", "alola": "assets/pokemon/10100"}
FORM_NAME = {"raichu": "Raichu", "alola": "Raichu di Alola"}


def is_pika(u) -> bool:
    return getattr(u, "passive_id", "") in PIKA_PASSIVES


def _ab(e):
    a, b = e.get("a"), e.get("b")
    return (a, b) if a is not None and b is not None else None


def _bits(fx, c, n, cols, speed=2.0, life=(0.2, 0.4), size=1, up=0.0):
    for _ in range(n):
        a = random.uniform(0, math.tau)
        v = random.uniform(0.4, 1.0) * speed
        fx._add(c[0], c[1], math.cos(a) * v, math.sin(a) * v - up, random.uniform(*life),
                random.choice(cols), size)


def _sparks(fx, c, r, n, cols=(ELEC_DK, ELEC, ELEC_HI), h=0.5, wait=0.0, life=0.25):
    """Piccole saette che crepitano attorno a un punto."""
    for k in range(n):
        an = k / max(1, n) * math.tau + random.uniform(-0.4, 0.4)
        p = (c[0] + math.cos(an) * r, c[1] + math.sin(an) * r * 0.6)
        fx._shape(kind="zigbolt", c=p, h=h, dx=random.uniform(-0.3, 0.3), w=0.05,
                  branch=False, col=cols[1], cols=cols, life=life, wait=wait + 0.03 * k)


# --- forme proprie: nessuna (si riusano quelle registrate) ---------------------------

SHAPES = ()


def draw_shape(overlay, s, S, ts, f, a):
    return


# --- handler degli eventi ---------------------------------------------------------------


def fx_pikaspark(fx, e, col):
    """Attacco base: pallina elettrica che crepita verso il bersaglio."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    fx._shape(kind="energy", a=a, b=b, col=ELEC, life=0.24, sz=0.11, lift_a=0.4, lift_b=0.32,
              trail=3)
    fx._shape(kind="ziglink", a=a, b=b, lift=0.38, amp=0.1, w=1, branch=False,
              col=ELEC, life=0.07, wait=0.04)


def fx_pikamuzzle(fx, e, col):
    """Q lanciata: lampo sulle guance e piccolo anello."""
    c = e.get("c")
    if c is None:
        return
    top = (c[0], c[1] - 0.45)
    fx._shape(kind="flash", c=top, r=0.3, col=ELEC_HI, life=0.08)
    fx._shape(kind="sparkring", c=top, r0=0.1, r=0.45, jag=0.05, col=ELEC, life=0.14)


def fx_pikabolthit(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    top = (c[0], c[1] - 0.4)
    fx._shape(kind="flash", c=top, r=0.45, col=ELEC_HI, life=0.12)
    fx._shape(kind="ring", c=top, r0=0.2, r1=0.8, col=ELEC, life=0.25, wd=0.06)
    fx._shape(kind="impactstar", c=top, r=0.45, rot=random.uniform(0, 1), n=6, col=ELEC,
              life=0.18, cols=(ELEC_DK, ELEC, ELEC_HI))
    _sparks(fx, top, 0.35, 3, h=0.4)
    _bits(fx, top, 8, (ELEC, ELEC_HI), speed=2.6)


def fx_pikaboltfizzle(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    top = (c[0], c[1] - 0.4)
    fx._shape(kind="flash", c=top, r=0.2, col=ELEC, life=0.08)
    _bits(fx, top, 4, (ELEC, ELEC_DK), speed=1.4)


def fx_pikawave(fx, e, col):
    """Tuononda: scarica da Pikachu al punto, anello che crepita, scintille."""
    c = e.get("c")
    if c is None:
        return
    r = float(e.get("radius", 1.3))
    if e.get("a") is not None:
        a = e["a"]
        fx._shape(kind="ziglink", a=a, b=c, lift=0.4, amp=0.25, w=2, branch=True,
                  col=ELEC, life=0.14)
    fx._shape(kind="sparkring", c=c, r0=r * 0.3, r=r, jag=0.09, fill=True, col=ELEC, life=0.4)
    fx._shape(kind="sparkring", c=c, r0=r * 0.9, r=r * 0.55, jag=0.06, col=ELEC, life=0.3,
              wait=0.08)
    _sparks(fx, c, r * 0.55, 4, h=0.5)


def fx_pikathunderstrike(fx, e, col):
    fx_thunderstrike(fx, e, col)


def fx_pikapsychicburst(fx, e, col):
    """Psichico: lampo rosa, anelli che si stringono e frammenti che salgono."""
    c = e.get("c")
    if c is None:
        return
    r = float(e.get("radius", 2.0))
    cols = (PSY_DK, PSY, PSY_HI)
    fx._shape(kind="flash", c=c, r=r * 0.5, col=PSY_HI, life=0.14)
    fx._shape(kind="sparkring", c=c, r0=r, r=r * 0.35, jag=0.04, fill=True, col=PSY, cols=cols,
              life=0.45)
    fx._shape(kind="ring", c=c, r0=r * 0.2, r1=r, col=PSY, life=0.4, wd=0.08)
    _bits(fx, c, 22, (PSY, PSY_HI, WHITE), speed=1.6, up=2.2, life=(0.4, 0.8))


def fx_pikatail(fx, e, col):
    """Codacciaio: mezzaluna d'acciaio che spazza davanti a sé."""
    o, d = e.get("o"), e.get("dir")
    if o is None or d is None:
        return
    base = math.atan2(d[1], d[0])
    rng = float(e.get("range", 2.2))
    fx._shape(kind="arc", o=o, base=base, half=math.radians(float(e.get("angle", 50))),
              rng=rng, col=STEEL, life=0.2)
    tip = (o[0] + d[0] * rng * 0.8, o[1] + d[1] * rng * 0.8)
    fx._shape(kind="impactstar", c=(tip[0], tip[1] - 0.3), r=0.5, rot=random.uniform(0, 1),
              n=5, col=STEEL, life=0.18, cols=(STEEL_DK, STEEL, STEEL_HI), wait=0.06)
    _bits(fx, tip, 8, (STEEL, STEEL_HI), speed=2.4)


def _dash_streak(fx, e, cols, w=0.35):
    ab = _ab(e)
    if ab is None:
        return None
    a, b = ab
    a2, b2 = (a[0], a[1] - 0.3), (b[0], b[1] - 0.3)
    fx._shape(kind="beam", a=a2, b=b2, w=w, col=cols[1], life=0.22)
    fx._shape(kind="ziglink", a=a, b=b, lift=0.3, amp=0.15, w=1, branch=False,
              col=cols[2], life=0.12)
    _bits(fx, b2, 6, cols[1:], speed=1.8)
    return a, b


def fx_pikadash(fx, e, col):
    """Rapidattacco: scia bianca e gialla."""
    _dash_streak(fx, e, (ELEC_DK, (250, 246, 220), ELEC))


def fx_pikaagility(fx, e, col):
    """Agilità: scia con anelli rosa di velocità."""
    ab = _dash_streak(fx, e, (PSY_DK, (255, 236, 250), PSY))
    if ab is None:
        return
    a, b = ab
    for k in range(3):
        u = (k + 1) / 4
        c = (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u)
        fx._shape(kind="ring", c=c, r0=0.2, r1=0.6, col=PSY, life=0.25, wd=0.04, wait=0.04 * k)


def fx_pikadoubleteam(fx, e, col):
    """Doppioteam: scia più sbuffi d'immagine residua."""
    ab = _dash_streak(fx, e, (ELEC_DK, (250, 246, 220), ELEC))
    if ab is None:
        return
    a, _b = ab
    fx._shape(kind="ring", c=a, r0=0.1, r1=0.9, col=(230, 230, 250), life=0.35, wd=0.05)
    _bits(fx, (a[0], a[1] - 0.3), 10, ((230, 230, 250), WHITE), speed=1.2, up=0.6)


def fx_pikavoltstart(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="sparkring", c=c, r0=0.3, r=1.1, jag=0.1, col=ELEC, life=0.25)
    fx._shape(kind="flash", c=(c[0], c[1] - 0.3), r=0.5, col=ELEC_HI, life=0.1)


def fx_pikavolttrail(fx, e, col):
    """Locomovolt in corsa: palla d'elettricità che lascia una scia spessa."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    a2, b2 = (a[0], a[1] - 0.35), (b[0], b[1] - 0.35)
    fx._shape(kind="beam", a=a2, b=b2, w=0.55, col=ELEC, life=0.3)
    fx._shape(kind="ziglink", a=a, b=b, lift=0.35, amp=0.3, w=2, branch=True, col=ELEC_HI,
              life=0.12)
    fx._shape(kind="flash", c=b2, r=0.55, col=ELEC_HI, life=0.06)
    _bits(fx, b2, 3, (ELEC, ELEC_HI), speed=2.0)


def fx_pikavolthit(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    top = (c[0], c[1] - 0.35)
    fx._shape(kind="flash", c=top, r=1.0, col=ELEC_HI, life=0.14)
    fx._shape(kind="sparkring", c=c, r0=0.3, r=1.6, jag=0.12, fill=True, col=ELEC, life=0.4)
    fx._shape(kind="impactstar", c=top, r=0.9, rot=random.uniform(0, 1), n=8, col=ELEC,
              life=0.25, cols=(ELEC_DK, ELEC, ELEC_HI))
    _sparks(fx, top, 0.7, 5, h=0.7)
    _bits(fx, top, 20, (ELEC, ELEC_HI, WHITE), speed=3.4, up=0.5)


def fx_pikabeam(fx, e, col):
    """Diecimilavolt: raggio giallo-bianco largo, lampo e scintille lungo la linea."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    a = (a[0], a[1] - 0.45)
    b = (b[0], b[1] - 0.45)
    w = float(e.get("w", 0.8))
    fx._shape(kind="railbeam", a=a, b=b, w=w * 1.3, col=ELEC, life=0.6)
    fx._shape(kind="flash", c=a, r=0.9, col=ELEC_HI, life=0.14)
    fx._shape(kind="sparkring", c=a, r0=0.4, r=1.5, jag=0.12, col=ELEC, life=0.3)
    for _ in range(12):
        u = random.random()
        p = (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u)
        _bits(fx, p, 2, (ELEC, ELEC_HI, WHITE), speed=3.0, life=(0.2, 0.5))
    until = pygame.time.get_ticks() + 350
    fx.shake_until_ms = max(getattr(fx, "shake_until_ms", 0), until)


def fx_pikadischargestart(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    r = float(e.get("radius", 3.0))
    fx._shape(kind="flash", c=(c[0], c[1] - 0.4), r=0.9, col=ELEC_HI, life=0.12)
    fx._shape(kind="sparkring", c=c, r0=0.3, r=r, jag=0.12, col=ELEC, life=0.35)


def fx_pikadischarge(fx, e, col):
    """Scarica: saette che partono da Raichu verso il bordo dell'area."""
    c = e.get("c")
    if c is None:
        return
    r = float(e.get("radius", 3.0))
    top = (c[0], c[1] - 0.4)
    for k in range(5):
        an = k / 5 * math.tau + random.uniform(-0.5, 0.5)
        d = random.uniform(0.6, 1.0) * r
        p = (c[0] + math.cos(an) * d, c[1] + math.sin(an) * d * 0.6)
        fx._shape(kind="ziglink", a=top, b=p, lift=0.0, amp=0.3, w=2, branch=k % 2 == 0,
                  col=ELEC, life=0.14, wait=0.02 * k)
    fx._shape(kind="sparkring", c=c, r0=r * 0.85, r=r, jag=0.1, col=ELEC, life=0.22)


def fx_pikazap(fx, e, col):
    """Megavolt: palla di cannone elettrica e fulmine sul bersaglio."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    par = bool(e.get("par"))
    fx._shape(kind="energy", a=a, b=b, col=ELEC, life=0.18, sz=0.3, lift_a=0.45, lift_b=0.4,
              trail=4)
    fx._shape(kind="ziglink", a=a, b=b, lift=0.42, amp=0.35, w=2, branch=True, col=ELEC_HI,
              life=0.16)
    fx._shape(kind="zigbolt", c=b, h=7.0, dx=random.uniform(-0.8, 0.8), w=0.4, col=ELEC,
              life=0.35, wait=0.1)
    fx._shape(kind="flash", c=(b[0], b[1] - 0.4), r=1.1 if par else 0.8, col=ELEC_HI,
              life=0.14, wait=0.1)
    fx._shape(kind="sparkring", c=b, r0=0.3, r=1.6 if par else 1.1, jag=0.12, fill=True,
              col=ELEC, life=0.4, wait=0.1)
    if par:   # bonus sul paralizzato: secondo anello e più scintille
        fx._shape(kind="sparkring", c=b, r0=1.6, r=0.4, jag=0.08, col=ELEC_HI, life=0.3, wait=0.18)
    _bits(fx, (b[0], b[1] - 0.4), 22 if par else 14, (ELEC, ELEC_HI, WHITE), speed=3.4,
          up=0.6)


def fx_pikasurfstart(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="ring", c=c, r0=0.2, r1=1.2, col=SURF, life=0.3, wd=0.08)
    fx._shape(kind="sparkring", c=c, r0=0.5, r=1.0, jag=0.08, col=ELEC, life=0.25)


def fx_pikasurftrail(fx, e, col):
    """Cavalcaonda: onda azzurra con la cresta elettrica."""
    ab = _ab(e)
    if ab is None:
        return
    a, b = ab
    fx._shape(kind="beam", a=(a[0], a[1] + 0.05), b=(b[0], b[1] + 0.05), w=0.7, col=SURF,
              life=0.45)
    fx._shape(kind="ziglink", a=a, b=b, lift=0.25, amp=0.25, w=1, branch=False, col=ELEC,
              life=0.15)
    _bits(fx, b, 4, (SURF, SURF_HI, WHITE), speed=2.2, up=0.8)


def fx_pikacheeks(fx, e, col):
    """Guance Elettriche scariche: lampi rossi sulle guance e anello."""
    c = e.get("c")
    if c is None:
        return
    for s in (-1, 1):
        p = (c[0] + 0.18 * s, c[1] - 0.45)
        fx._shape(kind="flash", c=p, r=0.18, col=CHEEK_HI, life=0.14)
    fx._shape(kind="sparkring", c=c, r0=0.3, r=1.0, jag=0.08, col=ELEC, life=0.3)
    _bits(fx, (c[0], c[1] - 0.45), 10, (CHEEK, CHEEK_HI, ELEC), speed=2.2)


def fx_pikawild(fx, e, col):
    """Elettricità Incontrollata: la scarica torna su Pichu."""
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="zigbolt", c=c, h=1.2, dx=0.3, w=0.08, branch=False, col=ELEC,
              cols=(ELEC_DK, (255, 160, 60), ELEC_HI), life=0.25)
    _bits(fx, (c[0], c[1] - 0.4), 6, ((255, 160, 60), ELEC), speed=1.6)


def fx_pikastatic(fx, e, col):
    """Statico: scarica dal Pokémon toccato a chi l'ha colpito."""
    c, a = e.get("c"), e.get("a")
    if c is None:
        return
    if a is not None:
        fx._shape(kind="ziglink", a=a, b=c, lift=0.4, amp=0.2, w=1, branch=False, col=ELEC,
                  life=0.15)
    fx_paralyzed(fx, e, col)


def fx_pikarod(fx, e, col):
    """Parafulmine: la scarica nemica devia sulla coda di Raichu."""
    c, a = e.get("c"), e.get("a")
    if c is None:
        return
    if a is not None:
        fx._shape(kind="ziglink", a=a, b=c, lift=0.5, amp=0.3, w=2, branch=True, col=ELEC,
                  life=0.2)
    fx._shape(kind="zigbolt", c=c, h=1.4, dx=-0.3, w=0.12, branch=False, col=ELEC, life=0.25)
    fx._shape(kind="ring", c=c, r0=0.9, r1=0.2, col=ELEC, life=0.35, wd=0.06)
    _bits(fx, (c[0], c[1] - 0.5), 10, (ELEC, ELEC_HI), speed=1.4, up=1.6)


def fx_pikastone(fx, e, col):
    """Pietratuono attivata: bagliore verde-giallo che sale."""
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="ring", c=c, r0=1.2, r1=0.3, col=STONE, life=0.5, wd=0.06)
    fx._shape(kind="sparkring", c=c, r0=0.4, r=0.9, jag=0.06, col=ELEC, life=0.3)
    _bits(fx, c, 10, (STONE, ELEC, ELEC_HI), speed=0.8, up=1.8, life=(0.4, 0.8))


def fx_pikastonefail(fx, e, col):
    c = e.get("c")
    if c is None:
        return
    fx._shape(kind="ring", c=c, r0=0.3, r1=0.8, col=(150, 150, 140), life=0.3, wd=0.05)
    _bits(fx, (c[0], c[1] - 0.4), 8, ((150, 150, 140), (90, 90, 90)), speed=1.2)


def fx_pikaevolve(fx, e, col):
    """Evoluzione con la Pietratuono: lampo bianco, anelli e scintille."""
    c = e.get("c")
    if c is None:
        return
    alola = e.get("form") == "alola"
    main = PSY if alola else ELEC
    top = (c[0], c[1] - 0.5)
    fx._shape(kind="flash", c=top, r=1.4, col=WHITE, life=0.25)
    fx._shape(kind="ring", c=c, r0=0.2, r1=2.0, col=main, life=0.6, wd=0.08)
    fx._shape(kind="sparkring", c=c, r0=0.4, r=1.6, jag=0.1, col=ELEC, life=0.5, wait=0.1)
    fx._shape(kind="zigbolt", c=c, h=8.0, dx=0.6, w=0.3, col=ELEC, life=0.3)
    _bits(fx, top, 26, (main, ELEC_HI, WHITE), speed=2.6, up=1.6, life=(0.4, 0.9))
    if alola:
        _bits(fx, c, 12, (SURF, SURF_HI), speed=1.8, up=0.4)


STYLES = {
    "pikaspark": fx_pikaspark, "pikamuzzle": fx_pikamuzzle, "pikabolthit": fx_pikabolthit,
    "pikaboltfizzle": fx_pikaboltfizzle, "pikawave": fx_pikawave,
    "pikathunderstrike": fx_pikathunderstrike, "pikapsychicburst": fx_pikapsychicburst,
    "pikatail": fx_pikatail, "pikadash": fx_pikadash, "pikaagility": fx_pikaagility,
    "pikadoubleteam": fx_pikadoubleteam, "pikavoltstart": fx_pikavoltstart,
    "pikavolttrail": fx_pikavolttrail, "pikavolthit": fx_pikavolthit, "pikabeam": fx_pikabeam,
    "pikadischargestart": fx_pikadischargestart, "pikadischarge": fx_pikadischarge,
    "pikazap": fx_pikazap, "pikasurfstart": fx_pikasurfstart, "pikasurftrail": fx_pikasurftrail,
    "pikacheeks": fx_pikacheeks, "pikawild": fx_pikawild, "pikastatic": fx_pikastatic,
    "pikarod": fx_pikarod, "pikastone": fx_pikastone, "pikastonefail": fx_pikastonefail,
    "pikaevolve": fx_pikaevolve,
}
# Q: i colpi in volo li disegna draw_bolt (lista pika_bolts); al lancio basta la scintilla.
for _k in ("pikabolt", "pikathunderbolt", "pikashockwave"):
    STYLES[_k] = fx_pikamuzzle


# --- disegni persistenti (game/world_fx.py) --------------------------------------------------


def _layer(w, h):
    return pygame.Surface((max(1, w), max(1, h)), pygame.SRCALPHA)


def draw_bolt(surface, camera, b, now):
    """Q in volo: pallina elettrica sollevata al busto, scia a zig-zag e ombra a
    terra. Ondashock: anello che la avvolge; con le Guance piene è più grossa."""
    ts = config.TILE_SIZE
    pos, d = b["pos"], b["dir"]
    gx, gy = camera.world_to_screen(pos.x * ts, pos.y * ts)
    lift = int(0.45 * ts)
    big = b.get("big")
    r = max(2, int((0.16 if big else 0.12) * ts))
    # ombra a terra
    pygame.draw.ellipse(surface, (12, 10, 14), pygame.Rect(gx - r, gy - r // 3, r * 2, max(2, r * 2 // 3)))
    hy = gy - lift
    tail = 0.9 * ts
    tx, ty = gx - d.x * tail, hy - d.y * tail
    rnd = random.Random(int(now * 30) + int(pos.x * 13))
    pts = _zigzag((tx, ty), (gx, hy), 4, 2.5, rnd)
    pygame.draw.lines(surface, ELEC_DK, False, [(x + 1, y + 1) for x, y in pts], 3)
    pygame.draw.lines(surface, ELEC, False, pts, 2)
    pygame.draw.lines(surface, ELEC_HI, False, pts[len(pts) // 2:], 1)
    pygame.draw.circle(surface, ELEC_DK, (gx, hy), r + 1)
    pygame.draw.circle(surface, ELEC, (gx, hy), r)
    pygame.draw.circle(surface, ELEC_HI, (gx - r // 3, hy - r // 3), max(1, r // 2))
    if b.get("homing") is not None or b.get("fx") == "pikashockwave":
        rr = r + 3 + int(1.5 * math.sin(now * 20))
        pygame.draw.ellipse(surface, ELEC_HI, pygame.Rect(gx - rr, hy - rr // 2, rr * 2, rr), 1)
    if b.get("fx") == "pikathunderbolt":   # Fulmine: scintille ai lati
        for k in range(2):
            an = rnd.uniform(0, math.tau)
            pygame.draw.line(surface, ELEC_HI, (gx, hy),
                             (gx + math.cos(an) * r * 2.4, hy + math.sin(an) * r * 2.4), 1)


def draw_mark(surface, camera, m, now):
    """Tuono in arrivo (nube e cerchio che si chiude) o Psichico in arrivo
    (cerchio rosa con occhi di energia che si stringono)."""
    if m.get("kind") != "psychic":
        draw_thunder_mark(surface, camera, m, now)
        return
    ts = config.TILE_SIZE
    c = m["c"]
    cx, cy = camera.world_to_screen(c.x * ts, c.y * ts)
    span = max(1e-6, m["at"] - m["start"])
    u = max(0.0, min(1.0, (now - m["start"]) / span))
    R = int(m["radius"] * ts)
    g = _layer(R * 2 + 8, R + 8)
    o = (R + 4, R // 2 + 4)
    rect = pygame.Rect(o[0] - R, o[1] - R // 2, R * 2, R)
    pygame.draw.ellipse(g, (*PSY_DK, int(50 + 70 * u)), rect)
    pygame.draw.ellipse(g, (*PSY, 230), rect, 2)
    ir = max(2, int(R * (1.0 - u)))
    pygame.draw.ellipse(g, (*PSY_HI, 230), pygame.Rect(o[0] - ir, o[1] - ir // 2, ir * 2, ir), 1)
    for k in range(6):   # spirale di punti che gira
        an = k / 6 * math.tau + now * 4.0
        rr = R * (0.85 - 0.5 * u)
        x, y = o[0] + math.cos(an) * rr, o[1] + math.sin(an) * rr * 0.5
        pygame.draw.circle(g, (*PSY_HI, 230), (int(x), int(y)), 2)
    surface.blit(g, (cx - o[0], cy - o[1]))


def draw_beam_charge(surface, camera, b, now):
    """Diecimilavolt in carica (visibile anche ai nemici): corsia tratteggiata che
    si accende, energia raccolta davanti a Pikachu."""
    ts = config.TILE_SIZE
    p, d = b["pos"], b["dir"]
    span = max(1e-6, b["at"] - b["start"])
    u = max(0.0, min(1.0, (now - b["start"]) / span))
    ax, ay = camera.world_to_screen(p.x * ts, p.y * ts)
    L = b["len"] * ts
    ux, uy = d.x, d.y
    px, py = -uy, ux
    w = b["w"] * ts
    sw, sh = surface.get_size()
    g = pygame.Surface((sw, sh), pygame.SRCALPHA)
    # corsia: bordi tratteggiati che scorrono, riempimento che cresce
    quad = [(ax + px * w, ay + py * w), (ax + ux * L + px * w, ay + uy * L + py * w),
            (ax + ux * L - px * w, ay + uy * L - py * w), (ax - px * w, ay - py * w)]
    pygame.draw.polygon(g, (*ELEC, int(40 + 80 * u)), quad)
    for s in (-1, 1):   # bordi pieni scuri sotto, tratteggio chiaro che scorre sopra
        pygame.draw.line(g, (*ELEC_DK, 200), (ax + px * w * s, ay + py * w * s),
                         (ax + ux * L + px * w * s, ay + uy * L + py * w * s), 2)
    dash = 0.6 * ts
    dd = (now * 8.0 * ts) % (dash * 2)
    while dd < L:
        e = min(L, dd + dash)
        for s in (-1, 1):
            pygame.draw.line(g, (*ELEC_HI, int(170 + 85 * u)),
                             (ax + ux * dd + px * w * s, ay + uy * dd + py * w * s),
                             (ax + ux * e + px * w * s, ay + uy * e + py * w * s), 1)
        dd += dash * 2
    # globo d'energia davanti al muso (non sopra lo sprite)
    hx, hy = ax + ux * 0.75 * ts, ay + uy * 0.75 * ts - 0.4 * ts
    rr = max(2, int((0.1 + 0.18 * u) * ts))
    pygame.draw.circle(g, (*ELEC_DK, 140), (int(hx), int(hy)), rr + 2)
    pygame.draw.circle(g, (*ELEC, 240), (int(hx), int(hy)), rr)
    pygame.draw.circle(g, (*ELEC_HI, 255), (int(hx - rr * 0.3), int(hy - rr * 0.3)), max(1, rr // 2))
    rnd = random.Random(int(now * 20))
    for _ in range(4):
        an = rnd.uniform(0, math.tau)
        d0 = rnd.uniform(0.7, 1.4) * ts
        pygame.draw.lines(g, (*ELEC_HI, 230), False,
                          _zigzag((hx + math.cos(an) * d0, hy + math.sin(an) * d0),
                                  (hx + math.cos(an) * rr, hy + math.sin(an) * rr), 4, 2, rnd), 1)
    surface.blit(g, (0, 0))


# --- sulle unità ---------------------------------------------------------------------------------

_icon_cache: dict = {}


def form_icon(form: str, side: int):
    """Primo fotogramma dell'Idle della forma (icona della Pietratuono), in cache."""
    key = (form, side)
    if key not in _icon_cache:
        img = None
        try:
            from .scenes.char_select_scene import load_idle
            frames = load_idle(FORM_SPRITE.get(form, ""))
            if frames:
                fr = frames[0][0]
                k = side / max(fr.get_width(), fr.get_height())
                img = pygame.transform.scale(fr, (max(1, int(fr.get_width() * k)),
                                                  max(1, int(fr.get_height() * k))))
        except Exception:
            img = None
        _icon_cache[key] = img
    return _icon_cache[key]


def _stone_badge(surface, x, y, side, form, frac):
    """Fumetto sopra la testa con la forma che si otterrà e l'anello del tempo."""
    box = pygame.Rect(x - side // 2 - 3, y - side - 6, side + 6, side + 6)
    edge = PSY if form == "alola" else ELEC
    pygame.draw.rect(surface, (20, 22, 30), box, border_radius=4)
    pygame.draw.rect(surface, edge, box, 1, border_radius=4)
    pygame.draw.polygon(surface, edge, [(x - 3, box.bottom), (x + 3, box.bottom), (x, box.bottom + 4)])
    img = form_icon(form, side)
    if img is not None:
        surface.blit(img, img.get_rect(center=box.center))
    # avanzamento: barretta in basso nel fumetto
    w = int((box.w - 4) * max(0.0, min(1.0, frac)))
    pygame.draw.rect(surface, (40, 40, 50), pygame.Rect(box.x + 2, box.bottom - 4, box.w - 4, 2))
    pygame.draw.rect(surface, STONE, pygame.Rect(box.x + 2, box.bottom - 4, w, 2))


def draw_unit_overlay(surface, u, gx, gy, now, ts):
    if not is_pika(u):
        return
    r = int(getattr(u, "radius", 0.4) * ts)
    # Pietratuono: fumetto con la forma che otterrà (visibile a tutti).
    form = getattr(u, "pika_stone_form", "")
    until = getattr(u, "pika_stone_until", -1.0)
    if form and until > now:
        frac = 1.0 - (until - now) / 1.5
        _stone_badge(surface, gx, gy - 2 * r - 10, 22, form, frac)
        rnd = random.Random(int(now * 12) + u.id)
        for _ in range(2):
            an = rnd.uniform(0, math.tau)
            x0, y0 = gx + math.cos(an) * r, gy - r + math.sin(an) * r
            pygame.draw.lines(surface, STONE, False,
                              _zigzag((x0, y0), (x0 + rnd.uniform(-5, 5), y0 - 6), 2, 1.5, rnd), 1)
    # Scarica: anello che crepita a 3 tile attorno a Raichu.
    if getattr(u, "pika_discharge_until", -1.0) > now:
        R = int(3.0 * ts)
        rnd = random.Random(int(now * 16) + u.id)
        n = 28
        pts = []
        for i in range(n):
            an = i / n * math.tau
            rr = R + rnd.uniform(-2.5, 2.5)
            pts.append((gx + math.cos(an) * rr, gy + math.sin(an) * rr * 0.55))
        pygame.draw.polygon(surface, ELEC_DK, [(x + 1, y + 1) for x, y in pts], 1)
        pygame.draw.polygon(surface, ELEC, pts, 1)
        for _ in range(3):
            an = rnd.uniform(0, math.tau)
            p1 = (gx + math.cos(an) * R * 0.9, gy + math.sin(an) * R * 0.5)
            pygame.draw.lines(surface, ELEC_HI, False, _zigzag((gx, gy - r), p1, 6, 3, rnd), 1)
    # Surfasfalto: schizzi azzurri ai piedi.
    if getattr(u, "pika_surf", False):
        k = int(now * 10) % 3
        for s in (-1, 1):
            x = gx + s * (r + 2 + k)
            pygame.draw.line(surface, SURF, (x, gy + 1), (x + s * 3, gy - 2), 1)
            pygame.draw.line(surface, SURF_HI, (x + s * 3, gy - 2), (x + s * 4, gy - 4), 1)
    # Parafulmine carico (+20% Att. Sp.): saetta che pulsa sopra la coda.
    if getattr(u, "pika_rod_until", -1.0) > now:
        pulse = int(now * 8) % 2
        x, y = gx + r, gy - 2 * r - 2 - pulse
        pts = [(x + 2, y - 5), (x - 2, y), (x + 1, y), (x - 1, y + 5), (x + 3, y - 1), (x, y - 1)]
        pygame.draw.polygon(surface, ELEC_DK, [(a + 1, b + 1) for a, b in pts])
        pygame.draw.polygon(surface, ELEC, pts)
    # Guance piene: scintille rosse sulle guance.
    if getattr(u, "pika_cheeks", 0.0) >= 100.0 and int(now * 6) % 2 == 0:
        for s in (-1, 1):
            x, y = gx + s * max(3, r // 2), gy - r - 2
            pygame.draw.line(surface, CHEEK_HI, (x, y), (x + s * 3, y - 3), 1)
            pygame.draw.line(surface, ELEC, (x + s * 3, y - 3), (x + s * 2, y - 6), 1)


# --- interfaccia -----------------------------------------------------------------------------------


def draw_hud(surface, font, p, bx, y0, bh, now):
    """Guance Elettriche: barra 0-100 che si riempie di giallo; a 100 le guance
    diventano rosse e la cornice lampeggia. Sotto: stato della passiva della forma."""
    cz = float(getattr(p, "pika_cheeks", 0.0))
    full = cz >= 100.0
    box = pygame.Rect(bx, y0, 16, bh)
    pygame.draw.rect(surface, (44, 36, 14), box)
    fill = int(bh * min(1.0, cz / 100.0))
    pygame.draw.rect(surface, CHEEK if full else ELEC, pygame.Rect(bx, y0 + bh - fill, 16, fill))
    for n in (25, 50, 75):
        ty = y0 + bh - int(bh * n / 100.0)
        pygame.draw.line(surface, ELEC_DK, (bx, ty), (bx + 15, ty))
    blink = full and int(now * 4) % 2 == 0
    frame = ELEC_HI if blink else (ELEC if full else (200, 170, 60))
    pygame.draw.rect(surface, frame, box, 2 if full else 1)
    label = "Guance PIENE +40%" if full else f"Guance {int(cz)}"
    surface.blit(font.render(label, True, CHEEK_HI if full else ELEC), (bx - 6, y0 - 18))
    pid = getattr(p, "passive_id", "")
    sub, col = "", ELEC
    if pid == "parafulmine" and getattr(p, "pika_rod_until", -1.0) > now:
        sub = f"Parafulmine {p.pika_rod_until - now:0.1f}s"
    elif pid == "surfasfalto" and getattr(p, "pika_surf", False):
        sub, col = "Surfasfalto", SURF
    elif pid == "guanceelettriche" and getattr(p, "pika_ball", False):
        sub, col = "Elettropalla x1,5", ELEC_HI
    elif getattr(p, "pika_stone_until", -1.0) > now and getattr(p, "pika_stone_form", ""):
        sub, col = "-> " + FORM_NAME.get(p.pika_stone_form, ""), STONE
    if sub:   # allineata a sinistra della barra: non copre il nome sotto il ritratto
        surface.blit(font.render(sub, True, col), (bx, y0 + bh + 2))


def style_rows(p):
    """Scelta dello stile dell'ultimate: [(stile, [(forma, mossa, tipo), ...]), ...]
    con la versione in ciascuna delle tre forme (Pikachu, Raichu, Raichu di Alola)."""
    ms = p.moveset.get("R")
    if ms is None or not ms.upgrades:
        return []
    forms = [("Pikachu", None)]
    for st in getattr(p, "evolutions", ()) or ():
        req = (st.get("requires") or {}).get("pika_stone")
        if req:
            forms.append((st.get("name", "?"), st.get("moves", {}).get("R", {}).get("upgrades", [])))
    base = [mv.d for mv in ms.upgrades]
    if p.passive_id != "guanceelettriche":
        # Già evoluto (o Pichu): la R attuale è quella della forma; Pikachu dal JSON base
        forms[0] = ("Pikachu", None)
    out = []
    for i, mv in enumerate(ms.upgrades[:2]):
        row = []
        for name, ups in forms:
            if ups is None:
                d = _pikachu_r(p, i) or base[i]
            else:
                d = ups[i] if i < len(ups) else {}
            row.append((name.replace("Raichu di Alola", "Alola"), d.get("name", "?"),
                        d.get("type", "Electric")))
        out.append((mv.d.get("style", f"Stile {i + 1}"), row))
    return out


_pikachu_r_cache: dict = {}


def _pikachu_r(p, i):
    """R di Pikachu (stile i) dal JSON della linea, anche se p è già evoluto."""
    if "r" not in _pikachu_r_cache:
        import json
        import os
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "data", "pokemon", "pichu.json")
        try:
            with open(path, encoding="utf-8") as f:
                _pikachu_r_cache["r"] = json.load(f)["moves"]["R"]["upgrades"]
        except (OSError, KeyError, ValueError):
            _pikachu_r_cache["r"] = []
    ups = _pikachu_r_cache["r"]
    return ups[i] if i < len(ups) else None


def choice_size(p) -> tuple:
    return 372, 34 + 46 * 2


def draw_style_choice(surface, rect, p, near_base, type_color, hud) -> list:
    """Popup della scelta dello stile dell'ultimate (una volta per partita): per
    ogni stile, la mossa in ciascuna delle tre forme. Ritorna i rettangoli cliccabili."""
    hud.panel(surface, rect, trim=hud.TRIM_HI)
    title = ("Ultimate: scegli lo stile - clic o 1/2" if near_base
             else "Ultimate: scegli lo stile - torna in BASE")
    hud.text(surface, title, (rect.x + 10, rect.y + 6), 14,
             hud.GOLD if near_base else (236, 170, 110), bold=True)
    mouse = pygame.mouse.get_pos()
    rows = []
    for i, (style, forms) in enumerate(style_rows(p)):
        r = pygame.Rect(rect.x + 6, rect.y + 28 + i * 46, rect.w - 12, 42)
        if near_base:
            pygame.draw.rect(surface, (64, 70, 90) if r.collidepoint(mouse) else (38, 42, 54),
                             r, border_radius=4)
            rows.append(r)
        hud.text(surface, f"{i + 1}. {style}", (r.x + 6, r.y + 3), 14, hud.TEXT, bold=True)
        x = r.x + 8
        for name, mname, mtype in forms:
            hud.text(surface, name + ":", (x, r.y + 22), 11, hud.DIM)
            w = hud.font(11).size(name + ": ")[0]
            hud.text(surface, mname, (x + w, r.y + 22), 11, type_color(mtype), bold=True)
            x += w + hud.font(11, True).size(mname)[0] + 12
    return rows


def draw_aim(surface, S, ts, ox, oy, nx, ny, dist, move, lane) -> bool:
    """Mirino delle mosse della linea. Ritorna False se la forma non è sua."""
    shape = move.shape
    if not shape.startswith("pika"):
        return False
    col = PSY if move.type == "Psychic" else (STEEL if move.type == "Steel" else ELEC)
    rng = move.range
    if shape in ("pikabolt", "pikabeam", "pikavolt", "pikasurf"):
        ex, ey = ox + nx * rng, oy + ny * rng
        lane(surface, S, ts, ox, oy, ex, ey, move.radius, col, cap=shape != "pikabeam")
        if shape == "pikabolt" and move.effects.get("homing"):
            d = min(dist, rng)
            pygame.draw.circle(surface, col, S(ox + nx * d, oy + ny * d),
                               int(float(move.effects["homing"]) * ts), 1)
        return True
    if shape == "pikadash":
        d = min(max(dist, rng * 0.6), rng)
        lane(surface, S, ts, ox, oy, ox + nx * d, oy + ny * d, move.radius, col, cap=True)
        return True
    if shape in ("pikawave", "pikathunder", "pikapsychic"):
        d = min(dist, rng)
        cx, cy = S(ox + nx * d, oy + ny * d)
        pygame.draw.circle(surface, (90, 90, 90), S(ox, oy), int(rng * ts), 1)
        pygame.draw.circle(surface, col, (cx, cy), int(move.radius * ts), 2)
        return True
    if shape == "pikatail":
        base = math.atan2(ny, nx)
        half = math.radians(move.angle)
        o = S(ox, oy)
        pts = [o] + [(o[0] + math.cos(base - half + 2 * half * i / 10) * rng * ts,
                      o[1] + math.sin(base - half + 2 * half * i / 10) * rng * ts)
                     for i in range(11)]
        pygame.draw.polygon(surface, col, pts, 1)
        return True
    if shape == "pikadischarge":
        pygame.draw.circle(surface, col, S(ox, oy), int(move.radius * ts), 2)
        return True
    if shape == "pikazap":
        d = min(dist, rng)
        cx, cy = S(ox + nx * d, oy + ny * d)
        pygame.draw.circle(surface, (90, 90, 90), S(ox, oy), int(rng * ts), 1)
        pygame.draw.line(surface, col, S(ox, oy), (cx, cy), 1)
        pygame.draw.circle(surface, col, (cx, cy), int(move.radius * ts), 1)
        return True
    return False
