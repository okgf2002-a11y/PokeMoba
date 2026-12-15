"""Geometria delle mosse: il CORPO del bersaglio (cerchio) tocca la forma?

Regola unica per tutte le forme: conta il bordo del corpo, mai solo il centro,
così chi tocca l'anteprima disegnata viene colpito e chi ne resta fuori no.
Solo numeri: nessuna regola di gioco (squadre, immunità) sta qui.
"""
from __future__ import annotations

import math

from .vec import Vec2


def in_cone(pos, body: float, origin, dirv, rng: float, half: float) -> bool:
    """Cerchio (pos, body) contro il cono con vertice `origin`, semiapertura
    `half` in radianti e lungo `rng`. Da fuori l'angolo si misura la distanza dal
    lato più vicino: un corpo grosso sporge dentro anche col centro fuori."""
    rx, ry = pos.x - origin.x, pos.y - origin.y
    d = math.hypot(rx, ry)
    if d > rng + body:
        return False
    if d < 1e-6:
        return True
    along = rx * dirv.x + ry * dirv.y
    if math.acos(max(-1.0, min(1.0, along / d))) <= half:
        return True
    # Per simmetria si lavora nel semipiano del bersaglio (across >= 0).
    across = abs(rx * -dirv.y + ry * dirv.x)
    ex, ey = math.cos(half), math.sin(half)
    t = max(0.0, min(rng, along * ex + across * ey))
    return math.hypot(along - ex * t, across - ey * t) <= body


def line_hit(pos, body: float, origin, dirv, rng: float, radius: float):
    """Cerchio contro la corsia dritta lunga `rng` e larga 2*radius (estremi
    squadrati, come l'anteprima). Distanza del centro lungo la corsia, o None.
    Chi ha il centro dietro a chi lancia non viene mai preso."""
    rx, ry = pos.x - origin.x, pos.y - origin.y
    along = rx * dirv.x + ry * dirv.y
    if along < 0.0:
        return None
    over = max(0.0, along - rng)
    side = max(0.0, abs(rx * -dirv.y + ry * dirv.x) - radius)
    return along if over * over + side * side <= body * body else None


def line_clear(grid, pos, body: float, origin, dirv) -> bool:
    """Il colpo arriva al corpo senza muri in mezzo? Basta che sia libero il centro
    oppure il punto del corpo più vicino alla linea di tiro: chi sporge da un
    angolo si può colpire mirando alla parte che sporge."""
    if grid.line_of_sight(origin.x, origin.y, pos.x, pos.y):
        return True
    across = (pos.x - origin.x) * -dirv.y + (pos.y - origin.y) * dirv.x
    k = max(-body, min(body, across)) * 0.95      # appena dentro il bordo
    return grid.line_of_sight(origin.x, origin.y, pos.x + dirv.y * k, pos.y - dirv.x * k)


def first_contact(pos, reach: float, start, dirv, length: float):
    """Un cerchio che avanza da `start` per `length`: distanza percorsa quando
    tocca `pos` (reach = somma dei raggi), o None se non lo tocca."""
    rx, ry = pos.x - start.x, pos.y - start.y
    if rx * rx + ry * ry <= reach * reach:
        return 0.0
    along = rx * dirv.x + ry * dirv.y
    across = rx * -dirv.y + ry * dirv.x
    if along <= 0.0 or abs(across) > reach:
        return None
    t = along - math.sqrt(reach * reach - across * across)
    return t if t <= length else None


def free_length(grid, start, dirv, length: float) -> float:
    """Quanto può avanzare un proiettile prima di entrare in un muro (<= length)."""
    if grid.is_walkable_point(start.x + dirv.x * length, start.y + dirv.y * length):
        return length
    lo, hi = 0.0, length
    for _ in range(5):                            # passo di 0,4 tile: errore ~0,01
        mid = (lo + hi) / 2
        p = Vec2(start.x + dirv.x * mid, start.y + dirv.y * mid)
        if grid.is_walkable_point(p.x, p.y):
            lo = mid
        else:
            hi = mid
    return lo
