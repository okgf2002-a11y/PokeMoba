"""Regole della linea Snover > Abomasnow (jungler mago da mischia).

Puro: nessun pygame. Mixin di Match (engine/match.py) come Dragapult. Il client legge
`abo_storms` (bufere attive, viste da tutte e due le squadre), `abo_seeds` (semi della
Q, visibili a tutti), `abo_trails` e i campi `abo_*` delle unità.

Passiva Bufera Personale: area di 3 tile che segue Abomasnow, accesa mentre combatte
(infligge danno con mosse o attacchi base, o ne subisce) e per 3 s dopo. NON è un
meteo e non congela. Ogni nemico dentro subisce un colpo Ghiaccio al secondo, +15%
per ogni secondo di fila (fino a +75%); fuori per 2 s, il conto riparte.
La bufera non è una mossa: non passa da _hit, quindi non accende gli effetti degli
oggetti sulle mosse (Carbonella, Assorbisfera, Metronomo). E né i suoi colpi né la
bruciatura di Carbonella contano come "combattere": tengono il conto solo _abo_fight
(mosse e attacchi base) e i danni subiti.

Mosse: Q Semebomba / Radici Gelate / Seme Doppio; W Assorbilinfa (tutti quelli nella
bufera; la accende) / Linfa Profonda / Corteccia; E Sentiero Innevato / Pista Comune /
Pugnogelo; R Grande Inverno (raggio fino a 6) / Velaurora (alleati dentro: -45% danni).
"""
from __future__ import annotations

import math

from . import paradox
from .entities import Minion, Pokemon, Wild
from .moves import Move
from .vec import Vec2

STORM_ID = "buferapersonale"
ABO_PASSIVES = {STORM_ID}

RADIUS, RADIUS_SUN = 3.0, 2.0
WINTER_RADIUS, WINTER_RADIUS_SUN = 6.0, 4.0
WINTER_GROW = 1.0                    # tile al secondo
WINTER_SHRINK = 1.0                  # s per tornare normale
LINGER = 3.0                         # s di bufera dopo l'ultimo scambio
TICK = 1.0
FORGET = 2.0                         # s fuori: il conto riparte
STEP, CAP, WINTER_CAP = 0.15, 0.75, 1.20
WILD_MULT = 1.5
DMG_BASE, DMG_LEVEL, DMG_RATIO = 12.0, 2.5, 0.12
STAB = 1.15
TRAIL_EVERY = 0.2                    # s tra un tratto e l'altro della scia


def is_abo(p) -> bool:
    return getattr(p, "passive_id", "") in ABO_PASSIVES


def _p(v) -> Vec2:
    return Vec2(v.x, v.y)


