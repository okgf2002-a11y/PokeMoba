"""Regole della linea Pichu (Pichu > Pikachu > Raichu / Raichu di Alola, o resta
Pikachu): mago mobile da mid lane, TUTTO il danno scala con l'Att. Sp.

Puro: nessun pygame. Mixin di Match (engine/match.py) come Delibird: usa lo
stesso stato (self.time, self.world, self.fx_events, _combat_hash, _hit...).
Il client legge le liste `pika_bolts`, `pika_marks`, `pika_beams` del Match e i
campi `pika_*` delle unità.

Passive (tutta la linea):
  - Guance Elettriche: contatore 0-100, +4 al secondo in movimento, +10 a ogni
    colpo (attacco base o mossa) su un Pokémon nemico. A 100 la prossima Q, W o
    E fa +40% di danno e lo consuma (al lancio).
  - Statico: chi colpisce il Pokémon con un attacco base in corpo a corpo ha il
    25% di probabilità di restare paralizzato 1 s (al massimo una volta ogni 6 s
    per nemico).
In più, per forma:
  - Pichu, Elettricità Incontrollata: ogni mossa ha il 20% di probabilità di
    togliergli il 3% degli HP massimi (non lo manda mai KO).
  - Raichu, Parafulmine: le mosse Elettro nemiche che colpiscono entro 4 tile da
    lui colpiscono LUI al posto degli altri; non subisce danno e ottiene +20% Att.
    Sp. per 4 s.
  - Raichu di Alola, Surfasfalto: nel fiume e sotto la pioggia (globale o
    locale) +40% velocità e attraversa le unità.

Pietratuono (oggetto attivabile, data/items.json): solo Pikachu dal liv.8 senza
Pietrastante. Canalizza 1,5 s fermo (interrotta da un controllo subito: stordito,
paralizzato, addormentato, congelato, in aria, affascinato, spaventato,
provocato, silenziato), poi si consuma e decide la forma: nel fiume Raichu di
Alola, altrimenti Raichu (requires.pika_stone, engine/evolution.py).
L'ultimate resta quella dello stesso stile ("keep_choice"), con grado e ricarica.
Elettropalla tenuta da Pikachu: +50% Attacco e Att. Sp. totali.
"""
from __future__ import annotations

from engine import rng as random

from .entities import Minion, Pokemon, Structure, Wild
from .hitshapes import first_contact, free_length, in_cone, line_hit
from .moves import Move
from .vec import Vec2

PICHU_ID = "elettricitaincontrollata"
PIKA_ID = "guanceelettriche"
RAICHU_ID = "parafulmine"
ALOLA_ID = "surfasfalto"
PIKA_PASSIVES = {PICHU_ID, PIKA_ID, RAICHU_ID, ALOLA_ID}

CHEEKS_MAX = 100.0
CHEEKS_MOVE = 4.0          # al secondo in movimento
CHEEKS_HIT = 10.0          # a colpo su un Pokémon nemico
CHEEKS_MULT = 1.4          # prossima Q/W/E a contatore pieno
STATIC_CHANCE = 0.25
STATIC_DUR = 1.0
STATIC_CD = 6.0
WILD_CHANCE = 0.20         # Elettricità Incontrollata
WILD_FRAC = 0.03
ROD_RADIUS = 4.0           # Parafulmine
ROD_MULT = 1.2
ROD_DUR = 4.0
SURF_SPEED = 1.4           # Surfasfalto
BALL_MULT = 1.5            # Elettropalla di Pikachu
AA_MULT = 0.9              # attacco base speciale (scintille), penalità da distanza
STONE_ID = "thunder_stone"
STONE_TIME = 1.5
STONE_LEVEL = 8
BOT_STONE_SAFE = 7.0       # i bot usano la Pietratuono senza nemici entro 7 tile

PIKA_SHAPES = ("pikabolt", "pikawave", "pikathunder", "pikatail", "pikadash", "pikavolt",
               "pikabeam", "pikadischarge", "pikazap", "pikasurf", "pikapsychic")
_TARGETS = (Pokemon, Minion, Structure, Wild)


def is_pika(p) -> bool:
    return getattr(p, "passive_id", "") in PIKA_PASSIVES


