"""Lumi, Spettrosonda e Lume Rivelatore (mixin del Match). Puro: nessun pygame.

SLOT VISIONE (tasto V): ogni Pokemon ci tiene uno strumento, si cambia gratis in
base. La Chiave Regi, finche' la si porta, prende il suo posto.

  LUME (predefinito)   piazza un lume entro 5 tile (anche oltre un muro). Vede
                       in un raggio di 7 tile, dura 2 minuti, dopo 1 s diventa
                       INVISIBILE ai nemici, si rompe con 3 attacchi base. 2
                       cariche (si parte con 1), una ricarica in 150 s al liv.1
                       fino a 90 s dal liv.15. Al massimo 3 lumi per Pokemon: il
                       quarto toglie il piu' vecchio.
  SPETTROSONDA         per 7 s rivela i lumi nemici entro 5,5 tile (si vedono,
                       si possono attaccare e smettono di dare visione).
                       Ricarica 90 s al liv.1 fino a 60 s dal liv.15.

LUME RIVELATORE (oggetto consumabile, 75 oro, massimo 2, uno solo piazzato):
visibile a tutti, non scade, 4 colpi, vede 6 tile e finche' e' in piedi rivela e
acceca i lumi nemici entro 6 tile.

Un colpo = un attacco base di un Pokemon (il danno non conta; le mosse e i minion
non toccano i lumi). Chi rompe un lume nemico prende 30 oro.

I lumi stanno in world.entities (entities.Ward) ma NON sono unita' ne'
strutture: non entrano in combattimento, collisioni, mosse ad area o bersagli
automatici. Si attaccano solo cliccandoli (ordine "attack"), con un ciclo a
parte che non passa dagli effetti dell'attacco base.
"""
from __future__ import annotations

import math

import config

from .basic_attack import is_melee
from .entities import Pokemon, Ward
from .vec import Vec2

LUME, SPETTROSONDA = "ward", "sweeper"
TRINKETS = (LUME, SPETTROSONDA)
TRINKET_NAMES = {LUME: "Lume", SPETTROSONDA: "Spettrosonda"}
CONTROL_ITEM = "control_ward"

PLACE_RANGE = 5.0            # tile
ARM_TIME = 1.0               # s: poi il Lume diventa invisibile
WARD_VISION = 7.0
WARD_HITS = 3
WARD_DURATION = 120.0
WARD_LIMIT = 3               # lumi in piedi per Pokemon
WARD_CHARGES = 2
WARD_RECHARGE = (150.0, 90.0)    # s: liv.1 -> liv.15
WARD_LOCK = 2.0              # s minimi tra due lumi
CONTROL_VISION = 6.0
CONTROL_HITS = 4
CONTROL_LIMIT = 1
JAM_RADIUS = 6.0             # il Lume Rivelatore rivela/acceca i lumi nemici entro qui
SWEEP_TIME = 7.0
SWEEP_RADIUS = 5.5
SWEEP_COOLDOWN = (90.0, 60.0)    # s: liv.1 -> liv.15
SCALE_LEVEL = 15             # livello a cui le ricariche toccano il minimo
WARD_GOLD = 30               # a chi rompe un lume nemico
WARD_RADIUS = 0.35           # tile: ingombro per mirarlo

# IA dei bot (solo decisioni).
BOT_THINK = 0.5              # s tra due decisioni di un bot
BOT_SPOT_SPACING = 6.0       # niente secondo lume entro questa distanza
BOT_FAR_FROM_BASE = 30.0     # tile: oltre, a cariche piene si pianta anche senza cespuglio
BOT_SWEEP_NEAR = 4.0         # usa la Spettrosonda vicino a un punto da lumi
BOT_ATTACK_EXTRA = 3.0       # va a rompere un lume nemico entro portata + questo
BOT_DANGER = 8.0             # ...se non ci sono campioni nemici visibili entro qui
BOT_MIN_HP = 0.4
BOT_SWEEPER_LEVEL = 6        # il jungler passa alla Spettrosonda
BOT_CONTROL_TIME = 360.0     # da quando i bot comprano il Lume Rivelatore
BOT_CONTROL_GOLD = 500       # oro minimo in tasca per comprarlo


def _by_level(lo_hi, level: int) -> float:
    a, b = lo_hi
    k = (min(SCALE_LEVEL, max(1, level)) - 1) / (SCALE_LEVEL - 1)
    return a + (b - a) * k


def ward_recharge(level: int) -> float:
    return _by_level(WARD_RECHARGE, level)


def sweep_cooldown(level: int) -> float:
    return _by_level(SWEEP_COOLDOWN, level)


