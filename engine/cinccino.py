"""Regole della linea Minccino > Cinccino (schermagliatore on-hit a corto raggio).

Puro: nessun pygame. Mixin di Match (engine/match.py) come Kommoo: usa lo stesso
stato (self.time, self.world, self.fx_events, _combat_hash, gli _apply_*). Il
client legge i campi `cinc_*` delle unità (i timer *_until passano da soli anche
online), la lista `cinc_shots` (semi in volo) e gli eventi fx.

Attacchi base: frustate di coda a 2,5 tile, corpo a corpo (basic_attack.MELEE_DEX).

Passive: Pulizia Maniacale (tutta la linea): ogni 5 colpi a segno su Pokémon
nemici (attacchi base, secondi colpi, ogni colpo di una mossa) +15% velocità per
2 s e -1 s alla ricarica di E. Abillegame (Cinccino): la Q colpisce 5 volte.

Mosse: Q Spazzasberla (raffica in 0,6 s su un nemico entro 3 tile, muovendosi) /
Semitraglia (5 tile, semi a ricerca) / Cadutamassi (4 tile, 50% entro 1 tile);
W Solletico (-15% Attacco e Difesa per 3 s) / Punto Debole (3 attacchi base sul
bersaglio a +40% vel. d'attacco) / Colpo di Scopa (toglie gli stati alterati e le
zone a terra nemiche entro 3 tile, anche senza bersaglio); E Pelo Oleoso (scatto,
schiva gli attacchi base 0,75 s) / Doppia Lucidata (2 cariche separate) /
Scivolata (on-hit a chi attraversa); R Coda Frenetica (secondo colpo al 40%,
+25% vel. d'attacco) / Grandi Pulizie (5 colpi in 2 s, raggio 3).

Gli effetti on-hit degli oggetti seguono la regola generale: campo "onhit" della
mossa e item_effects._item_on_hit.
"""
from __future__ import annotations

from .entities import Minion, Pokemon, Structure, Wild
from .moves import Move
from .vec import Vec2

CLEAN_ID = "puliziamaniacale"
LINK_ID = "abillegame"
CINC_PASSIVES = {CLEAN_ID, LINK_ID}

CLEAN_HITS = 5              # Pulizia Maniacale: ogni 5 colpi...
CLEAN_SPEED = 1.15          # ...+15% velocità...
CLEAN_DUR = 2.0             # ...per 2 s...
CLEAN_CDR = 1.0             # ...e -1 s alla ricarica di E
CHASE_SLACK = 2.0           # la raffica si interrompe oltre portata + 2 tile
SECOND_DELAY = 0.12         # Coda Frenetica: ritardo del secondo colpo
SHOT_LIFE = 2.0             # s: sicurezza, un seme non vola per sempre

# Colpo di Scopa: zone a terra (lista, chiave del centro, chiave del raggio). Fuori
# le ultimate (tempeste, tornado, Distortozona, Arena...), il meteo e le aure.
BROOM_ZONES = (
    ("item_clouds", "center", "radius"), ("smackdown_zones", "c", "radius"),
    ("smogs", "c", "radius"), ("honey_zones", "c", "radius"),
    ("deli_spikes", "c", "r"), ("flygon_sands", "c", "r"), ("sand_pits", "c", "r"),
    ("powder_clouds", "c", "radius"), ("sludge_lobs", "c", "radius"),
)


def is_cinc_line(p) -> bool:
    return getattr(p, "passive_id", "") in CINC_PASSIVES


