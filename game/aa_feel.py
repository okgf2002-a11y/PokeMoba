"""Sensazione dell'attacco base: RITMO del ciclo e NUMERI del danno.

Solo grafica, guidata dagli eventi fx cosmetici del motore (stessi offline e
online, quindi stesso comportamento in entrambe le scene):
  {"eid", "aa": True, "wu", "cy", ...}   inizio del caricamento (ciclo "cy" s)
  {"eid", "aa_cancel": True}            caricamento annullato (ciclo non speso)
  {"kind": "miss", "src", ...}          fuga lontana: ciclo restituito
  {"kind": "aa_hit", "src", "hit", "dmg", "crit", "c"}   colpo a segno

- AARhythm: quanto manca al PROSSIMO attacco del proprio Pokémon. Il renderer
  lo mostra come una riga di 1 px che si riempie sul bordo inferiore della
  barra della vita (poco vistosa) e brilla un attimo quando si può riattaccare.
- DmgNumbers: "N" in pixel art (cifre 3x5 di death_fx) sopra il bersaglio dei
  PROPRI colpi; i critici più grandi e arancioni. Salgono e svaniscono.
Nessuna Surface nuova a frame: sprite in cache e un blit per numero.
"""
from __future__ import annotations

import pygame

from .death_fx import _GLYPHS

READY_T = 0.16        # s: bagliore della barretta quando l'attacco è pronto
NUM_T = 0.7           # s: vita di un numero
NUM_RISE = 11         # px (bassa risoluzione) di salita
NUM_HEAD = 1.05       # tile sopra il punto a terra
MAX_NUMS = 24
_JITTER = (0, -5, 5, -2, 3)   # px: numeri ravvicinati non si sovrappongono

NUM_COL = (255, 238, 214)
NUM_DK = (196, 170, 140)
CRIT_COL = (255, 172, 58)
CRIT_DK = (200, 96, 20)
OUTLINE = (28, 18, 12)

_num_cache: dict = {}


def number_sprite(n: int, crit: bool) -> pygame.Surface:
    """Cifre 3x5 a risoluzione nativa, contorno scuro a 8 vicini; critico x2."""
    key = (n, crit)
    s = _num_cache.get(key)
    if s is not None:
        return s
    if len(_num_cache) > 400:
        _num_cache.clear()
    hi, dk = (CRIT_COL, CRIT_DK) if crit else (NUM_COL, NUM_DK)
    pts: dict = {}
    x0 = 0
    for ch in str(max(0, n)):
        g = _GLYPHS.get(ch)
        if g is None:
            continue
        for y, row in enumerate(g):
            for x, c in enumerate(row):
                if c == "#":
                    pts[(x0 + x, y)] = dk if y == 4 else hi   # luce dall'alto
        x0 += 4
    w, h = max(1, x0 - 1), 5
    s = pygame.Surface((w + 2, h + 2), pygame.SRCALPHA)
    for (x, y) in pts:
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                s.set_at((x + 1 + dx, y + 1 + dy), (*OUTLINE, 255))
    for (x, y), col in pts.items():
        s.set_at((x + 1, y + 1), (*col, 255))
    if crit:
        s = pygame.transform.scale(s, (s.get_width() * 2, s.get_height() * 2))
    _num_cache[key] = s
    return s


class AARhythm:
    """Ciclo dell'attacco base del PROPRIO Pokémon, dagli eventi."""

    def __init__(self):
        self.t = 0.0
        self.cy = 0.0
        self.active = False
        self.ready_t = 0.0

    def on_events(self, events, me) -> None:
        if me is None:
            return
        for e in events:
            if e.get("eid") == me:
                if e.get("aa") and e.get("cy") is not None:
                    self.t, self.cy, self.active = 0.0, max(0.05, float(e["cy"])), True
                    self.ready_t = 0.0
                elif e.get("aa_cancel"):
                    self.active = False   # il ciclo non si è consumato: niente bagliore
            elif e.get("kind") == "miss" and e.get("src") == me:
                self.active, self.ready_t = False, READY_T   # ciclo restituito: pronto

    def update(self, dt: float) -> None:
        if self.active:
            self.t += dt
            if self.t >= self.cy:
                self.active, self.ready_t = False, READY_T
        elif self.ready_t > 0.0:
            self.ready_t = max(0.0, self.ready_t - dt)

    def meter(self):
        """(riempimento 0..1, bagliore 0..1) o None se non c'è niente da mostrare."""
        if self.active:
            return min(1.0, self.t / self.cy), 0.0
        if self.ready_t > 0.0:
            return 1.0, self.ready_t / READY_T
        return None


class DmgNumbers:
    """Numeri del danno dei propri attacchi base."""

    def __init__(self):
        self.nums: list[list] = []   # [tgt, x, y, eta, n, crit, jitter]
        self._k = 0

    def add(self, e) -> None:
        n = int(e.get("dmg") or 0)
        c = e.get("c")
        if n <= 0 or not c:
            return
        if len(self.nums) >= MAX_NUMS:
            self.nums.pop(0)
        self._k = (self._k + 1) % len(_JITTER)
        self.nums.append([e.get("hit"), float(c[0]), float(c[1]), 0.0, n,
                          bool(e.get("crit")), _JITTER[self._k]])

    def update(self, dt: float) -> None:
        if self.nums:
            for m in self.nums:
                m[3] += dt
            self.nums = [m for m in self.nums if m[3] < NUM_T]

    def draw(self, surface, camera, ts: int, pos_of=None) -> None:
        for m in self.nums:
            tgt, x, y, t, n, crit, jit = m
            if pos_of is not None and tgt is not None and t < 0.25:
                p = pos_of(tgt)   # segue il bersaglio solo all'inizio, poi resta lì
                if p is not None:
                    m[1], m[2] = x, y = p
            sx, sy = camera.world_to_screen(x * ts, (y - NUM_HEAD) * ts)
            k = t / NUM_T
            rise = int(NUM_RISE * (1.0 - (1.0 - k) ** 3))   # ease-out
            spr = number_sprite(n, crit)
            if k < 0.07 and not crit:          # "pop" d'ingresso: un fotogramma x2
                spr = pygame.transform.scale(spr, (spr.get_width() * 2, spr.get_height() * 2))
            if k > 0.6:
                spr = spr.copy()
                spr.set_alpha(int(255 * (1.0 - (k - 0.6) / 0.4)))
            surface.blit(spr, (sx + jit - spr.get_width() // 2, sy - rise - spr.get_height()))
