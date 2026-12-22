"""Regole della linea Trapinch > Vibrava > Flygon (controllo della zona che
cambia ruolo evolvendosi: da trappista a schermagliatore mobile che si nasconde
nella sua tempesta di sabbia).

Puro: nessun pygame. Mixin di Match (engine/match.py) come Kommo-o: usa lo
stesso stato (self.time, self.world, self.fx_events, _combat_hash, gli
_apply_*). Il client legge le liste `sand_pits` (regola di visibilità propria:
net/visual.py e game/world_fx.py usano `pit_visible`), `flygon_quakes`,
`flygon_storms`, `flygon_sands`, `flygon_digs` e i campi delle unità.

FOSSE DI SABBIA (Q di Trapinch/Vibrava, Fossa Trappola): area circolare a
terra che si arma dopo 1 s (0,5 s dal liv.4) e dura 45 s. In un cespuglio è
invisibile ai nemici (la rivelano la Spettrosonda e il Fiuto della linea
Swinub), altrove si vede come sabbia smossa. Un Pokémon nemico che entra in una
fossa armata la ATTIVA per 2 s: chi è dentro è rallentato del 40% e trascinato
verso il centro a 1,5 tile/s; poi la fossa sparisce. Minion e neutrali non la
attivano; chi levita (Vibrava/Flygon nemici) e chi è in aria nemmeno.

Passive:
  - Trappoarena (Trapinch e Vibrava): chi è dentro una fossa attiva non può
    usare scatti né teletrasporti (dashlock rinnovato a ogni tick);
  - Levitazione (da Vibrava): immune alle zone a terra nemiche (pozze di Kyogre,
    schegge di Kleavor, Levitoroccia, Punte, fosse di sabbia);
  - Spirito del Deserto (Flygon): dentro la propria Tempesta di Sabbia è
    invisibile ai Pokémon nemici fuori dalla tempesta e a quelli dentro oltre
    2 tile (engine/vision.py, campo `desert_hide`); attaccare lo rende visibile
    per 1 s; il primo attacco base o mossa dopo essere sparito fa +40%.

Mosse: Q Fossa di Sabbia (Flygon: Geoforza, eruzione ritardata che non colpisce
i Volante), W Morso (danno doppio e stordimento contro chi è in una fossa
attiva; Ultrasuono: cono che confonde; Sgranocchio: -25% Difesa), E Fossa
(1 s sotto terra, riemerge con danno ad area; Fossa Trappola: lascia una fossa,
con Flygon sabbia che rallenta; Battito d'Ali: balzo in volo che scavalca muri
fino a 2 tile), R Tempesta di Sabbia / Sabbiotomba Gigante.
"""
from __future__ import annotations

import math

from .entities import Minion, Pokemon, Wild
from .grid import TILE_BUSH
from .hitshapes import in_cone
from .vec import Vec2

TRAP_ID = "trappoarena"            # Trapinch
TRAP_LEV_ID = "trappoarena_lev"    # Vibrava: Trappoarena + Levitazione
DESERT_ID = "spiritodeserto"       # Flygon: Levitazione + Spirito del Deserto
FLYGON_PASSIVES = {TRAP_ID, TRAP_LEV_ID, DESERT_ID}
TRAP_PASSIVES = {TRAP_ID, TRAP_LEV_ID}
LEV_PASSIVES = {TRAP_LEV_ID, DESERT_ID}
FLYGON_DEX = (328, 329, 330)

FIUTO_PIT_RANGE = 6.0       # il Fiuto (linea Swinub) rivela le fosse nei cespugli entro 6 tile
DESERT_SEE = 2.0            # Spirito del Deserto: lo vede solo chi è dentro ed entro 2 tile
REVEAL_TIME = 1.0           # attaccare lo rende visibile per 1 s
STORM_TICK = 1.0            # danno della tempesta: una volta al secondo
LOCK_TICK = 0.2             # Trappoarena: dashlock rinnovato finché si resta dentro


