"""Buff dei campi grandi (engine/jungle.py, CAMP_BUFFS): segni sul portatore e
sul bersaglio bruciato. Visibili a tutti, come in LoL: si vede chi ha il buff.

- Slowbro (ricariche piu' rapide): anello azzurro schiacciato ai piedi con tre
  gocce che ci girano attorno.
- Magmortar (attacchi base che bruciano): anello arancio ai piedi con braci
  che risalgono.
- Bruciato dal buff di Magmortar: fiammelle sul corpo.
Negli ultimi 10 s l'anello lampeggia. Anelli in cache (a frame solo blit);
gocce, braci e fiammelle sono pochi fill 2x2 ricavati dal tempo (niente stato).
Offline e online: i campi *_until passano da soli come timer (net/visual.py).
"""
import math

import pygame

WATER = (86, 168, 255)
WATER_HI = (210, 240, 255)
WATER_DK = (24, 60, 140)
FIRE = (255, 120, 40)
FIRE_HI = (255, 224, 120)
FIRE_DK = (150, 34, 14)

_ring_cache = {}
BLINK = 10.0   # s finali in cui l'anello lampeggia


def _ring(rx, col, hi):
    """Ellisse a 2 px con il lato alto-sinistro piu' chiaro (luce da in alto a sx)."""
    key = (rx, col)
    spr = _ring_cache.get(key)
    if spr is None:
        ry = max(2, rx // 2)
        spr = pygame.Surface((rx * 2 + 2, ry * 2 + 2), pygame.SRCALPHA)
        rect = pygame.Rect(1, 1, rx * 2, ry * 2)
        pygame.draw.ellipse(spr, (*col, 50), rect)
        pygame.draw.ellipse(spr, (0, 0, 0, 0), rect.inflate(-4, -4))
        pygame.draw.ellipse(spr, (*col, 210), rect, 2)
        pygame.draw.arc(spr, (*hi, 255), rect, math.radians(100), math.radians(200), 1)
        _ring_cache[key] = spr
    return spr


def _left(u, field, now) -> float:
    return getattr(u, field, -1.0) - now


def _shown(left, now) -> bool:
    return left > 0.0 and (left > BLINK or (now * 4.0) % 1.0 < 0.6)


def draw_unit_under(surface, u, gx, gy, now, ts):
    base = int(u.radius * ts) + 4
    rings = []
    if _shown(_left(u, "slowbro_buff_until", now), now):
        rings.append((WATER, WATER_HI))
    if _shown(_left(u, "magmortar_buff_until", now), now):
        rings.append((FIRE, FIRE_HI))
    for i, (col, hi) in enumerate(rings):   # con tutti e due: quello di fuoco fuori
        rx = base + 3 * i
        rx -= rx % 2
        spr = _ring(rx, col, hi)
        surface.blit(spr, (gx - spr.get_width() // 2, gy - spr.get_height() // 2))


def draw_unit_overlay(surface, u, gx, gy, now, ts):
    r = int(u.radius * ts)
    seed = (u.id * 37) % 97
    if _shown(_left(u, "slowbro_buff_until", now), now):
        rx, ry = r + 5, (r + 5) // 2
        for i in range(3):   # gocce che girano attorno ai piedi
            a = now * 2.4 + i * 2.094
            x = gx + int(math.cos(a) * rx)
            y = gy + int(math.sin(a) * ry) - 2
            surface.fill(WATER_DK, (x, y + 1, 3, 2))
            surface.fill(WATER, (x, y, 2, 2))
            surface.fill(WATER_HI, (x, y, 1, 1))
    if _shown(_left(u, "magmortar_buff_until", now), now):
        rise = ts * 1.1
        for i in range(5):   # braci che salgono dall'anello
            ph = (now * 0.8 + i / 5 + seed * 0.013) % 1.0
            dx = int(((i * 53 + seed * 7) % (2 * r + 1)) - r + math.sin(now * 3 + i) * 1.5)
            y = int(gy - ph * rise)
            sz = 2 if ph < 0.6 else 1
            surface.fill(FIRE_DK, (gx + dx + 1, y + 1, sz, sz))   # ombra in basso a destra
            surface.fill(FIRE_HI if ph < 0.4 else FIRE, (gx + dx, y, sz, sz))
    if getattr(u, "magma_burn_until", -1.0) > now:
        for i in range(4):   # fiammelle sul corpo che tremolano
            ph = (now * 3.0 + i * 0.25 + seed * 0.01) % 1.0
            dx = int(((i * 29 + seed * 5) % (2 * r - 1 if r > 1 else 1)) - r + 1)
            y = int(gy - r * 0.6 - ph * r * 1.2)
            h = 4 if ph < 0.5 else 3
            surface.fill(FIRE_DK, (gx + dx + 1, y + 1, 3, h))
            surface.fill(FIRE, (gx + dx, y, 3, h))
            surface.fill(FIRE_HI, (gx + dx + 1, y + h - 2, 1, 2))   # cuore giallo in basso
