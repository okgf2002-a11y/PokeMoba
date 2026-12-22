"""Regole della linea Popplio > Brionne > Primarina (assassina maga da mid).

Puro: nessun pygame. Mixin di Match (engine/match.py) come Exploud. Il client legge
`prim_bubbles` (bolle della Q, in volo o sospese), `prim_homing` (bolle richiamate dal
Canto) e i campi `prim_*` delle unità.

Passiva Spartito (tutta la linea): ogni bolla o canto a segno su un Pokémon dà 1 Strofa
(massimo 3, 6 s, si rinnova) su UNA sola vittima: colpirne un'altra azzera e riparte da
lei. A 3 Strofe il prossimo attacco base sulla vittima è il Finale: +20% dei suoi HP
mancanti, poi le Strofe si azzerano. Se la vittima cade (uccisione o assist, anche entro
6 s dal Finale) la ricarica di E si azzera.

Mosse: Q Bolla (vola al punto mirato, poi resta sospesa 8 s; massimo 3; scoppia sul primo
nemico; un attacco base nemico la elimina) / Bolla Densa / Bolle Gemelle; W Canto (1,5 s,
si muove ma non attacca né lancia; alla fine danno e le bolle vicine alla vittima le
volano addosso) / Ninnananna / Acuto Finale; E Bolla di Scena (vola sopra i muri,
invisibile oltre 4 tile; un danno da Pokémon o torre la fa scoppiare) / Entrata a
Sorpresa / Doppio Sipario; R Assolo (isola un nemico: niente cure né scudi, i suoi
alleati non lo vedono) / Gran Finale (5 bolle in orbita, le lancia il Canto).

Le bolle SOSPESE sono anche bersagli da un colpo: Ward con kind "bubble"
(World.bubbles(), mai in World.wards()). L'invisibilità la decide la visione dell'host
(`prim_veil`, engine/vision.py): i client nemici non ricevono proprio l'unità.
"""
from __future__ import annotations

import math

from .entities import Minion, Pokemon, Structure, Ward, Wild
from .hitshapes import line_hit
from .movement import _nearest_walkable
from .pathfinding import plan_move
from .vec import Vec2

SPARTITO_ID = "spartito"
PRIM_PASSIVES = {SPARTITO_ID}

VERSE_MAX = 3
VERSE_TIME = 6.0
FINALE_FRAC = 0.20           # degli HP mancanti
AA_MULT = 0.9                # attacco base speciale, come le altre linee da mago
FLY_Z = 0.04                 # Bolla di Scena: quanto basta a passare sui muri (sprite a terra)
SONG_REACH = 9.0             # il Canto si perde se la vittima è oltre
PULL_GAP = 0.1               # s tra una bolla richiamata e la successiva
ORBIT_R = 1.35               # Gran Finale: raggio dell'orbita (anche per la grafica)
ORBIT_W = 2.6                # rad/s
TWIN_GAP = 0.75              # Bolle Gemelle: scostamento dal punto mirato


def is_prim(p) -> bool:
    return getattr(p, "passive_id", "") in PRIM_PASSIVES


def orbit_pos(p, i: int, n: int, now: float) -> tuple:
    """Posizione (tile) dell'i-esima bolla in orbita: la stessa per motore e grafica."""
    a = now * ORBIT_W + i * math.tau / max(1, n)
    return p.pos.x + math.cos(a) * ORBIT_R, p.pos.y + math.sin(a) * ORBIT_R * 0.7


def fly_dest(grid, pos, target):
    """Arrivo di un ordine di movimento in Bolla di Scena: lo stesso punto raggiungibile
    di chi cammina, ma ci si va in linea retta. Usata anche dalla predizione online."""
    if not grid.is_walkable_point(pos[0], pos[1]):       # sopra un muro
        near = _nearest_walkable(grid, Vec2(pos[0], pos[1]), False)
        if near is None:
            return None
        pos = (near.x, near.y)
    pts = plan_move(grid, pos, target)
    return pts[-1] if pts else None


def _p(v) -> Vec2:
    return Vec2(v.x, v.y)


