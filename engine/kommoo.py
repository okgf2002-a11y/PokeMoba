"""Regole della linea Jangmo-o > Hakamo-o > Kommo-o (duellante split-pusher da
corsia laterale: vince l'uno contro uno, scappa quando arrivano in due, spinge
da solo).

Puro: nessun pygame. Mixin di Match (engine/match.py) come Incineroar: usa lo
stesso stato (self.time, self.world, self.fx_events, _combat_hash, gli
_apply_*). Il client legge i campi `kommo_*` delle unità (i timer *_until
passano da soli anche online), la lista condivisa `kommo_arenas` e gli eventi fx.

Passiva Codice del Guerriero (tutta la linea), ricalcolata a ogni tick:
  - esattamente un Pokémon nemico entro 8 tile = DUELLO: +10% danno inflitto,
    +10% Difesa e Dif. Sp.;
  - due o più Pokémon nemici entro 8 tile: +15% velocità di movimento;
  - nessun Pokémon alleato entro 10 tile: +25% danno a torri e minion;
  - durante la propria Arena del Guerriero è sempre in Duello.
  Lo stato (kommo_state, bit DUEL/CROWD/ALONE) si vede con un'icona.

Mosse: Q Dragartigli (arco ravvicinato; Stramontante: montante su un solo
bersaglio che lo lancia in aria 0,75 s e colpisce anche chi è in volo o non
bersagliabile perché in aria, interrompendo il volo; Assorbipugno: colpo che
cura del 50% del danno), W Scaglie Risonanti (cono, -20% Difesa ai colpiti per
4 s e -10% a sé; Sfida: colpo su un Pokémon entro 5 tile, provocato 1 s e
legato 3 s: oltre 6 tile viene trascinato indietro e rallentato; Granfisico:
stesso cono + Attacco e Difesa per grado, attivandola +25% per 4 s), E Carica
Draconica (scatto di 4 tile che si ferma sul primo nemico e lo colpisce;
Codadrago: lo respinge di 4 tile; Doppia carica: 2 cariche con ricarica
separata), R Anima Rimbombante (-33% HP max, mai sotto 1, e +30% a Attacco,
Difesa, Att. Sp., Dif. Sp. e velocità per 8 s) / Arena del Guerriero (anello
di muri di raggio 4 tra Kommo-o e un Pokémon nemico entro 5 tile, per 4 s:
nessuno entra né esce, scatti e teletrasporti compresi).
"""
from __future__ import annotations

import math

from .entities import Minion, Pokemon, Structure, Wild
from .grid import TILE_PILLAR
from .hitshapes import in_cone
from .moves import Move
from .vec import Vec2

CODE_ID = "codiceguerriero"
KOMMO_PASSIVES = {CODE_ID}
KOMMO_DEX = (782, 783, 784)

DUEL_RANGE = 8.0            # Codice del Guerriero: raggio di conteggio dei nemici
DUEL_DMG = 1.10             #   Duello: +10% danno inflitto
DUEL_DEF = 1.10             #   Duello: +10% Difesa e Dif. Sp.
CROWD_SPEED = 1.15          #   due o più nemici: +15% velocità
ALONE_RANGE = 10.0          #   nessun alleato entro 10 tile...
ALONE_MULT = 1.25           #   ...+25% a torri e minion

ST_DUEL, ST_CROWD, ST_ALONE = 1, 2, 4

DRAG_STUN = 0.12            # chi è respinto/trascinato non agisce (rinnovato ogni tick)
ARENA_BAND = 0.5            # tile dell'anello: |distanza del centro - raggio| <= 0.5


def has_code(p) -> bool:
    return getattr(p, "passive_id", "") in KOMMO_PASSIVES