class AbomasnowMixin:
    LINE = {
        "passives": frozenset(ABO_PASSIVES),
        "init": "_init_abo",
        "update": "_update_abo",
        "cast": "_abo_cast",
        "bot_cast": "_bot_abo_cast",
        "speed_mult": "_abo_speed_mult",
        "net": {
            "lists": {"abo_storms": "eye", "abo_trails": "c"},
            "shared": ("abo_seeds",),
            "unit_flags": {"abo_radius": 0.0, "abo_chill": 0},
        },
    }

    def _init_abo(self) -> None:
        self.abo_storms: list[dict] = []     # rifatta a ogni tick
        self.abo_seeds: list[dict] = []
        self.abo_trails: list[dict] = []
        self._abo_inside: dict = {}          # (Abomasnow, nemico) -> {n, next, seen}

    def _abo_fx(self, c, fx, radius, mtype="Ice", **kw) -> None:
        self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": radius,
                               "mtype": mtype, "fx": fx, **kw})

    def _abo_cast(self, p, mv, rank, origin, tgt, dirv) -> bool:
        fn = {"aboseed": self._cast_aboseed, "aboleech": self._cast_aboleech,
              "abotrail": self._cast_abotrail, "abowinter": self._cast_abowinter,
              "aboaurora": self._cast_aboaurora}.get(mv.shape)
        if fn is None:
            return False
        fn(p, mv, rank, origin, tgt, dirv)
        return True

    # --- Bufera Personale ------------------------------------------------------------
    def _abo_fight(self, caster) -> None:
        """Una mossa o un attacco base di `caster` è andato a segno."""
        if is_abo(caster):
            caster.abo_fight_at = self.time

    def _abo_radius_now(self, p) -> float:
        """Raggio della bufera adesso (0 = spenta)."""
        now = self.time
        if not is_abo(p) or not p.alive or p.is_decoy:
            return 0.0
        sun = paradox.in_sun(self, p.pos)
        base, top = ((RADIUS_SUN, WINTER_RADIUS_SUN) if sun else (RADIUS, WINTER_RADIUS))
        if p.abo_winter_until > now:
            p.abo_peak = min(top, base + WINTER_GROW * max(0.0, now - p.abo_winter_at))
            return p.abo_peak
        left = 1.0 - (now - p.abo_winter_until) / WINTER_SHRINK
        if left > 0.0 and p.abo_winter_at >= 0.0:
            return min(top, base + max(0.0, p.abo_peak - base) * left)
        if (now - max(p.abo_fight_at, p.last_damaged_at) <= LINGER
                or p.abo_aurora_until > now):
            return base
        return 0.0

    def _abo_foe_ok(self, team, e) -> bool:
        return (e.team != team and getattr(e, "alive", False)
                and isinstance(e, (Pokemon, Minion, Wild))
                and not (isinstance(e, Pokemon) and e.untargetable_until > self.time))

    def _abo_foes_in(self, p, r) -> list:
        return [e for e in self._combat_hash.query_radius(p.pos.x, p.pos.y, r + 1.5)
                if self._abo_foe_ok(p.team, e) and e.pos.dist(p.pos) <= r + e.radius]

    def _abo_storm_hit(self, p, e, n) -> None:
        """Un colpo della bufera: danno speciale Ghiaccio, senza effetti da mossa."""
        cap = WINTER_CAP if p.abo_winter_until > self.time else CAP
        raw = ((DMG_BASE + DMG_LEVEL * p.level + DMG_RATIO * p.eff_sp_attack())
               * p.ability_mult * STAB * (1.0 + min(cap, STEP * n))
               * self.jungle.weather_damage_mult("Ice"))
        if isinstance(e, Pokemon):
            raw *= self.types.moba_multiplier("Ice", e.types)
        elif isinstance(e, Wild):
            raw *= WILD_MULT
        prev, self._dmg_label = self._dmg_label, "Bufera Personale"
        try:
            self._deal_damage(p, e, self._mitigate_hit(p, e, raw, magic=True), dmg_type="Ice")
        finally:
            self._dmg_label = prev
        self._abo_fx(e.pos, "abotick", 0.5, tgt=e.id, n=n)

    def _abo_eye(self, p, r) -> Vec2:
        """Un punto della bufera che la squadra nemica vede (il centro, se può): la
        visione e la rete filtrano la bufera su questo."""
        see = self.vision.is_tile_visible
        for k in range(17):
            a, q = k * math.tau / 8, (0.0 if k == 0 else 0.5 if k <= 8 else 0.95) * r
            pt = Vec2(p.pos.x + math.cos(a) * q, p.pos.y + math.sin(a) * q)
            if see(1 - p.team, int(pt.x), int(pt.y)):
                return pt
        return _p(p.pos)

    def _update_abo_storms(self) -> None:
        now, storms = self.time, []
        for p in self.world.pokemons():
            p.abo_chill = 0
            if not is_abo(p):
                continue
            r = p.abo_radius = self._abo_radius_now(p)
            if r <= 0.0:
                continue
            winter = p.abo_winter_until > now
            storms.append({"c": _p(p.pos), "r": r, "team": p.team, "caster_id": p.id,
                           "eye": self._abo_eye(p, r), "winter": winter,
                           "veil": p.abo_aurora_until > now})
        self.abo_storms = storms
        for z in storms:
            p = self.world.get(z["caster_id"])
            for e in self._abo_foes_in(p, z["r"]):
                if not p.alive:
                    break                    # caduto per un effetto di rimando
                key = (p.id, e.id)
                st = self._abo_inside.get(key)
                if st is None:
                    st = self._abo_inside[key] = {"n": 0, "next": now, "seen": now}
                elif now - st["seen"] >= FORGET:
                    st["n"] = 0
                st["seen"] = now
                if z["winter"] and isinstance(e, Pokemon):
                    self._apply_slow(e, p.abo_winter[0], 0.3)
                if now + 1e-6 >= st["next"]:
                    self._abo_storm_hit(p, e, st["n"])
                    st["n"] += 1
                    st["next"] = now + TICK
        if self._abo_inside:
            cap = round(WINTER_CAP / STEP)
            gone = []
            for key, st in self._abo_inside.items():
                e = self.world.get(key[1])
                if e is None or not getattr(e, "alive", False) or now - st["seen"] >= FORGET:
                    gone.append(key)
                elif isinstance(e, Pokemon):
                    e.abo_chill = max(e.abo_chill, min(cap, st["n"]))
            for key in gone:
                del self._abo_inside[key]

    def _abo_on_death(self, p) -> None:
        """La bufera sparisce subito, con tutto quello che la teneva accesa."""
        if not is_abo(p):
            return
        p.abo_radius = 0.0
        p.abo_fight_at = p.abo_winter_at = p.abo_winter_until = p.abo_aurora_until = -99.0
        p.abo_run_until = p.abo_punch_until = -1.0
        self.abo_storms = [z for z in self.abo_storms if z["caster_id"] != p.id]
        self._abo_inside = {k: v for k, v in self._abo_inside.items() if k[0] != p.id}

    # --- moltiplicatori -------------------------------------------------------------------
    def _abo_aa_power(self, u) -> float:
        return u.stats.sp_attack + u.eff_sp_attack()

    def _abo_dmg_mult(self, target) -> float:
        """Velaurora: gli alleati (e Abomasnow) nella bufera subiscono -45%."""
        if self.abo_storms and isinstance(target, Pokemon):
            for z in self.abo_storms:
                if z["veil"] and z["team"] == target.team:
                    p = self.world.get(z["caster_id"])
                    if p is not None and p.pos.dist(target.pos) <= z["r"] + target.radius:
                        return p.abo_aurora_mult
        return 1.0

    def _abo_slow_taken(self, p, mult) -> float:
        if getattr(p, "abo_winter_until", -1.0) > self.time:
            return 1.0 - (1.0 - mult) * p.abo_winter[4]
        return mult

    def _abo_speed_mult(self, p) -> float:
        m, winter = 1.0, p.abo_winter_until > self.time
        if winter:
            m *= p.abo_winter[2]
        if p.abo_run_until > self.time:
            m *= p.abo_winter[3] if winter else p.abo_run_mult
        elif p.abo_path_until > self.time:
            m *= p.abo_path_mult             # Pista Comune (chi corre già non somma)
        return m

    # --- Q: Semebomba ------------------------------------------------------------------------
    def _cast_aboseed(self, p, mv, rank, origin, tgt, dirv):
        to = tgt - origin
        c = _p(tgt) if to.length() <= mv.range else origin + dirv * mv.range
        fx = mv.effects
        delay = float(fx.get("delay", 0.5))
        self.abo_seeds.append({"c": c, "a": _p(origin), "r": mv.radius, "team": p.team,
                               "caster_id": p.id, "start": self.time, "at": self.time + delay,
                               "core": float(fx.get("center", 0.0)), "twin": bool(fx.get("again")),
                               "n": 0, "mv": mv, "rank": rank})

    def _update_abo_seeds(self) -> None:
        keep = []
        for s in self.abo_seeds:
            p = self.world.get(s["caster_id"])
            if p is None:
                continue
            if self.time + 1e-6 < s["at"]:
                keep.append(s)
                continue
            mv, again = s["mv"], s["mv"].effects.get("again")
            mult = float(again["mult"]) if s["n"] else 1.0
            for e in list(self._combat_hash.query_radius(s["c"].x, s["c"].y, s["r"] + 1.5)):
                d = e.pos.dist(s["c"])
                if (not self._abo_foe_ok(s["team"], e) or d > s["r"] + e.radius
                        or not self._hit(p, mv, s["rank"], e, mult=mult)):
                    continue
                if s["core"] and d <= s["core"] and isinstance(e, Pokemon) and e.alive:
                    self._apply_hit_effects(p, e, {"root": mv.effects["root_center"]})
            self._abo_fx(s["c"], "aboboom", s["r"], "Grass", n=s["n"], cold=bool(s["core"]))
            if again and s["n"] == 0:
                s["n"], s["start"] = 1, self.time
                s["at"] = self.time + float(again["delay"])
                keep.append(s)
        self.abo_seeds = keep

    # --- W: Assorbilinfa ---------------------------------------------------------------------------
    def _cast_aboleech(self, p, mv, rank, origin, tgt, dirv):
        self._abo_fight(p)                   # accende la bufera
        r = self._abo_radius_now(p)
        fx = mv.effects

        def drain(k):
            return Move(mv.slot, mv.max_rank, {**mv.d, "effects": {"heal_self_ratio": k}})
        big, small = drain(float(fx.get("leech", 0.3))), drain(float(fx.get("minor", 0.15)))
        for e in self._abo_foes_in(p, r):
            c = _p(e.pos)
            if self._hit(p, big if isinstance(e, Pokemon) else small, rank, e):
                self._abo_fx(c, "abosap", 0.5, "Grass", to=p.id, o=(p.pos.x, p.pos.y))
        bark = fx.get("bark")
        if bark and p.alive:                 # Corteccia
            self._apply_def_buff(p, float(bark["mult"]), float(bark["duration"]))
        self._abo_fx(p.pos, "aboleech", r, "Grass", src=p.id, bark=bool(bark))

    # --- E: Sentiero Innevato ------------------------------------------------------------------------
    def _cast_abotrail(self, p, mv, rank, origin, tgt, dirv):
        fx = mv.effects
        p.abo_run_until = self.time + float(fx.get("duration", 4.0))
        p.abo_run_mult = float(fx.get("speed", 1.35))
        p.abo_trail = (float(fx.get("width", 0.9)), float(fx.get("trail", 3.0)),
                       float(fx.get("slow", 0.75)), float(fx.get("ally", 0.0)))
        p.abo_trail_at, p.abo_last = self.time, _p(origin)
        punch = fx.get("punch")
        if punch:                            # Pugnogelo
            p.abo_punch_until = self.time + float(punch["window"])
            p.abo_punch_stun = float(punch["stun"])
        self.fx_events.append({"kind": "buff", "c": (origin.x, origin.y), "radius": 0.9,
                               "mtype": mv.type, "src": p.id})

    def _update_abo_trails(self) -> None:
        now = self.time
        for p in self.world.pokemons():
            if p.abo_run_until <= now or not p.alive or now < p.abo_trail_at:
                continue
            last, d = p.abo_last, p.pos.dist(p.abo_last)
            if d < 0.15:
                continue
            p.abo_trail_at, p.abo_last = now + TRAIL_EVERY, _p(p.pos)
            if d > 3.0:                      # spostato di colpo: niente scia in mezzo
                continue
            w, dur, slow, ally = p.abo_trail
            self.abo_trails.append({"a": last, "b": _p(p.pos), "c": (last + p.pos) * 0.5, "w": w,
                                    "team": p.team, "caster_id": p.id, "start": now,
                                    "end": now + dur, "slow": slow, "ally": ally})
        if not self.abo_trails:
            return
        self.abo_trails = [t for t in self.abo_trails if t["end"] > now]
        for t in self.abo_trails:
            for e in self.world.pokemons():
                if (not e.alive or e.untargetable_until > now or (e.team == t["team"] and (
                        not t["ally"] or e.id == t["caster_id"]))
                        or self._point_seg_dist(e.pos, t["a"], t["b"]) > t["w"] + e.radius):
                    continue
                if e.team != t["team"]:
                    self._apply_slow(e, t["slow"], 0.3)
                else:                        # Pista Comune
                    e.abo_path_until, e.abo_path_mult = now + 0.3, t["ally"]

    def _abo_after_aa(self, u, tgt) -> None:
        """Attacco base a segno: tiene accesa la bufera; Pugnogelo stordisce."""
        if not is_abo(u):
            return
        self._abo_fight(u)
        if u.abo_punch_until > self.time:
            u.abo_punch_until = -1.0
            if isinstance(tgt, Pokemon) and tgt.alive:
                self._apply_stun(tgt, u.abo_punch_stun)
            self._abo_fx(tgt.pos, "abopunch", 0.8, tgt=tgt.id)

    # --- R: Grande Inverno / Velaurora ---------------------------------------------------------------
    def _cast_abowinter(self, p, mv, rank, origin, tgt, dirv):
        fx = mv.effects
        p.abo_winter = tuple(float(fx[k]) for k in ("slow", "def", "speed", "trail_speed",
                                                    "slow_taken"))
        p.abo_winter_at, p.abo_winter_until = self.time, self.time + float(fx["duration"])
        self._abo_fx(origin, "abowinter", 1.6, src=p.id)

    def _cast_aboaurora(self, p, mv, rank, origin, tgt, dirv):
        p.abo_aurora_until = self.time + float(mv.effects.get("duration", 5.0))
        p.abo_aurora_mult = float(mv.effects.get("taken", 0.55))
        self._abo_fx(origin, "aboaurora", RADIUS, src=p.id)

    # --- ciclo -------------------------------------------------------------------------------------------
    def _update_abo(self, dt: float) -> None:
        now = self.time
        for p in self.world.pokemons():
            if is_abo(p):
                p.abo_def_mult = p.abo_winter[1] if p.abo_winter_until > now else 1.0
        self._update_abo_trails()
        if self.abo_seeds:
            self._update_abo_seeds()
        self._update_abo_storms()

    # --- bot -----------------------------------------------------------------------------------------------
    def _bot_abo_cast(self, p, target) -> bool:
        """Entra nella mischia: E per arrivare, R quando ha i nemici attorno, W se la
        bufera prende qualcuno, Q appena a tiro. Ritorna sempre True: l'IA generica
        lancerebbe la W da lontano."""
        d = p.pos.dist(target.pos)

        def ready(slot):
            ms = p.moveset.get(slot)
            return ms.chosen if ms is not None and ms.ready and ms.rank > 0 else None

        def cast(slot, pt):
            p.pending_cast = (slot, pt.x, pt.y)
            return True

        hero = isinstance(target, Pokemon)
        if hero and d <= 3.5 and p.hp > 0.25 * p.max_hp and ready("R") is not None:
            return cast("R", p.pos)
        reach = p.abo_radius or (RADIUS_SUN if paradox.in_sun(self, p.pos) else RADIUS)
        if d <= reach and ready("W") is not None:
            return cast("W", p.pos)
        mv = ready("Q")
        if mv is not None and d <= mv.range:
            return cast("Q", target.pos)
        if hero and 2.0 < d <= 8.0 and ready("E") is not None:
            return cast("E", target.pos)
        return True
