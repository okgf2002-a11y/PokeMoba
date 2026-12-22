"""Regole della linea Larvesta > Volcarona (jungler mago che cresce tenendo il ritmo).

Puro: nessun pygame. Mixin di Match (engine/match.py) come Toxapex. Il client legge
`volc_zones` (visibili a TUTTI), `volc_ash`, `volc_trails` e i campi `volc_*`,
`quark_*` delle unità.

Danno tutto speciale (attacchi base compresi), tranne Slither Wing. Gli aumenti di
Att. Sp. (Braci, Eledanza, bonus di Iron Moth) moltiplicano il DANNO speciale, come
per Glimmora: nel modello del gioco eff_sp_attack è solo quello degli oggetti.

Passive:
  - Braci (tutta la linea, forme comprese): +1 per campo ripulito (ultimo colpo),
    uccisione o assist, max 5; ognuna +4% Att. Sp. e +2% velocità. -1 ogni 40 s
    senza guadagnarne, -2 morendo.
  - Corpodifuoco (Volcarona, non le sue forme): chi la colpisce in corpo a corpo ha
    il 30% di scottarsi; 6 s di attesa per nemico, da quando la scottatura riesce.
  - +25% di danno ai neutrali (tutta la linea).

Mosse: Q Scaglie Ardenti (cono + zona a ventaglio che brucia: NON scotta) / Ondata di
Brace / Nido di Fuoco; W Ronzio (suono; x2 su chi è scottato o dentro una zona che
brucia della squadra) / Eco Vibrante / Assorbilinfa; E Volo Rovente (scavalca muri
fino a 2 tile) / Eledanza / Scia di Cenere.

R: due PARADOSSI (engine/paradox.py, blocco "forms" di larvesta.json) di 8 s, 12 e
+30% alla statistica più alta se accesi: Slither Wing col Sole, Iron Moth in un
campo elettrico.
"""
from __future__ import annotations

import math

from engine import rng as random

from . import paradox
from .entities import Pokemon, Wild
from .hitshapes import in_cone
from .moves import Move
from .vec import Vec2

BRACI_ID = "braci"                   # Larvesta
FIRE_ID = "corpodifuoco"             # Volcarona: Braci + Corpodifuoco
SLITHER_ID = "volcslither"           # Slither Wing
MOTH_ID = "volcmoth"                 # Iron Moth
VOLC_PASSIVES = {BRACI_ID, FIRE_ID, SLITHER_ID, MOTH_ID}
VOLC_SPECIAL = {BRACI_ID, FIRE_ID, MOTH_ID}      # attacchi base speciali
FORM_IDS = {SLITHER_ID, MOTH_ID}

BRACI_MAX = 5
BRACI_SPA = 0.04
BRACI_SPEED = 0.02
BRACI_DECAY = 40.0
BRACI_DEATH = 2
WILD_MULT = 1.25
BODY_CHANCE = 0.30
BODY_CD = 6.0
BODY_BURN = 3.0
AA_MULT = 0.95                       # penalità da tiratore (come Glimmora)
ZONE_TICK = 0.5
WING_GAP = 0.18                      # tra un colpo d'ala e l'altro
LEAP_DUR = 0.28
TRAIL_EVERY = 0.22
# Oggetto meteo dell'altra R: bot e auto-acquisto non lo comprano.
WRONG_ROCK = {"volcancient": "electric_seed", "volcfuture": "heat_rock"}


def is_volc(p) -> bool:
    return getattr(p, "passive_id", "") in VOLC_PASSIVES


def _p(v) -> Vec2:
    return Vec2(v.x, v.y)


