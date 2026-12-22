"""Regole della linea Whismur > Loudred > Exploud (tiratore fisico immobile).

Puro: nessun pygame. Mixin di Match (engine/match.py) come Dragapult. Il client legge
`expl_waves` (onde della Q in viaggio), `expl_charges` (cariche di Acuto e Ondaboato)
e i campi `expl_*` delle unità.

Passiva Volume (tutta la linea, 0-100, visibile a tutti): +7 per attacco base a segno;
dopo 2 s senza attaccare cala di 15 al secondo. Per punto: +0,6% velocità d'attacco e
+0,25% danno degli attacchi base. Da 70 il colpo prosegue dietro il bersaglio (40%,
senza on-hit). A 100 è SENZA VOCE per 2 s: niente attacchi base né mosse sonore (campo
"sound" del JSON: Q, W, Ondaboato; non la E), poi il Volume torna a 0. Mentre carica
Acuto o Ondaboato il Volume si ferma a 99: non si resta senza voce a metà mossa.

Mosse: Q Acuto (carica, poi un'onda che attraversa unità e muri; consuma il Volume) /
Eco di Ritorno / Mezza Voce; W Urlo (cono che respinge e rallenta) / Assordante /
Fischio nelle Orecchie; E Tubi Aperti (piantato: portata e danno, non si muove, si
riattiva per uscire) / Cassa Armonica / Respiro Profondo; R Gran Concerto (Volume tra
70 e 99) / Ondaboato (carica interrompibile, onda circolare).

Le onde sono suono: passano le cupole di Toxapex (niente _tox_screen). Gli attacchi
base no: non hanno l'etichetta suono.
"""
from __future__ import annotations

import math

from .entities import Minion, Pokemon, Structure, Wild
from .hitshapes import in_cone, line_clear, line_hit
from .vec import Vec2

VOLUME_ID = "volume"
EXPL_PASSIVES = {VOLUME_ID}

VOL_MAX = 100.0
VOL_HIT = 7.0
VOL_HOLD = 2.0               # s senza attaccare prima che cali
VOL_DECAY = 15.0             # al secondo
VOL_AS = 0.006               # per punto
VOL_DMG = 0.0025
VOL_PIERCE = 70.0
VOL_WARN = 85.0
PIERCE_MULT = 0.40
PIERCE_LEN = 3.0             # tile oltre il bersaglio
PIERCE_W = 0.6               # semilarghezza della scia
MUTE_TIME = 2.0
BOOM_SHIFT = 0.35            # tile: spostato di così, Ondaboato si interrompe


def is_expl(p) -> bool:
    return getattr(p, "passive_id", "") in EXPL_PASSIVES


def _p(v) -> Vec2:
    return Vec2(v.x, v.y)


