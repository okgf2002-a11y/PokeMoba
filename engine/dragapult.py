"""Regole della linea Dreepy > Drakloak > Dragapult (tiratore fisico che cresce tardi).

Puro: nessun pygame. Mixin di Match (engine/match.py) come Volcarona. Il client legge
`drag_shots` (Dreepy in volo), `drag_ground` (Dreepy a terra), `drag_bombs`
(Bombardamento, visibile a TUTTI) e i campi `drag_*` delle unità.

Passiva Equipaggio (tutta la linea): Dreepy massimi 1/2/3/4 ai livelli 1/4/8/12.
Ognuno a bordo dà +10% velocità d'attacco, +4% danno degli attacchi base e -6% di
velocità. Quelli a bordo NON sono un contatore a parte: sono il massimo meno quelli
fuori (in partenza, in volo, a terra), quindi la somma non può mai sforare.
Un Dreepy lanciato resta a terra dove arriva: torna dopo 6 s, o appena il suo
Dragapult ci passa sopra. A terra non è un'entità: nessuno può colpirlo.

Mosse: Q Dragofrecce (2 Dreepy in linea) / Doppio Bersaglio (il secondo insegue un
altro nemico) / Colpo Concentrato (il secondo insegue lo stesso, +30%); W Spettrovento
(cono che respinge) / Brivido / Richiamo (i Dreepy a terra tornano ferendo); E
Intangibile (attraversa le unità, schiva gli attacchi base) / Corpochiaro / Caccia
Spettrale; R Stormo / Bombardamento (nessuna delle due consuma l'Equipaggio).
"""
from __future__ import annotations

import math

from .entities import Minion, Pokemon, Structure, Wild
from .hitshapes import first_contact, free_length, in_cone
from .moves import Move
from .vec import Vec2

CREW_ID = "equipaggio"
DRAG_PASSIVES = {CREW_ID}

CREW_LEVELS = (1, 4, 8, 12)          # livelli a cui si aggiunge un Dreepy
CREW_AS = 0.10
CREW_DMG = 0.04
CREW_SLOW = 0.06
GROUND_TIME = 6.0
PICKUP = 0.4                         # tile oltre il corpo di Dragapult
SHOT_LIFE = 2.5                      # s: sicurezza per chi insegue
BOMB_SHIFT = 0.35                    # tile: spostato di così, il Bombardamento si ferma


def is_drag(p) -> bool:
    return getattr(p, "passive_id", "") in DRAG_PASSIVES


def crew_max(level: int) -> int:
    return sum(level >= lv for lv in CREW_LEVELS)


def _p(v) -> Vec2:
    return Vec2(v.x, v.y)


