"""Interpolazione delle ALTRE entità con un buffer ADATTIVO.

Gli snapshot arrivano a 30 Hz (uno per tick) e a volte se ne perde uno. Se
disegnassimo l'ultima posizione ricevuta le unità avanzerebbero a scatti.
Invece si disegna il mondo com'era poco fa: in quel momento abbiamo quasi
sempre due campioni che lo racchiudono, e si interpola linearmente fra i due.

QUANTO "POCO FA" (RenderClock)
Prima erano 100 ms fissi: troppi con un ping basso, troppo pochi con uno alto
(gli snapshot arrivavano già scaduti e si estrapolava sempre). Ora si misura
come arrivano davvero gli snapshot: `arrivo locale - tempo del tick`, ultimi
~2 s. Il ritardo è il 90° percentile di quella misura più MEZZO intervallo fra
snapshot: con meno si comincia a estrapolare e si vedono scatti alle curve.
La misura contiene già il viaggio di sola andata e l'irregolarità della rete,
e non dipende dalla stima dell'orologio dell'host (ping).
"""
from __future__ import annotations

import bisect
import collections

LAG_WINDOW = 60            # snapshot osservati (~2 s)
LAG_QUANTILE = 0.90
LAG_UP = 0.20              # s di ritardo in più al secondo (rete che peggiora)
LAG_DOWN = 0.05            # s in meno al secondo: accelerazione del 5%, non si vede
LAG_JUMP = 0.40            # oltre (host bloccato, rientro) si riallinea di colpo
MAX_EXTRAPOLATE = 0.10     # oltre l'ultimo campione si prosegue al massimo così
TELEPORT_DIST = 3.0        # salto più lungo (tile) = teletrasporto: niente scivolata


class RenderClock:
    """Quale istante dell'host disegnare adesso (vedi sopra)."""

    def __init__(self, interval: float):
        self.margin = interval / 2
        self._lags = collections.deque(maxlen=LAG_WINDOW)
        self._last_now = None       # arrivo dell'ultimo snapshot
        self._last_t = None         # ultima chiamata a render_time
        self._lag = None            # orologio locale - istante disegnato

    def on_snapshot(self, tick_t: float, now: float) -> None:
        # Più snapshot letti nello stesso frame (gioco bloccato un attimo): conta
        # solo il più nuovo, gli altri farebbero sembrare lenta la rete.
        if self._lags and now == self._last_now:
            self._lags.pop()
        # Host bloccato per un po' (o client): i tempi di prima non valgono più.
        elif self._lags and abs(now - tick_t - self._lags[-1]) > LAG_JUMP:
            self._lags.clear()
        self._lags.append(now - tick_t)
        self._last_now = now

    def render_time(self, now: float):
        """Tempo della partita da disegnare, o None prima del primo snapshot."""
        if not self._lags:
            return None
        ls = sorted(self._lags)
        want = ls[min(len(ls) - 1, int(len(ls) * LAG_QUANTILE))] + self.margin
        dt = 0.0 if self._last_t is None else max(0.0, now - self._last_t)
        self._last_t = now
        if self._lag is None or abs(want - self._lag) > LAG_JUMP:
            self._lag = want
        else:
            self._lag += max(-LAG_DOWN * dt, min(LAG_UP * dt, want - self._lag))
        return now - self._lag

    @property
    def buffered(self):
        """Secondi di buffer oltre lo snapshot arrivato più in fretta (HUD F3):
        sommando metà ping si ha il ritardo totale rispetto all'host."""
        return None if self._lag is None else self._lag - min(self._lags)


class InterpBuffer:
    def __init__(self, keep: int = 24):
        self.keep = keep
        self._t: dict = {}       # id -> deque dei tempi
        self._p: dict = {}       # id -> deque di (x, y)

    def push(self, eid: int, t: float, x: float, y: float) -> None:
        ts = self._t.get(eid)
        if ts is None:
            ts = self._t[eid] = collections.deque(maxlen=self.keep)
            self._p[eid] = collections.deque(maxlen=self.keep)
        if ts and t <= ts[-1]:
            return
        ts.append(t)
        self._p[eid].append((x, y))

    def forget(self, keep_ids) -> None:
        for eid in [e for e in self._t if e not in keep_ids]:
            del self._t[eid]
            del self._p[eid]

    def sample(self, eid: int, render_t: float):
        ts = self._t.get(eid)
        if not ts:
            return None
        ps = self._p[eid]
        if render_t <= ts[0] or len(ts) == 1:
            return ps[0] if render_t <= ts[0] else ps[-1]
        if render_t >= ts[-1]:
            # Estrapolazione breve (pacchetto in ritardo), poi ci si ferma.
            (t0, (x0, y0)), (t1, (x1, y1)) = (ts[-2], ps[-2]), (ts[-1], ps[-1])
            if t1 - t0 <= 1e-6 or abs(x1 - x0) + abs(y1 - y0) > TELEPORT_DIST:
                return x1, y1
            a = min(render_t - t1, MAX_EXTRAPOLATE) / (t1 - t0)
            return x1 + (x1 - x0) * a, y1 + (y1 - y0) * a
        i = bisect.bisect_right(ts, render_t)
        t0, t1 = ts[i - 1], ts[i]
        (x0, y0), (x1, y1) = ps[i - 1], ps[i]
        if abs(x1 - x0) + abs(y1 - y0) > TELEPORT_DIST:
            return x0, y0
        a = (render_t - t0) / (t1 - t0)
        return x0 + (x1 - x0) * a, y0 + (y1 - y0) * a