class CinccinoMixin:
    # Agganci al Match (registro in engine/lines.py).
    LINE = {
        "passives": frozenset(CINC_PASSIVES),
        "init": "_init_cinc",
        "update": "_update_cinc",
        "precheck": "_cinc_precheck",
        "cast": "_cinc_cast",
        "bot_cast": "_bot_cinc_cast",
        "speed_mult": "_cinc_speed_mult",
        "net": {
            "lists": {"cinc_shots": "pos"},
            "moving": ("cinc_shots",),
            "unit_flags": {"cinc_hits": 0, "cinc_weak_n": 0, "cinc_weak_tgt": -1},
        },
    }

    def _init_cinc(self) -> None:
        self.cinc_combos: list[dict] = []    # raffiche della Q in corso
        self.cinc_shots: list[dict] = []     # semi di Semitraglia in volo
        self._cinc_seconds: list[dict] = []  # Coda Frenetica: secondi colpi in arrivo
        self._cinc_spins: list[dict] = []    # Grandi Pulizie in corso
        self._cinc_tickled: list = []        # unità sotto Solletico

    # --- dispatcher --------------------------------------------------------------
    def _cinc_cast(self, p, mv, rank, origin, tgt, dirv) -> bool:
        fn = {"cincslap": self._cast_cincslap, "cincseed": self._cast_cincslap,
              "cinctickle": self._cast_cinctickle, "cincbroom": self._cast_cinctickle,
              "cincdash": self._cast_cincdash, "cincfrenzy": self._cast_cincfrenzy,
              "cincspin": self._cast_cincspin}.get(mv.shape)
        if fn is None:
            return False
        fn(p, mv, rank, origin, tgt, dirv)
        return True

    def _cinc_precheck(self, p, mv, tgt) -> bool:
        """Senza un nemico a portata Q e W non partono e la ricarica non si spende
        (Colpo di Scopa sì: pulisce comunque). Scatto bloccato da Cucitombra."""
        if mv.shape in ("cincslap", "cincseed", "cinctickle"):
            return self._cinc_pick(p, tgt, mv.range) is not None
        if mv.shape == "cincdash":
            return p.dashlock_until <= self.time
        return True

    # --- bersagli ----------------------------------------------------------------
    def _cinc_foe_ok(self, p, e) -> bool:
        return (e.team != p.team and getattr(e, "alive", False)
                and isinstance(e, (Pokemon, Minion, Wild))
                and not (isinstance(e, Pokemon) and e.untargetable_until > self.time))

    def _cinc_pick(self, p, tgt, rng):
        """Nemico visibile entro `rng` (bordo a bordo) più vicino al punto mirato."""
        seen = self.vision.visible_enemies.get(p.team)
        best, bd = None, 1e9
        for e in self._combat_hash.query_radius(p.pos.x, p.pos.y, rng + 2.0):
            if not self._cinc_foe_ok(p, e) or (seen is not None and e.id not in seen):
                continue
            if e.pos.dist(p.pos) > rng + e.radius + p.radius:
                continue
            d = e.pos.dist(tgt) - e.radius
            if d < bd:
                best, bd = e, d
        return best

    # --- Pulizia Maniacale -------------------------------------------------------
    def _cinc_clean(self, p, target) -> None:
        """Un colpo a segno della linea su un Pokémon nemico."""
        if (not is_cinc_line(p) or not isinstance(target, Pokemon) or target.is_decoy
                or target.team == p.team):
            return
        p.cinc_hits += 1
        if p.cinc_hits < CLEAN_HITS:
            return
        p.cinc_hits = 0
        p.cinc_clean_until = self.time + CLEAN_DUR
        ms = p.moveset.get("E")
        mv = ms.chosen if ms is not None else None
        if mv is not None:
            if mv.charges > 0:   # Doppia Lucidata: la carica più vicina a tornare
                if p.cinc_charge_t:
                    p.cinc_charge_t = sorted(p.cinc_charge_t)
                    p.cinc_charge_t[0] -= CLEAN_CDR
            else:
                ms.cooldown_remaining = max(0.0, ms.cooldown_remaining - CLEAN_CDR)
        self.fx_events.append({"kind": "buff", "c": (p.pos.x, p.pos.y), "radius": 0.8,
                               "mtype": "Normal", "fx": "cincclean"})

    def _cinc_on_hit(self, caster, target, mv) -> None:
        """Fine di ogni colpo di mossa a segno (Match._hit_core): contano quelli che
        fanno danno o attivano gli on-hit, non Solletico."""
        if is_cinc_line(caster) and (mv.onhit > 0.0 or mv.power_at(1) > 0
                                     or mv.d.get("pure_ratio")):
            self._cinc_clean(caster, target)

    def _cinc_speed_mult(self, p) -> float:
        m = CLEAN_SPEED if p.cinc_clean_until > self.time else 1.0
        if p.cinc_spin_until > self.time:
            m *= p.cinc_spin_mult
        return m

    # --- attacchi base -----------------------------------------------------------
    def _cinc_as_bonus(self, u) -> float:
        b = 0.0
        if u.cinc_frenzy_until > self.time:
            b += u.cinc_frenzy[2]
        if u.cinc_weak_n > 0 and u.cinc_weak_until > self.time:
            tid = u.aa_target_id if u.aa_active else u.target_id
            if tid == u.cinc_weak_tgt:
                b += u.cinc_weak_as
        return b

    def _cinc_dodge(self, attacker, target) -> bool:
        """Pelo Oleoso e Intangibile (Dragapult): schiva gli attacchi base di Pokémon, minion e neutrali (non i
        colpi delle torri, come Luminpolvere). Prendimira (Octillery) non si schiva."""
        if (not isinstance(target, Pokemon)
                or max(target.cinc_slick_until, target.drag_phase_until) <= self.time
                or isinstance(attacker, Structure)
                or self._octi_ignores_dodge(attacker, target)):
            return False
        self.fx_events.append({"kind": "miss", "c": (target.pos.x, target.pos.y),
                               "mtype": "Normal", "fx": "miss"})
        return True

    def _cinc_after_aa(self, u, tgt, snap, dmg) -> None:
        if not isinstance(u, Pokemon):
            return
        self._cinc_clean(u, tgt)
        if u.cinc_weak_n > 0 and tgt.id == u.cinc_weak_tgt:   # Punto Debole
            u.cinc_weak_n -= 1
        if u.cinc_frenzy_until > self.time and tgt.alive:     # Coda Frenetica
            self._cinc_seconds.append({
                "at": self.time + SECOND_DELAY, "src": u.id, "tid": tgt.id,
                "dmg": dmg * u.cinc_frenzy[0], "coef": u.cinc_frenzy[1],
                "ctx": snap.get("onhit"), "type": "Ghost" if snap["claws"] else None})

    def _update_cinc_seconds(self) -> None:
        keep = []
        for s in self._cinc_seconds:
            if self.time < s["at"]:
                keep.append(s)
                continue
            u, tgt = self.world.get(s["src"]), self.world.get(s["tid"])
            if (u is None or not u.alive or tgt is None or not getattr(tgt, "alive", False)
                    or (isinstance(tgt, Pokemon) and tgt.untargetable_until > self.time)):
                continue
            self.fx_events.append({"kind": "attack", "a": (u.pos.x, u.pos.y),
                                   "b": (tgt.pos.x, tgt.pos.y), "mtype": "Normal",
                                   "melee": True, "src": u.id, "tgt": tgt.id, "n": 1,
                                   "fx": "cinctail2"})
            self._dmg_label = "Attacco base"
            self._deal_damage(u, tgt, s["dmg"], dmg_type=s["type"])
            self._dmg_label = None
            self._vamp(u, s["dmg"], physical=True)
            self._item_on_hit(u, tgt, s["coef"], s["ctx"])   # stessa memoria dell'attacco
            self._cinc_clean(u, tgt)
        self._cinc_seconds = keep

    # --- Q: Spazzasberla / Semitraglia / Cadutamassi ------------------------------
    def _cast_cincslap(self, p, mv, rank, origin, tgt, dirv):
        e = self._cinc_pick(p, tgt, mv.range)
        if e is None:
            return
        fx = mv.effects
        n = int(fx.get("hits_link", 5) if p.passive_id == LINK_ID else fx.get("hits", 3))
        self.cinc_combos = [c for c in self.cinc_combos if c["pid"] != p.id]
        co = {"pid": p.id, "tid": e.id, "mv": mv, "rank": rank, "n": n, "i": 0,
              "t0": self.time, "step": float(fx.get("span", 0.6)) / max(1, n - 1)}
        sp = fx.get("splash")
        if sp:   # Cadutamassi: schegge sui vicini, senza on-hit
            co["splash"] = (Move(mv.slot, mv.max_rank, {**mv.d, "onhit": 0.0}),
                            float(sp.get("radius", 1.0)), float(sp.get("mult", 0.5)))
        self.cinc_combos.append(co)
        self._cinc_combo_step(co)   # il primo colpo parte subito

    def _cinc_combo_step(self, co) -> bool:
        """Colpi dovuti fino ad adesso. False = raffica finita o interrotta."""
        p, e = self.world.get(co["pid"]), self.world.get(co["tid"])
        mv = co["mv"]
        while co["i"] < co["n"] and self.time >= co["t0"] + co["i"] * co["step"] - 1e-6:
            if (p is None or not p.alive or self._immobile(p) or e is None
                    or not self._cinc_foe_ok(p, e)
                    or e.pos.dist(p.pos) > mv.range + e.radius + p.radius + CHASE_SLACK):
                return False
            i = co["i"]
            co["i"] += 1
            if mv.shape == "cincseed":
                d = (e.pos - p.pos).normalized()
                self.cinc_shots.append({"pos": Vec2(p.pos.x, p.pos.y), "dir": d,
                                        "speed": mv.speed, "tid": e.id, "team": p.team,
                                        "caster_id": p.id, "mv": mv, "rank": co["rank"],
                                        "life": SHOT_LIFE, "n": i})
                continue
            self._hit(p, mv, co["rank"], e)
            self.fx_events.append({"kind": "attack", "a": (p.pos.x, p.pos.y),
                                   "b": (e.pos.x, e.pos.y), "mtype": mv.type, "melee": True,
                                   "fx": mv.fx, "src": p.id, "tgt": e.id, "n": i})
            if "splash" in co:
                smv, r, mult = co["splash"]
                for o in list(self._combat_hash.query_radius(e.pos.x, e.pos.y, r + 1.0)):
                    if (o is not e and self._cinc_foe_ok(p, o)
                            and o.pos.dist(e.pos) <= r + o.radius):
                        self._hit(p, smv, co["rank"], o, mult=mult)
        return co["i"] < co["n"]

    def _update_cinc_shots(self, dt: float) -> None:
        self.cinc_shots = self._tox_screen(self.cinc_shots, dt)   # cupole (linea Mareanie)
        keep = []
        for s in self.cinc_shots:
            p, e = self.world.get(s["caster_id"]), self.world.get(s["tid"])
            if p is None or e is None or not self._cinc_foe_ok(p, e):
                continue   # bersaglio sparito: il seme svanisce
            s["life"] -= dt
            d = e.pos - s["pos"]
            dist, step = d.length(), s["speed"] * dt
            if dist <= step + e.radius * 0.6 or s["life"] <= 0.0:
                self._hit(p, s["mv"], s["rank"], e)
                self.fx_events.append({"kind": "area", "c": (e.pos.x, e.pos.y), "radius": 0.5,
                                       "mtype": s["mv"].type, "fx": "cincseedhit",
                                       "tgt": e.id, "n": s["n"]})
                continue
            s["dir"] = d * (1.0 / dist)
            s["pos"] = s["pos"] + s["dir"] * step
            keep.append(s)
        self.cinc_shots = keep

    # --- W: Solletico / Punto Debole / Colpo di Scopa -----------------------------
    def _apply_tickle(self, e, mult: float, dur: float) -> None:
        """-15% Attacco e Difesa (minion e neutrali non hanno Difesa: solo il danno)."""
        e.tickle_mult = mult
        e.tickle_until = self.time + dur
        if e not in self._cinc_tickled:
            self._cinc_tickled.append(e)

    def _cinc_tickle_mult(self, attacker) -> float:
        """Danno di minion e neutrali sotto Solletico (i Pokémon usano eff_attack)."""
        if isinstance(attacker, (Minion, Wild)) and attacker.tickle_until > self.time:
            return attacker.tickle_mult
        return 1.0

    def _cast_cinctickle(self, p, mv, rank, origin, tgt, dirv):
        if mv.shape == "cincbroom":
            self._cinc_sweep(p, mv.radius)
            self.fx_events.append({"kind": "area", "c": (origin.x, origin.y),
                                   "radius": mv.radius, "mtype": mv.type, "fx": "cincbroom"})
        e = self._cinc_pick(p, tgt, mv.range)
        if e is None:
            return
        landed = self._hit(p, mv, rank, e)
        self.fx_events.append({"kind": "attack", "a": (origin.x, origin.y),
                               "b": (e.pos.x, e.pos.y), "mtype": mv.type, "melee": True,
                               "fx": "cinctickle"})
        if not landed:
            return
        if not isinstance(e, Pokemon):   # sui Pokémon passa da _apply_hit_effects
            tk = mv.effects.get("tickle", {})
            self._apply_tickle(e, float(tk.get("mult", 0.85)), float(tk.get("duration", 3.0)))
        wk = mv.effects.get("weak")
        if wk:
            p.cinc_weak_tgt = e.id
            p.cinc_weak_n = int(wk.get("attacks", 3))
            p.cinc_weak_as = float(wk.get("aspd", 0.4))
            p.cinc_weak_until = self.time + float(wk.get("duration", 6.0))

    def _cinc_sweep(self, p, r: float) -> int:
        """Colpo di Scopa: stati alterati di `p` e zone a terra nemiche entro `r`."""
        self._cleanse(p)
        p.healcut_until = p.smoke_until = -1.0
        c, before, after = p.pos, 0, 0

        def mine(z):
            t = z.get("team")
            if t is None:
                o = self.world.get(z.get("caster_id", -1))
                t = o.team if o is not None else None
            return t is None or t == p.team

        def far(z, ck, rk):
            return z[ck].dist(c) > r + float(z.get(rk, 0.0))

        def ult(z):   # le ultimate restano; e i colpi singoli in arrivo non sono zone
            m = z.get("mv")
            return (z.get("big") or z.get("kind") == "storm" or "perish" in z or "follow" in z
                    or z.get("interval", 0.0) >= 1e8 or (m is not None and m.slot == "R"))

        for name, ck, rk in (("area_effects", "center", "radius"),) + BROOM_ZONES:
            old = getattr(self, name)
            new = [z for z in old if mine(z) or ult(z) or far(z, ck, rk)]
            if len(new) != len(old):
                before += len(old)
                after += len(new)
                setattr(self, name, new)
        for name in ("ice_trails", "ion_trails", "abo_trails"):   # scie: distanza dal segmento
            old = getattr(self, name)
            new = [z for z in old if mine(z)
                   or self._point_seg_dist(c, z["a"], z["b"]) > r + float(z.get("w", 0.5))]
            before += len(old)
            after += len(new)
            setattr(self, name, new)
        old = self.scy_fields
        self.scy_fields = [z for z in old if mine(z) or ult(z) or not self._in_field(z, c, r)]
        gems = self._glim_sweep(p.team, c, r)   # cristalli (linea Glimmet): via senza detonare
        return before - after + len(old) - len(self.scy_fields) + gems

    # --- E: Pelo Oleoso / Doppia Lucidata / Scivolata -----------------------------
    def _cast_cincdash(self, p, mv, rank, origin, tgt, dirv):
        fx = mv.effects
        cts = fx.get("charge_times")
        if cts and mv.charges > 0:   # Doppia Lucidata: ogni carica ha la sua ricarica
            ct = float(cts[min(max(1, rank), len(cts)) - 1])
            p.cinc_charge_t = [t for t in p.cinc_charge_t if t > self.time] + [self.time + ct]
            p.cinc_charge_ct = ct
        dist = min((tgt - origin).length(), mv.range)
        dest = self._clamp_to_wall(origin, origin + dirv * dist)
        dest, _ = self._intercept_dash(p, origin, dest)   # Abbattimento, Arena
        p.cinc_slick_until = self.time + float(fx.get("dodge", 0.75))
        hits = 0
        if mv.onhit > 0.0:   # Scivolata: on-hit a chi attraversa, una volta ciascuno
            mid = (origin + dest) * 0.5
            for e in list(self._combat_hash.query_radius(mid.x, mid.y,
                                                         origin.dist(dest) * 0.5 + 1.5)):
                if (self._cinc_foe_ok(p, e) and self._point_seg_dist(e.pos, origin, dest)
                        <= mv.radius + e.radius):
                    hits += bool(self._hit(p, mv, rank, e))
        p.pos = dest
        p.stop()
        self.fx_events.append({"kind": "dash", "a": (origin.x, origin.y),
                               "b": (dest.x, dest.y), "mtype": mv.type, "hit": hits > 0})

    def _cinc_charges_tick(self, p) -> None:
        """Doppia Lucidata: 2 cariche, ognuna col suo conto alla rovescia."""
        ms = p.moveset.get("E")
        mv = ms.chosen if ms is not None else None
        if mv is None or mv.charges <= 0 or not mv.effects.get("charge_times"):
            return
        pend = sorted(t for t in p.cinc_charge_t if t > self.time)
        p.cinc_charge_t = pend
        frac = 0.0
        if pend:
            frac = max(0.0, min(0.999, 1.0 - (pend[0] - self.time) / max(0.1, p.cinc_charge_ct)))
        ms.charges_cur = float(max(0, mv.charges - len(pend))) + frac

    # --- R: Coda Frenetica / Grandi Pulizie ----------------------------------------
    def _cast_cincfrenzy(self, p, mv, rank, origin, tgt, dirv):
        fx = mv.effects
        p.cinc_frenzy_until = self.time + float(fx.get("duration", 6.0))
        p.cinc_frenzy = (float(fx.get("second", 0.4)), float(fx.get("second_onhit", 0.5)),
                         float(fx.get("aspd", 0.25)))
        self.fx_events.append({"kind": "buff", "c": (origin.x, origin.y), "radius": 1.0,
                               "mtype": mv.type})

    def _cast_cincspin(self, p, mv, rank, origin, tgt, dirv):
        """Rotea la coda per 2 s muovendosi piano: niente attacchi base né altre
        mosse (channel_until); chi lo immobilizza la interrompe."""
        fx = mv.effects
        dur, n = float(fx.get("duration", 2.0)), int(fx.get("hits", 5))
        p.cinc_spin_until = p.channel_until = self.time + dur
        p.cinc_spin_mult = float(fx.get("move_mult", 0.7))
        p.aa_active = False
        self._cinc_spins = [s for s in self._cinc_spins if s["pid"] != p.id]
        self._cinc_spins.append({"pid": p.id, "mv": mv, "rank": rank, "i": 0, "n": n,
                                 "t0": self.time, "step": dur / n})
        self.fx_events.append({"kind": "buff", "c": (origin.x, origin.y),
                               "radius": mv.radius, "mtype": mv.type})

    def _update_cinc_spins(self) -> None:
        keep = []
        for s in self._cinc_spins:
            p, mv = self.world.get(s["pid"]), s["mv"]
            if p is None or not p.alive or self._immobile(p):
                if p is not None:
                    p.cinc_spin_until = -1.0
                    p.channel_until = min(p.channel_until, self.time)
                continue
            while s["i"] < s["n"] and self.time >= s["t0"] + s["i"] * s["step"] - 1e-6:
                s["i"] += 1
                hits = 0
                for e in list(self._combat_hash.query_radius(p.pos.x, p.pos.y, mv.radius + 1.0)):
                    if self._cinc_foe_ok(p, e) and e.pos.dist(p.pos) <= mv.radius + e.radius:
                        hits += bool(self._hit(p, mv, s["rank"], e))
                self.fx_events.append({"kind": "area", "c": (p.pos.x, p.pos.y),
                                       "radius": mv.radius, "mtype": mv.type, "src": p.id,
                                       "fx": "cincspinhit", "hit": hits, "n": s["i"]})
            if s["i"] < s["n"]:
                keep.append(s)
        self._cinc_spins = keep

    # --- aggiornamento -------------------------------------------------------------
    def _update_cinc(self, dt: float) -> None:
        if self._cinc_tickled:
            keep = []
            for e in self._cinc_tickled:
                if e.tickle_until > self.time and e.alive:
                    keep.append(e)
                else:
                    e.tickle_until, e.tickle_mult = -1.0, 1.0
            self._cinc_tickled = keep
        for p in self.world.pokemons():
            if p.cinc_weak_n and p.cinc_weak_until <= self.time:
                p.cinc_weak_n = 0
            if is_cinc_line(p):
                self._cinc_charges_tick(p)
        if self.cinc_combos:
            self.cinc_combos = [c for c in self.cinc_combos if self._cinc_combo_step(c)]
        if self.cinc_shots:
            self._update_cinc_shots(dt)
        if self._cinc_seconds:
            self._update_cinc_seconds()
        if self._cinc_spins:
            self._update_cinc_spins()

    # --- bot -------------------------------------------------------------------------
    def _bot_cinc_cast(self, p, target) -> bool:
        """Q e W a bersaglio, E per agganciare o sfuggire, R nel vivo dello scontro."""
        if not is_cinc_line(p) or not isinstance(target, Pokemon):
            return False
        d = p.pos.dist(target.pos) - target.radius - p.radius

        def ready(slot):
            ms = p.moveset.get(slot)
            return ms.chosen if ms is not None and ms.ready and ms.rank > 0 else None

        mv = ready("R")
        if mv is not None and d <= (2.0 if mv.shape == "cincspin" else 3.0):
            p.pending_cast = ("R", p.pos.x, p.pos.y)
            return True
        for slot in ("Q", "W"):
            mv = ready(slot)
            if mv is not None and d <= mv.range:
                p.pending_cast = (slot, target.pos.x, target.pos.y)
                return True
        mv = ready("E")
        if mv is not None:
            if p.hp < 0.3 * p.max_hp and d <= 3.0:      # scappa
                away = p.pos + (p.pos - target.pos).normalized() * mv.range
                p.pending_cast = ("E", away.x, away.y)
                return True
            if 2.5 < d <= mv.range + 1.5 and p.hp > 0.5 * p.max_hp:   # aggancia
                pt = target.pos + (p.pos - target.pos).normalized() * 1.5
                p.pending_cast = ("E", pt.x, pt.y)
                return True
        return False
