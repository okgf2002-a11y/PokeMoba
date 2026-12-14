"""Predizione VISIVA del caricamento del proprio attacco base (solo online).

Online il caricamento parte quando arriva l'evento dell'host: un ping dopo il
clic (~120 ms con 120 ms di ping), e il ritmo non si prende. Qui il client
avvia SUBITO animazione e suono quando il clic su un nemico può davvero far
partire un attacco (a portata, ciclo finito); l'evento dell'host poi CONFERMA
la previsione invece di riavviarla. Senza conferma entro ping + margine
(bersaglio fuori portata, stordimento, ciclo non finito sull'host)
l'animazione si annulla.

Nessuna logica di gioco: danno, colpo e ciclo restano dell'host. La previsione
allunga il caricamento visivo di circa un ping, così il fotogramma del colpo
cade quando arriva il rilascio vero (game/aa_sync tiene la posa se serve).
Puro: nessun pygame.
"""
from __future__ import annotations

LEAD_EXTRA = 0.03      # s: attesa del tick dell'host (gli snapshot partono subito dopo) + un frame
CONFIRM_SLACK = 0.15   # s oltre il ping prima di dare la previsione per sbagliata
REACH_MARGIN = 0.1     # tile: sul bordo della portata non si prevede


class AAPredict:
    def __init__(self):
        self.t = 0.0
        self.last = None        # (wu, cy, melee) dell'ultimo caricamento confermato
        self.pending = None     # (target, scadenza)
        self.predicted = 0      # statistiche (debug / misure)
        self.confirmed = 0
        self.cancelled = 0

    def try_start(self, target_id, dist, reach, ready, rtt):
        """Clic su un nemico: (wu, cy, melee) da passare all'animatore se la
        previsione parte, altrimenti None."""
        if self.last is None or self.pending is not None or not ready:
            return None
        if dist > reach - REACH_MARGIN:
            return None
        rtt = max(0.0, min(0.5, rtt or 0.0))
        lead = rtt + LEAD_EXTRA
        self.pending = (target_id, self.t + rtt + LEAD_EXTRA + CONFIRM_SLACK)
        self.predicted += 1
        wu, cy, melee = self.last
        return wu + lead, cy + lead, melee

    def on_command(self, kind_is_attack: bool, target_id=None) -> bool:
        """Nuovo comando. True se la previsione in corso va annullata (ordine
        diverso: l'host non farà quell'attacco)."""
        if self.pending is None:
            return False
        if kind_is_attack and target_id == self.pending[0]:
            return False                  # clic ripetuto sullo stesso bersaglio
        self.pending = None
        self.cancelled += 1
        return True

    def on_events(self, events, me) -> None:
        """Eventi dall'host: il caricamento del proprio Pokémon conferma la
        previsione (marcato "pred": niente seconda animazione né suono)."""
        if me is None:
            return
        for e in events:
            if e.get("eid") == me and e.get("aa") and e.get("wu") is not None:
                self.last = (float(e["wu"]), float(e.get("cy", 1.0)),
                             bool(e.get("melee", True)))
                if self.pending is not None:
                    self.pending = None
                    self.confirmed += 1
                    e["pred"] = True

    def update(self, dt: float) -> bool:
        """True se la previsione è scaduta senza conferma (annullare l'animazione)."""
        self.t += dt
        if self.pending is not None and self.t > self.pending[1]:
            self.pending = None
            self.cancelled += 1
            return True
        return False