class WardsMixin:
    def _init_wards(self) -> None:
        self._ward_spots: list | None = None     # punti buoni per i bot (in cache)

    # --- uso dello slot visione ------------------------------------------------
    def use_vision(self, p, x: float, y: float) -> bool:
        """Tasto V verso il punto (x, y): Chiave Regi se la si porta, altrimenti
        lo strumento visivo equipaggiato."""
        if not isinstance(p, Pokemon):
            return False
        if p.regi_key_until > self.time:
            return self.use_regi_key(p)
        if not self._vision_usable(p):
            return False
        if p.trinket == SPETTROSONDA:
            if self.time < p.sweep_ready_at:
                return False
            p.sweep_until = self.time + SWEEP_TIME
            p.sweep_ready_at = self.time + sweep_cooldown(p.level)
            self.fx_events.append({"kind": "ward_sweep", "eid": p.id,
                                   "c": (p.pos.x, p.pos.y), "radius": SWEEP_RADIUS})
            return True
        if p.ward_charges <= 0 or self.time < p.ward_ready_at:
            return False
        if self.place_ward(p, LUME, x, y) is None:
            return False
        p.ward_charges -= 1
        p.ward_ready_at = self.time + WARD_LOCK
        if p.ward_regen_at < 0.0:
            p.ward_regen_at = self.time + ward_recharge(p.level)
        return True

    def _vision_usable(self, p) -> bool:
        return (p.alive and not p.is_decoy and not self._immobile(p) and not p.submerged
                and p.untargetable_until <= self.time)

    def set_trinket(self, p, kind: str) -> bool:
        """Cambia lo strumento dello slot visione (gratis, solo in base). Cariche
        e ricariche dei due strumenti restano le loro: cambiare non le azzera."""
        if (not isinstance(p, Pokemon) or not p.alive or kind not in TRINKETS
                or p.pos.dist(p.spawn_pos) > config.SHOP_RANGE or p.trinket == kind):
            return False
        p.trinket = kind
        return True

    # --- piazzamento -----------------------------------------------------------
    def ward_point(self, p, x: float, y: float) -> Vec2 | None:
        """Dove finisce un lume lanciato verso (x, y): entro la gittata (oltre,
        si accorcia) e su un punto calpestabile, anche dall'altra parte di un
        muro; se il punto e' dentro un muro si arretra verso il lanciatore."""
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        dx, dy = x - p.pos.x, y - p.pos.y
        d = math.hypot(dx, dy)
        if d > PLACE_RANGE:
            dx, dy, d = dx * PLACE_RANGE / d, dy * PLACE_RANGE / d, PLACE_RANGE
        grid = self.world.grid
        steps = int(d / 0.25) + 1
        for i in range(steps, -1, -1):
            k = i / steps
            px, py = p.pos.x + dx * k, p.pos.y + dy * k
            if grid.is_walkable_point(px, py):
                return Vec2(px, py)
        return None

    def place_ward(self, p, kind: str, x: float, y: float) -> Ward | None:
        """Pianta un lume (kind = "ward" | "control"); toglie il piu' vecchio se
        il Pokemon ne ha gia' il massimo. Ritorna il lume o None."""
        pos = self.ward_point(p, x, y)
        if pos is None:
            return None
        control = kind == "control"
        limit = CONTROL_LIMIT if control else WARD_LIMIT
        mine = sorted((w for w in self.world.wards()
                       if w.owner_id == p.id and w.kind == kind), key=lambda w: (w.born, w.id))
        for old in mine[:max(0, len(mine) - limit + 1)]:
            self._remove_ward(old)
        hits = CONTROL_HITS if control else WARD_HITS
        w = self.world.spawn_ward(
            pos, p.team, kind, owner_id=p.id, hp=hits,
            vision=CONTROL_VISION if control else WARD_VISION, born=self.time,
            armed_at=self.time + ARM_TIME,
            expires_until=-1.0 if control else self.time + WARD_DURATION)
        w.radius = WARD_RADIUS
        p.recalling = False
        self.fx_events.append({"kind": "ward_place", "c": (pos.x, pos.y), "team": p.team})
        return w

    def _remove_ward(self, w) -> None:
        w.alive = False
        self.world.remove(w.id)

    # --- stato per tick --------------------------------------------------------
    def _update_wards(self, dt: float) -> None:
        """Prima della visione: cariche, scadenze, lumi rivelati e accecati."""
        now = self.time
        pokes = self.world.pokemons()
        for p in pokes:
            if p.ward_charges >= WARD_CHARGES:
                p.ward_regen_at = -1.0
            elif p.ward_regen_at < 0.0:
                p.ward_regen_at = now + ward_recharge(p.level)
            elif now >= p.ward_regen_at:
                p.ward_charges += 1
                p.ward_regen_at = (now + ward_recharge(p.level)
                                   if p.ward_charges < WARD_CHARGES else -1.0)
        wards = self.world.wards()
        if not wards:
            return
        sweepers = [p for p in pokes if p.alive and p.sweep_until > now]
        controls = [w for w in wards if w.kind == "control"]
        for w in wards:
            if 0.0 <= w.expires_until <= now:
                self._remove_ward(w)
                continue
            if w.kind != "ward":
                continue
            w.hidden = now >= w.armed_at
            found = (any(s.team != w.team and s.pos.dist(w.pos) <= SWEEP_RADIUS
                         for s in sweepers)
                     or any(c.team != w.team and c.pos.dist(w.pos) <= JAM_RADIUS
                            for c in controls))
            w.revealed = w.disabled = found
            w.vision = 0.0 if found else WARD_VISION

    # --- attacco ai lumi ---------------------------------------------------------
    def _ward_attackable(self, p, w) -> bool:
        return (isinstance(w, Ward) and w.alive and w.team != p.team
                and self.vision.is_enemy_visible(p.team, w.id))

    def _ward_reach(self, p, w) -> float:
        return self._auto_reach(p) + p.radius + w.radius

    def _ward_attack(self, p, w, dt: float) -> None:
        """Un tick di "attacca quel lume": avvicinati, poi un colpo per ciclo."""
        p.target_id = None
        self._aa_cancel(p)
        if p.pos.dist(w.pos) > self._ward_reach(p, w):
            self._move_towards(p, w.pos, dt, use_astar=True)
            return
        p.stop()
        self._face(p, w)
        if p.ward_swing_id or p.attack_timer > 0.0 or p.expl_mute_until > self.time:
            return
        if not self._prim_swing_ok(p):   # Primarina: canta (in Bolla di Scena esce)
            return
        cycle, windup = self._aa_timing(p)
        p.attack_timer = cycle
        p.ward_swing_id = w.id
        p.ward_swing_at = self.time + windup
        self.fx_events.append({"eid": p.id, "anim": "Attack", "aa": True,
                               "wu": round(windup, 3), "cy": round(cycle, 3),
                               "melee": is_melee(p)})

    def _update_ward_attacks(self, dt: float) -> None:
        """Dopo l'IA: decisioni dei bot e colpi in caricamento che escono."""
        if self.world.wards() or self.world.bubbles() or any(p.ward_swing_id for p in self.world.pokemons()):
            for p in self.world.pokemons():
                if p.alive and not p.is_decoy and not self._follows_orders(p):
                    if not self._bot_break_bubble(p, dt):
                        self._bot_break_ward(p, dt)
                if p.ward_swing_id:
                    self._resolve_ward_swing(p)
        self._bot_vision()

    def _follows_orders(self, p) -> bool:
        """Guidato da ordini: un giocatore, o un bot in mano a una politica
        esterna (engine/bot_direct.py)."""
        hands = self.__dict__.get("rl_hands")
        return not p.is_bot or (hands is not None and p.id in hands.ids)

    def _resolve_ward_swing(self, p) -> None:
        w = self.world.get(p.ward_swing_id)
        dropped = (p.target_id is not None          # ora mira a qualcun altro
                   or (self._follows_orders(p) and p.order != "attack"))   # Ferma, altro ordine
        if (dropped or not p.alive or p.moving or self._immobile(p) or w is None
                or not self._ward_attackable(p, w)):
            p.ward_swing_id = 0       # mosso, fermato o bersaglio sparito: niente colpo
            if p.alive:
                p.attack_timer = 0.0
                self.fx_events.append({"eid": p.id, "aa_cancel": True})
            return
        if self.time < p.ward_swing_at:
            return
        p.ward_swing_id = 0
        p.last_aa_at = self.time
        self.fx_events.append({"eid": p.id, "aa_rel": True})
        if w.kind == "bubble":                       # bolla di Primarina: un colpo, niente oro
            self._prim_bubble_hit(w)
            return
        self.fx_events.append({"kind": "ward_hit", "a": (p.pos.x, p.pos.y),
                               "c": (w.pos.x, w.pos.y), "src": p.id,
                               "team": w.team})
        w.hp -= 1
        if w.hp <= 0:
            self._remove_ward(w)
            p.gold += WARD_GOLD
            self.fx_events.append({"kind": "ward_break", "c": (w.pos.x, w.pos.y),
                                   "team": w.team})

    # --- IA dei bot --------------------------------------------------------------
    def ward_spots(self) -> list:
        """Punti buoni per un lume: il tile centrale di ogni cespuglio e le tane."""
        if self._ward_spots is None:
            grid = self.world.grid
            patches: dict = {}
            for y in range(grid.height):
                for x in range(grid.width):
                    i = self.vision.bush_id(x + 0.5, y + 0.5)
                    # Non sotto la sagoma disegnata di un muro: li' non si pianta.
                    if i and grid.is_walkable_point(x + 0.5, y + 0.5):
                        patches.setdefault(i, []).append((x, y))
            spots = []
            for tiles in patches.values():
                cx = sum(t[0] for t in tiles) / len(tiles)
                cy = sum(t[1] for t in tiles) / len(tiles)
                x, y = min(tiles, key=lambda t: ((t[0] - cx) ** 2 + (t[1] - cy) ** 2, t))
                spots.append(Vec2(x + 0.5, y + 0.5))
            dens = [Vec2(x + 0.5, y + 0.5)
                    for _n, (x, y) in sorted((getattr(self.map, "dens", None) or {}).items())]
            self._ward_spots = sorted(spots, key=lambda v: (v.x, v.y)) + dens
            self._ward_dens = dens
        return self._ward_spots

    def _foe_champ_near(self, p, r: float) -> bool:
        return any(e.team != p.team and e.alive and p.pos.dist(e.pos) <= r
                   and self.vision.is_enemy_visible(p.team, e.id)
                   for e in self.world.pokemons())

    def _bot_break_ward(self, p, dt: float) -> None:
        if p.hp < p.max_hp * BOT_MIN_HP or p.recalling or self._immobile(p):
            return
        best, bd = None, None
        for w in self.world.wards():
            if not self._ward_attackable(p, w):
                continue
            d = p.pos.dist(w.pos)
            if d <= self._ward_reach(p, w) + BOT_ATTACK_EXTRA and (bd is None or d < bd):
                best, bd = w, d
        if (best is None or self._foe_champ_near(p, BOT_DANGER)
                or self._under_enemy_tower(p, best.pos)):
            return
        self._ward_attack(p, best, dt)

    def _bot_vision(self) -> None:
        """A turno, ogni bot decide se cambiare strumento o piantare un lume."""
        every = max(1, int(round(BOT_THINK * config.TICK_RATE)))
        for p in self.world.pokemons():
            if (not p.is_bot or p.bot_standin or p.is_decoy or not p.alive
                    or (self._tick + p.id) % every):
                continue
            if p.is_jungler and p.level >= BOT_SWEEPER_LEVEL and p.trinket == LUME:
                self.set_trinket(p, SPETTROSONDA)     # solo se e' in base
            if self._immobile(p) or p.recalling or p.regi_key_until > self.time:
                continue
            self._bot_place(p)

    def _bot_place(self, p) -> None:
        slot = p.items.index(CONTROL_ITEM) if CONTROL_ITEM in p.items else -1
        ready_ward = (p.trinket == LUME and p.ward_charges > 0 and self.time >= p.ward_ready_at)
        ready_sweep = p.trinket == SPETTROSONDA and self.time >= p.sweep_ready_at
        if slot < 0 and not ready_ward and not ready_sweep:
            return
        spots = self.ward_spots()
        near = [s for s in spots if p.pos.dist(s) <= PLACE_RANGE]
        if ready_sweep and any(p.pos.dist(s) <= BOT_SWEEP_NEAR for s in near):
            self.use_vision(p, p.pos.x, p.pos.y)
        mine = [w for w in self.world.wards() if w.team == p.team]

        def free(s):
            return (all(s.dist(w.pos) > BOT_SPOT_SPACING for w in mine)
                    and not self._under_enemy_tower(p, s))
        open_spots = sorted((s for s in near if free(s)), key=lambda s: (p.pos.dist(s), s.x, s.y))
        if not open_spots:
            # Cariche piene e nessun cespuglio a portata: meglio un lume dove si e',
            # lontano dalla base, che una ricarica sprecata.
            if (ready_ward and p.ward_charges >= WARD_CHARGES
                    and p.pos.dist(p.spawn_pos) > BOT_FAR_FROM_BASE
                    and all(p.pos.dist(w.pos) > 1.5 * BOT_SPOT_SPACING for w in mine)
                    and not self._under_enemy_tower(p, p.pos)):
                self.use_vision(p, p.pos.x, p.pos.y)
            return
        # Il Lume Rivelatore va alle tane, se se ne passa vicino.
        if slot >= 0 and any(s in self._ward_dens for s in open_spots):
            den = next(s for s in open_spots if s in self._ward_dens)
            self.use_item(p, slot, den.x, den.y)
        elif ready_ward:
            self.use_vision(p, open_spots[0].x, open_spots[0].y)

    def _bot_buy_vision(self, p) -> None:
        """Jungler e supporto: un Lume Rivelatore in tasca, da meta' partita."""
        if (self.time < BOT_CONTROL_TIME or p.gold < BOT_CONTROL_GOLD or len(p.items) > 4
                or not (p.is_jungler or getattr(p, "role", "") == "supporto")
                or CONTROL_ITEM in p.items
                or any(w.owner_id == p.id and w.kind == "control" for w in self.world.wards())):
            return
        self.shop_buy(p, CONTROL_ITEM)