class ExploudMixin:
    LINE = {
        "passives": frozenset(EXPL_PASSIVES),
        "init": "_init_expl",
        "update": "_update_expl",
        "precheck": "_expl_precheck",
        "cast": "_expl_cast",
        "bot_cast": "_bot_expl_cast",
        "speed_mult": "_expl_speed_mult",
        "net": {
            "lists": {"expl_waves": "pos", "expl_charges": "c"},
            "moving": ("expl_waves",),
            "unit_flags": {"expl_volume": 0.0},
        },
    }

    def _init_expl(self) -> None:
        self.expl_waves: list[dict] = []
        self.expl_charges: list[dict] = []   # "kind": q (corsia) | r (cerchio)

    def _expl_fx(self, c, fx, radius=0.8, **kw) -> None:
        self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": radius,
                               "mtype": "Normal", "fx": fx, **kw})

    def _expl_foe_ok(self, team, e, structures=True) -> bool:
        kinds = (Pokemon, Minion, Wild, Structure) if structures else (Pokemon, Minion, Wild)
        return (e.team != team and getattr(e, "alive", False) and isinstance(e, kinds)
                and not (isinstance(e, Pokemon) and e.untargetable_until > self.time))

    # --- dispatcher --------------------------------------------------------------
    def _expl_cast(self, p, mv, rank, origin, tgt, dirv) -> bool:
        fn = {"explq": self._cast_explq, "explw": self._cast_explw,
              "explplant": self._cast_explplant, "explshow": self._cast_explshow,
              "explboom": self._cast_explboom}.get(mv.shape)
        if fn is None:
            return False
        fn(p, mv, rank, origin, tgt, dirv)
        return True

    def _expl_precheck(self, p, mv, tgt) -> bool:
        """Senza Voce: le mosse sonore della linea non partono (ricarica intatta)."""
        return mv.shape not in ("explq", "explw", "explboom") or p.expl_mute_until <= self.time

    # --- Volume ----------------------------------------------------------------------
    def _expl_as_bonus(self, u) -> float:
        return VOL_AS * u.expl_volume

    def _expl_aa_mult(self, u) -> float:
        return (1.0 + VOL_DMG * u.expl_volume) * self._expl_plant_mult(u)

    def _expl_gain(self, p, n: float) -> None:
        now = self.time
        if not is_expl(p) or not p.alive or p.expl_mute_until > now:
            return
        safe = p.expl_show_until > now or p.expl_charge_until > now
        p.expl_volume = min(p.expl_volume + n, p.expl_show[1] if p.expl_show_until > now
                            else 99.0 if safe else VOL_MAX)
        if p.expl_volume >= VOL_MAX:
            self._expl_mute(p, MUTE_TIME)
        elif p.expl_volume >= VOL_WARN and not safe:
            self._expl_fx(p.pos, "explwarn", 1.0, tgt=p.id, n=int(p.expl_volume))

    def _expl_mute(self, p, dur: float) -> None:
        p.expl_mute_until = self.time + dur
        self._aa_cancel(p)
        self._expl_fx(p.pos, "explmute", 1.0, tgt=p.id)

    def _expl_spend(self, p, frac: float = 1.0) -> float:
        """Consuma il Volume e restituisce il moltiplicatore del danno (+1% per punto
        che c'era). Durante Gran Concerto non scende sotto il suo minimo."""
        vol = p.expl_volume
        low = p.expl_show[0] if p.expl_show_until > self.time else 0.0
        p.expl_volume = max(low, vol * (1.0 - frac))
        return 1.0 + vol / 100.0

    def _expl_snap(self, u, snap) -> None:
        """Rilascio di un attacco base: conta come attaccare, e da 70 trapassa."""
        if is_expl(u):
            u.expl_aa_at = self.time
            if u.expl_volume >= VOL_PIERCE:
                snap["expl_from"] = _p(u.pos)

    def _expl_after_aa(self, u, tgt, snap) -> None:
        if not is_expl(u):
            return
        u.expl_aa_at = self.time
        if "expl_from" in snap:
            self._expl_pierce(u, tgt, snap)
        planted = u.expl_plant_until > self.time
        self._expl_gain(u, u.expl_plant["gain"] if planted else VOL_HIT)

    def _expl_pierce(self, u, tgt, snap) -> None:
        """L'onda prosegue dietro il bersaglio: 40% del danno, niente effetti on-hit."""
        a = _p(tgt.pos)
        d = a - snap["expl_from"]
        dirv = d.normalized() if d.length() > 1e-6 else Vec2(1.0, 0.0)
        for e in list(self._combat_hash.query_radius(a.x, a.y, PIERCE_LEN + 2.0)):
            if (e is tgt or not self._expl_foe_ok(u.team, e, structures=False)
                    or (e.pos.x - a.x) * dirv.x + (e.pos.y - a.y) * dirv.y <= 0.0
                    or line_hit(e.pos, e.radius, a, dirv, PIERCE_LEN, PIERCE_W) is None
                    or not line_clear(self.world.grid, e.pos, e.radius, a, dirv)
                    or self._expl_domed(u.team, a, e.pos)
                    or self._item_dodge(u, e) or self._cinc_dodge(u, e)):
                continue
            dmg = self._basic_damage(u, e, power=snap["power"], magic=False)
            self._dmg_label = "Attacco base"
            self._deal_damage(u, e, dmg * snap["mult"] * PIERCE_MULT)
            self._dmg_label = None
        b = a + dirv * PIERCE_LEN
        self.fx_events.append({"kind": "beam", "a": (a.x, a.y), "b": (b.x, b.y),
                               "c": (a.x, a.y), "mtype": "Normal", "fx": "explpierce",
                               "src": u.id})

    def _expl_domed(self, team, a, b) -> bool:
        """Una cupola nemica sta tra il bersaglio e chi è dietro (è un colpo, non suono)."""
        return any(z["team"] != team and a.dist(z["c"]) > z["r"] >= b.dist(z["c"])
                   for z in self.tox_domes)

    # --- cariche (Q e Ondaboato) ---------------------------------------------------------
    def _expl_charge(self, p, mv, rank, kind, dirv, **kw) -> None:
        dur = float(mv.effects.get("charge", 0.5))
        p.stop()
        p.channel_until = p.expl_charge_until = self.time + dur
        self.expl_charges = [c for c in self.expl_charges if c["caster_id"] != p.id]
        self.expl_charges.append({"kind": kind, "c": _p(p.pos), "dir": _p(dirv), "team": p.team,
                                  "caster_id": p.id, "start": self.time, "at": self.time + dur,
                                  "r": mv.radius, "mv": mv, "rank": rank, **kw})

    def _expl_broken(self, p, c) -> bool:
        now = self.time
        if not p.alive or self._immobile(p) or p.silence_until > now:
            return True
        # Ondaboato: la interrompe qualunque controllo, spostamenti compresi.
        return c["kind"] == "r" and (
            p.pos.dist(c["c"]) > BOOM_SHIFT
            or any(getattr(p, k) > now for k in ("fear_until", "charm_until", "taunt_until",
                                                 "confuse_until", "root_until")))

    def _update_expl_charges(self) -> None:
        keep = []
        for c in self.expl_charges:
            p = self.world.get(c["caster_id"])
            if p is None:
                continue
            if self._expl_broken(p, c):          # il Volume non si consuma
                p.expl_charge_until = -1.0
                p.channel_until = min(p.channel_until, self.time)
                self._expl_fx(p.pos, "explfizz")
                continue
            if self.time + 1e-6 < c["at"]:
                keep.append(c)
                continue
            p.expl_charge_until = -1.0
            (self._expl_fire if c["kind"] == "q" else self._expl_blast)(p, c)
        self.expl_charges = keep

    # --- Q: Acuto ------------------------------------------------------------------------
    def _cast_explq(self, p, mv, rank, origin, tgt, dirv):
        self._expl_charge(p, mv, rank, "q", dirv, len=mv.range)

    def _expl_fire(self, p, c) -> None:
        mv, vol = c["mv"], p.expl_volume
        mult = self._expl_spend(p, float(mv.effects.get("consume", 1.0)))
        self.expl_waves.append({"pos": _p(p.pos), "dir": c["dir"], "speed": mv.speed,
                                "left": mv.range, "radius": mv.radius, "team": p.team,
                                "caster_id": p.id, "mv": mv, "rank": c["rank"], "mult": mult,
                                "hit": set(), "back": False, "vol": int(vol)})
        self._expl_fx(p.pos, "explshout", 1.0, dir=(c["dir"].x, c["dir"].y), n=int(vol))

    def _update_expl_waves(self, dt: float) -> None:
        keep = []
        for w in self.expl_waves:
            p, mv = self.world.get(w["caster_id"]), w["mv"]
            if p is None:
                continue
            a, step = w["pos"], min(w["speed"] * dt, w["left"])
            for e in list(self._combat_hash.query_radius(a.x, a.y, step + w["radius"] + 2.0)):
                if (e.id not in w["hit"] and self._expl_foe_ok(w["team"], e)
                        and line_hit(e.pos, getattr(e, "radius", 0.0), a, w["dir"], step,
                                     w["radius"]) is not None):
                    w["hit"].add(e.id)
                    if self._hit(p, mv, w["rank"], e, mult=w["mult"]):
                        self._expl_fx(e.pos, "explhit", 0.7, tgt=e.id)
            w["pos"] = a + w["dir"] * step
            w["left"] -= step
            if w["left"] > 1e-6:
                keep.append(w)
            elif not w["back"] and mv.effects.get("echo"):    # Eco di Ritorno
                keep.append({**w, "dir": w["dir"] * -1.0, "left": mv.range, "back": True,
                             "hit": set(), "mult": w["mult"] * float(mv.effects["echo"])})
        self.expl_waves = keep

    # --- W: Urlo ---------------------------------------------------------------------------
    def _cast_explw(self, p, mv, rank, origin, tgt, dirv):
        fx, half, hero = mv.effects, math.radians(mv.angle), False
        for e in list(self._combat_hash.query_radius(origin.x, origin.y, mv.range + 2.0)):
            if (self._expl_foe_ok(p.team, e)
                    and in_cone(e.pos, getattr(e, "radius", 0.0), origin, dirv, mv.range, half)
                    and self._hit(p, mv, rank, e)):
                hero = hero or (isinstance(e, Pokemon) and not e.is_decoy)
                if not isinstance(e, Structure) and e.alive:
                    self._glim_shove(e, origin, float(fx.get("push", 2.0)))
        if hero and fx.get("volume"):            # Fischio nelle Orecchie: una volta per lancio
            p.expl_aa_at = self.time
            self._expl_gain(p, float(fx["volume"]))
        self.fx_events.append({"kind": "cone", "o": (origin.x, origin.y),
                               "dir": (dirv.x, dirv.y), "range": mv.range, "angle": mv.angle,
                               "mtype": mv.type, "deaf": bool(fx.get("dashlock"))})

    # --- E: Tubi Aperti ------------------------------------------------------------------------
    def _expl_reach(self, u) -> float:
        return u.expl_plant["reach"] if u.expl_plant_until > self.time else 0.0

    def _expl_plant_mult(self, u) -> float:
        """+15% danno (attacchi base e mosse) da piantato."""
        if isinstance(u, Pokemon) and u.expl_plant_until > self.time:
            return u.expl_plant["dmg"]
        return 1.0

    def _expl_speed_mult(self, p) -> float:
        return 0.0 if max(p.expl_plant_until, p.expl_charge_until) > self.time else 1.0

    def _cast_explplant(self, p, mv, rank, origin, tgt, dirv):
        ms, now, fx = p.moveset.get("E"), self.time, mv.effects
        if p.expl_plant_until > now:             # riattivata: esce
            p.expl_plant_until = min(p.expl_plant_until, now + float(fx.get("exit", 0.4)))
            p.expl_exit_until = p.expl_plant_until
            if ms is not None:
                ms.cooldown_remaining = max(0.0, p.expl_plant_ready - now)
            return
        p.stop()
        p.expl_plant = {"reach": float(fx.get("reach", 1.5)), "dmg": float(fx.get("dmg", 1.15)),
                        "def": float(fx.get("defense", 1.0)), "gain": float(fx.get("gain", VOL_HIT))}
        p.expl_plant_until = now + float(fx.get("duration", 5.0))
        p.expl_exit_until = -1.0
        if ms is not None:                       # di nuovo pronta, per uscire prima
            p.expl_plant_ready = now + ms.cooldown_remaining
            ms.cooldown_remaining = 0.0
        self._expl_fx(origin, "explplant", 1.0, tgt=p.id)

    def _expl_orders(self, p) -> None:
        """Piantato: gli ordini di movimento non valgono, attacca chi è a portata."""
        if p.expl_plant_until <= self.time:
            return
        t = self.world.get(p.order_target_id) if p.order_target_id is not None else None
        if p.order in ("move", "attackmove") or (
                p.order == "attack" and (t is None or not self._within_attack(p, t))):
            p.order = "stop"
            p.order_target_id = p.order_point = p.move_dest = None
            self._move_resume.pop(p.id, None)
        p.stop()

    def _expl_unplant(self, p) -> None:
        """Fine di Tubi Aperti: la E riprende la sua ricarica."""
        p.expl_plant_until = p.expl_exit_until = -1.0
        ms = p.moveset.get("E")
        if ms is not None:
            ms.cooldown_remaining = max(0.0, p.expl_plant_ready - self.time)

    # --- R: Gran Concerto / Ondaboato -------------------------------------------------------------
    def _cast_explshow(self, p, mv, rank, origin, tgt, dirv):
        fx = mv.effects
        p.expl_show = (float(fx.get("floor", 70)), float(fx.get("cap", 99)),
                       float(fx.get("mute", 1.0)))
        p.expl_show_until = self.time + float(fx.get("duration", 6.0))
        p.expl_mute_until = -1.0                 # ritrova subito la voce
        p.expl_volume = min(p.expl_show[1], max(p.expl_show[0], p.expl_volume))
        self._expl_fx(origin, "explshow", 1.6, tgt=p.id)

    def _cast_explboom(self, p, mv, rank, origin, tgt, dirv):
        self._expl_charge(p, mv, rank, "r", dirv, inner=float(mv.effects.get("inner", 4.0)))

    def _expl_blast(self, p, c) -> None:
        mv, o = c["mv"], _p(p.pos)
        vol, mult = p.expl_volume, self._expl_spend(p)
        far = float(mv.effects.get("far", 0.5))
        for e in list(self._combat_hash.query_radius(o.x, o.y, mv.radius + 2.0)):
            d = e.pos.dist(o) - getattr(e, "radius", 0.0)
            if self._expl_foe_ok(p.team, e) and d <= mv.radius:
                self._hit(p, mv, c["rank"], e, mult=mult * (far if d > c["inner"] else 1.0))
        self._expl_fx(o, "explblast", mv.radius, inner=c["inner"], n=int(vol))

    # --- ciclo ----------------------------------------------------------------------------------------
    def _update_expl(self, dt: float) -> None:
        if self.expl_charges:
            self._update_expl_charges()
        if self.expl_waves:
            self._update_expl_waves(dt)
        now = self.time
        for p in self.world.pokemons():
            if not is_expl(p):
                continue
            if not p.alive:                      # sconfitto: Volume a 0, tutto finito
                if p.expl_plant_until > 0.0:
                    self._expl_unplant(p)
                p.expl_volume, p.expl_def_mult = 0.0, 1.0
                p.expl_mute_until = p.expl_show_until = p.expl_charge_until = -1.0
                continue
            if p.expl_plant_until > now:
                p.stop()
            elif p.expl_plant_until > 0.0:
                self._expl_unplant(p)
            p.expl_def_mult = p.expl_plant["def"] if p.expl_plant_until > now else 1.0
            if p.expl_charge_until > now:
                continue
            if 0.0 < p.expl_show_until <= now:   # il concerto è finito
                p.expl_show_until = -1.0
                self._expl_mute(p, p.expl_show[2])
            if p.expl_mute_until > now:
                continue
            if p.expl_mute_until > 0.0:          # la voce torna: da zero
                p.expl_mute_until = -1.0
                p.expl_volume = 0.0
            elif p.expl_volume > 0.0 and now - p.expl_aa_at > VOL_HOLD:
                low = p.expl_show[0] if p.expl_show_until > now else 0.0
                p.expl_volume = max(low, p.expl_volume - VOL_DECAY * dt)

    # --- bot ---------------------------------------------------------------------------------------------
    def _bot_expl_cast(self, p, target) -> bool:
        """Scarica il Volume con la Q prima di restare senza voce, si pianta quando il
        bersaglio è lontano e nessuno lo incalza, W su chi si avvicina."""
        d, now = p.pos.dist(target.pos), self.time
        hero = isinstance(target, Pokemon)

        def ready(slot):
            ms = p.moveset.get(slot)
            return ms.chosen if ms is not None and ms.ready and ms.rank > 0 else None

        def cast(slot, pt):
            p.pending_cast = (slot, pt.x, pt.y)
            return True

        mv = ready("E")
        if p.expl_plant_until > now:
            if mv is not None and (d > p.attack_range + 2.5 or p.hp < 0.35 * p.max_hp
                                   or (hero and d < 2.5)):
                return cast("E", p.pos)
        elif (mv is not None and hero and 4.0 < d <= p.attack_range + 1.2
              and p.hp > 0.5 * p.max_hp and p.expl_mute_until <= now):
            return cast("E", p.pos)
        r = ready("R")
        if r is not None and hero:
            if r.shape == "explshow" and d <= p.attack_range + 1.0 and p.expl_volume < 90.0:
                return cast("R", p.pos)
            if r.shape == "explboom" and d <= 4.0 and p.expl_mute_until <= now:
                return cast("R", p.pos)
        if p.expl_mute_until > now:
            return True
        mv = ready("W")
        if mv is not None and hero and d <= mv.range - 0.5:
            return cast("W", target.pos)
        mv = ready("Q")
        if mv is not None and d <= mv.range - 0.5 and p.expl_show_until <= now:
            if p.expl_volume >= 80.0 or (hero and (p.expl_volume >= 50.0
                                                   or target.hp < 0.3 * target.max_hp)):
                return cast("Q", target.pos)
        return True