class PrimarinaMixin:
    LINE = {
        "passives": frozenset(PRIM_PASSIVES),
        "init": "_init_prim",
        "update": "_update_prim",
        "precheck": "_prim_precheck",
        "cast": "_prim_cast",
        "bot_cast": "_bot_prim_cast",
        "speed_mult": "_prim_speed_mult",
        "net": {
            "lists": {"prim_bubbles": "pos", "prim_homing": "pos"},
            "moving": ("prim_bubbles", "prim_homing"),
            "unit_flags": {"prim_mark": 0, "prim_orbit_n": 0, "prim_song_tid": 0},
            "me": ("prim_victim", "prim_strofe"),
        },
    }

    def _init_prim(self) -> None:
        self.prim_bubbles: list[dict] = []   # speed 0 = sospesa ("wid": il suo Ward)
        self.prim_homing: list[dict] = []

    def _prim_fx(self, c, fx, radius=0.8, **kw) -> None:
        self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": radius,
                               "mtype": "Water", "fx": fx, **kw})

    def _prim_foe_ok(self, team, e) -> bool:
        return (e.team != team and getattr(e, "alive", False)
                and isinstance(e, (Pokemon, Minion, Wild))
                and not (isinstance(e, Pokemon) and e.untargetable_until > self.time))

    def _prim_pick(self, p, tgt, rng, hero_only=False):
        """Nemico visibile entro `rng` (bordo a bordo) più vicino al punto mirato; un
        Pokémon ha 2 tile di vantaggio su minion e neutrali."""
        seen = self.vision.visible_enemies.get(p.team)
        best, bd = None, 1e9
        for e in self._combat_hash.query_radius(p.pos.x, p.pos.y, rng + 2.0):
            hero = isinstance(e, Pokemon)
            if (not self._prim_foe_ok(p.team, e) or (hero_only and not hero)
                    or (seen is not None and e.id not in seen)
                    or e.pos.dist(p.pos) > rng + e.radius + p.radius):
                continue
            d = e.pos.dist(tgt) - (2.0 if hero else 0.0)
            if d < bd:
                best, bd = e, d
        return best

    # --- dispatcher --------------------------------------------------------------
    def _prim_precheck(self, p, mv, tgt) -> bool:
        """Mentre canta parte solo la E; Canto e Assolo vogliono un bersaglio."""
        if (is_prim(p) and p.prim_song_until > self.time
                and mv.shape in ("primbubble", "primsong", "primsolo", "primgrand")):
            return False
        if mv.shape in ("primsong", "primsolo"):
            return self._prim_pick(p, tgt, mv.range, mv.shape == "primsolo") is not None
        return True

    def _prim_cast(self, p, mv, rank, origin, tgt, dirv) -> bool:
        fn = {"primbubble": self._cast_primbubble, "primsong": self._cast_primsong,
              "primstage": self._cast_primstage, "primsolo": self._cast_primsolo,
              "primgrand": self._cast_primgrand}.get(mv.shape)
        if fn is None:
            return False
        if mv.shape != "primstage" and p.prim_stage_until > self.time:
            self._prim_exit(p)                   # lanciare la fa uscire
        fn(p, mv, rank, origin, tgt, dirv)
        return True

    # --- Spartito ---------------------------------------------------------------------
    def _prim_aa_power(self, u) -> float:
        return u.stats.sp_attack * AA_MULT + u.eff_sp_attack()

    def _prim_verse(self, p, e, n: int = 1) -> None:
        """Un colpo a segno: Strofa sulla vittima (una sola alla volta)."""
        if (not is_prim(p) or not p.alive or not isinstance(e, Pokemon) or e.is_decoy
                or e.team == p.team or not e.alive):
            return
        now = self.time
        if p.prim_surprise_until > now:          # Entrata a Sorpresa: il primo colpo
            p.prim_surprise_until = -1.0
            n = max(n, p.prim_surprise)
        if p.prim_victim != e.id or p.prim_strofe_until <= now:
            p.prim_strofe = 0
        p.prim_victim = e.id
        p.prim_strofe = min(VERSE_MAX, p.prim_strofe + n)
        p.prim_strofe_until = p.prim_mem_until = now + VERSE_TIME
        self._prim_fx(e.pos, "primverse", 0.7, tgt=e.id, src=p.id, n=p.prim_strofe)

    def _prim_after_aa(self, u, tgt) -> None:
        if not is_prim(u) or not isinstance(tgt, Pokemon) or tgt.is_decoy:
            return
        now = self.time
        if (tgt.alive and u.prim_victim == tgt.id and u.prim_strofe >= VERSE_MAX
                and u.prim_strofe_until > now):
            u.prim_strofe, u.prim_strofe_until = 0, -1.0     # la vittima resta in memoria
            u.prim_mem_until = now + VERSE_TIME
            raw = FINALE_FRAC * max(0.0, tgt.max_hp - tgt.hp)
            self._prim_fx(tgt.pos, "primfinale", 1.3, tgt=tgt.id, src=u.id)
            if raw > 0.0:
                dmg = self._mitigate_hit(u, tgt, raw, magic=True)
                self._dmg_label = "Finale"
                self._deal_damage(u, tgt, dmg)
                self._dmg_label = None
        if u.alive and u.prim_surprise_until > now:   # il primo colpo può essere un attacco
            self._prim_verse(u, tgt, u.prim_surprise)

    def _prim_on_takedown(self, victim, killer, assisters) -> None:
        """Uccisione o assist sulla vittima: la E torna pronta."""
        for p in ([killer] if killer is not None else []) + list(assisters):
            if is_prim(p) and p.prim_victim == victim.id and p.prim_mem_until > self.time:
                p.prim_stage_ready = self.time
                ms = p.moveset.get("E")
                if ms is not None:
                    ms.cooldown_remaining = 0.0
                self._prim_fx(p.pos, "primencore", 1.0, tgt=p.id)

    def _prim_on_death(self, victim) -> None:
        """Caduta la vittima: Strofe azzerate. Caduta lei: sparisce tutto il suo."""
        for p in self.world.pokemons():
            if p.prim_victim == victim.id:
                self._prim_forget(p)
        victim.prim_solo_until = -1.0
        if not is_prim(victim):
            return
        self._prim_forget(victim)
        for b in self.prim_bubbles:
            if b["caster_id"] == victim.id:
                self._prim_drop(b)
        self.prim_bubbles = [b for b in self.prim_bubbles if b["caster_id"] != victim.id]
        self.prim_homing = [b for b in self.prim_homing if b["caster_id"] != victim.id]
        for e in self.world.pokemons():
            if e.prim_solo_by == victim.id:
                e.prim_solo_until, e.prim_solo_by = -1.0, 0
        if victim.prim_stage_until > 0.0 or victim.prim_encore_until > 0.0:
            self._prim_stage_cd(victim)
        victim.prim_stage_until = victim.prim_encore_until = victim.prim_surprise_until = -1.0
        victim.prim_encore = victim.prim_veil = 0.0
        victim.prim_orbit_n, victim.prim_orbit_until = 0, -1.0
        self._prim_hush(victim)

    @staticmethod
    def _prim_forget(p) -> None:
        p.prim_victim = p.prim_strofe = 0
        p.prim_strofe_until = p.prim_mem_until = -1.0

    # --- Q: Bolla ------------------------------------------------------------------------
    def _cast_primbubble(self, p, mv, rank, origin, tgt, dirv):
        n = int(mv.effects.get("count", 1))
        side = Vec2(-dirv.y, dirv.x)
        d = min(mv.range, origin.dist(tgt))
        for i in range(n):
            dest = origin + dirv * d + side * (TWIN_GAP * (2 * i - (n - 1)))
            dest = self._clamp_to_wall(origin, dest)
            to = dest - origin
            self.prim_bubbles.append({
                "pos": _p(origin), "dir": to.normalized() if to.length() > 1e-6 else dirv,
                "speed": mv.speed, "left": to.length(), "radius": mv.radius, "team": p.team,
                "caster_id": p.id, "mv": mv, "rank": rank, "born": self.time, "until": 0.0,
                "wid": 0, "thick": "slow" in mv.effects, "twin": n > 1})
        mine = [b for b in self.prim_bubbles if b["caster_id"] == p.id]
        for b in mine[:max(0, len(mine) - int(mv.effects.get("max", 3)))]:
            self._prim_drop(b)                   # le più vecchie
            self.prim_bubbles.remove(b)

    def _prim_drop(self, b, fx: str = "primfade") -> None:
        """La bolla sparisce senza fare danno."""
        self._prim_unward(b)
        self._prim_fx(b["pos"], fx, 0.6)

    def _prim_unward(self, b) -> None:
        w = self.world.get(b["wid"]) if b["wid"] else None
        if w is not None:
            self._remove_ward(w)
        b["wid"] = 0

    def _prim_bubble_hit(self, w) -> None:
        """Un attacco base nemico ha colpito la bolla sospesa (engine/wards.py)."""
        for b in self.prim_bubbles:
            if b["wid"] == w.id:
                self._prim_drop(b, "primpop")
                self.prim_bubbles.remove(b)
                return
        self._remove_ward(w)

    def _prim_burst(self, b, e, mult: float = 1.0) -> bool:
        p = self.world.get(b["caster_id"])
        self._prim_unward(b)
        self._prim_fx(e.pos, "primburst", 0.9, tgt=e.id, big=mult > 1.0)
        if p is None or not self._hit(p, b["mv"], b["rank"], e, mult=mult):
            return False
        self._prim_verse(p, e)
        return True

    def _update_prim_bubbles(self, dt: float) -> None:
        was = self.prim_bubbles
        self.prim_bubbles = self._tox_screen(self.prim_bubbles, dt)
        if len(self.prim_bubbles) != len(was):   # fermate da una cupola
            kept = {id(b) for b in self.prim_bubbles}
            for b in was:
                if id(b) not in kept:
                    self._prim_unward(b)
        for b in list(self.prim_bubbles):
            if b not in self.prim_bubbles:       # tolta da una morte in questo giro
                continue
            step = min(b["speed"] * dt, b["left"])
            a, best, bk = b["pos"], None, 1e9
            for e in self._combat_hash.query_radius(a.x, a.y, step + b["radius"] + 1.5):
                if not self._prim_foe_ok(b["team"], e):
                    continue
                k = (line_hit(e.pos, e.radius, a, b["dir"], step, b["radius"]) if step > 0.0
                     else (0.0 if e.pos.dist(a) <= b["radius"] + e.radius else None))
                if k is not None and e.pos.dist(a) < bk:
                    best, bk = e, e.pos.dist(a)
            if best is not None:
                self.prim_bubbles.remove(b)
                self._prim_burst(b, best)
                continue
            if b["speed"] > 0.0:
                b["pos"] = a + b["dir"] * step
                b["left"] -= step
                if b["left"] <= 1e-6:            # arrivata: resta sospesa
                    b["speed"] = 0.0
                    b["until"] = self.time + float(b["mv"].effects.get("life", 8.0))
                    w = self.world.spawn_ward(b["pos"], b["team"], "bubble", b["caster_id"],
                                              hp=1, vision=0.0, born=self.time, armed_at=0.0,
                                              expires_until=-1.0)
                    w.radius = b["radius"]
                    b["wid"] = w.id
            elif b["until"] <= self.time:
                self.prim_bubbles.remove(b)
                self._prim_drop(b)

    # --- W: Canto ---------------------------------------------------------------------------
    def _cast_primsong(self, p, mv, rank, origin, tgt, dirv):
        e = self._prim_pick(p, tgt, mv.range)
        if e is None:
            return
        self._face(p, e)
        p.prim_song = (mv, rank)
        p.prim_song_tid = e.id
        p.prim_song_until = self.time + float(mv.effects.get("sing", 1.5))
        self._prim_fx(origin, "primsing", 1.0, src=p.id, tgt=p.id)

    @staticmethod
    def _prim_hush(p) -> None:
        p.prim_song, p.prim_song_tid, p.prim_song_until = None, 0, -1.0

    def _prim_sing(self, p) -> None:
        """Avanza il Canto: interrotto da stordimenti e silenzio, poi il gran finale."""
        if self._immobile(p) or p.silence_until > self.time:
            self._prim_hush(p)
            self._prim_fx(p.pos, "primhush", 0.8, tgt=p.id)
            return
        if p.prim_song_until > self.time + 1e-6:
            return
        (mv, rank), e = p.prim_song, self.world.get(p.prim_song_tid)
        self._prim_hush(p)
        if e is None or not self._prim_foe_ok(p.team, e) or e.pos.dist(p.pos) > SONG_REACH:
            self._prim_fx(p.pos, "primhush", 0.8, tgt=p.id)
            return
        self._prim_fx(e.pos, "primchord", 1.1, tgt=e.id, src=p.id)
        if self._hit(p, mv, rank, e):
            self._prim_verse(p, e)
        if p.alive and e.alive:
            self._prim_pull(p, mv, e)

    def _prim_pull(self, p, mv, e) -> None:
        """Le sue bolle vicine alla vittima (e tutte quelle in orbita) le volano addosso."""
        near = sorted((b for b in self.prim_bubbles if b["caster_id"] == p.id
                       and b["pos"].dist(e.pos) <= float(mv.effects.get("pull", 9.0))),
                      key=lambda b: b["pos"].dist(e.pos))
        for b in near:
            self._prim_unward(b)
            self.prim_bubbles.remove(b)
        if p.prim_orbit_n > 0 and p.prim_orbit is not None:
            omv, orank = p.prim_orbit
            for i in range(p.prim_orbit_n):
                near.append({"pos": Vec2(*orbit_pos(p, i, p.prim_orbit_n, self.time)),
                             "radius": 0.4, "team": p.team, "caster_id": p.id, "mv": omv,
                             "rank": orank, "wid": 0, "thick": False, "twin": False})
            p.prim_orbit_n, p.prim_orbit_until = 0, -1.0
        song = {"left": len(near), "came": 0, "mv": mv}
        for i, b in enumerate(near):
            to = e.pos - b["pos"]
            self.prim_homing.append({
                **b, "dir": to.normalized() if to.length() > 1e-6 else Vec2(1.0, 0.0),
                "speed": max(12.0, b["mv"].speed), "tid": e.id, "start": self.time + i * PULL_GAP,
                "rel": song, "until": self.time + 3.0 + i * PULL_GAP})

    def _update_prim_homing(self, dt: float) -> None:
        was = self.prim_homing
        self.prim_homing = self._tox_screen(self.prim_homing, dt)
        if len(self.prim_homing) != len(was):
            kept = {id(b) for b in self.prim_homing}
            for b in was:
                if id(b) not in kept:
                    b["rel"]["left"] -= 1
        now = self.time
        for b in list(self.prim_homing):
            if b not in self.prim_homing or b["start"] > now:
                continue
            e, song = self.world.get(b["tid"]), b["rel"]
            if e is None or not self._prim_foe_ok(b["team"], e) or b["until"] <= now:
                self.prim_homing.remove(b)
                song["left"] -= 1
                self._prim_fx(b["pos"], "primfade", 0.6)
                continue
            to = e.pos - b["pos"]
            d, step = to.length(), b["speed"] * dt
            if d > 1e-6:
                b["dir"] = to * (1.0 / d)
            if d > step + e.radius:
                b["pos"] = b["pos"] + b["dir"] * step
                continue
            self.prim_homing.remove(b)
            song["left"] -= 1
            song["came"] += 1
            fx, last = song["mv"].effects, song["left"] <= 0
            self._prim_burst(b, e, float(fx.get("last", 1.0)) if last else 1.0)
            lull = fx.get("lullaby")             # dopo l'ultima: il danno sveglia
            if last and lull and song["came"] >= int(lull.get("bubbles", 3)) and e.alive \
                    and isinstance(e, Pokemon):
                self._apply_sleep(e, float(lull.get("duration", 1.0)))
                self._prim_fx(e.pos, "primsleep", 1.0, tgt=e.id)

    # --- E: Bolla di Scena --------------------------------------------------------------------
    def _cast_primstage(self, p, mv, rank, origin, tgt, dirv):
        now, ms, fx = self.time, p.moveset.get("E"), mv.effects
        if p.prim_stage_until > now:             # ripremuta: esce prima
            self._prim_exit(p)
            return
        if p.prim_song_until > now:
            self._prim_hush(p)
        if p.prim_encore_until > now:            # Doppio Sipario: il rientro
            p.prim_encore, p.prim_encore_until = 0.0, -1.0
        else:
            p.prim_stage_ready = now + (ms.cooldown_remaining if ms is not None else 0.0)
            p.prim_encore = float(fx.get("encore", 0.0))
        sur = fx.get("surprise") or {}
        p.prim_stage = (float(fx.get("speed", 1.4)), float(fx.get("veil", 4.0)),
                        int(sur.get("verses", 0)), float(sur.get("window", 4.0)))
        p.prim_stage_until = now + float(fx.get("duration", 2.5))
        p.prim_veil = p.prim_stage[1]
        p.recalling = False
        if ms is not None:                       # di nuovo pronta, per uscire
            ms.cooldown_remaining = 0.0
        self._prim_float(p)
        self._prim_fx(origin, "primenter", 1.0, tgt=p.id)

    def _prim_stage_cd(self, p) -> None:
        ms = p.moveset.get("E")
        if ms is not None:
            ms.cooldown_remaining = max(0.0, p.prim_stage_ready - self.time)

    def _prim_exit(self, p, popped: bool = False) -> None:
        now = self.time
        p.prim_stage_until, p.prim_veil = -1.0, 0.0
        if p.airborne_until <= now:
            p.air_z = 0.0
        if p.prim_stage[2]:
            p.prim_surprise, p.prim_surprise_until = p.prim_stage[2], now + p.prim_stage[3]
        if p.prim_encore > 0.0 and p.prim_encore_until <= now:
            p.prim_encore_until = now + p.prim_encore       # la E resta pronta
            ms = p.moveset.get("E")
            if ms is not None:
                ms.cooldown_remaining = 0.0
        else:
            self._prim_stage_cd(p)
        p.path = []                              # di nuovo a piedi: percorso da rifare
        self.forget_path(p)
        self._move_resume.pop(p.id, None)
        self._prim_fx(p.pos, "primpop" if popped else "primexit", 1.1, tgt=p.id)

    def _prim_float(self, p) -> None:
        """In volo: l'ordine di movimento in corso va dritto a destinazione."""
        if p.airborne_until <= self.time:
            p.air_z = FLY_Z
        if p.order == "move" and p.move_dest is not None and p.pos.dist(p.move_dest) > 0.25:
            p.set_path([_p(p.move_dest)])

    def _prim_orders(self, p) -> None:
        if p.prim_stage_until > self.time:
            self._prim_float(p)

    def _prim_swing_ok(self, u) -> bool:
        """In Bolla di Scena si attacca solo con un ordine esplicito su chi è a portata:
        la fa uscire. Mentre canta non attacca."""
        if u.prim_song_until > self.time:
            return False
        if u.prim_stage_until <= self.time:
            return True
        t = self.world.get(u.order_target_id) if u.order == "attack" else None
        if t is None or not getattr(t, "alive", False) or not self._within_attack(u, t):
            return False
        self._prim_exit(u)
        return True

    def _prim_stage_damaged(self, attacker, target, amount: float) -> None:
        """Prima degli scudi: un danno da Pokémon o torre nemici la fa scoppiare."""
        if (amount > 0.0 and attacker is not None and attacker.team != target.team
                and isinstance(attacker, (Pokemon, Structure))):
            self._prim_exit(target, popped=True)

    def _prim_speed_mult(self, p) -> float:
        return p.prim_stage[0] if p.prim_stage_until > self.time else 1.0

    # --- R: Assolo / Gran Finale ------------------------------------------------------------------
    def _cast_primsolo(self, p, mv, rank, origin, tgt, dirv):
        e = self._prim_pick(p, tgt, mv.range, hero_only=True)
        if e is None:
            return
        if e.is_decoy:
            self._pop_decoy(e)
            return
        self._face(p, e)
        e.prim_solo_until = self.time + float(mv.effects.get("duration", 2.5))
        e.prim_solo_by = p.id
        self._prim_fx(e.pos, "primsolo", 1.3, tgt=e.id, src=p.id)

    def _prim_solo(self, p) -> bool:
        """Isolato da Assolo: niente cure né scudi."""
        return getattr(p, "prim_solo_until", -1.0) > self.time

    def prim_isolated(self, team: int, viewer_id=None) -> frozenset:
        """Id dei Pokémon di `team` che i compagni non vedono (il diretto interessato sì)."""
        return frozenset(e.id for e in self.world.pokemons()
                         if e.team == team and e.id != viewer_id and e.alive
                         and e.prim_solo_until > self.time)

    def _cast_primgrand(self, p, mv, rank, origin, tgt, dirv):
        p.prim_orbit_n = int(mv.effects.get("bubbles", 5))
        p.prim_orbit = (mv, rank)
        p.prim_orbit_until = self.time + float(mv.effects.get("duration", 5.0))
        self._prim_fx(origin, "primgrand", 1.7, tgt=p.id)

    # --- ciclo ----------------------------------------------------------------------------------------
    def _update_prim(self, dt: float) -> None:
        if self.prim_bubbles:
            self._update_prim_bubbles(dt)
        if self.prim_homing:
            self._update_prim_homing(dt)
        now = self.time
        pokes = self.world.pokemons()
        for p in pokes:
            p.prim_mark, p.prim_mark_until = 0, -1.0
        for p in pokes:
            if not is_prim(p) or not p.alive:
                continue
            if p.prim_song_until > 0.0:
                self._prim_sing(p)
            if p.prim_stage_until > now:
                self._prim_float(p)
            elif p.prim_stage_until > 0.0:
                self._prim_exit(p)
            if 0.0 < p.prim_encore_until <= now:             # secondo sipario non usato
                p.prim_encore, p.prim_encore_until = 0.0, -1.0
                self._prim_stage_cd(p)
            if p.prim_orbit_n and p.prim_orbit_until <= now:
                p.prim_orbit_n = 0
                self._prim_fx(p.pos, "primfade", 1.2)
            if p.prim_strofe and p.prim_strofe_until <= now:
                p.prim_strofe = 0
            if p.prim_victim and max(p.prim_strofe_until, p.prim_mem_until) <= now:
                self._prim_forget(p)
            v = self.world.get(p.prim_victim) if p.prim_strofe else None
            if v is not None and v.alive:                    # le Strofe sopra la vittima
                v.prim_mark, v.prim_mark_until = p.prim_strofe, p.prim_strofe_until

    # --- bot ---------------------------------------------------------------------------------------------
    def _bot_break_bubble(self, p, dt: float) -> bool:
        """Un bot senza bersaglio a portata rompe la bolla nemica che ha davanti."""
        if (p.recalling or self._immobile(p) or p.hp < 0.4 * p.max_hp
                or (p.attack_timer > 0.0 and not p.ward_swing_id)):
            return False
        t = self.world.get(p.target_id) if p.target_id is not None else None
        if t is not None and self._within_attack(p, t):
            return False
        near = [w for w in self.world.bubbles() if self._ward_attackable(p, w)
                and p.pos.dist(w.pos) <= self._ward_reach(p, w)]
        if not near:
            return False
        self._ward_attack(p, min(near, key=lambda w: (p.pos.dist(w.pos), w.id)), dt)
        return True

    def _bot_prim_cast(self, p, target) -> bool:
        """Bolle addosso alla vittima, Canto quando ce ne sono, E per scappare o per
        raggiungere chi sta morendo, R nel vivo."""
        d, now = p.pos.dist(target.pos), self.time
        hero = isinstance(target, Pokemon)

        def ready(slot):
            ms = p.moveset.get(slot)
            return ms.chosen if ms is not None and ms.ready and ms.rank > 0 else None

        def cast(slot, pt):
            p.pending_cast = (slot, pt.x, pt.y)
            return True

        if p.prim_song_until > now:
            return True
        low = p.hp < 0.35 * p.max_hp
        if p.prim_stage_until > now:             # esce addosso alla preda
            return cast("E", p.pos) if not low and d <= p.attack_range else True
        e = ready("E")
        if e is not None and p.prim_encore_until <= now and hero and (
                (low and d < 6.0) or (d > 6.0 and target.hp < 0.4 * target.max_hp)):
            return cast("E", p.pos)
        near = sum(b["caster_id"] == p.id and b["pos"].dist(target.pos) <= SONG_REACH
                   for b in self.prim_bubbles) + p.prim_orbit_n
        w, r = ready("W"), ready("R")
        if r is not None and hero:
            if r.shape == "primsolo" and d <= r.range and target.hp < 0.6 * target.max_hp:
                return cast("R", target.pos)
            if r.shape == "primgrand" and w is not None and d <= w.range:
                return cast("R", p.pos)
        if w is not None and hero and d <= w.range and (
                near >= 1 or p.prim_victim == target.id or target.hp < 0.4 * target.max_hp):
            return cast("W", target.pos)
        q = ready("Q")
        if q is not None and d <= q.range and (hero or not isinstance(target, Structure)):
            return cast("Q", target.pos)
        return True
