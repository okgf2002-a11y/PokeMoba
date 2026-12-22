"""DRAFT della partita online: chi sceglie il Pokémon, in che ordine.

Solo logica pura (niente rete, niente pygame): la usa l'host (net/host.py) e la
testano i test. In giocatore singolo non c'è draft: il Pokémon si sceglie prima
(game/scenes/char_select_scene.py).

ORDINE
- 3v3: uno a testa, comincia il primo BLU      B1 R1 B2 R2 B3 R3
- 5v5: stile LoL, uno-due-due-due-due-uno     B1 R1 R2 B2 B3 R3 R4 B4 B5 R5
In ogni squadra le posizioni 1..k vanno ai k giocatori umani (in ordine di
slot), le altre ai BOT: i turni dei bot si saltano e, quando tutti gli umani
hanno scelto, i bot prendono TUTTI INSIEME un Pokémon a caso, fra quelli rimasti
adatti al loro RUOLO (net/roles.py: i bot occupano i posti lasciati dagli umani).
Un Pokémon si può prendere una volta sola in tutta la partita.
"""
from __future__ import annotations

import random

from .roles import fill_team, pick_seat

PICK_TIME = 30.0          # s per scegliere; scaduto si prende l'anteprima o uno a caso
DONE_TIME = 3.0           # s in cui si mostra il draft completo prima di caricare

ORDERS = {
    3: [0, 1, 0, 1, 0, 1],
    5: [0, 1, 1, 0, 0, 1, 1, 0, 0, 1],
}


def pick_order(team_size: int) -> list:
    """[(squadra, posizione nella squadra)] nell'ordine di scelta."""
    teams = ORDERS.get(team_size) or [k % 2 for k in range(2 * team_size)]
    seen = [0, 0]
    out = []
    for t in teams:
        out.append((t, seen[t]))
        seen[t] += 1
    return out


class Draft:
    """entries: una per posizione, nell'ordine di scelta:
    {"team", "pos", "slot" (indice slot dell'umano o None = bot), "poke" (o None), "role"}."""

    def __init__(self, team_size, humans, roster_size, now=0.0, rng=None, roles=None,
                 suited=None):
        """humans: {squadra: [indici di slot in ordine]}; roles: {slot: ruolo} scelti in
        lobby (chi manca prende il primo libero); suited: {ruolo: indici adatti}."""
        self.roster_size = roster_size
        self.rng = rng or random.Random()
        self.suited = suited or {}
        roles = dict(roles or {})
        for team in (0, 1):
            for slot in humans.get(team, []):
                if slot not in roles:
                    others = [(team, roles[s]) for s in humans[team] if s in roles]
                    roles[slot] = pick_seat(team_size, others, team)[1]
        mine = {t: [roles[s] for s in humans.get(t, [])] for t in (0, 1)}
        bots = {t: fill_team(team_size, mine[t], mine[1 - t]) for t in (0, 1)}
        self.entries = []
        for team, pos in pick_order(team_size):
            slots = humans.get(team, [])
            slot = slots[pos] if pos < len(slots) else None
            self.entries.append({"team": team, "pos": pos, "slot": slot, "poke": None,
                                 "role": roles[slot] if slot is not None
                                 else bots[team][pos - len(slots)]})
        self.turn = None          # indice in entries di chi sceglie ora (None = umani finiti)
        self.hover = None         # anteprima di chi sceglie
        self.deadline = 0.0
        self.done = False
        self._next(now)

    # --- stato -------------------------------------------------------------------
    def taken(self) -> set:
        return {e["poke"] for e in self.entries if e["poke"] is not None}

    def free(self) -> list:
        t = self.taken()
        return [i for i in range(self.roster_size) if i not in t]

    def current_slot(self):
        return None if self.turn is None else self.entries[self.turn]["slot"]

    def time_left(self, now) -> float:
        return max(0.0, self.deadline - now) if self.turn is not None else 0.0

    # --- azioni ------------------------------------------------------------------
    def hover_pick(self, slot, poke) -> bool:
        if slot is None or slot != self.current_slot() or poke not in self.free():
            return False
        self.hover = poke
        return True

    def lock(self, slot, poke, now) -> bool:
        if not self.hover_pick(slot, poke):
            return False
        self.entries[self.turn]["poke"] = poke
        self._next(now)
        return True

    def tick(self, now) -> bool:
        """Tempo scaduto: si prende l'anteprima (se libera) o uno a caso. True se cambia."""
        if self.turn is None or now < self.deadline:
            return False
        e = self.entries[self.turn]
        e["poke"] = (self.hover if self.hover in self.free()
                     else self.rng.choice(self._fitting(e) or self.free()))
        self._next(now)
        return True

    def drop_slot(self, slot, now) -> bool:
        """Il giocatore dello slot se n'è andato: la sua posizione diventa un bot
        (tiene il Pokémon se l'aveva già scelto). True se cambia."""
        changed = False
        for k, e in enumerate(self.entries):
            if e["slot"] == slot:
                e["slot"] = None
                changed = True
                if k == self.turn:
                    self._next(now)
        return changed

    def _fitting(self, e) -> list:
        """Pokémon liberi adatti al ruolo della posizione `e`."""
        ok = self.suited.get(e["role"], ())
        return [i for i in self.free() if i in ok]

    def _next(self, now) -> None:
        self.hover = None
        for k, e in enumerate(self.entries):
            if e["slot"] is not None and e["poke"] is None:
                self.turn = k
                self.deadline = now + PICK_TIME
                return
        self.turn = None
        # Umani finiti: i bot prendono tutti insieme un Pokémon adatto al loro ruolo.
        # Sceglie prima chi ha meno alternative, se no un altro gliele porta via.
        todo = [e for e in self.entries if e["poke"] is None]
        while todo:
            e = min(todo, key=lambda x: len(self._fitting(x)))
            todo.remove(e)
            pool = self._fitting(e) or self.free() or range(self.roster_size)
            e["poke"] = self.rng.choice(pool)
        self.done = True