def is_flygon_line(p) -> bool:
    return getattr(p, "passive_id", "") in FLYGON_PASSIVES


def flygon_levitates(p) -> bool:
    """Levitazione (Vibrava e Flygon): sopra le zone a terra nemiche."""
    return getattr(p, "passive_id", "") in LEV_PASSIVES


def pit_visible(pit, team, tile_seen) -> bool:
    """La squadra `team` vede la fossa? La propria sempre; quella nemica se il
    tile è in vista e, se è in un cespuglio, solo se rivelata (Spettrosonda,
    Fiuto). `tile_seen(pos)` = il tile è nella visione della squadra."""
    if pit.get("team") == team:
        return True
    if pit.get("hid") and team not in pit.get("rev", ()):
        return False
    return tile_seen(pit["c"])


def _xy(c):
    return (c.x, c.y) if hasattr(c, "x") else (c[0], c[1])


class FlygonMixin:
    # Agganci al Match (registro in engine/lines.py).
    LINE = {
        "passives": frozenset(FLYGON_PASSIVES),
        "init": "_init_flygon",
        "update": "_update_flygon",
        "precheck": "_flygon_precheck",
        "cast": "_flygon_cast",
        "bot_cast": "_bot_flygon_cast",
        "speed_mult": "_flygon_speed_mult",
        "net": {
            # Geoforza in arrivo e chi scava/vola: filtrati dalla visione.
            "lists": {"flygon_quakes": "c", "flygon_digs": "pos"},
            # Tempesta e sabbia di Fossa Trappola si vedono da tutte e due le squadre.
            "shared": ("flygon_storms", "flygon_sands"),
            "moving": (),
            "unit_flags": {"desert_hide": None, "flygon_ambush": False},
        },
    }

    def _init_flygon(self) -> None:
        # Fosse: {"c","r","team","caster_id","born","armed_at","end","active_until",
        # "big","trap","hid","rev","slow","pull","seed"}
        self.sand_pits: list[dict] = []
        self.flygon_quakes: list[dict] = []   # Geoforza in arrivo
        self.flygon_storms: list[dict] = []   # Tempesta di Sabbia
        self.flygon_sands: list[dict] = []    # Fossa Trappola con Flygon: sabbia che rallenta
        self.flygon_digs: list[dict] = []     # Fossa (sotto terra) e Battito d'Ali (in volo)
        self._flygon_tick = False             # danno della tempesta: non rivela, niente +40%

    # --- dispatcher --------------------------------------------------------------
    def _flygon_cast(self, p, mv, rank, origin, tgt, dirv) -> bool:
        fn = {"flygonpit": self._cast_flygonpit, "flygonquake": self._cast_flygonquake,
              "flygonbite": self._cast_flygonbite, "flygonsonic": self._cast_flygonsonic,
              "flygondig": self._cast_flygondig, "flygonwing": self._cast_flygonwing,
              "flygonstorm": self._cast_flygonstorm, "flygontomb": self._cast_flygontomb,
              }.get(mv.shape)
        if fn is None:
            return False
        fn(p, mv, rank, origin, tgt, dirv)
        return True

    def _flygon_precheck(self, p, mv, tgt) -> bool:
        """Fossa e Battito d'Ali sono spostamenti: bloccati da Cucitombra/Trappoarena."""
        if mv.shape in ("flygondig", "flygonwing"):
            return p.dashlock_until <= self.time
        return True

    # --- utilità -----------------------------------------------------------------
    @staticmethod
    def _flygon_point(origin, tgt, rng) -> Vec2:
        to = tgt - origin
        if to.length() <= rng:
            return Vec2(tgt.x, tgt.y)
        return origin + to.normalized() * rng

    def _flygon_foe(self, team, e, pokemon_only=False) -> bool:
        if e.team == team or not getattr(e, "alive", False):
            return False
        if not isinstance(e, (Pokemon, Minion, Wild)):
            return False
        if pokemon_only and not isinstance(e, Pokemon):
            return False
        if isinstance(e, Pokemon) and e.untargetable_until > self.time:
            return False
        return True

    def _flygon_area(self, team, c, r, pokemon_only=False):
        out = []
        for e in self._combat_hash.query_radius(c.x, c.y, r + 1.5):
            if self._flygon_foe(team, e, pokemon_only) and c.dist(e.pos) <= r + getattr(e, "radius", 0.0):
                out.append(e)
        return out

    def _flygon_in_pit(self, e) -> bool:
        return isinstance(e, Pokemon) and e.flygon_pitted_until > self.time

    def _flygon_pit_ok(self, e) -> bool:
        """Chi può essere preso da una fossa: Pokémon a terra, non levitanti."""
        return (isinstance(e, Pokemon) and e.alive and not e.is_decoy
                and e.untargetable_until <= self.time and e.air_z <= 0.05
                and not flygon_levitates(e))

    # --- Q Fossa di Sabbia --------------------------------------------------------
    def _flygon_add_pit(self, p, c, mv) -> None:
        fx = mv.effects
        now = self.time
        arm = float(fx.get("arm_lv4", 0.5) if p.level >= 4 else fx.get("arm", 1.0))
        g = self.world.grid
        pit = {"c": Vec2(c.x, c.y), "r": mv.radius, "team": p.team, "caster_id": p.id,
               "born": now, "armed_at": now + arm, "end": now + float(fx.get("life", 45.0)),
               "active_until": -1.0, "big": False, "trap": p.passive_id in TRAP_PASSIVES,
               "hid": g.tile_at(int(c.x), int(c.y)) == TILE_BUSH, "rev": [],
               "active": float(fx.get("active", 2.0)), "slow": float(fx.get("grab_slow", 0.6)),
               "pull": float(fx.get("pull", 1.5)), "seed": (p.cast_seq * 31 + p.id) & 0xFFFF}
        self.sand_pits.append(pit)
        cap = int(fx.get("max_lv4", 2) if p.stage >= 1 else fx.get("max", 3))
        mine = [s for s in self.sand_pits if s["caster_id"] == p.id and not s["big"]
                and s["active_until"] < 0]
        extra = len(mine) - cap
        if extra > 0:   # oltre il limite: sparisce la più vecchia
            drop = {id(s) for s in mine[:extra]}
            for s in mine[:extra]:
                if s["hid"]:
                    continue   # nascosta nel cespuglio: sparisce senza lampi
                self.fx_events.append({"kind": "area", "c": (s["c"].x, s["c"].y), "radius": s["r"],
                                       "mtype": "Ground", "fx": "flygonpitgone", "team": s["team"]})
            self.sand_pits = [s for s in self.sand_pits if id(s) not in drop]

    def _flygon_pit_move(self, p):
        """La mossa Q base della linea (per i parametri delle fosse di Fossa Trappola)."""
        ms = p.moveset.get("Q")
        mv = ms.base if ms is not None else None
        if mv is not None and mv.shape == "flygonpit":
            return mv
        return None

    def _cast_flygonpit(self, p, mv, rank, origin, tgt, dirv):
        c = self._nearest_walkable(self._flygon_point(origin, tgt, mv.range), origin)
        self._flygon_add_pit(p, c, mv)
        # Nel cespuglio niente lampo: gli effetti istantanei li vedono tutti.
        if not self.sand_pits[-1]["hid"]:
            self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": mv.radius,
                                   "mtype": mv.type, "fx": "flygonpit"})

    def _update_flygon_pits(self, dt: float) -> None:
        now = self.time
        keep = []
        pokes = self.world.pokemons()
        sweepers = [q for q in pokes if q.alive and q.sweep_until > now]
        sniffers = [q for q in pokes if q.alive and getattr(q, "passive_id", "") in
                    ("fiuto", "grassospesso", "gelo")]
        from .wards import SWEEP_RADIUS
        for pit in self.sand_pits:
            c, r = pit["c"], pit["r"]
            if pit["active_until"] >= 0.0:
                if now >= pit["active_until"]:   # attiva per 2 s, poi sparisce
                    self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": r,
                                           "mtype": "Ground", "fx": "flygonpitgone",
                                           "team": pit["team"]})
                    continue
                self._flygon_pit_grab(pit, dt)
                keep.append(pit)
                continue
            if now >= pit["end"]:
                continue
            if pit["hid"]:   # in un cespuglio: rivelata da Spettrosonda e Fiuto
                rev = {q.team for q in sweepers if q.team != pit["team"]
                       and q.pos.dist(c) <= SWEEP_RADIUS}
                rev |= {q.team for q in sniffers if q.team != pit["team"]
                        and q.pos.dist(c) <= FIUTO_PIT_RANGE}
                pit["rev"] = sorted(rev)
            if now >= pit["armed_at"]:
                for e in pokes:
                    if (e.team != pit["team"] and self._flygon_pit_ok(e)
                            and e.pos.dist(c) <= r + e.radius * 0.5):
                        pit["active_until"] = now + pit["active"]
                        pit["hid"] = False   # attivata: la vedono tutti
                        self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": r,
                                               "mtype": "Ground", "fx": "flygonpittrig"})
                        self._flygon_pit_grab(pit, dt)
                        break
            keep.append(pit)
        self.sand_pits = keep

    def _flygon_pit_grab(self, pit, dt: float) -> None:
        """Fossa attiva: rallenta, trascina verso il centro e (Trappoarena) blocca
        scatti e teletrasporti di chi è dentro."""
        now = self.time
        c, r = pit["c"], pit["r"]
        for e in self.world.pokemons():
            if e.team == pit["team"] or not self._flygon_pit_ok(e):
                continue
            d = e.pos.dist(c)
            if d > r + e.radius * 0.5:
                continue
            e.flygon_pitted_until = now + 0.15
            self._apply_slow(e, pit["slow"], 0.25)
            if pit["trap"]:
                self._apply_dashlock(e, LOCK_TICK)
            if d > 0.12 and not self._cc_immune(e) and not self._unmovable(e):
                step = min(d - 0.1, pit["pull"] * dt)
                to = (c - e.pos) * (1.0 / d)
                e.pos = self._clamp_to_wall(Vec2(e.pos.x, e.pos.y), e.pos + to * step)

    # --- Q Geoforza (Flygon) ----------------------------------------------------------
    def _cast_flygonquake(self, p, mv, rank, origin, tgt, dirv):
        c = self._nearest_walkable(self._flygon_point(origin, tgt, mv.range), origin)
        delay = float(mv.effects.get("delay", 0.5))
        self.flygon_quakes.append({"c": c, "r": mv.radius, "team": p.team, "caster_id": p.id,
                                   "start": self.time, "at": self.time + delay,
                                   "mv": mv, "rank": rank})

    def _update_flygon_quakes(self) -> None:
        now = self.time
        keep = []
        for q in self.flygon_quakes:
            if now < q["at"]:
                keep.append(q)
                continue
            p = self.world.get(q["caster_id"])
            mv = q["mv"]
            if p is not None:   # il rallentamento è negli effetti della mossa (_hit)
                for e in self._flygon_area(q["team"], q["c"], q["r"]):
                    if (mv.effects.get("no_flying") and isinstance(e, Pokemon)
                            and "Flying" in e.types):
                        continue   # Geoforza non colpisce i Volante
                    self._hit(p, mv, q["rank"], e)
            self.fx_events.append({"kind": "area", "c": (q["c"].x, q["c"].y), "radius": q["r"],
                                   "mtype": "Ground", "fx": "flygonquake"})
        self.flygon_quakes = keep

    # --- W Morso / Ultrasuono / Sgranocchio ---------------------------------------------
    def _flygon_single(self, p, origin, dirv, rng, half):
        best, bk = None, 1e9
        for e in self._combat_hash.query_radius(origin.x, origin.y, rng + 1.5):
            if not self._flygon_foe(p.team, e):
                continue
            if not in_cone(e.pos, getattr(e, "radius", 0.0), origin, dirv, rng, half):
                continue
            k = origin.dist(e.pos) - (10.0 if isinstance(e, Pokemon) else 0.0)
            if k < bk:
                best, bk = e, k
        return best

    def _cast_flygonbite(self, p, mv, rank, origin, tgt, dirv):
        fx = mv.effects
        e = self._flygon_single(p, origin, dirv, mv.range, math.radians(mv.angle))
        tip = origin + dirv * min(mv.range, 1.0)
        pit = False
        if e is not None:
            pit = self._flygon_in_pit(e)
            self._hit(p, mv, rank, e, mult=float(fx.get("pit_mult", 2.0)) if pit else 1.0)
            if e.alive and isinstance(e, Pokemon):
                if pit:
                    self._apply_stun(e, float(fx.get("pit_stun", 0.75)))
                if fx.get("def_down"):   # Sgranocchio: -25% Difesa
                    self._apply_def_debuff(e, 0.0, float(fx.get("duration", 4.0)),
                                           mult=float(fx["def_down"]))
            tip = Vec2(e.pos.x, e.pos.y)
        self.fx_events.append({"kind": "attack", "a": (origin.x, origin.y), "b": (tip.x, tip.y),
                               "mtype": mv.type, "melee": True, "hit": e is not None,
                               "pit": pit, "fx": mv.fx})

    def _cast_flygonsonic(self, p, mv, rank, origin, tgt, dirv):
        fx = mv.effects
        n = 0
        for e in self._combat_hash.query_radius(origin.x, origin.y, mv.range + 1.5):
            if not (self._flygon_foe(p.team, e, pokemon_only=True)
                    and in_cone(e.pos, e.radius, origin, dirv, mv.range, math.radians(mv.angle))):
                continue
            dur = float(fx.get("pit_confuse", 2.5) if self._flygon_in_pit(e) else fx.get("confuse", 1.5))
            self._apply_confuse(e, dur)
            n += 1
        self.fx_events.append({"kind": "cone", "o": (origin.x, origin.y), "dir": (dirv.x, dirv.y),
                               "range": mv.range, "angle": mv.angle, "mtype": mv.type,
                               "n": n, "fx": "flygonsonic"})

    # --- E Fossa / Fossa Trappola / Battito d'Ali --------------------------------------------
    def _cast_flygondig(self, p, mv, rank, origin, tgt, dirv):
        if p.dashlock_until > self.time:
            return
        dest = self._clamp_to_wall(origin, self._flygon_point(origin, tgt, mv.range))
        dest, _ = self._intercept_dash(p, origin, dest)
        dur = float(mv.effects.get("dig", 1.0))
        self._flygon_start_move(p, mv, rank, origin, dest, dur, "dig")
        p.flygon_dig_until = self.time + dur
        self.fx_events.append({"kind": "area", "c": (origin.x, origin.y), "radius": 0.8,
                               "mtype": "Ground", "fx": "flygondigin"})

    def _flygon_hop_dest(self, origin, tgt, rng, hop) -> Vec2:
        """Battito d'Ali: fin dove arriva il balzo. Scavalca i muri spessi al più
        `hop` tile; davanti a un muro più spesso si ferma prima."""
        d = tgt - origin
        L = min(d.length(), rng)
        if L < 0.1:
            return Vec2(origin.x, origin.y)
        u = d.normalized()
        g = self.world.grid
        n = int(L * 8) + 1
        last_ok = Vec2(origin.x, origin.y)
        run = 0.0
        for i in range(1, n + 1):
            pt = origin + u * (L * i / n)
            if not (0.0 <= pt.x < g.width and 0.0 <= pt.y < g.height):
                break
            if g.is_walkable_point(pt.x, pt.y):
                last_ok = pt
                run = 0.0
            else:
                run += L / n
                if run > hop + 0.25:   # tolleranza del campionamento
                    break
        return last_ok

    def _cast_flygonwing(self, p, mv, rank, origin, tgt, dirv):
        if p.dashlock_until > self.time:
            return
        fx = mv.effects
        dest = self._flygon_hop_dest(origin, tgt, mv.range, float(fx.get("wall_hop", 2.0)))
        dest, _ = self._intercept_dash(p, origin, dest)
        dur = float(fx.get("flight", 0.45))
        self._flygon_start_move(p, mv, rank, origin, dest, dur, "wing")
        self.fx_events.append({"kind": "area", "c": (origin.x, origin.y), "radius": 0.8,
                               "mtype": "Flying", "fx": "flygonwing"})

    def _flygon_start_move(self, p, mv, rank, a, b, dur, kind) -> None:
        now = self.time
        p.stop()
        p.aa_active = False
        p.channel_until = max(p.channel_until, now + dur)
        self._apply_untargetable(p, dur)
        self.flygon_digs.append({"pid": p.id, "a": Vec2(a.x, a.y), "b": Vec2(b.x, b.y),
                                 "pos": Vec2(a.x, a.y), "start": now, "end": now + dur,
                                 "team": p.team, "kind": kind, "mv": mv, "rank": rank})

    def _update_flygon_digs(self) -> None:
        now = self.time
        keep = []
        for dg in self.flygon_digs:
            p = self.world.get(dg["pid"])
            if p is None or not p.alive:
                if p is not None:
                    p.air_z = 0.0
                continue
            span = max(0.05, dg["end"] - dg["start"])
            u = max(0.0, min(1.0, (now - dg["start"]) / span))
            if dg["kind"] == "wing" and p.untargetable_until < dg["end"] - 0.02:
                # abbattuto in volo (Stramontante...): cade dov'è, sul lato di partenza
                p.air_z = 0.0
                p.pos = self._nearest_walkable(p.pos, dg["a"])
                p.channel_until = now
                continue
            p.pos = dg["a"] + (dg["b"] - dg["a"]) * u
            dg["pos"] = Vec2(p.pos.x, p.pos.y)
            p.stop()
            if dg["kind"] == "wing":
                p.air_z = 4.0 * 0.9 * u * (1.0 - u)
            if u < 1.0:
                keep.append(dg)
                continue
            p.pos = self._nearest_walkable(Vec2(dg["b"].x, dg["b"].y), dg["a"])
            p.air_z = 0.0
            p.channel_until = now
            p.untargetable_until = min(p.untargetable_until, now)
            self._flygon_emerge(p, dg)
        self.flygon_digs = keep

    def _flygon_emerge(self, p, dg) -> None:
        """Fine di Fossa/Battito d'Ali: danno ad area all'arrivo (+ Fossa Trappola)."""
        mv, rank = dg["mv"], dg["rank"]
        c = Vec2(p.pos.x, p.pos.y)
        for e in self._flygon_area(p.team, c, mv.radius):
            self._hit(p, mv, rank, e)
        self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": mv.radius,
                               "mtype": mv.type,
                               "fx": "flygonwingland" if dg["kind"] == "wing" else "flygondigout"})
        fx = mv.effects
        if not fx.get("leave_pit"):
            return
        if p.stage >= 2:   # Flygon: niente fosse, sabbia che rallenta per 2 s
            sd = fx.get("sand", {})
            self.flygon_sands.append({"c": c, "r": float(sd.get("radius", 1.3)), "team": p.team,
                                      "start": self.time, "end": self.time + float(sd.get("duration", 2.0)),
                                      "mult": float(sd.get("mult", 0.7))})
            return
        qmv = self._flygon_pit_move(p)
        if qmv is not None:
            self._flygon_add_pit(p, c, qmv)

    def _update_flygon_sands(self) -> None:
        now = self.time
        keep = []
        for s in self.flygon_sands:
            if now >= s["end"]:
                continue
            for e in self._flygon_area(s["team"], s["c"], s["r"], pokemon_only=True):
                if not flygon_levitates(e):
                    self._apply_slow(e, s["mult"], 0.25)
            keep.append(s)
        self.flygon_sands = keep

    # --- R Tempesta di Sabbia ------------------------------------------------------------
    def _cast_flygonstorm(self, p, mv, rank, origin, tgt, dirv):
        c = self._nearest_walkable(self._flygon_point(origin, tgt, mv.range), origin)
        fx = mv.effects
        self.flygon_storms = [s for s in self.flygon_storms if s["caster_id"] != p.id]
        self.flygon_storms.append({
            "c": c, "r": mv.radius, "team": p.team, "caster_id": p.id, "start": self.time,
            "end": self.time + float(fx.get("duration", 7.0)), "next": self.time + STORM_TICK,
            "dps": mv.power_at(rank), "slow": float(fx.get("storm_slow", 0.85)),
            "speed": float(fx.get("speed", 1.3)), "ambush": float(fx.get("ambush", 1.4))})
        self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": mv.radius,
                               "mtype": "Ground", "fx": "flygonstorm"})

    def _flygon_storm_of(self, p):
        """La Tempesta di Sabbia di `p` che lo contiene, o None."""
        for s in self.flygon_storms:
            if s["caster_id"] == p.id and p.pos.dist(s["c"]) <= s["r"]:
                return s
        return None

    def _update_flygon_storms(self) -> None:
        now = self.time
        keep = []
        for s in self.flygon_storms:
            caster = self.world.get(s["caster_id"])
            if now >= s["end"] or caster is None:
                continue
            tick = now >= s["next"]
            if tick:
                s["next"] += STORM_TICK
            for e in self.world.pokemons():
                if (e.team == s["team"] or not e.alive or e.is_decoy
                        or e.pos.dist(s["c"]) > s["r"]):
                    continue
                e.sandblind_until = now + 0.3   # vista ridotta a 2 tile (_update_status)
                self._apply_slow(e, s["slow"], 0.3)
                if tick and caster.alive and e.untargetable_until <= now:
                    self._flygon_tick = True
                    try:
                        self._deal_damage(caster, e, s["dps"], dmg_type=None)
                    finally:
                        self._flygon_tick = False
            keep.append(s)
        self.flygon_storms = keep

    def _flygon_dmg_mult(self, attacker, target) -> float:
        """Spirito del Deserto: +40% al primo colpo dopo essere sparito; ogni colpo
        lo rende visibile per 1 s (non il danno della tempesta)."""
        if (self._flygon_tick or not isinstance(attacker, Pokemon)
                or attacker.passive_id != DESERT_ID
                or getattr(target, "team", attacker.team) == attacker.team):
            return 1.0
        m = 1.0
        if attacker.flygon_ambush:
            s = self._flygon_storm_of(attacker)
            m = s["ambush"] if s is not None else 1.4
            attacker.flygon_ambush = False
            self.fx_events.append({"kind": "area", "c": (target.pos.x, target.pos.y), "radius": 0.8,
                                   "mtype": "Ground", "fx": "flygonambush"})
        attacker.flygon_reveal_until = self.time + REVEAL_TIME
        attacker.desert_hide = None
        return m

    def _flygon_speed_mult(self, p) -> float:
        if p.passive_id == DESERT_ID and self.flygon_storms:
            s = self._flygon_storm_of(p)
            if s is not None:
                return s["speed"]
        return 1.0

    def _flygon_desert_tick(self, p) -> None:
        now = self.time
        s = self._flygon_storm_of(p) if p.alive else None
        prev = p.desert_hide
        if s is not None and p.flygon_reveal_until <= now:
            p.desert_hide = (round(s["c"].x, 2), round(s["c"].y, 2), s["r"])
        else:
            p.desert_hide = None
        if prev is None and p.desert_hide is not None:
            p.flygon_ambush = True   # appena sparito: il prossimo colpo fa +40%
        if s is None:
            p.flygon_ambush = False

    # --- R Sabbiotomba Gigante -----------------------------------------------------------
    def _cast_flygontomb(self, p, mv, rank, origin, tgt, dirv):
        c = self._nearest_walkable(self._flygon_point(origin, tgt, mv.range), origin)
        fx = mv.effects
        now = self.time
        dur = float(fx.get("duration", 3.0))
        for e in self._flygon_area(p.team, c, mv.radius, pokemon_only=True):
            if self._flygon_pit_ok(e):
                self._hit(p, mv, rank, e)
        self.sand_pits.append({"c": Vec2(c.x, c.y), "r": mv.radius, "team": p.team,
                               "caster_id": p.id, "born": now, "armed_at": now, "end": now + dur,
                               "active_until": now + dur, "big": True, "trap": True, "hid": False,
                               "rev": [], "active": dur, "slow": float(fx.get("grab_slow", 0.5)),
                               "pull": float(fx.get("pull", 1.5)), "seed": p.id})
        self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": mv.radius,
                               "mtype": "Ground", "fx": "flygontomb"})

    # --- tick ----------------------------------------------------------------------------
    def _update_flygon(self, dt: float) -> None:
        if self.flygon_digs:
            self._update_flygon_digs()
        if self.flygon_quakes:
            self._update_flygon_quakes()
        if self.flygon_storms:
            self._update_flygon_storms()
        if self.flygon_sands:
            self._update_flygon_sands()
        for p in self.world.pokemons():
            if not is_flygon_line(p):
                if p.desert_hide is not None:
                    p.desert_hide = None
                continue
            if p.stage >= 2 and any(s["caster_id"] == p.id and not s["big"]
                                    for s in self.sand_pits):
                # Flygon: le fosse di Trapinch/Vibrava spariscono
                self.sand_pits = [s for s in self.sand_pits
                                  if s["caster_id"] != p.id or s["big"]]
            if p.passive_id == DESERT_ID:
                self._flygon_desert_tick(p)
        if self.sand_pits:
            self._update_flygon_pits(dt)

    # --- bot ------------------------------------------------------------------------------
    def _bot_flygon_cast(self, p, target) -> bool:
        """Fosse e mosse senza potenza: le altre le lancia l'IA generica."""
        if not isinstance(target, Pokemon) or not is_flygon_line(p):
            return False
        d = p.pos.dist(target.pos)
        ms = p.moveset.get("Q")
        mv = ms.chosen if ms is not None else None
        if (mv is not None and mv.shape == "flygonpit" and ms.ready and ms.rank > 0
                and d <= mv.range):
            # davanti al bersaglio, nella direzione in cui corre
            lead = target.pos + (target.pos - p.pos).normalized() * 0.6 if d > 0.1 else target.pos
            p.pending_cast = ("Q", lead.x, lead.y)
            return True
        ms = p.moveset.get("W")
        mv = ms.chosen if ms is not None else None
        if (mv is not None and mv.shape == "flygonsonic" and ms.ready and ms.rank > 0
                and d <= mv.range * 0.85):
            p.pending_cast = ("W", target.pos.x, target.pos.y)
            return True
        ms = p.moveset.get("R")
        mv = ms.chosen if ms is not None else None
        if mv is not None and ms.ready and ms.rank > 0 and ms.unlocked and d <= mv.range:
            if mv.shape == "flygonstorm" and d <= 4.0 and p.hp >= 0.35 * p.max_hp:
                p.pending_cast = ("R", target.pos.x, target.pos.y)
                return True
            if mv.shape == "flygontomb":
                p.pending_cast = ("R", target.pos.x, target.pos.y)
                return True
        return False