class DragapultMixin:
    LINE = {
        "passives": frozenset(DRAG_PASSIVES),
        "init": "_init_drag",
        "update": "_update_drag",
        "precheck": "_drag_precheck",
        "cast": "_drag_cast",
        "bot_cast": "_bot_drag_cast",
        "speed_mult": "_drag_speed_mult",
        "net": {
            "lists": {"drag_shots": "pos", "drag_ground": "c"},
            "shared": ("drag_bombs",),
            "moving": ("drag_shots",),
            "unit_flags": {"drag_aboard": 0, "drag_hunt_n": 0},
        },
    }

    def _init_drag(self) -> None:
        # Dreepy in volo; "free" = extra di Stormo (non è dell'Equipaggio), "back" =
        # richiamato (torna dal suo Dragapult ferendo chi attraversa).
        self.drag_shots: list[dict] = []
        self.drag_ground: list[dict] = []
        self.drag_bombs: list[dict] = []
        self._drag_queue: list[dict] = []    # secondo Dreepy della Q, in partenza
        self._drag_seq = 0

    def _drag_fx(self, c, fx, radius=0.6, mtype="Dragon", **kw) -> None:
        self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": radius,
                               "mtype": mtype, "fx": fx, **kw})

    # --- dispatcher --------------------------------------------------------------
    def _drag_cast(self, p, mv, rank, origin, tgt, dirv) -> bool:
        fn = {"dragdarts": self._cast_dragdarts, "dragwind": self._cast_dragwind,
              "dragphase": self._cast_dragphase, "dragswarm": self._cast_dragswarm,
              "dragbomb": self._cast_dragbomb}.get(mv.shape)
        if fn is None:
            return False
        fn(p, mv, rank, origin, tgt, dirv)
        return True

    def _drag_precheck(self, p, mv, tgt) -> bool:
        """Dragofrecce senza Dreepy a bordo non parte (la ricarica non si spende)."""
        return mv.shape != "dragdarts" or self._drag_count(p) > 0

    # --- Equipaggio ----------------------------------------------------------------
    def _drag_count(self, p) -> int:
        """Dreepy a bordo adesso: massimo del livello meno quelli fuori."""
        if not is_drag(p):
            p.drag_aboard = 0
            return 0
        out = sum(o["caster_id"] == p.id and not o.get("free")
                  for lst in (self.drag_shots, self.drag_ground, self._drag_queue) for o in lst)
        p.drag_aboard = max(0, crew_max(p.level) - out)
        return p.drag_aboard

    def _drag_as_bonus(self, u) -> float:
        return CREW_AS * u.drag_aboard

    def _drag_aa_mult(self, u) -> float:
        return 1.0 + CREW_DMG * u.drag_aboard

    def _drag_speed_mult(self, p) -> float:
        if p.drag_bomb_until > self.time:
            return 0.0                       # Bombardamento: resta fermo
        return 1.0 - CREW_SLOW * p.drag_aboard

    def _drag_land(self, sh) -> None:
        """Il Dreepy si ferma dov'è arrivato."""
        if sh.get("free"):
            return
        p = self.world.get(sh["caster_id"])
        c = self._nearest_walkable(_p(sh["pos"]), p.pos if p is not None else sh["pos"])
        self.drag_ground.append({"c": c, "dir": _p(sh["dir"]), "team": sh["team"],
                                 "caster_id": sh["caster_id"], "start": self.time,
                                 "end": self.time + GROUND_TIME, "seed": sh["n"]})

    def _update_drag_ground(self) -> None:
        keep = []
        for g in self.drag_ground:
            p = self.world.get(g["caster_id"])
            if p is None:
                continue
            if self.time >= g["end"] or p.pos.dist(g["c"]) <= p.radius + PICKUP:
                self.fx_events.append({"kind": "area", "c": (g["c"].x, g["c"].y), "radius": 0.5,
                                       "mtype": "Ghost", "fx": "dragboard", "src": p.id,
                                       "to": (p.pos.x, p.pos.y)})
                continue
            keep.append(g)
        self.drag_ground = keep

    def _drag_all_aboard(self, p) -> None:
        for name in ("drag_shots", "drag_ground", "_drag_queue"):
            lst = getattr(self, name)
            if lst:
                setattr(self, name, [o for o in lst if o["caster_id"] != p.id])

    # --- Q: Dragofrecce ----------------------------------------------------------------
    def _cast_dragdarts(self, p, mv, rank, origin, tgt, dirv):
        fx = mv.effects
        self._drag_seq += 1
        for i in range(min(int(fx.get("darts", 2)), self._drag_count(p))):
            self._drag_queue.append({"at": self.time + i * float(fx.get("gap", 0.15)),
                                     "caster_id": p.id, "dir": _p(dirv), "mv": mv, "rank": rank,
                                     "vid": self._drag_seq, "n": i, "tid": None})
        self._update_drag_queue()
        self._drag_count(p)

    def _update_drag_queue(self) -> None:
        keep = []
        for q in self._drag_queue:
            p = self.world.get(q["caster_id"])
            if p is None or not p.alive or self._immobile(p):
                continue                     # resta a bordo
            if self.time + 1e-6 < q["at"]:
                keep.append(q)
                continue
            mv = q["mv"]
            self.drag_shots.append({"pos": _p(p.pos), "dir": q["dir"], "speed": mv.speed,
                                    "left": mv.range, "radius": mv.radius, "team": p.team,
                                    "caster_id": p.id, "mv": mv, "rank": q["rank"],
                                    "vid": q["vid"], "n": q["n"], "tid": q["tid"],
                                    "end": self.time + SHOT_LIFE})
        self._drag_queue = keep

    def _drag_foe_ok(self, team, e, structures=True) -> bool:
        kinds = (Pokemon, Minion, Wild, Structure) if structures else (Pokemon, Minion, Wild)
        return (e.team != team and getattr(e, "alive", False) and isinstance(e, kinds)
                and not (isinstance(e, Pokemon) and e.untargetable_until > self.time))

    def _drag_guide(self, sh, e) -> None:
        """Il primo Dreepy ha colpito `e`: indica il bersaglio a quello che segue."""
        mode = sh["mv"].effects.get("mode")
        rest = [o for o in self.drag_shots + self._drag_queue
                if o.get("vid") == sh["vid"] and o is not sh and o["n"] > sh["n"]]
        if not rest or mode not in ("split", "focus"):
            return
        tid = e.id if mode == "focus" and e.alive else None
        if mode == "split":
            r = float(sh["mv"].effects.get("seek", 3.0))
            seen = self.vision.visible_enemies.get(sh["team"])
            near = [o for o in self._combat_hash.query_radius(e.pos.x, e.pos.y, r + 1.5)
                    if o is not e and self._drag_foe_ok(sh["team"], o, structures=False)
                    and (seen is None or o.id in seen)
                    and o.pos.dist(e.pos) <= r + o.radius]
            if near:                         # prima un Pokémon, poi il più vicino
                tid = min(near, key=lambda o: (not isinstance(o, Pokemon), o.pos.dist(e.pos))).id
        for o in rest:
            o["tid"] = tid

    def _drag_strike(self, sh, e) -> None:
        p = self.world.get(sh["caster_id"])
        if p is None:
            return
        self._hit(p, sh["mv"], sh["rank"], e)
        self._drag_fx(sh["pos"], "dragdarthit", 0.6, sh["mv"].type, tgt=e.id)
        if not sh.get("free"):
            self._drag_guide(sh, e)

    def _update_drag_shots(self, dt: float) -> None:
        flying = self.drag_shots
        self.drag_shots = self._tox_screen(self.drag_shots, dt)   # cupole (linea Mareanie)
        kept = {id(o) for o in self.drag_shots}
        for o in flying:
            if id(o) not in kept:
                self._drag_land(o)           # fermato dalla cupola: cade lì
        keep = []
        for sh in list(self.drag_shots):
            if self._drag_step(sh, dt):
                keep.append(sh)
            elif not sh.get("home"):
                self._drag_land(sh)
        self.drag_shots = keep

    def _drag_step(self, sh, dt) -> bool:
        """Un passo di volo. False = arrivato ("home": è risalito a bordo)."""
        step = sh["speed"] * dt
        tgt = self.world.get(sh["tid"]) if sh["tid"] is not None else None
        if tgt is not None and (not getattr(tgt, "alive", False) or (
                not sh.get("back") and not self._drag_foe_ok(sh["team"], tgt))):
            tgt = None
        if tgt is None:                      # nessuno da inseguire: prosegue dritto
            sh["tid"] = None
            if sh.get("free"):
                return False                 # l'extra di Stormo svanisce
        if tgt is not None:
            d = tgt.pos - sh["pos"]
            dist = d.length()
            if dist > 1e-6:
                sh["dir"] = d * (1.0 / dist)
            if sh.get("back"):
                self._drag_graze(sh, min(step, dist))
            if dist <= step + 1e-6 or self.time >= sh["end"]:
                sh["pos"] = _p(tgt.pos)
                if sh.get("back"):
                    sh["home"] = True
                else:
                    self._drag_strike(sh, tgt)
                return False
            sh["pos"] = sh["pos"] + sh["dir"] * step
            sh["left"] = max(sh["left"] - step, 0.01)
            return True
        step = min(step, sh["left"])
        a, free = sh["pos"], free_length(self.world.grid, sh["pos"], sh["dir"], step)
        hit, go = None, free
        for e in self._combat_hash.query_radius(a.x, a.y, step + sh["radius"] + 2.0):
            if not self._drag_foe_ok(sh["team"], e):
                continue
            t = first_contact(e.pos, sh["radius"] + getattr(e, "radius", 0.0), a, sh["dir"], free)
            if t is not None and (hit is None or t < go):
                hit, go = e, t
        sh["pos"] = a + sh["dir"] * go
        sh["left"] -= step
        if hit is not None:
            self._drag_strike(sh, hit)
            return False
        return free >= step - 1e-6 and sh["left"] > 1e-6

    # --- W: Spettrovento --------------------------------------------------------------------
    def _cast_dragwind(self, p, mv, rank, origin, tgt, dirv):
        half, push = math.radians(mv.angle), float(mv.effects.get("push", 2.0))
        for e in list(self._combat_hash.query_radius(origin.x, origin.y, mv.range + 2.0)):
            if (self._drag_foe_ok(p.team, e)
                    and in_cone(e.pos, getattr(e, "radius", 0.0), origin, dirv, mv.range, half)
                    and self._hit(p, mv, rank, e) and not isinstance(e, Structure) and e.alive):
                self._glim_shove(e, origin, push)
        self.fx_events.append({"kind": "cone", "o": (origin.x, origin.y),
                               "dir": (dirv.x, dirv.y), "range": mv.range, "angle": mv.angle,
                               "mtype": mv.type, "cold": bool(mv.effects.get("slow"))})
        rc = mv.effects.get("recall")
        if not rc:
            return
        back = Move(mv.slot, mv.max_rank, {**mv.d, "shape": "dragrecall"})
        for g in [g for g in self.drag_ground if g["caster_id"] == p.id]:
            self.drag_ground.remove(g)
            self.drag_shots.append({"pos": g["c"], "dir": (p.pos - g["c"]).normalized(),
                                    "speed": float(rc.get("speed", 16.0)), "left": 99.0,
                                    "radius": 0.5, "team": p.team, "caster_id": p.id,
                                    "mv": back, "rank": rank, "mult": float(rc.get("mult", 0.4)),
                                    "vid": -1, "n": g["seed"], "tid": p.id, "back": True,
                                    "hit": set(), "end": self.time + SHOT_LIFE})

    def _drag_graze(self, sh, step) -> None:
        """Richiamo: ferisce una volta chi attraversa."""
        p, b = self.world.get(sh["caster_id"]), sh["pos"] + sh["dir"] * step
        for e in list(self._combat_hash.query_radius(b.x, b.y, step + sh["radius"] + 1.5)):
            if (e.id not in sh["hit"] and self._drag_foe_ok(sh["team"], e, structures=False)
                    and self._point_seg_dist(e.pos, sh["pos"], b) <= sh["radius"] + e.radius):
                sh["hit"].add(e.id)
                if self._hit(p, sh["mv"], sh["rank"], e, mult=sh["mult"]):
                    self._drag_fx(e.pos, "draggraze", 0.5, "Ghost", tgt=e.id)

    # --- E: Intangibile -----------------------------------------------------------------------
    def _cast_dragphase(self, p, mv, rank, origin, tgt, dirv):
        fx = mv.effects
        p.drag_phase_until = self.time + float(fx.get("duration", 1.0))
        if fx.get("clear"):                  # Corpochiaro
            p.slow_until, p.slow_mult = -1.0, 1.0
            p.drag_clear_until = self.time + float(fx["clear"])
        if fx.get("hunt"):                   # Caccia Spettrale
            p.drag_hunt_n = int(fx["hunt"].get("attacks", 3))
            p.drag_hunt_range = float(fx["hunt"].get("range", 1.0))
        self.fx_events.append({"kind": "buff", "c": (origin.x, origin.y), "radius": 0.8,
                               "mtype": mv.type, "src": p.id})

    def _drag_reach(self, u) -> float:
        return u.drag_hunt_range if u.drag_hunt_n > 0 else 0.0

    # --- R: Stormo / Bombardamento ----------------------------------------------------------------
    def _cast_dragswarm(self, p, mv, rank, origin, tgt, dirv):
        fx = mv.effects
        p.drag_swarm_until = self.time + float(fx.get("duration", 6.0))
        p.drag_swarm_n = 0
        p.drag_swarm = (Move(mv.slot, mv.max_rank, {
            "id": mv.id, "name": mv.name, "type": mv.type, "category": "physical",
            "shape": "dragextra", "power": [0], "ratio": float(fx.get("ratio", 0.5)),
            "pure_ratio": True, "onhit": float(fx.get("onhit", 0.35)), "effects": {}}),
            rank, int(fx.get("every", 3)), float(fx.get("speed", 20.0)))
        self.fx_events.append({"kind": "buff", "c": (origin.x, origin.y), "radius": 1.0,
                               "mtype": mv.type, "src": p.id})

    def _drag_after_release(self, u, tgt) -> None:
        """Un attacco base della linea è appena partito."""
        if not is_drag(u):
            return
        u.drag_hunt_n = max(0, u.drag_hunt_n - 1)
        if u.drag_swarm_until <= self.time or u.drag_swarm is None or tgt.team == u.team:
            return
        u.drag_swarm_n += 1
        mv, rank, every, speed = u.drag_swarm
        if u.drag_swarm_n % every:
            return
        self.drag_shots.append({"pos": _p(u.pos), "dir": (tgt.pos - u.pos).normalized(),
                                "speed": speed, "left": 99.0, "radius": 0.4, "team": u.team,
                                "caster_id": u.id, "mv": mv, "rank": rank, "vid": -1, "n": 0,
                                "tid": tgt.id, "free": True, "end": self.time + SHOT_LIFE})

    def _cast_dragbomb(self, p, mv, rank, origin, tgt, dirv):
        to = tgt - origin
        c = _p(tgt) if to.length() <= mv.range else origin + dirv * mv.range
        dur, n = float(mv.effects.get("duration", 2.0)), int(mv.effects.get("bombs", 4))
        p.stop()
        p.aa_active = False
        p.channel_until = p.drag_bomb_until = self.time + dur
        self.drag_bombs = [b for b in self.drag_bombs if b["caster_id"] != p.id]
        self.drag_bombs.append({"c": c, "r": mv.radius, "team": p.team, "caster_id": p.id,
                                "start": self.time, "end": self.time + dur, "step": dur / n,
                                "n": n, "i": 0, "at": _p(origin), "mv": mv, "rank": rank})

    def _update_drag_bombs(self) -> None:
        now, keep = self.time, []
        for b in self.drag_bombs:
            p = self.world.get(b["caster_id"])
            if p is None:
                continue
            if (not p.alive or self._immobile(p) or p.pos.dist(b["at"]) > BOMB_SHIFT
                    or any(getattr(p, k) > now for k in ("fear_until", "charm_until",
                           "silence_until", "taunt_until", "confuse_until"))):
                p.drag_bomb_until = -1.0
                p.channel_until = min(p.channel_until, now)
                self._drag_fx(p.pos, "dragfizz", 0.8, "Ghost")
                continue
            while b["i"] < b["n"] and now + 1e-6 >= b["start"] + (b["i"] + 1) * b["step"]:
                b["i"] += 1
                for e in list(self._combat_hash.query_radius(b["c"].x, b["c"].y, b["r"] + 1.5)):
                    if (self._drag_foe_ok(b["team"], e, structures=False)
                            and e.pos.dist(b["c"]) <= b["r"] + e.radius):
                        self._hit(p, b["mv"], b["rank"], e)
                self._drag_fx(b["c"], "dragboom", b["r"], n=b["i"])
            if b["i"] < b["n"]:
                keep.append(b)
        self.drag_bombs = keep

    # --- ciclo ----------------------------------------------------------------------------------------
    def _update_drag(self, dt: float) -> None:
        crew = [p for p in self.world.pokemons() if is_drag(p)]
        for p in crew:
            if not p.alive:                  # sconfitto: tornano tutti a bordo
                self._drag_all_aboard(p)
                p.drag_hunt_n = 0
                p.drag_swarm_until = p.drag_phase_until = p.drag_clear_until = -1.0
                p.drag_bomb_until = -1.0
        if self._drag_queue:
            self._update_drag_queue()
        if self.drag_shots:
            self._update_drag_shots(dt)
        if self.drag_ground:
            self._update_drag_ground()
        if self.drag_bombs:
            self._update_drag_bombs()
        for p in crew:
            self._drag_count(p)

    # --- bot ---------------------------------------------------------------------------------------------
    def _bot_drag_cast(self, p, target) -> bool:
        """Q con almeno due Dreepy, W per allontanare chi è vicino (o richiamare), E se
        minacciato, R nel vivo. Ritorna sempre True: l'IA generica riproverebbe la Q
        senza Dreepy a ogni giro."""
        d = p.pos.dist(target.pos)

        def ready(slot):
            ms = p.moveset.get(slot)
            return ms.chosen if ms is not None and ms.ready and ms.rank > 0 else None

        def cast(slot, pt):
            p.pending_cast = (slot, pt.x, pt.y)
            return True

        hero = isinstance(target, Pokemon)
        mv = ready("Q")
        if mv is not None and d <= mv.range - 0.5 and p.drag_aboard >= 2 - (p.level < 4):
            if hero or p.drag_aboard == crew_max(p.level):
                return cast("Q", target.pos)
        if not hero:
            return True
        mv = ready("R")
        if mv is not None:
            if mv.shape == "dragswarm" and d <= 7.0:
                return cast("R", p.pos)
            if mv.shape == "dragbomb" and 5.0 < d <= mv.range and target.hp < 0.6 * target.max_hp:
                return cast("R", target.pos)
        mv = ready("E")
        if mv is not None and d <= (7.0 if mv.effects.get("hunt") else 3.5):
            return cast("E", p.pos)
        mv = ready("W")
        if mv is not None and d <= mv.range - 0.3:
            return cast("W", target.pos)
        return True