class PikachuMixin:
    LINE = {
        "passives": frozenset(PIKA_PASSIVES),
        "init": "_init_pika",
        "update": "_update_pika",
        "precheck": "_pika_precheck",
        "cast": "_pika_cast",
        "speed_mult": "_pika_speed_mult",
        "net": {
            "lists": {"pika_bolts": "pos", "pika_marks": "c", "pika_beams": "pos"},
            "moving": ("pika_bolts",),
            "unit_flags": {"pika_stone_form": "", "pika_surf": False},
            "me": ("pika_cheeks",),
        },
    }

    def _init_pika(self) -> None:
        self.pika_bolts: list[dict] = []   # Tuonoshock / Fulmine / Ondashock in volo
        self.pika_marks: list[dict] = []   # Tuono e Psichico in arrivo
        self.pika_beams: list[dict] = []   # Diecimilavolt in carica
        self.pika_rides: list[dict] = []   # Locomovolt / Cavalcaonda in corsa
        self._pika_hit_moves: dict = {}    # mosse con "hit_type" (danno di un altro tipo)

    # --- moltiplicatori e agganci del Match -------------------------------------------
    def _pika_has_ball(self, p) -> bool:
        """Elettropalla: vale solo per Pikachu (non Pichu né i Raichu)."""
        return p.passive_id == PIKA_ID and "light_ball" in p.items

    def _pika_spa_mult(self, caster) -> float:
        if not isinstance(caster, Pokemon) or not is_pika(caster):
            return 1.0
        m = BALL_MULT if caster.pika_ball else 1.0
        if caster.pika_rod_active:
            m *= ROD_MULT
        return m

    def _pika_aa_power(self, u) -> float:
        return (u.stats.sp_attack * AA_MULT + u.eff_sp_attack()) * self._pika_spa_mult(u)

    def _pika_speed_mult(self, p) -> float:
        m = SURF_SPEED if p.pika_surf else 1.0
        if p.pika_discharge_until > self.time:
            ms = p.moveset.get("R")
            mv = ms.chosen if ms else None
            m *= float(mv.effects.get("speed", 1.3)) if mv is not None else 1.3
        return m

    def _pika_move_mult(self, caster, target, mv) -> float:
        bvp = mv.effects.get("bonus_vs_paralyzed")   # Megavolt: +50% sui paralizzati
        if bvp and isinstance(target, Pokemon) and target.root_until > self.time:
            return float(bvp)
        return 1.0

    def _pika_cheek(self, p, amount: float) -> None:
        if is_pika(p):
            p.pika_cheeks = min(CHEEKS_MAX, p.pika_cheeks + amount)

    def _pika_on_hit(self, caster, target, mv) -> None:
        """Guance Elettriche: +10 a ogni colpo di una mossa su un Pokémon nemico."""
        if (isinstance(caster, Pokemon) and is_pika(caster) and isinstance(target, Pokemon)
                and target.team != caster.team and not target.is_decoy):
            self._pika_cheek(caster, CHEEKS_HIT)

    def _pika_after_aa(self, u, tgt) -> None:
        """Attacco base a segno: Guance Elettriche (+10) e Statico."""
        if not isinstance(u, Pokemon) or not isinstance(tgt, Pokemon) or u.team == tgt.team:
            return
        if is_pika(u) and not tgt.is_decoy:
            self._pika_cheek(u, CHEEKS_HIT)
        if is_pika(tgt) and tgt.alive and u.alive and not u.is_decoy:
            from .basic_attack import is_melee
            if not is_melee(u):
                return
            now = self.time
            if tgt.pika_static_cd.get(u.id, -1.0) > now:
                return
            if random.random() < STATIC_CHANCE:
                tgt.pika_static_cd[u.id] = now + STATIC_CD
                self._apply_root(u, STATIC_DUR)
                self.fx_events.append({"kind": "buff", "c": (u.pos.x, u.pos.y), "radius": 0.6,
                                       "mtype": "Electric", "fx": "pikastatic",
                                       "a": (tgt.pos.x, tgt.pos.y)})

    def _pika_lightning_rod(self, caster, target, mv) -> bool:
        """Parafulmine: una mossa Elettro nemica che colpisce entro 4 tile da un
        Raichu viene assorbita da lui (nessun danno, +20% Att. Sp. per 4 s).
        True = il bersaglio originale non viene colpito."""
        if mv.type != "Electric" or not isinstance(caster, Pokemon):
            return False
        tp = getattr(target, "pos", None)
        if tp is None or getattr(target, "team", -1) == caster.team:
            return False
        best, bd = None, ROD_RADIUS
        for r in self.world.pokemons():
            if (r.passive_id != RAICHU_ID or not r.alive or r.is_decoy
                    or r.team == caster.team):
                continue
            d = r.pos.dist(tp)
            if d <= bd:
                best, bd = r, d
        if best is None:
            return False
        now = self.time
        fresh = best.pika_rod_until < now + ROD_DUR - 0.05
        best.pika_rod_until = now + ROD_DUR
        best.pika_rod_active = True
        if fresh or target is best:
            self.fx_events.append({"kind": "buff", "c": (best.pos.x, best.pos.y), "radius": 0.9,
                                   "mtype": "Electric", "fx": "pikarod",
                                   "a": (tp.x, tp.y)})
        return True

    # --- lancio ------------------------------------------------------------------------
    def _pika_precheck(self, p, mv, tgt) -> bool:
        if mv.shape not in PIKA_SHAPES:
            return True
        if p.pika_stone_until > self.time:
            return False   # sta canalizzando la Pietratuono
        if mv.shape == "pikazap":
            return self._pika_zap_target(p, mv, tgt) is not None
        return True

    def _pika_cast(self, p, mv, rank, origin, tgt, dirv) -> bool:
        fn = {"pikabolt": self._cast_pikabolt, "pikawave": self._cast_pikawave,
              "pikathunder": self._cast_pikathunder, "pikatail": self._cast_pikatail,
              "pikadash": self._cast_pikadash, "pikavolt": self._cast_pikavolt,
              "pikabeam": self._cast_pikabeam, "pikadischarge": self._cast_pikadischarge,
              "pikazap": self._cast_pikazap, "pikasurf": self._cast_pikasurf,
              "pikapsychic": self._cast_pikapsychic}.get(mv.shape)
        if fn is None:
            return False
        boost = 1.0
        if is_pika(p) and mv.slot in ("Q", "W", "E") and p.pika_cheeks >= CHEEKS_MAX:
            boost = CHEEKS_MULT   # Guance Elettriche cariche: +40% e si svuotano
            p.pika_cheeks = 0.0
            self.fx_events.append({"kind": "buff", "c": (p.pos.x, p.pos.y), "radius": 0.8,
                                   "mtype": "Electric", "fx": "pikacheeks"})
        fn(p, mv, rank, origin, tgt, dirv, boost)
        if p.passive_id == PICHU_ID and random.random() < WILD_CHANCE:
            # Elettricità Incontrollata: la scarica torna indietro (mai KO).
            p.hp = max(1.0, p.hp - WILD_FRAC * p.max_hp)
            p.last_damaged_at = self.time
            self.fx_events.append({"kind": "buff", "c": (p.pos.x, p.pos.y), "radius": 0.6,
                                   "mtype": "Electric", "fx": "pikawild"})
        return True

    def _pika_move_for_hit(self, mv) -> Move:
        """Agilità: la mossa è Psico, ma lo scatto colpisce come Rapidattacco (Normale)."""
        ht = mv.d.get("hit_type")
        if not ht:
            return mv
        key = (mv.id, ht)
        alt = self._pika_hit_moves.get(key)
        if alt is None:
            alt = self._pika_hit_moves[key] = Move(slot=mv.slot, max_rank=mv.max_rank,
                                                   d={**mv.d, "type": ht})
        return alt

    def _pika_hit(self, p, mv, rank, e, mult: float = 1.0) -> None:
        """Colpo di una mossa della linea: danno (con l'eventuale +40% delle Guance) e
        paralisi a probabilità ("paralyze": {chance, duration})."""
        self._hit(p, self._pika_move_for_hit(mv), rank, e, mult)
        par = mv.effects.get("paralyze")
        if (par and isinstance(e, Pokemon) and e.alive and not e.is_decoy
                and e.team != p.team and e.untargetable_until <= self.time
                and random.random() < float(par.get("chance", 0.2))):
            self._apply_root(e, float(par.get("duration", 1.0)))
            self.fx_events.append({"kind": "buff", "c": (e.pos.x, e.pos.y), "radius": 0.6,
                                   "mtype": "Electric", "fx": "paralyzed"})

    def _pika_foes(self, p, c, r):
        """Nemici (unità colpibili) entro r da c, corpo compreso."""
        out = []
        for e in self._combat_hash.query_radius(c.x, c.y, r + 1.0):
            if e.team == p.team or not getattr(e, "alive", False) or not isinstance(e, _TARGETS):
                continue
            if c.dist(e.pos) <= r + getattr(e, "radius", 0.0):
                out.append(e)
        return out

    def _pika_point(self, origin, tgt, rng):
        to = tgt - origin
        d = to.length()
        if d > rng:
            return origin + to.normalized() * rng
        return Vec2(tgt.x, tgt.y)

    def _pika_rain_at(self, c) -> bool:
        if self.jungle.weather == "rain":
            return True
        return any(c.dist(rz["center"]) <= rz["radius"] for rz in self.rain_zones)

    # --- Q: Tuonoshock / Fulmine / Ondashock ----------------------------------------------
    def _cast_pikabolt(self, p, mv, rank, origin, tgt, dirv, boost):
        homing = None
        hr = float(mv.effects.get("homing", 0.0))
        if hr > 0.0:
            # Ondashock: insegue il Pokémon nemico più vicino al punto mirato.
            aim = self._pika_point(origin, tgt, mv.range)
            best, bd = None, hr
            for e in self.world.pokemons():
                if (e.team == p.team or not e.alive or e.untargetable_until > self.time
                        or not self.vision.is_enemy_visible(p.team, e.id)
                        or e.pos.dist(origin) > mv.range + 1.5):
                    continue
                d = e.pos.dist(aim)
                if d <= bd:
                    best, bd = e, d
            if best is not None:
                homing = best.id
        self.pika_bolts.append({
            "pos": Vec2(origin.x, origin.y), "dir": Vec2(dirv.x, dirv.y), "speed": mv.speed,
            "left": mv.range + (4.0 if homing is not None else 0.0), "r": mv.radius,
            "team": p.team, "caster_id": p.id, "mv": mv, "rank": rank, "mult": boost,
            "homing": homing, "fx": mv.fx, "big": boost > 1.0})
        self.fx_events.append({"kind": "buff", "c": (origin.x, origin.y), "radius": 0.4,
                               "mtype": mv.type, "fx": "pikamuzzle",
                               "dir": (dirv.x, dirv.y)})

    def _update_pika_bolts(self, dt: float) -> None:
        self.pika_bolts = self._tox_screen(self.pika_bolts, dt)   # cupole (linea Mareanie)
        keep = []
        grid = self.world.grid
        for b in self.pika_bolts:
            caster = self.world.get(b["caster_id"])
            if caster is None:
                continue
            prev = Vec2(b["pos"].x, b["pos"].y)
            step = min(b["speed"] * dt, b["left"])
            if b["homing"] is not None:
                t = self.world.get(b["homing"])
                if (t is None or not t.alive or t.untargetable_until > self.time):
                    self.fx_events.append({"kind": "area", "c": (prev.x, prev.y), "radius": 0.4,
                                           "mtype": "Electric", "fx": "pikaboltfizzle"})
                    continue
                to = t.pos - prev
                dist = to.length()
                if dist <= step + t.radius + b["r"]:
                    self._pika_hit(caster, b["mv"], b["rank"], t, b["mult"])
                    self.fx_events.append({"kind": "area", "c": (t.pos.x, t.pos.y),
                                           "radius": 0.6, "mtype": "Electric",
                                           "fx": "pikabolthit"})
                    continue
                b["dir"] = to.normalized()
                b["pos"] = prev + b["dir"] * step
                b["left"] = max(0.5, b["left"] - step * 0.5)   # non si perde: insegue
                keep.append(b)
                continue
            free = free_length(grid, prev, b["dir"], step)
            hit, go = None, free
            for e in self._combat_hash.query_radius(prev.x, prev.y, step + b["r"] + 2.0):
                if e.team == b["team"] or not getattr(e, "alive", False):
                    continue
                if not isinstance(e, _TARGETS):
                    continue
                if isinstance(e, Pokemon) and e.untargetable_until > self.time:
                    continue
                t = first_contact(e.pos, b["r"] + getattr(e, "radius", 0.0), prev, b["dir"], free)
                if t is not None and (hit is None or t < go):
                    hit, go = e, t
            b["pos"] = prev + b["dir"] * go
            b["left"] -= step
            if hit is not None:
                self._pika_hit(caster, b["mv"], b["rank"], hit, b["mult"])
                self.fx_events.append({"kind": "area", "c": (b["pos"].x, b["pos"].y),
                                       "radius": 0.6, "mtype": "Electric", "fx": "pikabolthit"})
                continue
            if free < step or b["left"] <= 0.0:
                self.fx_events.append({"kind": "area", "c": (b["pos"].x, b["pos"].y),
                                       "radius": 0.4, "mtype": "Electric", "fx": "pikaboltfizzle"})
                continue
            keep.append(b)
        self.pika_bolts = keep

    # --- W: Tuononda / Tuono / Codacciaio ------------------------------------------------------
    def _cast_pikawave(self, p, mv, rank, origin, tgt, dirv, boost):
        c = self._pika_point(origin, tgt, mv.range)
        for e in self._pika_foes(p, c, mv.radius):
            self._pika_hit(p, mv, rank, e, boost)
        self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": mv.radius,
                               "mtype": mv.type, "a": (origin.x, origin.y)})

    def _cast_pikathunder(self, p, mv, rank, origin, tgt, dirv, boost):
        c = self._pika_point(origin, tgt, mv.range)
        rain = self._pika_rain_at(c)
        delay = 0.0 if rain else float(mv.effects.get("delay", 0.75))
        mark = {"c": c, "radius": mv.radius, "start": self.time, "at": self.time + delay,
                "team": p.team, "caster_id": p.id, "mv": mv, "rank": rank, "mult": boost,
                "kind": "thunder", "rain": rain}
        if delay <= 0.0:
            self._pika_resolve_mark(mark)
        else:
            self.pika_marks.append(mark)

    def _cast_pikatail(self, p, mv, rank, origin, tgt, dirv, boost):
        import math
        half = math.radians(mv.angle)
        for e in self._combat_hash.query_radius(origin.x, origin.y, mv.range + 2.0):
            if e.team == p.team or not getattr(e, "alive", False) or not isinstance(e, _TARGETS):
                continue
            if in_cone(e.pos, getattr(e, "radius", 0.0), origin, dirv, mv.range, half):
                self._pika_hit(p, mv, rank, e, boost)
        self.fx_events.append({"kind": "cone", "o": (origin.x, origin.y), "dir": (dirv.x, dirv.y),
                               "range": mv.range, "angle": mv.angle, "mtype": mv.type})

    # --- E: Rapidattacco / Agilità / Doppioteam -------------------------------------------------
    def _cast_pikadash(self, p, mv, rank, origin, tgt, dirv, boost):
        if p.dashlock_until > self.time:   # Cucitombra: niente scatti
            return
        to = tgt - origin
        dist = min(max(to.length(), mv.range * 0.6), mv.range)
        dest = self._clamp_to_wall(origin, origin + dirv * dist)
        dest, _ = self._intercept_dash(p, origin, dest)
        if mv.effects.get("clone"):
            # Doppioteam: il clone parte da qui e corre in avanti per 3 s.
            dur = float(mv.effects["clone"])
            self._spawn_decoy(p, dirv, dur)
            d = next((q for q in self.world.pokemons() if q.is_decoy
                      and q.decoy_until >= self.time + dur - 1e-6 and q.team == p.team
                      and q.pos.dist(origin) < 0.05), None)
            if d is not None:
                far = self._nearest_walkable(origin + dirv * (p.move_speed_base * dur), origin)
                d.set_path([far])
        span = origin.dist(dest)
        for e in self._combat_hash.query_radius((origin.x + dest.x) / 2, (origin.y + dest.y) / 2,
                                                span + mv.radius + 1.0):
            if e.team == p.team or not getattr(e, "alive", False) or not isinstance(e, _TARGETS):
                continue
            if self._point_seg_dist(e.pos, origin, dest) <= mv.radius + getattr(e, "radius", 0.0):
                self._pika_hit(p, mv, rank, e, boost)
        p.pos = dest
        p.stop()
        self._apply_support(p, mv, rank, dest)   # Agilità: scatto di velocità
        self.fx_events.append({"kind": "dash", "a": (origin.x, origin.y),
                               "b": (dest.x, dest.y), "mtype": mv.type})

    # --- R di Pikachu: Locomovolt / Diecimilavolt --------------------------------------------
    def _pika_start_ride(self, p, mv, rank, dirv, length, kind):
        p.stop()
        p.aa_active = False
        self.pika_rides.append({"caster_id": p.id, "dir": Vec2(dirv.x, dirv.y), "left": length,
                                "speed": mv.speed, "kind": kind, "hit": set(), "mv": mv,
                                "rank": rank, "team": p.team})
        p.channel_until = max(p.channel_until, self.time + length / max(1.0, mv.speed) + 0.1)

    def _cast_pikavolt(self, p, mv, rank, origin, tgt, dirv, boost):
        if p.dashlock_until > self.time:   # Cucitombra: niente scatti
            return
        self._pika_start_ride(p, mv, rank, dirv, mv.range, "volt")
        self.fx_events.append({"kind": "buff", "c": (origin.x, origin.y), "radius": 1.0,
                               "mtype": mv.type, "fx": "pikavoltstart"})

    def _cast_pikabeam(self, p, mv, rank, origin, tgt, dirv, boost):
        delay = float(mv.effects.get("delay", 0.5))
        end = self._beam_end(origin, dirv, mv.range)
        self.pika_beams.append({"pos": Vec2(origin.x, origin.y), "dir": Vec2(dirv.x, dirv.y),
                                "len": origin.dist(end), "w": mv.radius, "start": self.time,
                                "at": self.time + delay, "team": p.team, "caster_id": p.id,
                                "mv": mv, "rank": rank})
        p.stop()
        p.channel_until = max(p.channel_until, self.time + delay)
        p.root_until = max(p.root_until, self.time + delay)

    def _update_pika_beams(self) -> None:
        now = self.time
        keep = []
        for b in self.pika_beams:
            if now < b["at"]:
                keep.append(b)
                continue
            p = self.world.get(b["caster_id"])
            if p is None or not p.alive:
                continue
            o, d = b["pos"], b["dir"]
            for e in self._combat_hash.query_radius(o.x + d.x * b["len"] / 2,
                                                    o.y + d.y * b["len"] / 2, b["len"] / 2 + 2.0):
                if e.team == p.team or not getattr(e, "alive", False) or not isinstance(e, _TARGETS):
                    continue
                if line_hit(e.pos, getattr(e, "radius", 0.0), o, d, b["len"], b["w"]) is not None:
                    self._pika_hit(p, b["mv"], b["rank"], e)
            end = o + d * b["len"]
            self.fx_events.append({"kind": "projectile", "a": (o.x, o.y), "b": (end.x, end.y),
                                   "mtype": "Electric", "fx": "pikabeam", "w": b["w"], "side": p.team})
        self.pika_beams = keep

    # --- R di Raichu: Scarica / Megavolt ------------------------------------------------------
    def _cast_pikadischarge(self, p, mv, rank, origin, tgt, dirv, boost):
        dur = float(mv.effects.get("duration", 3.0))
        p.pika_discharge_until = self.time + dur
        p.pika_discharge_next = self.time
        self.fx_events.append({"kind": "buff", "c": (origin.x, origin.y), "radius": mv.radius,
                               "mtype": mv.type, "fx": "pikadischargestart"})

    def _pika_discharge_tick(self, p) -> None:
        ms = p.moveset.get("R")
        mv = ms.chosen if ms else None
        if mv is None or mv.shape != "pikadischarge":
            p.pika_discharge_until = -1.0
            return
        for e in self._pika_foes(p, p.pos, mv.radius):
            self._pika_hit(p, mv, ms.rank, e)
        self.fx_events.append({"kind": "area", "c": (p.pos.x, p.pos.y), "radius": mv.radius,
                               "mtype": "Electric", "fx": "pikadischarge"})

    def _pika_zap_target(self, p, mv, tgt):
        """Megavolt: il Pokémon nemico visibile entro gittata più vicino al mirino."""
        best, bd = None, mv.radius + 1e-6
        for e in self.world.pokemons():
            if (e.team == p.team or not e.alive or e.untargetable_until > self.time
                    or not self.vision.is_enemy_visible(p.team, e.id)
                    or e.pos.dist(p.pos) > mv.range + e.radius):
                continue
            d = e.pos.dist(tgt)
            if d <= bd:
                best, bd = e, d
        if best is None:   # mirino lontano: il più vicino a Raichu, se a portata
            cands = [e for e in self.world.pokemons()
                     if e.team != p.team and e.alive and e.untargetable_until <= self.time
                     and self.vision.is_enemy_visible(p.team, e.id)
                     and e.pos.dist(p.pos) <= mv.range + e.radius
                     and e.pos.dist(tgt) <= mv.range]
            best = min(cands, key=lambda e: e.pos.dist(tgt), default=None)
        return best

    def _cast_pikazap(self, p, mv, rank, origin, tgt, dirv, boost):
        t = self._pika_zap_target(p, mv, tgt)
        if t is None:
            return
        self.fx_events.append({"kind": "projectile", "a": (origin.x, origin.y),
                               "b": (t.pos.x, t.pos.y), "mtype": mv.type, "fx": "pikazap",
                               "par": t.root_until > self.time})
        self._pika_hit(p, mv, rank, t)

    # --- R di Raichu di Alola: Cavalcaonda / Psichico -------------------------------------------
    def _cast_pikasurf(self, p, mv, rank, origin, tgt, dirv, boost):
        if p.dashlock_until > self.time:   # Cucitombra: niente scatti
            return
        river = self._river_at(origin)   # fiume o Marea (Dondozo)
        length = float(mv.effects.get("river_range", mv.range)) if river else mv.range
        self._pika_start_ride(p, mv, rank, dirv, length, "surf")
        self.fx_events.append({"kind": "buff", "c": (origin.x, origin.y), "radius": 1.0,
                               "mtype": mv.type, "fx": "pikasurfstart"})

    def _cast_pikapsychic(self, p, mv, rank, origin, tgt, dirv, boost):
        c = self._pika_point(origin, tgt, mv.range)
        self.pika_marks.append({"c": c, "radius": mv.radius, "start": self.time,
                                "at": self.time + float(mv.effects.get("delay", 0.5)),
                                "team": p.team, "caster_id": p.id, "mv": mv, "rank": rank,
                                "mult": 1.0, "kind": "psychic", "rain": False})

    def _pika_resolve_mark(self, m) -> None:
        p = self.world.get(m["caster_id"])
        if p is None:
            return
        mv = m["mv"]
        for e in self._pika_foes(p, m["c"], m["radius"]):
            if m["kind"] == "psychic" and isinstance(e, Pokemon):
                self._apply_airborne(e, float(mv.effects.get("lift", 1.5)), 1.2)
            self._pika_hit(p, mv, m["rank"], e, m["mult"])
        self.fx_events.append({"kind": "area", "c": (m["c"].x, m["c"].y), "radius": m["radius"],
                               "mtype": mv.type, "fx": "pikathunderstrike" if m["kind"] == "thunder"
                               else "pikapsychicburst"})

    def _update_pika_marks(self) -> None:
        now = self.time
        keep = []
        for m in self.pika_marks:
            if now < m["at"]:
                keep.append(m)
            else:
                self._pika_resolve_mark(m)
        self.pika_marks = keep

    # --- corse: Locomovolt / Cavalcaonda --------------------------------------------------------
    def _update_pika_rides(self, dt: float) -> None:
        keep = []
        grid = self.world.grid
        now = self.time
        for r in self.pika_rides:
            p = self.world.get(r["caster_id"])
            if p is None or not p.alive:
                continue
            if self._immobile(p) or p.root_until > now and p.channel_until <= now:
                p.channel_until = now
                continue   # fermato da un controllo
            prev = Vec2(p.pos.x, p.pos.y)
            step = min(r["speed"] * dt, r["left"])
            free = free_length(grid, prev, r["dir"], step)
            mv = r["mv"]
            done = free < step - 1e-6
            go = free
            if r["kind"] == "volt":
                # Locomovolt: si ferma sul PRIMO Pokémon nemico toccato.
                hit, ht = None, free
                for e in self._combat_hash.query_radius(prev.x, prev.y, step + 3.0):
                    if (not isinstance(e, Pokemon) or e.team == p.team or not e.alive
                            or e.untargetable_until > now):
                        continue
                    t = first_contact(e.pos, mv.radius + e.radius, prev, r["dir"], free)
                    if t is not None and (hit is None or t < ht):
                        hit, ht = e, t
                if hit is not None:
                    p.pos = prev + r["dir"] * ht
                    self._pika_hit(p, mv, r["rank"], hit)
                    self.fx_events.append({"kind": "area", "c": (hit.pos.x, hit.pos.y),
                                           "radius": 1.2, "mtype": "Electric", "fx": "pikavolthit"})
                    p.channel_until = now
                    p.stop()
                    continue
            else:
                # Cavalcaonda: colpisce tutti i nemici sul percorso, una volta ciascuno.
                seg_end = prev + r["dir"] * go
                for e in self._combat_hash.query_radius((prev.x + seg_end.x) / 2,
                                                        (prev.y + seg_end.y) / 2, step + 2.0):
                    if (e.team == p.team or not getattr(e, "alive", False)
                            or not isinstance(e, _TARGETS) or e.id in r["hit"]):
                        continue
                    if self._point_seg_dist(e.pos, prev, seg_end) <= mv.radius + getattr(e, "radius", 0.0):
                        r["hit"].add(e.id)
                        self._pika_hit(p, mv, r["rank"], e)
            p.pos = prev + r["dir"] * go
            p.stop()
            r["left"] -= step
            self.fx_events.append({"kind": "dash", "a": (prev.x, prev.y), "b": (p.pos.x, p.pos.y),
                                   "mtype": "Electric", "fx": "pikavolttrail" if r["kind"] == "volt"
                                   else "pikasurftrail"})
            if done or r["left"] <= 1e-6:
                p.channel_until = now
                continue
            keep.append(r)
        self.pika_rides = keep

    # --- Pietratuono -----------------------------------------------------------------------------
    def _pika_stone_ok(self, p) -> bool:
        return (p.passive_id == PIKA_ID and p.alive and p.level >= STONE_LEVEL
                and "everstone" not in p.items and p.pika_stone_until <= self.time
                and not p.pika_stone and not self._immobile(p)
                and p.silence_until <= self.time)

    def _pika_use_stone(self, p) -> bool:
        """Attiva la Pietratuono (da use_item): canalizzazione di 1,5 s, ferma."""
        if not self._pika_stone_ok(p):
            return False
        now = self.time
        river = self._river_at(p.pos)   # fiume o Marea (Dondozo)
        p.pika_stone_form = "alola" if river else "raichu"
        p.pika_stone_start = now
        p.pika_stone_until = now + STONE_TIME
        p.stop()
        p.aa_active = False
        p.recalling = False
        p.channel_until = max(p.channel_until, p.pika_stone_until)
        p.root_until = max(p.root_until, p.pika_stone_until)
        p._pika_stone_root = p.root_until
        self.fx_events.append({"kind": "buff", "c": (p.pos.x, p.pos.y), "radius": 1.0,
                               "mtype": "Electric", "fx": "pikastone", "form": p.pika_stone_form})
        return True

    def _pika_stone_interrupted(self, p) -> bool:
        t = self.time
        return (p.stun_until > t or p.sleep_until > t or p.frozen_until > t
                or p.airborne_until > t or p.charm_until > t or p.fear_until > t
                or p.taunt_until > t or p.silence_until > t or p.confuse_until > t
                or p.root_until > getattr(p, "_pika_stone_root", -1.0) + 1e-6)

    def _pika_stone_end(self, p) -> None:
        now = self.time
        if abs(p.root_until - getattr(p, "_pika_stone_root", -9.0)) < 1e-6:
            p.root_until = now
        p.channel_until = min(p.channel_until, now)
        p.pika_stone_until = -1.0
        p._pika_stone_root = -1.0

    def _update_pika_stone(self, p) -> None:
        now = self.time
        if not p.alive or p.passive_id != PIKA_ID or self._pika_stone_interrupted(p):
            form = p.pika_stone_form
            self._pika_stone_end(p)
            p.pika_stone_form = ""
            if p.alive:
                self.fx_events.append({"kind": "buff", "c": (p.pos.x, p.pos.y), "radius": 0.8,
                                       "mtype": "Electric", "fx": "pikastonefail", "form": form})
            return
        if now < p.pika_stone_until:
            return
        form = p.pika_stone_form
        self._pika_stone_end(p)
        if STONE_ID in p.items:
            self._consume_item(p, STONE_ID)
        if STONE_ID in (p.rec_items or ()):   # i bot non la ricomprano
            p.rec_items = [i for i in p.rec_items if i != STONE_ID]
        p.pika_stone = form          # _update_evolution (stesso tick) fa evolvere
        p.pika_stone_form = ""
        self.fx_events.append({"kind": "buff", "c": (p.pos.x, p.pos.y), "radius": 1.6,
                               "mtype": "Psychic" if form == "alola" else "Electric",
                               "fx": "pikaevolve", "form": form})

    def _pika_bot_stone(self, p) -> None:
        if not (p.is_bot and not p.bot_standin and STONE_ID in p.items and self._pika_stone_ok(p)):
            return
        for e in self.world.pokemons():
            if e.team != p.team and e.alive and e.pos.dist(p.pos) <= BOT_STONE_SAFE:
                return
        self.use_item(p, p.items.index(STONE_ID))

    # --- ciclo --------------------------------------------------------------------------------------
    def _update_pika(self, dt: float) -> None:
        if self.pika_bolts:
            self._update_pika_bolts(dt)
        if self.pika_marks:
            self._update_pika_marks()
        if self.pika_beams:
            self._update_pika_beams()
        if self.pika_rides:
            self._update_pika_rides(dt)
        now = self.time
        for p in self.world.pokemons():
            if not is_pika(p) or p.is_decoy:
                continue
            if p.is_bot and not p.__dict__.get("_pika_bot_path"):
                # I bot scelgono a caso la strada: Pietratuono (Raichu) o Elettropalla
                # (resta Pikachu); l'altro oggetto esce dai consigliati.
                p.__dict__["_pika_bot_path"] = True
                drop = "light_ball" if random.random() < 0.7 else STONE_ID
                p.rec_items = [i for i in (p.rec_items or ()) if i != drop]
            # Guance Elettriche: +4 al secondo in movimento.
            if p.alive and p.pika_last_x >= 0.0:
                dx, dy = p.pos.x - p.pika_last_x, p.pos.y - p.pika_last_y
                if dx * dx + dy * dy > (0.2 * dt) ** 2:
                    self._pika_cheek(p, CHEEKS_MOVE * dt)
            p.pika_last_x, p.pika_last_y = p.pos.x, p.pos.y
            p.pika_rod_active = p.pika_rod_until > now
            if p.pika_stone_until > -1.0 and p.pika_stone_form:
                self._update_pika_stone(p)
            elif p.passive_id == PIKA_ID and p.level >= STONE_LEVEL:
                self._pika_bot_stone(p)
            # Surfasfalto (Raichu di Alola): fiume o pioggia -> più veloce e "fantasma".
            # (_update_status lo rende "fantasma": attraversa le unità.)
            p.pika_surf = p.passive_id == ALOLA_ID and p.alive and self._in_rain(p)
            # Scarica (Raichu): colpi ogni 0,5 s attorno a sé.
            if p.pika_discharge_until > now and p.alive:
                if now >= p.pika_discharge_next:
                    ms = p.moveset.get("R")
                    tick = float(ms.chosen.effects.get("tick", 0.5)) if ms and ms.chosen else 0.5
                    p.pika_discharge_next = now + tick
                    self._pika_discharge_tick(p)
            elif not p.alive:
                p.pika_discharge_until = -1.0