class VolcaronaMixin:
    LINE = {
        "passives": frozenset(VOLC_PASSIVES),
        "init": "_init_volc",
        "update": "_update_volc",
        "precheck": "_volc_precheck",
        "cast": "_volc_cast",
        "bot_cast": "_bot_volc_cast",
        "speed_mult": "_volc_speed_mult",
        "net": {
            "lists": {"volc_ash": "c", "volc_trails": "c"},
            "shared": ("volc_zones",),
            "me": ("volc_braci",),
        },
    }

    def _init_volc(self) -> None:
        self.volc_zones: list[dict] = []    # ventagli che bruciano (Q)
        self.volc_ash: list[dict] = []      # Scia di Cenere (E)
        self.volc_trails: list[dict] = []   # nubi velenose dietro a Iron Moth
        self._volc_combos: list[dict] = []  # Slither Wing: colpi d'ala in corso
        self._volc_leaps: list[dict] = []   # Slither Wing: balzi in corso

    def _volc_fx(self, c, fx, radius, mtype="Fire", **kw) -> None:
        self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": radius,
                               "mtype": mtype, "fx": fx, **kw})

    # --- dispatcher --------------------------------------------------------------
    def _volc_cast(self, p, mv, rank, origin, tgt, dirv) -> bool:
        fn = {"volcfan": self._cast_volcfan, "volcbuzz": self._cast_volcbuzz,
              "volcdash": self._cast_volcdash, "volcparadox": self._cast_volcparadox,
              "volcwings": self._cast_volcwings, "volcleech": self._cast_volcleech,
              "volcleap": self._cast_volcleap, "volcbeam": self._cast_volcbeam,
              "volcsludge": self._cast_volcsludge}.get(mv.shape)
        if fn is None:
            return False
        fn(p, mv, rank, origin, tgt, dirv)
        return True

    def _volc_precheck(self, p, mv, tgt) -> bool:
        """Le mosse a bersaglio di Slither Wing non partono a vuoto."""
        if mv.shape in ("volcdash", "volcleap") and p.dashlock_until > self.time:
            return False
        if mv.shape in ("volcleech", "volcleap"):
            return self._cinc_pick(p, tgt, mv.range) is not None
        return True

    # --- moltiplicatori ------------------------------------------------------------
    def _volc_spa_mult(self, p) -> float:
        if not is_volc(p):
            return 1.0
        m = (1.0 + BRACI_SPA * p.volc_braci) * paradox.boost_mult(p, "sp_attack")
        return m * p.volc_dance[0] if p.volc_dance_until > self.time else m

    def _volc_aa_power(self, u) -> float:
        return (u.stats.sp_attack * AA_MULT + u.eff_sp_attack()) * self._volc_spa_mult(u)

    def _volc_convert(self, p) -> None:
        """Slither Wing: l'Att. Sp. bonus degli oggetti diventa Attacco."""
        if p.passive_id != SLITHER_ID:
            return
        spa = p.item_bonus.pop("sp_attack", 0.0)
        if spa:
            p.item_bonus["attack"] = p.item_bonus.get("attack", 0.0) + spa

    def _volc_speed_mult(self, p) -> float:
        if not is_volc(p):
            return 1.0
        m = 1.0 + BRACI_SPEED * p.volc_braci
        return m * p.volc_dance[2] if p.volc_dance_until > self.time else m

    def _volc_wild_mult(self, attacker, target) -> float:
        return WILD_MULT if isinstance(target, Wild) and is_volc(attacker) else 1.0

    def _volc_in_fire(self, team, e) -> bool:
        """`e` è dentro una zona che brucia della squadra `team`?"""
        return any(z["team"] == team and in_cone(e.pos, getattr(e, "radius", 0.0), z["c"],
                                                 z["dir"], z["range"], z["half"])
                   for z in self.volc_zones)

    def _volc_move_mult(self, caster, target, mv) -> float:
        if not is_volc(caster):
            return 1.0
        m = 1.0
        if mv.shape == "volcbuzz" and (getattr(target, "burn_until", -1.0) > self.time
                                       or self._volc_in_fire(caster.team, target)):
            m *= float(mv.effects.get("burn_mult", 2.0))
        if isinstance(target, Wild):
            m *= float(mv.effects.get("wild_mult", 1.0))   # Nido di Fuoco
        return m

    # --- Braci -----------------------------------------------------------------------
    def _volc_gain(self, p) -> None:
        if not is_volc(p) or p.is_decoy:
            return
        p.volc_braci = min(BRACI_MAX, p.volc_braci + 1)
        p.volc_braci_until = self.time + BRACI_DECAY
        if p.alive:
            self._volc_fx(p.pos, "volcgain", 0.8, src=p.id, n=p.volc_braci)

    def _volc_on_wild_death(self, victim, killer) -> None:
        if (isinstance(killer, Pokemon) and is_volc(killer) and victim.kind == "camp"
                and self.jungle.camp_cleared_by(victim)):
            self._volc_gain(killer)

    def _volc_on_takedown(self, killer, assisters) -> None:
        for p in ([killer] if killer is not None else []) + list(assisters):
            self._volc_gain(p)

    def _volc_on_death(self, p) -> None:
        if not is_volc(p):
            return
        p.volc_braci = max(0, p.volc_braci - BRACI_DEATH)
        p.volc_dance_until = -1.0
        p.volc_spdef_mult = 1.0
        if p.passive_id in FORM_IDS:
            self._volc_leave(p)

    # --- Corpodifuoco ------------------------------------------------------------------
    def _volc_on_contact(self, attacker, target) -> None:
        if (getattr(target, "passive_id", "") != FIRE_ID or not isinstance(attacker, Pokemon)
                or attacker.team == target.team or attacker.is_decoy or target.is_decoy
                or target.volc_burn_cd.get(attacker.id, -1.0) > self.time
                or random.random() >= BODY_CHANCE):
            return
        self._apply_burn(target, attacker, BODY_BURN)
        if attacker.burn_until > self.time:   # non se è immune agli stati
            target.volc_burn_cd[attacker.id] = self.time + BODY_CD

    def _volc_on_move(self, caster, target, mv) -> None:
        if (getattr(target, "passive_id", "") == FIRE_ID
                and self._is_contact_move(caster, target, mv)):
            self._volc_on_contact(caster, target)

    # --- Q: Scaglie Ardenti --------------------------------------------------------------
    def _cast_volcfan(self, p, mv, rank, origin, tgt, dirv):
        self._cast_cone(p, mv, rank, origin, dirv)
        b = mv.effects.get("burn_zone") or {}
        # Stesso id della mossa (Metronomo, Bendascelta), ma i tick non lo fanno crescere.
        tick = Move(mv.slot, mv.max_rank, {
            "id": mv.id, "name": mv.name, "type": mv.type, "category": mv.category,
            "shape": "volcburn", "power": b.get("power", [7, 11, 15, 19]),
            "ratio": b.get("ratio", 0.06), "tick": True,
            "effects": {"wild_mult": mv.effects.get("wild_mult", 1.0)}})
        self.volc_zones.append({
            "c": _p(origin), "dir": _p(dirv), "range": mv.range, "half": _half(mv),
            "team": p.team, "caster_id": p.id, "start": self.time,
            "end": self.time + float(b.get("duration", 3.0)) + 1e-6,
            "next": self.time + ZONE_TICK, "mv": tick, "rank": rank})

    def _update_volc_zones(self) -> None:
        keep = []
        for z in self.volc_zones:
            src = self.world.get(z["caster_id"])
            if src is None:
                continue
            if self.time >= z["next"] and z["next"] <= z["end"]:
                z["next"] += ZONE_TICK
                for e in list(self._combat_hash.query_radius(z["c"].x, z["c"].y,
                                                             z["range"] + 1.5)):
                    if (self._cinc_foe_ok(src, e) and in_cone(e.pos, e.radius, z["c"], z["dir"],
                                                              z["range"], z["half"])):
                        self._hit(src, z["mv"], z["rank"], e)
            if self.time < z["end"]:
                keep.append(z)
        self.volc_zones = keep

    # --- W: Ronzio ----------------------------------------------------------------------
    def _cast_volcbuzz(self, p, mv, rank, origin, tgt, dirv):
        self._cast_cone(p, mv, rank, origin, dirv)

    # --- E: Volo Rovente, Eledanza, Scia di Cenere; scatti di Iron Moth ---------------------
    def _cast_volcdash(self, p, mv, rank, origin, tgt, dirv):
        fx = mv.effects
        hop = float(fx.get("wall_hop", 0.0))
        if hop > 0.0:
            dest = self._flygon_hop_dest(origin, tgt, mv.range, hop)
        else:
            dest = self._clamp_to_wall(origin, origin + dirv * min(origin.dist(tgt), mv.range))
        dest, _ = self._intercept_dash(p, origin, dest)
        p.pos = dest
        p.stop()
        self.fx_events.append({"kind": "dash", "a": (origin.x, origin.y),
                               "b": (dest.x, dest.y), "mtype": mv.type, "hit": False})
        d = fx.get("dance")
        if d:
            p.volc_dance = (float(d["spa"]), float(d["spd"]), float(d["speed"]))
            p.volc_dance_until = self.time + float(d.get("duration", 4.0))
            self._volc_fx(dest, "volcdance", 1.2, src=p.id)
        ash = fx.get("ash")
        if ash and origin.dist(dest) > 0.3:
            self.volc_ash.append({
                "a": _p(origin), "b": _p(dest), "c": (origin + dest) * 0.5, "team": p.team,
                "w": float(ash.get("width", 0.7)), "mult": float(ash.get("mult", 0.7)),
                "start": self.time, "end": self.time + float(ash.get("duration", 3.0))})

    def _update_volc_ash(self) -> None:
        self.volc_ash = [s for s in self.volc_ash if self.time < s["end"]]
        for s in self.volc_ash:
            for e in self.world.pokemons():
                if (e.team != s["team"] and e.alive and e.untargetable_until <= self.time
                        and self._point_seg_dist(e.pos, s["a"], s["b"]) <= s["w"] + e.radius):
                    self._apply_slow(e, s["mult"], 0.3)

    # --- R: paradossi ---------------------------------------------------------------------------
    def _cast_volcparadox(self, p, mv, rank, origin, tgt, dirv):
        if p.passive_id in FORM_IDS:
            return
        fd = paradox.form_data(mv.effects.get("form"))
        if not fd:
            return
        p.volc_saved = paradox.enter_form(self, p, fd)
        p.volc_form_until = self.time + float(mv.effects.get("duration", 8.0))
        p.volc_dance_until = -1.0        # Eledanza è di Volcarona
        p.volc_last, p.volc_trail_at = _p(p.pos), self.time
        self._volc_fx(origin, mv.fx, 1.4, mv.type, src=p.id)
        self._volc_boost(p)              # il campo dell'oggetto c'è già

    def _volc_boost(self, p) -> None:
        lit = (paradox.in_sun if p.passive_id == SLITHER_ID
               else paradox.in_electric_field)(self, p.pos)
        if lit and paradox.boost(self, p):
            p.volc_form_until = max(p.volc_form_until, p.quark_until)
            self._volc_fx(p.pos, "volcboost", 1.3, src=p.id,
                          sun=p.passive_id == SLITHER_ID)

    def _volc_leave(self, p) -> None:
        sv, p.volc_saved, p.volc_form_until = p.volc_saved, None, -1.0
        for lp in self._volc_leaps:
            if lp["pid"] == p.id:        # la forma finisce a mezz'aria: scende qui
                p.air_z = 0.0
                p.channel_until = self.time
                p.pos = self._nearest_walkable(p.pos, lp["a"])
        self._volc_combos = [c for c in self._volc_combos if c["pid"] != p.id]
        self._volc_leaps = [c for c in self._volc_leaps if c["pid"] != p.id]
        if sv:
            paradox.leave_form(self, p, sv)
            self._volc_fx(p.pos, "volcback", 1.2, src=p.id)

    # Slither Wing -----------------------------------------------------------------------------
    def _cast_volcwings(self, p, mv, rank, origin, tgt, dirv):
        """Tripla Ala: tre colpi davanti a sé (seguono Slither Wing), il terzo lancia
        in aria."""
        self._volc_combos.append({"pid": p.id, "dir": _p(dirv), "n": 0, "at": self.time,
                                  "mv": mv, "rank": rank})
        self._update_volc_combos()

    def _update_volc_combos(self) -> None:
        keep = []
        for c in self._volc_combos:
            p = self.world.get(c["pid"])
            if p is None or not p.alive or self._immobile(p):
                continue
            if self.time + 1e-6 < c["at"]:
                keep.append(c)
                continue
            mv = c["mv"]
            c["n"] += 1
            c["at"] += WING_GAP
            last = c["n"] >= int(mv.effects.get("hits", 3))
            for e in list(self._combat_hash.query_radius(p.pos.x, p.pos.y, mv.range + 1.5)):
                if not self._cinc_foe_ok(p, e) or not in_cone(e.pos, e.radius, p.pos, c["dir"],
                                                              mv.range, _half(mv)):
                    continue
                if self._hit(p, mv, c["rank"], e) and last and isinstance(e, Pokemon):
                    self._apply_airborne(e, float(mv.effects.get("lift", 0.5)), 0.8)
            self.fx_events.append({"kind": "cone", "o": (p.pos.x, p.pos.y),
                                   "dir": (c["dir"].x, c["dir"].y), "range": mv.range,
                                   "angle": mv.angle, "mtype": mv.type, "fx": "volcwing",
                                   "n": c["n"], "src": p.id})
            if not last:
                keep.append(c)
        self._volc_combos = keep

    def _cast_volcleech(self, p, mv, rank, origin, tgt, dirv):
        e = self._cinc_pick(p, tgt, mv.range)
        if e is not None:
            a = _p(e.pos)
            if self._hit(p, mv, rank, e):    # cura: effects.heal_self_ratio
                self.fx_events.append({"kind": "area", "c": (a.x, a.y), "radius": 0.8,
                                       "mtype": mv.type, "fx": "volcleechhit",
                                       "to": p.id, "o": (p.pos.x, p.pos.y)})

    def _cast_volcleap(self, p, mv, rank, origin, tgt, dirv):
        e = self._cinc_pick(p, tgt, mv.range)
        if e is None:
            return
        away = origin - e.pos
        away = away.normalized() if away.length() > 1e-6 else dirv * -1.0
        dest = self._nearest_walkable(e.pos + away * (e.radius + p.radius + 0.1), origin)
        dest, cut = self._intercept_dash(p, origin, dest)
        p.stop()
        p.channel_until = max(p.channel_until, self.time + LEAP_DUR)
        self._volc_leaps.append({"pid": p.id, "tid": None if cut else e.id, "a": _p(origin),
                                 "b": dest, "start": self.time, "mv": mv, "rank": rank})

    def _update_volc_leaps(self) -> None:
        keep = []
        for lp in self._volc_leaps:
            p = self.world.get(lp["pid"])
            if p is None or not p.alive:
                continue
            u = min(1.0, (self.time - lp["start"]) / LEAP_DUR)
            if self._immobile(p):            # controllato in volo: cade dov'è
                p.air_z = 0.0
                p.channel_until = self.time
                p.pos = self._nearest_walkable(p.pos, lp["a"])
                continue
            p.pos = lp["a"] + (lp["b"] - lp["a"]) * u
            p.air_z = 4.0 * 0.9 * u * (1.0 - u)
            p.stop()
            if u < 1.0:
                keep.append(lp)
                continue
            p.air_z = 0.0
            p.channel_until = self.time
            e = self.world.get(lp["tid"]) if lp["tid"] is not None else None
            if (e is not None and e.alive
                    and e.pos.dist(p.pos) <= e.radius + p.radius + 1.2):   # non è scappato
                self._hit(p, lp["mv"], lp["rank"], e)
            self._volc_fx(p.pos, "volcland", 1.1, lp["mv"].type, src=p.id)
        self._volc_leaps = keep

    # Iron Moth ----------------------------------------------------------------------------------
    def _cast_volcbeam(self, p, mv, rank, origin, tgt, dirv):
        self._cast_delibeam(p, mv, rank, origin, tgt, dirv)

    def _cast_volcsludge(self, p, mv, rank, origin, tgt, dirv):
        self._cast_area(p, mv, rank, origin, tgt)

    def _volc_trail(self, p) -> None:
        """Muovendosi lascia nubi che avvelenano."""
        last, p.volc_last = p.volc_last, _p(p.pos)
        if last is None or self.time < p.volc_trail_at or last.dist(p.pos) < 0.02:
            return
        p.volc_trail_at = self.time + TRAIL_EVERY
        t = paradox.form_data(994).get("trail", {})
        self.volc_trails.append({
            "c": _p(p.pos), "r": float(t.get("radius", 0.7)), "team": p.team, "caster_id": p.id,
            "start": self.time, "end": self.time + float(t.get("duration", 2.5)),
            "seed": (p.cast_seq * 7 + int(self.time * 10)) % 97})

    def _update_volc_trails(self) -> None:
        self.volc_trails = [t for t in self.volc_trails if self.time < t["end"]]
        d = paradox.form_data(994).get("trail", {})
        done = set()
        for t in self.volc_trails:
            src = self.world.get(t["caster_id"])
            if src is None:
                continue
            for e in self.world.pokemons():
                if (e.id in done or e.team == t["team"] or not e.alive or e.is_decoy
                        or e.untargetable_until > self.time
                        or e.pos.dist(t["c"]) > t["r"] + e.radius):
                    continue
                done.add(e.id)
                if e.poison_until <= self.time:
                    e.poison_dps = 0.0        # avanzo di un veleno già finito
                dps = ((float(d.get("dps", 10.0)) + float(d.get("dps_lvl", 1.5)) * src.level
                        + float(d.get("ratio", 0.05)) * src.eff_sp_attack())
                       * self._volc_spa_mult(src))
                self._apply_poison(e, src, dps, float(d.get("poison", 2.0)))

    # --- ciclo ------------------------------------------------------------------------------------
    def _update_volc(self, dt: float) -> None:
        now = self.time
        if self._volc_combos:
            self._update_volc_combos()
        if self._volc_leaps:
            self._update_volc_leaps()
        if self.volc_zones:
            self._update_volc_zones()
        if self.volc_ash:
            self._update_volc_ash()
        for p in self.world.pokemons():
            if not is_volc(p) or p.is_decoy:
                continue
            if p.volc_braci and now >= p.volc_braci_until:
                p.volc_braci -= 1
                p.volc_braci_until = now + BRACI_DECAY
            p.volc_spdef_mult = p.volc_dance[1] if p.volc_dance_until > now else 1.0
            if p.passive_id not in FORM_IDS:
                continue
            if not p.alive or p.volc_form_until <= now:
                self._volc_leave(p)
                continue
            if not p.quark_active:
                self._volc_boost(p)
            if p.passive_id == MOTH_ID:
                self._volc_trail(p)
        if self.volc_trails:
            self._update_volc_trails()

    # --- bot e acquisti -------------------------------------------------------------------------------
    def _volc_skip_item(self, p, iid) -> bool:
        """Scelta la R, la roccia dell'altro paradosso non serve più."""
        if iid not in ("heat_rock", "electric_seed") or not is_volc(p):
            return False
        ms = p.moveset.get("R")
        mv = ms.chosen if ms is not None else None
        return mv is not None and WRONG_ROCK.get(mv.fx) == iid

    def _bot_volc_cast(self, p, target) -> bool:
        """R nella mischia, E per chiudere o scappare; Q, W e il resto li lancia
        l'IA generica (Q prima di W: il Ronzio trova la zona accesa)."""
        if not isinstance(target, Pokemon):
            return False
        d = p.pos.dist(target.pos)

        def ready(slot):
            ms = p.moveset.get(slot)
            return ms.chosen if ms is not None and ms.ready and ms.rank > 0 else None

        def cast(slot, pt):
            p.pending_cast = (slot, pt.x, pt.y)
            return True

        away = p.pos + (p.pos - target.pos).normalized() * 4.0
        mv = ready("R")
        if mv is not None and mv.shape == "volcparadox" and p.hp > 0.35 * p.max_hp:
            if d <= (3.5 if mv.effects.get("form") == 988 else 6.5):
                return cast("R", p.pos)
        mv = ready("E")
        if mv is not None and mv.shape == "volcdash":
            if d <= 3.0 and p.hp < 0.45 * p.max_hp:
                return cast("E", away)
            if p.passive_id == MOTH_ID:
                return d <= 2.0 and cast("E", away)
            if 5.0 < d <= 8.0 and p.hp > 0.6 * p.max_hp and target.hp < 0.6 * target.max_hp:
                return cast("E", target.pos)
        return False


def _half(mv) -> float:
    return math.radians(mv.angle)
