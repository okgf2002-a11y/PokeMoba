"""Simulazione a tick fisso: applica i comandi e avanza il World.

Questo è l'oggetto che, in Fase 5, girerà identico sul server. In Fase 1 lo
usa direttamente il client.
"""
from __future__ import annotations

from engine import rng as engine_rng
from engine.pathfinding import plan_move
from engine.primarina import fly_dest
from engine.vec import Vec2
from engine.world import World

import config
from engine import evolution, skills

from .commands import (AttackCommand, AttackMoveCommand, AutoBuyCommand, BuyItemCommand,
                       ChooseUpgradeCommand, Command, CastMoveCommand, MoveCommand,
                       RankMoveCommand, RecallCommand, SellItemCommand, SmiteCommand, StopCommand,
                       SurrenderVoteCommand,
                       TrinketCommand, UseItemCommand, VisionCommand)

_DEAD_OK = (BuyItemCommand, SellItemCommand, AutoBuyCommand)


class Simulation:
    def __init__(self, world: World, tick_dt: float, match=None):
        self.world = world
        self.tick_dt = tick_dt
        self.match = match          # engine.match.Match, opzionale (None = demo libera)
        self.tick_count = 0
        self._pending: list[Command] = []
        self.rng = None             # random.Random della partita (None = globale)
        self.record = None          # f(tick, comandi): registro del replay

    def queue_command(self, cmd: Command) -> None:
        """Accoda un comando da applicare all'inizio del prossimo tick."""
        self._pending.append(cmd)

    def step(self) -> None:
        """Esegue un singolo tick di simulazione."""
        if self.record is not None and self._pending:
            self.record(self.tick_count, self._pending)
        with engine_rng.use(self.rng):
            self._step()

    def _step(self) -> None:
        for cmd in self._pending:
            self._apply(cmd)
        self._pending.clear()
        if self.match is not None:
            # Il Match applica le regole e, al suo interno, avanza il movimento.
            self.match.update(self.tick_dt, self.tick_count)
        else:
            self.world.tick(self.tick_dt)
        self.tick_count += 1

    # --- applicazione comandi ------------------------------------------------
    def _apply(self, cmd: Command) -> None:
        unit = self.world.get(cmd.entity_id)
        if unit is None:
            return
        # Da KO si può solo fare acquisti (negozio e auto-acquisto).
        if not getattr(unit, "alive", True) and not isinstance(cmd, _DEAD_OK):
            return
        if isinstance(cmd, MoveCommand):
            self._drop_lock(unit)
            self._set_order(unit, "move", point=Vec2(cmd.x, cmd.y))
            self._apply_move(unit, cmd.x, cmd.y)
        elif isinstance(cmd, AttackCommand):
            # Attacca un bersaglio: il movimento (inseguimento) lo guida il Match.
            self._set_order(unit, "attack", target_id=cmd.target_id)
            unit.stop()
        elif isinstance(cmd, AttackMoveCommand):
            self._set_order(unit, "attackmove", point=Vec2(cmd.x, cmd.y))
            if hasattr(unit, "champs_only"):
                unit.champs_only = bool(getattr(cmd, "champs_only", False))
                unit.target_id = None   # nuovo attacco-movimento: si sceglie da capo
            self._aim_attackmove(unit, cmd.x, cmd.y)
        elif isinstance(cmd, CastMoveCommand):
            # Il lancio vero lo esegue il Match al prossimo tick (autoritativo).
            if hasattr(unit, "pending_cast"):
                unit.pending_cast = (cmd.slot, cmd.x, cmd.y)
                unit.cast_hold = max(0.0, min(2.0, float(getattr(cmd, "hold", 0.0))))
        elif isinstance(cmd, RankMoveCommand):
            if hasattr(unit, "moveset"):
                skills.rank_up(unit, cmd.slot)
        elif isinstance(cmd, ChooseUpgradeCommand):
            # La scelta del potenziamento si fa solo in base.
            if (hasattr(unit, "moveset") and getattr(unit, "spawn_pos", None) is not None
                    and unit.pos.dist(unit.spawn_pos) <= config.SHOP_RANGE):
                evolution.apply_choice(unit, cmd.slot, cmd.index)
        elif isinstance(cmd, BuyItemCommand):
            if self.match is not None:
                self.match.shop_buy(unit, cmd.item_id)
        elif isinstance(cmd, SellItemCommand):
            if self.match is not None:
                self.match.shop_sell(unit, cmd.slot)
        elif isinstance(cmd, AutoBuyCommand):
            if self.match is not None:
                self.match.set_auto_buy(unit, cmd.on)
        elif isinstance(cmd, UseItemCommand):
            if self.match is not None:
                self.match.use_item(unit, cmd.slot, cmd.x, cmd.y)
        elif isinstance(cmd, RecallCommand):
            # Avvia o annulla il richiamo verso la base.
            if self.match is not None and hasattr(unit, "recalling"):
                if unit.recalling:
                    unit.recalling = False
                else:
                    unit.recalling = True
                    unit.recall_start = self.match.time
                    unit.recall_until = self.match.time + config.RECALL_TIME
                    unit.order = "stop"
                    unit.stop()
        elif isinstance(cmd, SmiteCommand):
            if self.match is not None:
                self.match.use_smite(unit)
        elif isinstance(cmd, VisionCommand):
            if self.match is not None:
                self.match.use_vision(unit, cmd.x, cmd.y)
        elif isinstance(cmd, TrinketCommand):
            if self.match is not None:
                self.match.set_trinket(unit, cmd.kind)
        elif isinstance(cmd, SurrenderVoteCommand):
            if self.match is not None:
                self.match.surrender_vote(unit, cmd.yes)
        elif isinstance(cmd, StopCommand):
            self._set_order(unit, "stop")
            unit.stop()

    def _drop_lock(self, unit) -> None:
        """Ordine di movimento: il bersaglio agganciato si molla davvero. Da fermo
        non verra' reinseguito per un po' (solo attaccato se entra a portata)."""
        if self.match is None or not hasattr(unit, "order"):
            return
        tid = unit.order_target_id if unit.order == "attack" else unit.target_id
        if tid is not None:
            self.match.skip_chase(unit, tid)

    @staticmethod
    def _set_order(unit, order: str, target_id=None, point=None) -> None:
        # Solo i Pokémon hanno il concetto di "ordine"; per gli altri è innocuo.
        if hasattr(unit, "order"):
            unit.order = order
            unit.order_target_id = target_id
            unit.order_point = point
            unit.idle_anchor = None     # nuovo ordine: nuova ancora d'inseguimento
            unit.champs_only = False
            if hasattr(unit, "move_dest"):
                unit.move_dest = None   # lo imposta _apply_move per gli ordini di movimento

    def _aim_attackmove(self, unit, tx: float, ty: float) -> None:
        """Dove cammina un attacco-movimento: stessa destinazione di un movimento
        (clic su un muro -> tile raggiungibile vicino), come nella predizione
        online. order_point resta il punto cliccato, per scegliere il bersaglio."""
        if self.match is not None:
            self.match.forget_path(unit)    # il percorso era dell'ordine precedente
        if hasattr(unit, "move_dest"):
            pts = self._plan(unit, tx, ty)
            if pts:
                unit.move_dest = Vec2(*pts[-1])

    def _plan(self, unit, tx: float, ty: float) -> list:
        """Percorso a piedi, o in linea retta in Bolla di Scena (linea Popplio)."""
        pos = (unit.pos.x, unit.pos.y)
        if self.match is not None and getattr(unit, "prim_stage_until", -1.0) > self.match.time:
            dest = fly_dest(self.world.grid, pos, (tx, ty))
            return [dest] if dest else []
        return plan_move(self.world.grid, pos, (tx, ty))

    def _apply_move(self, unit, tx: float, ty: float) -> None:
        if not getattr(unit, "alive", True):
            return
        # Punto esatto del clic (anche nel proprio tile); clic su un muro o in
        # una zona irraggiungibile -> tile raggiungibile piu' vicino al clic.
        pts = self._plan(unit, tx, ty)
        if not pts:
            return
        unit.set_path([Vec2(px, py) for (px, py) in pts])
        if hasattr(unit, "move_dest"):
            # Destinazione ricordata: dopo un CC o un richiamo l'ordine riprende.
            unit.move_dest = Vec2(*pts[-1])