class KommooMixin:
    # Agganci al Match (registro in engine/lines.py).
    LINE = {
        "passives": frozenset(KOMMO_PASSIVES),
        "init": "_init_kommo",
        "update": "_update_kommo",
        "precheck": "_kommo_precheck",
        "cast": "_kommo_cast",
        "bot_cast": "_bot_kommo_cast",
        "speed_mult": "_kommo_speed_mult",
        "net": {
            # L'Arena è un ostacolo: la vedono tutti e due le squadre.
            "shared": ("kommo_arenas",),
            "unit_flags": {"kommo_state": 0, "kommo_tie_src": -1},
        },
    }

    def _init_kommo(self) -> None:
        self.kommo_rushes: list[dict] = []   # Carica Draconica in corso
        self.kommo_knocks: list[dict] = []   # Codadrago: nemici respinti
        # Arena del Guerriero: {"c","r","start","end","team","caster_id",
        # "target_id","tiles":[[tx,ty,tile di prima]],"caught":set(id dentro)}
        self.kommo_arenas: list[dict] = []
        self._kommo_cone_cache: dict = {}    # Granfisico: id mossa -> Move del cono

    # --- dispatcher --------------------------------------------------------------
    def _kommo_cast(self, p, mv, rank, origin, tgt, dirv) -> bool:
        fn = {"kommoclaw": self._cast_kommoclaw, "kommouppercut": self._cast_kommouppercut,
              "kommodrain": self._cast_kommodrain, "kommoscales": self._cast_kommoscales,
              "kommochallenge": self._cast_kommochallenge, "kommorush": self._cast_kommorush,
              "kommosoul": self._cast_kommosoul, "kommoarena": self._cast_kommoarena
              }.get(mv.shape)
        if fn is None:
            return False
        fn(p, mv, rank, origin, tgt, dirv)
        return True

    def _kommo_precheck(self, p, mv, tgt) -> bool:
        """Sfida e Arena senza un Pokémon nemico a portata: non partono e la
        ricarica non si spende. Carica Draconica bloccata da Cucitombra."""
        if mv.shape == "kommochallenge":
            return self._kommo_pick(p, tgt, mv.range) is not None
        if mv.shape == "kommoarena":
            return self._kommo_pick(p, tgt, mv.range) is not None
        if mv.shape == "kommorush":
            return p.dashlock_until <= self.time
        return True

    # --- bersagli ----------------------------------------------------------------
    def _kommo_foe_ok(self, p, e, pokemon_only=False, structures=True) -> bool:
        if e.team == p.team or not getattr(e, "alive", False):
            return False
        if pokemon_only and not isinstance(e, Pokemon):
            return False
        kinds = (Pokemon, Minion, Wild, Structure) if structures else (Pokemon, Minion, Wild)
        if not isinstance(e, kinds):
            return False
        if isinstance(e, Pokemon) and (e.untargetable_until > self.time
                                       or (e.is_decoy and pokemon_only)):
            return False
        return True

    def _kommo_cone(self, p, origin, dirv, rng, half, pokemon_only=False):
        out = []
        for e in self._combat_hash.query_radius(origin.x, origin.y, rng + 1.5):
            if not self._kommo_foe_ok(p, e, pokemon_only):
                continue
            if in_cone(e.pos, getattr(e, "radius", 0.0), origin, dirv, rng, half):
                out.append(e)
        return out

    def _kommo_pick(self, p, tgt, rng):
        """Pokémon nemico entro `rng` da Kommo-o più vicino al punto mirato."""
        best, bd = None, 1e9
        for e in self.world.pokemons():
            if not self._kommo_foe_ok(p, e, pokemon_only=True) or e.is_decoy:
                continue
            if e.pos.dist(p.pos) > rng + e.radius + p.radius:
                continue
            d = e.pos.dist(tgt)
            if d < bd:
                best, bd = e, d
        return best

    def _kommo_single(self, p, origin, dirv, rng, half, anti_air=False):
        """Un solo bersaglio nel cono: preferisce i Pokémon, poi il più vicino.
        `anti_air`: vale anche chi è in volo o non bersagliabile perché in aria."""
        best, bk = None, 1e9
        cands = list(self._kommo_cone(p, origin, dirv, rng, half))
        if anti_air:
            for e in self.world.pokemons():
                if (e.team != p.team and e.alive and not e.is_decoy and e not in cands
                        and self._kommo_in_air(e)
                        and in_cone(e.pos, e.radius, origin, dirv, rng, half)):
                    cands.append(e)
        for e in cands:
            k = origin.dist(e.pos) - (10.0 if isinstance(e, Pokemon) else 0.0)
            if k < bk:
                best, bk = e, k
        return best

    # --- Stramontante: chi è in aria ------------------------------------------------
    def _kommo_in_air(self, e) -> bool:
        """In volo o non bersagliabile perché in aria (Taxi Volante, Rimbalzo,
        scavalcamento dei muri, salti)."""
        if not isinstance(e, Pokemon) or not e.alive:
            return False
        if any(fl.get("phase") == "flight" and e.id in (fl["caster_id"], fl.get("ally_id"))
               for fl in getattr(self, "taxi_flights", ())):
            return True
        if any(al["pid"] == e.id for al in getattr(self, "air_landings", ())):
            return True
        if any(lp["pid"] == e.id for lp in getattr(self, "claw_leaps", ())):
            return True
        return e.untargetable_until > self.time and e.air_z > 0.05

    def _kommo_ground(self, e) -> bool:
        """Interrompe il volo di `e` (lo riporta a terra dov'è). True se era in aria
        o stava canalizzando Volo."""
        now = self.time
        grounded = self._cancel_fly(e)   # Volo di Charizard in canalizzazione
        for fl in list(getattr(self, "taxi_flights", ())):
            if e.id not in (fl["caster_id"], fl.get("ally_id")):
                continue
            # Taxi Volante: scendono tutti e due dove si trovano.
            for rid in (fl["caster_id"], fl.get("ally_id")):
                r = self.world.get(rid) if rid is not None else None
                if r is None:
                    continue
                r.air_z = 0.0
                r.channel_until = r.root_until = r.untargetable_until = now
                r.pos = self._nearest_walkable(r.pos, fl.get("src", fl["origin"]))
                r.stop()
            self.taxi_flights.remove(fl)
            grounded = True
        for al in list(getattr(self, "air_landings", ())):
            if al["pid"] == e.id:   # Rimbalzo: atterra subito senza colpire
                self.air_landings.remove(al)
                e.untargetable_until = now
                e.stun_until = now
                grounded = True
        for lp in list(getattr(self, "claw_leaps", ())):
            if lp["pid"] == e.id:   # balzo sui muri: cade sul lato di partenza
                self.claw_leaps.remove(lp)
                e.air_z = 0.0
                e.untargetable_until = now
                e.stun_until = now
                e.pos = self._nearest_walkable(e.pos, lp["a"])
                grounded = True
        if e.untargetable_until > now and e.air_z > 0.05:
            e.untargetable_until = now
            e.air_z = 0.0
            grounded = True
        if grounded:
            e.channel_until = min(e.channel_until, now)
            self.fx_events.append({"kind": "area", "c": (e.pos.x, e.pos.y), "radius": 0.9,
                                   "mtype": "Fighting", "fx": "kommogrounded"})
        return grounded

    # --- Codice del Guerriero -------------------------------------------------------
    def _kommo_in_arena(self, p) -> bool:
        return any(a["caster_id"] == p.id for a in self.kommo_arenas)

    def _kommo_code_state(self, p) -> int:
        if not p.alive:
            return 0
        foes = allies = 0
        for q in self.world.pokemons():
            if not q.alive or q.is_decoy or q is p:
                continue
            d = q.pos.dist(p.pos)
            if q.team != p.team:
                if d <= DUEL_RANGE + q.radius:
                    foes += 1
            elif d <= ALONE_RANGE + q.radius:
                allies += 1
        st = 0
        if self._kommo_in_arena(p) or foes == 1:
            st |= ST_DUEL
        elif foes >= 2:
            st |= ST_CROWD
        if allies == 0:
            st |= ST_ALONE
        return st

    def _kommo_dmg_mult(self, attacker, target) -> float:
        """Duello: +10% a tutto; da solo: +25% a torri e minion."""
        if not isinstance(attacker, Pokemon) or not has_code(attacker):
            return 1.0
        st = attacker.kommo_state
        m = DUEL_DMG if st & ST_DUEL else 1.0
        if st & ST_ALONE and isinstance(target, (Minion, Structure)):
            m *= ALONE_MULT
        return m

    def _kommo_speed_mult(self, p) -> float:
        m = 1.0
        if p.kommo_state & ST_CROWD:
            m *= CROWD_SPEED
        if p.kommo_soul_until > self.time:
            m *= p.kommo_soul_mult
        return m

    def _kommo_stat_mults(self, p) -> None:
        now = self.time
        atk = spa = dfn = spd = 1.0
        if p.kommo_state & ST_DUEL:
            dfn *= DUEL_DEF
            spd *= DUEL_DEF
        if p.kommo_soul_until > now:
            s = p.kommo_soul_mult
            atk *= s
            spa *= s
            dfn *= s
            spd *= s
        if p.kommo_scale_until > now:     # Scaglie Risonanti subite
            dfn *= p.kommo_scale_mult
        if p.kommo_self_until > now:      # Scaglie Risonanti lanciate (Kommo-o)
            dfn *= p.kommo_self_mult
        p.kommo_atk_mult, p.kommo_spa_mult = atk, spa
        p.kommo_def_mult, p.kommo_spdef_mult = dfn, spd

    # --- Q Dragartigli / Stramontante / Assorbipugno ---------------------------------
    def _cast_kommoclaw(self, p, mv, rank, origin, tgt, dirv):
        foes = self._kommo_cone(p, origin, dirv, mv.range, math.radians(mv.angle))
        for e in foes:
            self._hit(p, mv, rank, e)
        self.fx_events.append({"kind": "cone", "o": (origin.x, origin.y), "dir": (dirv.x, dirv.y),
                               "range": mv.range, "angle": mv.angle, "mtype": mv.type,
                               "n": len(foes)})

    def _cast_kommouppercut(self, p, mv, rank, origin, tgt, dirv):
        fx = mv.effects
        e = self._kommo_single(p, origin, dirv, mv.range, math.radians(mv.angle),
                               anti_air=bool(fx.get("anti_air")))
        tip = origin + dirv * min(mv.range, 1.2)
        air = False
        if e is not None:
            if isinstance(e, Pokemon):
                air = self._kommo_ground(e)
            self._hit(p, mv, rank, e)
            if isinstance(e, Pokemon) and e.alive:
                self._apply_airborne(e, float(fx.get("air", 0.75)), 1.3)
            tip = Vec2(e.pos.x, e.pos.y)
        self.fx_events.append({"kind": "attack", "a": (origin.x, origin.y), "b": (tip.x, tip.y),
                               "mtype": mv.type, "melee": True, "hit": e is not None,
                               "air": air})

    def _cast_kommodrain(self, p, mv, rank, origin, tgt, dirv):
        e = self._kommo_single(p, origin, dirv, mv.range, math.radians(mv.angle))
        tip = origin + dirv * min(mv.range, 1.2)
        healed = 0.0
        if e is not None:
            now = self.time
            sh0 = e.shield if isinstance(e, Pokemon) and e.shield_until > now else 0.0
            before = e.hp + sh0
            self._hit(p, mv, rank, e)
            sh1 = e.shield if isinstance(e, Pokemon) and e.shield_until > now else 0.0
            dealt = max(0.0, before - max(0.0, e.hp) - sh1)
            if dealt > 0.0:
                hp0 = p.hp
                self._give_heal(p, p, dealt * float(mv.effects.get("drain", 0.5)))
                healed = p.hp - hp0
            tip = Vec2(e.pos.x, e.pos.y)
        self.fx_events.append({"kind": "attack", "a": (origin.x, origin.y), "b": (tip.x, tip.y),
                               "mtype": mv.type, "melee": True, "hit": e is not None,
                               "heal": round(healed, 1)})

    # --- W Scaglie Risonanti / Sfida / Granfisico ---------------------------------------
    def _kommo_cone_move(self, mv) -> Move:
        """Granfisico mantiene il cono delle Scaglie: danno con tipo e categoria
        del blocco "cone" (Drago speciale)."""
        cone = mv.effects.get("cone")
        if not cone:
            return mv
        cache = self._kommo_cone_cache
        cached = cache.get(mv.id)
        if cached is None:
            cached = Move(slot=mv.slot, max_rank=mv.max_rank, d={
                "id": mv.id + "_cone", "name": mv.name, "type": cone.get("type", "Dragon"),
                "category": cone.get("category", "special"), "power": cone.get("power", [60]),
                "ratio": cone.get("ratio", 0.6), "shape": mv.shape, "fx": mv.fx})
            cache[mv.id] = cached
        return cached

    def _cast_kommoscales(self, p, mv, rank, origin, tgt, dirv):
        fx = mv.effects
        now = self.time
        hmv = self._kommo_cone_move(mv)
        dur = float(fx.get("duration", 4.0))
        foes = self._kommo_cone(p, origin, dirv, mv.range, math.radians(mv.angle))
        for e in foes:
            self._hit(p, hmv, rank, e)
            if isinstance(e, Pokemon) and e.alive:
                e.kommo_scale_until = now + dur
                e.kommo_scale_mult = float(fx.get("def_down", 0.8))
        if fx.get("self_def"):
            p.kommo_self_until = now + dur
            p.kommo_self_mult = float(fx["self_def"])
        bulk = fx.get("bulk")
        if bulk and "assault_vest" not in self._fx_items(p):   # Corpetto Assalto: niente bonus attivo
            bd = float(bulk.get("duration", 4.0))
            self._apply_atk(p, float(bulk.get("atk", 1.25)), bd)
            self._apply_def_buff(p, float(bulk.get("def", 1.25)), bd)
        self._kommo_stat_mults(p)
        self.fx_events.append({"kind": "cone", "o": (origin.x, origin.y), "dir": (dirv.x, dirv.y),
                               "range": mv.range, "angle": mv.angle, "mtype": hmv.type,
                               "n": len(foes), "bulk": bool(bulk)})

    def _cast_kommochallenge(self, p, mv, rank, origin, tgt, dirv):
        fx = mv.effects
        e = self._kommo_pick(p, tgt, mv.range)
        if e is None:
            return
        self._hit(p, mv, rank, e)
        self.fx_events.append({"kind": "attack", "a": (origin.x, origin.y), "b": (e.pos.x, e.pos.y),
                               "mtype": mv.type, "melee": False, "fx": "kommochallenge"})
        if not e.alive or self._cc_immune(e):
            return
        self._apply_taunt(e, p, float(fx.get("provoke", 1.0)))
        e.kommo_tie_src = p.id
        e.kommo_tie_until = self.time + float(fx.get("tether", 3.0))
        e.kommo_tie_range = float(fx.get("tether_range", 6.0))
        e.kommo_tie_pull = float(fx.get("pull_to", 4.5))
        sl = fx.get("pull_slow", {})
        e.kommo_tie_slow = (float(sl.get("mult", 0.6)), float(sl.get("duration", 1.0)))

    def _kommo_tether_tick(self, e) -> None:
        now = self.time
        src = self.world.get(e.kommo_tie_src)
        if (e.kommo_tie_until <= now or not e.alive or src is None or not src.alive):
            e.kommo_tie_src = -1
            e.kommo_tie_until = -1.0
            return
        d = e.pos.dist(src.pos)
        if d <= e.kommo_tie_range or self._unmovable(e):
            return
        # Troppo lontano: trascinato indietro (fino al primo muro) e rallentato.
        to = (src.pos - e.pos).normalized()
        dest = src.pos - to * min(e.kommo_tie_pull, d)
        start = Vec2(e.pos.x, e.pos.y)
        e.pos = self._clamp_to_wall(start, dest)
        e.stop()
        mult, dur = e.kommo_tie_slow
        self._apply_slow(e, mult, dur)
        self.fx_events.append({"kind": "dash", "a": (start.x, start.y), "b": (e.pos.x, e.pos.y),
                               "mtype": "Fighting", "fx": "kommopull"})

    # --- E Carica Draconica / Codadrago / Doppia carica ------------------------------------
    def _cast_kommorush(self, p, mv, rank, origin, tgt, dirv):
        if p.dashlock_until > self.time:
            return
        cts = mv.effects.get("charge_times")
        if cts and mv.charges > 0:   # Doppia carica: ogni carica ha la sua ricarica
            ct = float(cts[min(max(1, rank), len(cts)) - 1])
            p.kommo_charge_t = [t for t in p.kommo_charge_t if t > self.time] + [self.time + ct]
            p.kommo_charge_ct = ct
        p.stop()
        p.aa_active = False
        p.channel_until = self.time + mv.range / max(0.1, mv.speed) + 0.1
        self.kommo_rushes.append({"pid": p.id, "dir": Vec2(dirv.x, dirv.y), "left": mv.range,
                                  "speed": mv.speed, "mv": mv, "rank": rank, "fx_next": 0.0,
                                  "start": Vec2(origin.x, origin.y)})

    def _kommo_end_rush(self, p) -> None:
        p.channel_until = self.time
        p.stop()

    def _update_kommo_rushes(self, dt: float) -> None:
        keep = []
        g = self.world.grid
        for ru in self.kommo_rushes:
            p = self.world.get(ru["pid"])
            if p is None or not p.alive or self._immobile(p):
                if p is not None:
                    p.channel_until = self.time
                continue
            if any(z["team"] != p.team and p.pos.dist(z["c"]) <= z["radius"] + p.radius
                   for z in self.smackdown_zones):   # Abbattimento nemico: si ferma
                self._intercept_dash(p, p.pos, p.pos)
                self._kommo_end_rush(p)
                continue
            mv, d = ru["mv"], ru["dir"]
            step = min(ru["speed"] * dt, max(0.0, ru["left"]))
            nxt = p.pos + d * step
            front = nxt + d * (p.radius * 0.8)
            if not g.is_walkable_point(front.x, front.y):   # muro (o anello dell'Arena)
                self._kommo_end_rush(p)
                continue
            p.pos = nxt
            p.stop()
            ru["left"] -= step
            hit = None
            for e in self._combat_hash.query_radius(p.pos.x, p.pos.y, p.radius + 1.5):
                if not self._kommo_foe_ok(p, e, structures=False):
                    continue
                if e.pos.dist(p.pos) <= p.radius + getattr(e, "radius", 0.0) + mv.radius * 0.5:
                    hit = e
                    break
            if self.time >= ru["fx_next"]:
                ru["fx_next"] = self.time + 0.05
                self.fx_events.append({"kind": "dash", "a": (p.pos.x - d.x * 0.7, p.pos.y - d.y * 0.7),
                                       "b": (p.pos.x, p.pos.y), "mtype": "Dragon", "fx": "kommorush"})
            if hit is not None:
                self._kommo_rush_hit(p, ru, hit)
                self._kommo_end_rush(p)
                continue
            if ru["left"] <= 0.0:
                self._kommo_end_rush(p)
                continue
            keep.append(ru)
        self.kommo_rushes = keep

    def _kommo_rush_hit(self, p, ru, e) -> None:
        mv = ru["mv"]
        self._hit(p, mv, ru["rank"], e)
        self.fx_events.append({"kind": "area", "c": (e.pos.x, e.pos.y), "radius": 0.8,
                               "dir": (ru["dir"].x, ru["dir"].y), "mtype": mv.type,
                               "fx": "kommorushhit"})
        kb = float(mv.effects.get("knockback", 0.0))
        if (kb > 0.0 and e.alive and isinstance(e, (Pokemon, Minion, Wild))
                and not self._cc_immune(e) and not self._unmovable(e)
                and getattr(e, "kind", "") != "regigigas"):
            # Codadrago: alla fine dello scatto il nemico vola via di 4 tile.
            self.kommo_knocks.append({"pid": e.id, "dir": Vec2(ru["dir"].x, ru["dir"].y),
                                      "left": kb, "total": kb,
                                      "speed": float(mv.effects.get("kb_speed", 16.0)),
                                      "fx_next": 0.0})
            e.stop()
            e.aa_active = False
            self.fx_events.append({"eid": e.id, "anim": "Hurt"})

    def _update_kommo_knocks(self, dt: float) -> None:
        keep = []
        g = self.world.grid
        for kn in self.kommo_knocks:
            e = self.world.get(kn["pid"])
            if e is None or not e.alive:
                continue
            d = kn["dir"]
            step = min(kn["speed"] * dt, max(0.0, kn["left"]))
            nxt = e.pos + d * step
            front = nxt + d * (getattr(e, "radius", 0.4) * 0.8)
            if not g.is_walkable_point(front.x, front.y):
                e.air_z = 0.0
                e.stop()
                self.fx_events.append({"kind": "area", "c": (e.pos.x, e.pos.y), "radius": 0.8,
                                       "mtype": "Dragon", "fx": "kommotailland"})
                continue
            e.pos = nxt
            e.stop()
            kn["left"] -= step
            u = 1.0 - kn["left"] / max(1e-6, kn["total"])
            e.air_z = 0.5 * 4.0 * u * (1.0 - u)
            if hasattr(e, "stun_until"):   # i minion non hanno stati: basta fermarli
                e.stun_until = max(e.stun_until, self.time + DRAG_STUN)
            if self.time >= kn["fx_next"]:
                kn["fx_next"] = self.time + 0.05
                self.fx_events.append({"kind": "dash", "a": (e.pos.x - d.x * 0.5, e.pos.y - d.y * 0.5),
                                       "b": (e.pos.x, e.pos.y), "mtype": "Dragon",
                                       "fx": "kommotail", "z": e.air_z})
            if kn["left"] <= 0.0:
                e.air_z = 0.0
                self.fx_events.append({"kind": "area", "c": (e.pos.x, e.pos.y), "radius": 0.8,
                                       "mtype": "Dragon", "fx": "kommotailland"})
                continue
            keep.append(kn)
        self.kommo_knocks = keep

    def _kommo_charges_tick(self, p) -> None:
        """Doppia carica: 2 cariche, ognuna col suo conto alla rovescia."""
        ms = p.moveset.get("E")
        mv = ms.chosen if ms is not None else None
        if mv is None or mv.charges <= 0 or not mv.effects.get("charge_times"):
            return
        now = self.time
        pend = sorted(t for t in p.kommo_charge_t if t > now)
        p.kommo_charge_t = pend
        ready = mv.charges - len(pend)
        frac = 0.0
        if pend and ready < mv.charges:
            frac = max(0.0, min(0.999, 1.0 - (pend[0] - now) / max(0.1, p.kommo_charge_ct)))
        ms.charges_cur = float(ready) + frac

    # --- R Anima Rimbombante -------------------------------------------------------------------
    def _cast_kommosoul(self, p, mv, rank, origin, tgt, dirv):
        fx = mv.effects
        cost = float(fx.get("hp_cost", 0.33)) * p.max_hp
        p.hp = max(1.0, p.hp - cost)   # mai sotto 1 HP
        p.kommo_soul_until = self.time + float(fx.get("duration", 8.0))
        p.kommo_soul_mult = float(fx.get("mult", 1.3))
        self._kommo_stat_mults(p)
        self.fx_events.append({"kind": "area", "c": (origin.x, origin.y), "radius": mv.radius,
                               "mtype": mv.type, "fx": "kommosoul"})

    # --- R Arena del Guerriero -------------------------------------------------------------------
    def _cast_kommoarena(self, p, mv, rank, origin, tgt, dirv):
        e = self._kommo_pick(p, tgt, mv.range)
        if e is None:
            return
        for old in [a for a in self.kommo_arenas if a["caster_id"] == p.id]:
            self._kommo_arena_end(old)
            self.kommo_arenas.remove(old)
        c = Vec2((p.pos.x + e.pos.x) * 0.5, (p.pos.y + e.pos.y) * 0.5)
        R = mv.radius
        dur = float(mv.effects.get("duration", 4.0))
        ar = {"c": c, "r": R, "start": self.time, "end": self.time + dur, "team": p.team,
              "caster_id": p.id, "target_id": e.id, "tiles": [], "caught": set()}
        # Chi sta dentro (centro entro il raggio) resta dentro, gli altri fuori.
        for u in self.world.alive_units():
            if u.pos.dist(c) < R:
                ar["caught"].add(u.id)
        g = self.world.grid
        cands = []
        r0 = int(math.ceil(R + 1))
        for ty in range(int(c.y) - r0, int(c.y) + r0 + 1):
            for tx in range(int(c.x) - r0, int(c.x) + r0 + 1):
                if not (0 <= ty < len(g.tiles) and 0 <= tx < len(g.tiles[0])):
                    continue
                tc = Vec2(tx + 0.5, ty + 0.5)
                if abs(tc.dist(c) - R) > ARENA_BAND:
                    continue
                cands.append((tx, ty))
        self.kommo_arenas.append(ar)
        self._kommo_arena_stamp(ar, cands)
        self._kommo_arena_clamp(ar, hard=True)
        self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": R, "mtype": mv.type,
                               "fx": "kommoarena"})

    def _kommo_arena_stamp(self, ar, cands=None) -> None:
        """Timbra i tile dell'anello (alla creazione, da `cands`) o li ri-timbra
        dopo un cambio meteo. ar["tiles"] = [[tx, ty, tile di prima], ...]: solo
        quelli davvero diventati muro (il client disegna questi)."""
        g = self.world.grid
        if cands is None:
            for st in ar["tiles"]:
                tx, ty = st[0], st[1]
                t = g.tiles[ty][tx]
                if t != TILE_PILLAR:   # griglia rigenerata: si ri-timbra
                    st[2] = t
                    g.tiles[ty][tx] = TILE_PILLAR
            return
        for tx, ty in cands:
            if not g.is_walkable(tx, ty) or self._pillar_at(tx, ty) is not None:
                continue   # già muro (o pilastro di qualcun altro)
            tc = Vec2(tx + 0.5, ty + 0.5)
            if any(s.alive and tc.dist(s.pos) < s.radius + 0.6 for s in self.world.structures()):
                continue   # mai sopra torri/nucleo
            ar["tiles"].append([tx, ty, g.tiles[ty][tx]])
            g.tiles[ty][tx] = TILE_PILLAR

    def _kommo_arena_end(self, ar) -> None:
        g = self.world.grid
        for tx, ty, prev in ar["tiles"]:
            if g.tiles[ty][tx] == TILE_PILLAR:
                g.tiles[ty][tx] = prev
        ar["tiles"] = []
        self.fx_events.append({"kind": "area", "c": (ar["c"].x, ar["c"].y), "radius": ar["r"],
                               "mtype": "Dragon", "fx": "kommoarenaend"})

    def _kommo_arena_side(self, ar, uid, pos) -> Vec2 | None:
        """Posizione corretta se `pos` sta dal lato sbagliato dell'anello, altrimenti None."""
        c, R = ar["c"], ar["r"]
        off = pos - c
        d = off.length()
        u = off * (1.0 / d) if d > 1e-6 else Vec2(1.0, 0.0)
        if uid in ar["caught"]:
            if d <= R - 0.2:
                return None
            fix = c + u * (R - 1.25)
            return self._nearest_walkable(fix, Vec2(c.x, c.y))
        if d >= R + 0.2:
            return None
        fix = c + u * (R + 1.25)
        return self._nearest_walkable(fix, c + u * (R + 4.0))

    def _kommo_arena_clamp(self, ar, hard=False) -> None:
        """Nessuno entra né esce: chi finisce dall'altra parte (teletrasporti,
        respinte, salti) torna contro il muro dal proprio lato. `hard` = alla
        creazione, spinge fuori dai tile dell'anello anche chi ci sta sopra."""
        for u in self.world.alive_units():
            fix = self._kommo_arena_side(ar, u.id, u.pos)
            if fix is None and hard:
                d = u.pos.dist(ar["c"])
                if abs(d - ar["r"]) <= 1.0:
                    inside = u.id in ar["caught"]
                    off = u.pos - ar["c"]
                    k = off * (1.0 / d) if d > 1e-6 else Vec2(1.0, 0.0)
                    fix = ar["c"] + k * (ar["r"] - 1.25 if inside else ar["r"] + 1.25)
                    fix = self._nearest_walkable(fix, ar["c"] if inside else ar["c"] + k * (ar["r"] + 4.0))
            if fix is None:
                continue
            u.pos = Vec2(fix.x, fix.y)
            u.stop()
            if getattr(u, "recalling", False):
                u.recalling = False   # il richiamo è un teletrasporto: l'Arena lo ferma

    def _kommo_clip_dash(self, p, origin, dest) -> Vec2:
        """Scatti e teletrasporti si fermano contro il muro dell'Arena (chiamata da
        _intercept_dash)."""
        for ar in self.kommo_arenas:
            if self._kommo_arena_side(ar, p.id, dest) is None:
                continue
            d = dest - origin
            n = int(d.length() * 8) + 1
            stop = Vec2(origin.x, origin.y)
            for i in range(n + 1):
                pt = origin + d * (i / n)
                if self._kommo_arena_side(ar, p.id, pt) is not None:
                    break
                stop = pt
            # un passo indietro dal muro
            back = stop - d.normalized() * 0.35 if d.length() > 1e-6 else stop
            dest = back if self._kommo_arena_side(ar, p.id, back) is None else stop
            self.fx_events.append({"kind": "area", "c": (dest.x, dest.y), "radius": 0.7,
                                   "mtype": "Dragon", "fx": "kommoarenablock"})
        return dest

    def _update_kommo_arenas(self) -> None:
        keep = []
        for ar in self.kommo_arenas:
            caster = self.world.get(ar["caster_id"])
            if self.time >= ar["end"] or caster is None or not caster.alive:
                self._kommo_arena_end(ar)
                continue
            self._kommo_arena_stamp(ar)
            self._kommo_arena_clamp(ar)
            keep.append(ar)
        self.kommo_arenas = keep

    # --- tick ----------------------------------------------------------------------------
    def _update_kommo(self, dt: float) -> None:
        if self.kommo_arenas:
            self._update_kommo_arenas()
        if self.kommo_rushes:
            self._update_kommo_rushes(dt)
        if self.kommo_knocks:
            self._update_kommo_knocks(dt)
        now = self.time
        for p in self.world.pokemons():
            if p.kommo_tie_src >= 0:
                self._kommo_tether_tick(p)
            if has_code(p):
                p.kommo_state = self._kommo_code_state(p)
                self._kommo_charges_tick(p)
            elif p.kommo_state:
                p.kommo_state = 0
            if (has_code(p) or p.kommo_scale_until > -1.0 or p.kommo_def_mult != 1.0):
                self._kommo_stat_mults(p)
                if p.kommo_scale_until <= now and not has_code(p):
                    p.kommo_scale_until = -1.0

    # --- bot ------------------------------------------------------------------------------
    def _bot_kommo_cast(self, p, target) -> bool:
        """Mosse senza potenza (R) e quelle che servono a bersaglio preciso."""
        if not isinstance(target, Pokemon) or not has_code(p):
            return False
        d = p.pos.dist(target.pos)
        ms = p.moveset.get("W")
        mv = ms.chosen if ms is not None else None
        if mv is not None and ms.ready and ms.rank > 0:
            if mv.shape == "kommoscales" and d <= mv.range * 0.8:
                p.pending_cast = ("W", target.pos.x, target.pos.y)
                return True
            if mv.shape == "kommochallenge" and d <= mv.range:
                p.pending_cast = ("W", target.pos.x, target.pos.y)
                return True
        ms = p.moveset.get("R")
        mv = ms.chosen if ms is not None else None
        if mv is not None and ms.ready and ms.rank > 0 and ms.unlocked:
            if mv.shape == "kommosoul" and d <= 3.0 and p.hp >= 0.5 * p.max_hp:
                p.pending_cast = ("R", p.pos.x, p.pos.y)
                return True
            if (mv.shape == "kommoarena" and d <= mv.range
                    and p.kommo_state & ST_DUEL and p.hp >= 0.4 * p.max_hp):
                p.pending_cast = ("R", target.pos.x, target.pos.y)
                return True
        return False
