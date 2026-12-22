"""Predizione VISIVA del lancio delle proprie mosse Q/W/E/R (solo online).

Online la posa di lancio e il suono arrivavano con l'evento dell'host, un ping
dopo il tasto. Qui partono SUBITO quando la mossa può davvero partire (pronta,
nessun controllo subito); l'evento dell'host poi la CONFERMA invece di riavviarla.
Senza conferma entro ping + margine la posa si annulla.

Nessuna logica di gioco: danno, proiettili, ricarica ed effetti restano
dell'host e si vedono quando arrivano. Le mosse che senza bersaglio non partono
(NEEDS_TARGET) non si prevedono: il client non sa se l'host troverà il bersaglio.
Puro: nessun pygame.
"""
from __future__ import annotations

LEAD_EXTRA = 0.03      # s: attesa del tick dell'host + un frame
CONFIRM_SLACK = 0.15   # s oltre il ping prima di dare la previsione per sbagliata
# Forme con un "precheck" nel motore che può rifiutare il lancio (engine/*.py).
NEEDS_TARGET = frozenset({
    "nightshade", "grudgeblade", "swift", "florsolar", "incingrab", "incinropes", "magfield",
    "octigrab", "beatup", "cliffambush", "painsplit", "spiritcall", "pikazap",
    "chimedash", "chimewish", "kommochallenge", "kommoarena", "kommorush",
    "flygondig", "flygonwing",
    "cincslap", "cincseed", "cinctickle", "cincdash", "glimswap", "toxshelter", "dozospit",
    "volcdash", "volcleech", "volcleap",
    "mawtears", "mawclamp", "mawjaw", "mawhead", "mawhelp", "dragdarts",
    "explq", "explw", "explboom",   # Senza Voce
    "primbubble", "primsong", "primsolo", "primgrand"})   # Canto in corso, bersaglio
# Stati che nel motore impediscono il lancio (Match._update_casts / _cast).
BLOCKERS = ("stun_until", "sleep_until", "frozen_until", "airborne_until", "fear_until",
            "memento_until", "puddle_until", "charm_until", "taunt_until", "silence_until",
            "channel_until")
# Suoni di PARTENZA: si possono anticipare. Gli impatti (boom, colpi) no.
LAUNCH_SOUNDS = frozenset({"shoot", "swing", "dash", "beam", "buff", "cast"})


def can_cast(unit, now: float) -> bool:
    """Il Pokémon, per quanto ne sa il client, può lanciare adesso?"""
    return (getattr(unit, "alive", True) and not getattr(unit, "submerged", False)
            and all(getattr(unit, name, -1.0) <= now for name in BLOCKERS))


class CastPredict:
    def __init__(self):
        self.t = 0.0
        self.pending: dict = {}     # id mossa -> scadenza
        self._quiet: dict = {}      # id mossa -> fino a quando non si riprevede
        self._mute: dict = {}       # id mossa -> suono già suonato, da togliere alla conferma
        self._sound: dict = {}      # id mossa -> suono di partenza imparato (None = nessuno)
        self.predicted = 0          # statistiche (debug / misure)
        self.confirmed = 0
        self.cancelled = 0

    def try_start(self, move_id: str, shape: str, rtt):
        """(True, suono o None) se posa e suono partono adesso, altrimenti None."""
        if not move_id or shape in NEEDS_TARGET or self.t < self._quiet.get(move_id, -1.0):
            return None
        wait = max(0.0, min(0.5, rtt or 0.0)) + LEAD_EXTRA + CONFIRM_SLACK
        self.pending[move_id] = self.t + wait
        # Tasto ripetuto prima che la ricarica arrivi dall'host: una volta basta.
        self._quiet[move_id] = self.t + wait
        self.predicted += 1
        snd = self._sound.get(move_id)
        if snd is not None:
            self._mute[move_id] = snd
        return True, snd

    def on_events(self, events, me, sound_of) -> None:
        """Eventi dell'host: conferma la posa ("pred") e il suono ("snd_pred") già
        partiti, e impara il suono di partenza di ogni mossa. sound_of(evento) ->
        nome del suono o None."""
        if me is None:
            return
        for e in events:
            mv = e.get("move")
            if not mv:
                continue
            if e.get("eid") == me and "anim" in e:
                if self.pending.pop(mv, None) is not None:
                    self.confirmed += 1
                    e["pred"] = True
            elif e.get("src") == me and e.get("kind"):
                snd = sound_of(e)
                if snd is None:
                    continue
                if mv not in self._sound:
                    self._sound[mv] = snd if snd in LAUNCH_SOUNDS else None
                if self._mute.get(mv) == snd:
                    del self._mute[mv]
                    e["snd_pred"] = True

    def update(self, dt: float) -> list:
        """Mosse previste e mai confermate: la loro posa va annullata."""
        self.t += dt
        late = [m for m, end in self.pending.items() if self.t > end]
        for m in late:
            del self.pending[m]
            self._mute.pop(m, None)
            self.cancelled += 1
        return late
