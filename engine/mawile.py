"""Mawile (dex 303, più la forma temporanea Mega Mawile): supporto con la PRESA.

Mixin di Match, come engine/toxapex.py. Nessuna evoluzione: potenziamenti ai
livelli 5/6/7, ultimate all'8.

Passiva Falsa Innocenza: dopo 5 s senza colpire Pokémon nemici, il colpo dopo
rallenta e le dà uno scudo. Pronta = maw_innocent_ready_at passato (è un timer
*_ready_at, quindi lo ricevono anche i nemici: l'icona la vedono tutti).
Q Mascella a Scatto: 0,4 s di spalle (maw_winds), la mascella in volo (maw_jaws),
il trascinamento (_maw_pulls, dopo le collisioni). W Falselacrime. E Metaltestata.
R Fauci Serrate (_maw_clamps), unica ultimate.
Mawilite (oggetto): come la Chimechite, per 10 s la R diventa la Megaevoluzione con
la ricarica della R (blocco "mega" del JSON). Usa gli stessi campi
(chime_armed, chime_stone_until), così miccia, arco ai piedi e rete sono comuni.

REGOLE COMUNI DELLE PRESE (`_grab_ok`, `_grab_mark`): le usano anche Ribaltiro
(engine/match.py), Corsa alle Corde e Presa del Campione (engine/incineroar.py) e
Presa a Ventosa (engine/octillery.py). Una presa nuova deve chiamarle.
"""
from __future__ import annotations

import math

from . import paradox
from .chimecho import STONE_CD, STONE_WINDOW
from .entities import Minion, Pokemon, Wild
from .high_den import is_regi
from .hitshapes import first_contact, free_length
from .item_effects import IRONBALL_MULT
from .stats import Stats
from .vec import Vec2, direction_index

INNOCENT_ID = "falsainnocenza"
MAW_PASSIVES = {INNOCENT_ID}
MEGA_DEX = 10303
STONE_ID = "mawilite"        # stesse regole della Chimechite (engine/chimecho.py)

INNOCENT_CD = 5.0            # s senza colpire Pokémon nemici
INNOCENT_SLOW = 0.7
INNOCENT_SLOW_DUR = 1.5
INNOCENT_SHIELD = 0.08       # degli HP massimi
INNOCENT_SHIELD_DUR = 3.0

GRAB_IMMUNE = 3.0            # s di immunità alle prese dopo essere stati afferrati
DRAG_STUN = 0.12             # chi è trascinato non agisce (rinnovato a ogni tick)
PULL_SPEED = 14.0
TOSS_TIME = 0.35
TOSS_REACH = 5.0             # chi si è già allontanato oltre non viene scagliato
CLASH_REACH = 0.7            # spazio massimo tra i due corpi perché si scontrino
CASTING_WINDOW = 0.5         # "sta usando una mossa": in carica, o lanciata da così poco
CURSOR_PICK = 1.2            # Soccorso: quanto vicino all'alleato va messo il cursore


def mega_data() -> dict:
    return paradox.line_block("mawile", "mega")


def is_maw(p) -> bool:
    return getattr(p, "passive_id", "") in MAW_PASSIVES


def is_mega_maw(p) -> bool:
    return getattr(p, "maw_saved", None) is not None


def _p(v) -> Vec2:
    return Vec2(v.x, v.y)


def _rot(d, a) -> Vec2:
    c, s = math.cos(a), math.sin(a)
    return Vec2(d.x * c - d.y * s, d.x * s + d.y * c)


class MawileMixin:
    # Agganci al Match (registro in engine/lines.py).
    LINE = {
        "passives": frozenset(MAW_PASSIVES),
        "init": "_init_maw",
        "update": "_update_maw",
        "precheck": "_maw_precheck",
        "cast": "_maw_cast",
        "bot_cast": "_bot_maw_cast",
        "speed_mult": "_maw_speed_mult",
        "net": {
            "lists": {"maw_winds": "c", "maw_jaws": "pos"},
            "moving": ("maw_jaws",),
            "unit_flags": {"maw_held_by": -1, "maw_pull_by": -1},
        },
    }

    def _init_maw(self) -> None:
        self.maw_winds: list[dict] = []      # Mawile di spalle, prima del lancio
        self.maw_jaws: list[dict] = []       # mascelle in volo
        self._maw_pulls: list[dict] = []     # nemici tirati
        self._maw_pins: list[dict] = []      # minion/neutrali tenuti fermi (non hanno stati)
        self._maw_clamps: list[dict] = []    # Fauci Serrate

    def _maw_fx(self, c, fx, radius, mtype="Steel", **kw) -> None:
        self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": radius,
                               "mtype": mtype, "fx": fx, **kw})

    # --- regole comuni delle prese ------------------------------------------------------
    def _grab_ok(self, p, e, path: bool = True) -> bool:
        """`p` può afferrare `e`? No: torri, mostri epici, unità non bersagliabili,
        chi è stato afferrato da poco, chi è in Agodifesa. Con `path` anche: niente
        muri, pilastri o cupole nemiche in mezzo."""
        now = self.time
        if not isinstance(e, (Pokemon, Minion, Wild)) or not e.alive or e.team == p.team:
            return False
        if isinstance(e, Wild) and (e.kind != "camp" or e.resetting):
            return False
        if isinstance(e, Minion) and is_regi(e):
            return False
        if e.grab_immune_until > now:
            return False
        if isinstance(e, Pokemon) and (e.is_decoy or e.untargetable_until > now
                                       or self._glim_guarded(e)):
            return False
        return not path or self._grab_path(p, e)

    def _grab_path(self, p, e) -> bool:
        a, b = _p(p.pos), _p(e.pos)
        end = self._clamp_to_wall(a, b)
        if end.dist(b) > 1e-6:
            return False
        return not self.tox_domes or self._tox_first(p.team, a, b) is None

    def _grab_mark(self, e, hold: float = 0.0) -> None:
        """`e` è afferrato (per `hold` secondi): poi 3 s di immunità alle prese."""
        e.grab_immune_until = max(e.grab_immune_until, self.time + hold + GRAB_IMMUNE)

    # --- dispatcher ------------------------------------------------------------------------
    def _maw_cast(self, p, mv, rank, origin, tgt, dirv) -> bool:
        fn = {"mawjaw": self._cast_mawjaw, "mawtears": self._cast_mawtears,
              "mawhead": self._cast_mawhead, "mawhelp": self._cast_mawhead,
              "mawclamp": self._cast_mawclamp}.get(mv.shape)
        if fn is None:
            return False
        if mv.slot == "R" and p.chime_armed:     # Mawilite premuta: questa R è la Mega
            p.chime_armed = False
            p.chime_stone_until = -1.0
            fn = self._cast_mawmega
        fn(p, mv, rank, origin, tgt, dirv)
        return True

    def _maw_precheck(self, p, mv, tgt) -> bool:
        if p.maw_clamp_until > self.time:        # tiene un nemico in bocca: solo Falselacrime
            return mv.shape == "mawtears" and self._maw_tears_target(p, mv, tgt) is not None
        if mv.shape in ("mawhead", "mawhelp"):
            return p.dashlock_until <= self.time
        if mv.shape == "mawtears":
            return self._maw_tears_target(p, mv, tgt) is not None
        if mv.shape == "mawclamp":
            return p.chime_armed or self._maw_clamp_target(p, mv, tgt) is not None
        if mv.shape == "mawjaw" and p.maw_toss_until > self.time:
            return bool(self._maw_toss_targets(p))
        return True

    def _maw_foe(self, p, e) -> bool:
        """Pokémon nemico vero e bersagliabile."""
        return (isinstance(e, Pokemon) and e.team != p.team and e.alive and not e.is_decoy
                and e.untargetable_until <= self.time)

    # --- passiva ------------------------------------------------------------------------------
    def _maw_on_hit(self, u, tgt) -> None:
        """Un colpo (attacco base o mossa) andato a segno."""
        if (not is_maw(u) or not isinstance(tgt, Pokemon) or tgt.team == u.team
                or tgt.is_decoy or not u.alive):
            return
        now = self.time
        ready = now >= u.maw_innocent_ready_at
        u.maw_innocent_ready_at = now + INNOCENT_CD
        if not ready:
            return
        if tgt.alive:
            self._apply_slow(tgt, INNOCENT_SLOW, INNOCENT_SLOW_DUR)
        self._give_shield(u, u, INNOCENT_SHIELD * u.max_hp, INNOCENT_SHIELD_DUR)
        self._maw_fx(tgt.pos, "mawinnocent", 0.8, "Fairy", src=u.id)

    # --- Q: Mascella a Scatto -----------------------------------------------------------------
    def _cast_mawjaw(self, p, mv, rank, origin, tgt, dirv):
        if p.maw_toss_until > self.time:
            self._maw_toss(p, mv, dirv)
            return
        dur = float(mv.effects.get("windup", 0.4))
        now = self.time
        p.stop()
        p.aa_active = False
        p.channel_until = now + dur
        p.facing = direction_index(-dirv.x, -dirv.y)       # si volta: la mascella è sulla nuca
        self.maw_winds.append({"c": _p(origin), "dir": _p(dirv), "team": p.team,
                               "caster_id": p.id, "start": now, "end": now + dur,
                               "mega": is_mega_maw(p), "mv": mv, "rank": rank})

    def _update_maw_winds(self) -> None:
        keep = []
        for w in self.maw_winds:
            p = self.world.get(w["caster_id"])
            if p is None or not p.alive:
                continue
            if self._immobile(p):                          # interrotta: niente lancio
                p.channel_until = min(p.channel_until, self.time)
                continue
            if self.time < w["end"]:
                p.stop()
                w["c"] = _p(p.pos)
                keep.append(w)
                continue
            self._maw_launch(p, w)
        self.maw_winds = keep

    def _maw_launch(self, p, w) -> None:
        mv = w["mv"]
        # Stato comune alle mascelle di uno stesso lancio (Mega: due).
        grp = {"hit": set(), "grabbed": [], "done": set(), "refund": False, "clashed": False}
        half = math.radians(float(mega_data()["effects"].get("spread", 30))) / 2.0
        for a in ((-half, half) if is_mega_maw(p) else (0.0,)):
            self.maw_jaws.append({"pos": _p(p.pos), "origin": _p(p.pos), "dir": _rot(w["dir"], a),
                                  "speed": mv.speed, "radius": mv.radius, "left": mv.range,
                                  "team": p.team, "caster_id": p.id, "mega": is_mega_maw(p),
                                  "since": self.time, "mv": mv, "rank": w["rank"],
                                  "hit": grp["hit"], "rel": grp})
        self.fx_events.append({"kind": "area", "c": (p.pos.x, p.pos.y), "radius": 0.7,
                               "mtype": "Steel", "fx": "mawsnap", "dir": (w["dir"].x, w["dir"].y)})

    def _maw_back(self, o, pos, stop="") -> None:
        """La mascella torna a vuoto (solo grafica)."""
        p = self.world.get(o["caster_id"])
        b = p.pos if p is not None else o["origin"]
        self.fx_events.append({"kind": "projectile", "a": (pos.x, pos.y), "b": (b.x, b.y),
                               "mtype": "Steel", "fx": "mawback", "mega": o["mega"], "stop": stop})

    def _update_maw_jaws(self, dt: float) -> None:
        if not self.maw_jaws:
            return
        before = self.maw_jaws
        self.maw_jaws = self._tox_screen(self.maw_jaws, dt)
        if len(self.maw_jaws) != len(before):
            for o in before:
                if not any(o is q for q in self.maw_jaws):
                    self._maw_back(o, o["pos"], "dome")
        keep = []
        for o in self.maw_jaws:
            p = self.world.get(o["caster_id"])
            if p is None or not p.alive:
                continue
            step = min(o["speed"] * dt, o["left"])
            free = free_length(self.world.grid, o["pos"], o["dir"], step)
            e, t = self._maw_first(p, o, free)
            if e is not None:
                o["pos"] = o["pos"] + o["dir"] * t
                self._maw_catch(p, o, e)
                continue
            o["pos"] = o["pos"] + o["dir"] * free
            o["left"] -= step
            if free < step - 1e-6:
                self._maw_back(o, o["pos"], "wall")
            elif o["left"] <= 1e-6:
                self._maw_back(o, o["pos"])
            else:
                keep.append(o)
        self.maw_jaws = keep

    def _maw_first(self, p, o, length):
        """(primo nemico toccato, distanza) entro `length`, o (None, 0)."""
        best, bt = None, 1e9
        for e in self._combat_hash.query_radius(o["pos"].x, o["pos"].y, length + o["radius"] + 1.5):
            if (not isinstance(e, (Pokemon, Minion, Wild)) or e.team == p.team or not e.alive
                    or e.id in o["hit"]
                    or (isinstance(e, Pokemon) and e.untargetable_until > self.time)
                    or (isinstance(e, Wild) and e.resetting)):
                continue
            t = first_contact(e.pos, o["radius"] + e.radius, o["pos"], o["dir"], length)
            if t is not None and t < bt:
                best, bt = e, t
        return best, (bt if best is not None else 0.0)

    def _maw_catch(self, p, o, e) -> None:
        mv, grp, fx = o["mv"], o["rel"], o["mv"].effects
        grp["hit"].add(e.id)
        ok = self._hit(p, mv, o["rank"], e)
        self._maw_fx(e.pos, "mawbitehit", 0.7)
        if ok and isinstance(e, Pokemon) and not e.is_decoy and not grp["refund"]:
            grp["refund"] = True                           # una volta per lancio
            ms = p.moveset.get("Q")
            if ms is not None:
                cut = float(fx.get("refund", 3.0))
                ms.cooldown_remaining = max(0.0, ms.cooldown_remaining - cut)
                p.maw_q_ready -= cut                       # finestra del Lancio già aperta
        if (not ok or not e.alive or not self._grab_ok(p, e, path=False)
                or self._cc_immune(e) or self._unmovable(e)):
            self._maw_back(o, o["pos"], "blocked")
            return
        dist = float(fx.get("pull", 5.0)) * self._maw_push_mult(e)
        self._grab_mark(e)
        grp["grabbed"].append(e.id)
        self._maw_pull(p, e, dist, mv, grp)
        if len(grp["grabbed"]) == 2:
            self._maw_meet(p, mv, grp)

    def _maw_push_mult(self, e) -> float:
        if not isinstance(e, Pokemon):
            return 1.0
        m = IRONBALL_MULT if "iron_ball" in self._fx_items(e) else 1.0
        return m * self._octi_disp_mult(e)                 # Ferropalla, Ventose

    def _maw_pull(self, p, e, left, mv, grp, goal=None) -> None:
        self._maw_pulls = [q for q in self._maw_pulls if q["id"] != e.id]
        self._maw_pulls.append({"id": e.id, "caster_id": p.id, "left": left, "goal": goal,
                                "mv": mv, "grp": grp})
        e.maw_pull_by = p.id
        self._maw_hold_still(e)

    def _maw_hold_still(self, e) -> None:
        e.stop()
        if isinstance(e, Pokemon):
            e.aa_active = False
            e.recalling = False
            e.stun_until = max(e.stun_until, self.time + DRAG_STUN)

    def _maw_meet(self, p, mv, grp) -> None:
        """Mega: presi in due. Le mascelle li portano nello stesso punto."""
        es = [self.world.get(i) for i in grp["grabbed"]]
        if any(e is None or not e.alive for e in es):
            return
        ends = []
        for e in es:
            q = next((q for q in self._maw_pulls if q["id"] == e.id), None)
            to = p.pos - e.pos
            d = to.length()
            go = max(0.0, min(q["left"] if q else 0.0, d - p.radius - e.radius - 0.1))
            ends.append(e.pos + (to * (go / d) if d > 1e-6 else Vec2(0.0, 0.0)))
        mid = (ends[0] + ends[1]) * 0.5
        ax = ends[0] - ends[1]
        ax = ax.normalized() if ax.length() > 1e-6 else Vec2(0.0, 1.0)
        gap = (es[0].radius + es[1].radius) / 2.0 + 0.02
        for e, s in zip(es, (1.0, -1.0)):
            goal = mid + ax * (gap * s)
            grp["done"].discard(e.id)
            self._maw_pull(p, e, e.pos.dist(goal), mv, grp, goal)

    def _update_maw_drags(self, dt: float) -> None:
        """Dopo movimento e collisioni (come le altre respinte)."""
        if self._maw_pulls:
            todo, self._maw_pulls = self._maw_pulls, []
            for q in todo:
                if self._maw_pull_step(q, dt):
                    self._maw_pulls.append(q)
        if self._maw_pins:
            keep = []
            for q in self._maw_pins:
                e = self.world.get(q["id"])
                if e is None or not e.alive or self.time >= q["end"]:
                    continue
                e.pos = _p(q["pos"])
                e.stop()
                keep.append(q)
            self._maw_pins = keep
        if self._maw_clamps:
            self._maw_clamps = [c for c in self._maw_clamps if self._maw_clamp_step(c)]

    def _maw_pull_step(self, q, dt) -> bool:
        e, p = self.world.get(q["id"]), self.world.get(q["caster_id"])
        if e is None:
            return False
        if (not e.alive or p is None or not p.alive
                or (isinstance(e, Pokemon) and e.untargetable_until > self.time)):
            e.maw_pull_by = -1
            return False
        to, stop = (q["goal"] - e.pos, 0.0) if q["goal"] is not None else (
            p.pos - e.pos, p.radius + e.radius + 0.1)
        d = to.length()
        step = min(PULL_SPEED * dt, q["left"], max(0.0, d - stop))
        moved = 0.0
        if step > 1e-6:
            a = _p(e.pos)
            dest = self._clamp_to_wall(a, a + to * (step / d))
            if self.kommo_arenas:
                dest = self._kommo_clip_dash(e, a, dest)
            e.pos = dest
            moved = a.dist(dest)
            q["left"] -= step
        self._maw_hold_still(e)
        if step > 1e-6 and moved >= step * 0.25 and q["left"] > 1e-3 and d - step - stop > 1e-3:
            return True
        self._maw_pull_end(p, e, q)
        return False

    def _maw_pull_end(self, p, e, q) -> None:
        mv, grp, fx = q["mv"], q["grp"], q["mv"].effects
        e.maw_pull_by = -1
        grp["done"].add(e.id)
        hold = float(fx.get("hold", 0.0))
        if hold > 0.0:                                     # Morsa
            self._maw_freeze(e, hold, root=True)
            self._maw_fx(e.pos, "mawvise", 0.8, dur=hold)
        win = float(fx.get("toss_window", 0.0))
        ms = p.moveset.get("Q")
        if win > 0.0 and ms is not None:                   # Lancio alle Spalle: Q di nuovo pronta
            if p.maw_toss_until <= self.time:
                p.maw_q_ready = self.time + ms.cooldown_remaining
                ms.cooldown_remaining = 0.0
            p.maw_toss_until = self.time + win
            p.maw_toss_ids = tuple(grp["grabbed"])
        if len(grp["grabbed"]) == 2 and not grp["clashed"] and set(grp["grabbed"]) <= grp["done"]:
            grp["clashed"] = True
            self._maw_clash(p, [self.world.get(i) for i in grp["grabbed"]])

    def _maw_freeze(self, e, dur, root=False) -> None:
        if isinstance(e, Pokemon):
            (self._apply_root if root else self._apply_stun)(e, dur)
        else:
            self._maw_pins.append({"id": e.id, "pos": _p(e.pos), "end": self.time + dur})

    def _maw_clash(self, p, es) -> None:
        if any(e is None or not e.alive for e in es):
            return
        a, b = es
        if a.pos.dist(b.pos) > a.radius + b.radius + CLASH_REACH:
            return                                         # un muro li ha tenuti lontani
        dur = float(mega_data()["effects"].get("clash_stun", 0.75))
        for e in es:
            self._maw_freeze(e, dur)
        self._maw_fx((a.pos + b.pos) * 0.5, "mawclash", 1.1)

    # Lancio alle Spalle
    def _maw_toss_targets(self, p) -> list:
        out = []
        for i in p.maw_toss_ids:
            e = self.world.get(i)
            if (e is None or not e.alive or e.pos.dist(p.pos) > TOSS_REACH + e.radius
                    or self._cc_immune(e) or self._unmovable(e)
                    or (isinstance(e, Pokemon) and e.untargetable_until > self.time)):
                continue
            out.append(e)
        return out

    def _maw_end_toss(self, p) -> None:
        """Finestra usata o scaduta: la Q riprende la sua ricarica."""
        p.maw_toss_until = -1.0
        p.maw_toss_ids = ()
        ms = p.moveset.get("Q")
        if ms is not None:
            ms.cooldown_remaining = max(0.0, p.maw_q_ready - self.time)

    def _maw_toss(self, p, mv, dirv) -> None:
        es = self._maw_toss_targets(p)
        self._maw_end_toss(p)
        for e in es:
            dist = float(mv.effects.get("toss", 3.0)) * self._maw_push_mult(e)
            a = _p(e.pos)
            dest = self._clamp_to_wall(a, a + dirv * dist)
            if self.kommo_arenas:
                dest = self._kommo_clip_dash(e, a, dest)
            self._maw_pulls = [q for q in self._maw_pulls if q["id"] != e.id]
            self._maw_pins = [q for q in self._maw_pins if q["id"] != e.id]
            e.maw_pull_by = -1
            e.stop()
            if isinstance(e, Pokemon):
                e.aa_active = False
                e.stun_until = max(e.stun_until, self.time + TOSS_TIME)
            self.tosses.append({"pid": e.id, "start": a, "end": dest, "t0": self.time,
                                "dur": TOSS_TIME, "peak": 1.1})
            self.fx_events.append({"kind": "dash", "a": (a.x, a.y), "b": (dest.x, dest.y),
                                   "mtype": mv.type, "fx": "mawtoss"})

    # --- W: Falselacrime -------------------------------------------------------------------------
    def _maw_tears_target(self, p, mv, tgt):
        """Il Pokémon nemico visibile più vicino al cursore entro la portata."""
        seen = self.vision.visible_enemies.get(p.team)
        foes = [e for e in self.world.pokemons()
                if self._maw_foe(p, e) and (seen is None or e.id in seen)
                and e.pos.dist(p.pos) <= mv.range + e.radius]
        return min(foes, key=lambda e: e.pos.dist(tgt)) if foes else None

    def _cast_mawtears(self, p, mv, rank, origin, tgt, dirv):
        first = self._maw_tears_target(p, mv, tgt)
        if first is None:
            return
        td = mv.effects["tears"]
        r = float(td.get("spread", 0.0))
        hit = [first] + [e for e in self.world.pokemons() if r > 0.0 and e is not first
                         and self._maw_foe(p, e) and e.pos.dist(first.pos) <= r + e.radius]
        dur, mult = float(td["duration"]), float(td["mult"])
        for e in hit:
            if td.get("stat") == "def":
                self._apply_def_debuff(e, 0.0, dur, mult)
            else:
                self._apply_spdef_debuff(e, 0.0, dur, mult)
            if "next" in td:                               # Lacrime di Coccodrillo
                e.maw_tear_until = self.time + dur
                e.maw_tear_mult, e.maw_tear_by = float(td["next"]), p.id
            self._maw_fx(e.pos, "mawtearhit", 0.7, "Dark", dur=dur)
        self.fx_events.append({"kind": "projectile", "a": (origin.x, origin.y),
                               "b": (first.pos.x, first.pos.y), "mtype": "Dark", "r": r})

    def _maw_tear_mult(self, u, tgt) -> float:
        """Lacrime di Coccodrillo: il primo attacco di un ALLEATO di Mawile fa +10%."""
        if not isinstance(tgt, Pokemon) or tgt.maw_tear_until <= self.time:
            return 1.0
        by = self.world.get(tgt.maw_tear_by)
        if not isinstance(u, Pokemon) or by is None or u is by or u.team != by.team:
            return 1.0
        tgt.maw_tear_until = -1.0
        self._maw_fx(tgt.pos, "mawtearpop", 0.7, "Dark")
        return tgt.maw_tear_mult

    # --- E: Metaltestata / Soccorso / Sbigoattacco -------------------------------------------------
    def _maw_casting(self, e) -> bool:
        """`e` sta usando una mossa: la carica, la canalizza o l'ha appena lanciata."""
        return (isinstance(e, Pokemon) and (e.channel_until > self.time
                or any(ch.get("caster_id") == e.id for ch in self.channels)
                or self.time - e.last_cast_at <= CASTING_WINDOW))

    def _maw_rescue_target(self, p, mv, tgt):
        """Soccorso: l'alleato sotto il cursore, se non c'è un nemico più vicino."""
        if mv.shape != "mawhelp":
            return None
        a = self._tox_ally(p, mv, tgt)
        if a is None or a.pos.dist(tgt) > CURSOR_PICK + a.radius:
            return None
        foe = min((e.pos.dist(tgt) for e in self.world.pokemons() if self._maw_foe(p, e)),
                  default=1e9)
        return a if a.pos.dist(tgt) <= foe else None

    def _cast_mawhead(self, p, mv, rank, origin, tgt, dirv):
        fx = mv.effects
        a = self._maw_rescue_target(p, mv, tgt)
        if a is not None:
            to = a.pos - origin
            d = to.length()
            dest = origin + (to * (max(0.0, d - a.radius - p.radius - 0.1) / d)
                             if d > 1e-6 else Vec2(0.0, 0.0))
            dest, _ = self._intercept_dash(p, origin, self._clamp_to_wall(origin, dest))
            p.pos = dest
            p.stop()
            rs = fx["rescue"]
            amt = (self._rank_val(rs["amount"], rank)
                   + float(rs.get("def_ratio", 0.0)) * p.eff_defense()) * p.heal_power
            for q in (p, a):
                self._give_shield(p, q, amt, float(rs["duration"]))
                self._maw_fx(q.pos, "mawrescue", 0.9, "Fairy")
            self.fx_events.append({"kind": "dash", "a": (origin.x, origin.y),
                                   "b": (dest.x, dest.y), "mtype": "Fairy", "fx": "mawrescuedash"})
            return
        dist = float(fx.get("dash", mv.range))
        dest = self._clamp_to_wall(origin, origin + dirv * dist)
        dest, _ = self._intercept_dash(p, origin, dest)
        hits = []
        for e in self._combat_hash.query_radius(origin.x, origin.y, dist + 2.0):
            if (not isinstance(e, (Pokemon, Minion, Wild)) or e.team == p.team or not e.alive
                    or (isinstance(e, Pokemon) and e.untargetable_until > self.time)
                    or self._point_seg_dist(e.pos, origin, dest) > p.radius + e.radius + 0.1):
                continue
            rel = e.pos - origin
            hits.append((rel.x * dirv.x + rel.y * dirv.y, e))
        hits.sort(key=lambda h: h[0])
        got = []
        for along, e in hits:
            got.append(e)
            if isinstance(e, Pokemon):                     # si ferma sul primo Pokémon
                go = max(0.0, min(origin.dist(dest), along - e.radius - p.radius))
                dest = origin + dirv * go
                break
        p.pos = dest
        p.stop()
        self.fx_events.append({"kind": "dash", "a": (origin.x, origin.y), "b": (dest.x, dest.y),
                               "mtype": mv.type})
        for e in got:
            busy = "vs_casting" in fx and self._maw_casting(e)
            if not self._hit(p, mv, rank, e, float(fx["vs_casting"]) if busy else 1.0):
                continue
            self._maw_fx(e.pos, "mawbonk", 0.8, mv.type, big=busy)
            if isinstance(e, Pokemon) and e.alive:
                self._scy_interrupt(e)
                self._apply_stun(e, float(fx.get("daze", 0.5)))

    # --- R: Megaevoluzione ---------------------------------------------------------------------------
    def _cast_mawmega(self, p, mv, rank, origin, tgt, dirv):
        md = mega_data()
        if is_mega_maw(p) or not md:
            return
        p.maw_saved = {"name": p.name, "dex": p.dex, "types": list(p.types),
                       "base_stats": p.base_stats, "radius": p.radius}
        p.name, p.dex, p.types = md["name"], int(md["dex"]), list(md["types"])
        p.base_stats = Stats.from_dict(md["base_stats"])
        p.radius = float(md.get("radius", p.radius))
        p.maw_mega_until = self.time + float(md["effects"].get("duration", 8.0))
        self._recompute_stats(p, preserve_ratio=True)      # HP: stessa percentuale
        ms = p.moveset.get("Q")
        if ms is not None:
            ms.cooldown_remaining = 0.0
            p.maw_q_ready = self.time
        self.fx_events.append({"kind": "buff", "c": (origin.x, origin.y), "radius": 1.5,
                               "mtype": "Fairy", "fx": "mawmega", "src": p.id})

    def _maw_from_mega(self, p, quiet=False) -> None:
        sv, p.maw_saved, p.maw_mega_until = p.maw_saved, None, -1.0
        if not sv:
            return
        p.name, p.dex, p.types = sv["name"], sv["dex"], list(sv["types"])
        p.base_stats, p.radius = sv["base_stats"], sv["radius"]
        if p.alive:
            self._recompute_stats(p, preserve_ratio=True)
        if not quiet:
            self.fx_events.append({"kind": "buff", "c": (p.pos.x, p.pos.y), "radius": 1.0,
                                   "mtype": "Fairy", "fx": "mawmegaend", "src": p.id})

    def _maw_aa_mult(self, u) -> float:
        """Macroforza (Mega Mawile): attacchi base +50%."""
        return float(mega_data()["effects"].get("aa_mult", 1.5)) if is_mega_maw(u) else 1.0

    def _maw_on_death(self, p) -> None:
        p.maw_held_by = p.maw_pull_by = -1
        p.maw_tear_until = p.grab_immune_until = -1.0
        if not is_maw(p):
            return
        self._maw_from_mega(p, quiet=True)
        p.chime_armed, p.chime_stone_until = False, -1.0
        if p.maw_toss_until > 0.0:
            self._maw_end_toss(p)

    # Mawilite
    def _maw_stone_ok(self, p) -> bool:
        ms = p.moveset.get("R")
        return (is_maw(p) and p.alive and ms is not None and ms.rank > 0
                and ms.chosen is not None
                and not p.chime_armed and not is_mega_maw(p))

    def _maw_use_stone(self, p) -> bool:
        """Dalla barra degli oggetti (use_item): apre la finestra della Mega."""
        if not self._maw_stone_ok(p):
            return False
        p.chime_armed = True
        p.chime_stone_until = self.time + STONE_WINDOW
        p.item_cd[STONE_ID] = self.time + STONE_CD
        self.fx_events.append({"kind": "buff", "c": (p.pos.x, p.pos.y), "radius": 1.4,
                               "mtype": "Fairy", "fx": "chimearmed"})
        return True

    def _update_maw_stone(self, p) -> None:
        """Finestra scaduta (o pietra venduta): niente Mega."""
        if STONE_ID in p.items and self.time < p.chime_stone_until:
            return
        p.chime_armed, p.chime_stone_until = False, -1.0
        if p.alive:
            self.fx_events.append({"kind": "buff", "c": (p.pos.x, p.pos.y), "radius": 0.8,
                                   "mtype": "Fairy", "fx": "chimestonefail"})

    # --- R: Fauci Serrate -------------------------------------------------------------------------------
    def _maw_clamp_target(self, p, mv, tgt):
        best, bd = None, 1e9
        for e in self._combat_hash.query_radius(p.pos.x, p.pos.y, mv.range + 2.0):
            if (not isinstance(e, Pokemon)
                    or p.pos.dist(e.pos) > mv.range + p.radius + e.radius
                    or self._cc_immune(e) or self._unmovable(e) or not self._grab_ok(p, e)):
                continue
            d = e.pos.dist(tgt)
            if d < bd:
                best, bd = e, d
        return best

    def _cast_mawclamp(self, p, mv, rank, origin, tgt, dirv):
        e = self._maw_clamp_target(p, mv, tgt)
        if e is None or not self._hit(p, mv, rank, e) or not e.alive:
            return
        dur = float(mv.effects.get("duration", 1.5))
        p.maw_clamp_until = self.time + dur
        p.maw_clamp_speed = float(mv.effects.get("drag_speed", 0.6))
        e.maw_held_by = p.id
        self._grab_mark(e, dur)
        self._maw_hold_still(e)
        self._maw_pulls = [q for q in self._maw_pulls if q["id"] != e.id]
        self._maw_clamps.append({"pid": p.id, "id": e.id})
        # La mascella sta dietro: di spalle al nemico, pronta a trascinarlo.
        p.facing = direction_index(p.pos.x - e.pos.x, p.pos.y - e.pos.y)
        self._maw_fx(e.pos, "mawclampbite", 0.9, src=p.id)

    def _maw_clamp_step(self, c) -> bool:
        p, e = self.world.get(c["pid"]), self.world.get(c["id"])
        ok = (p is not None and p.alive and e is not None and e.alive
              and self.time < p.maw_clamp_until and not self._immobile(p)
              and e.untargetable_until <= self.time and not self._cc_immune(e))
        if ok:
            reach = p.radius + e.radius + 0.05
            d = e.pos - p.pos
            if d.length() > reach:                         # la corda si tende: lo trascina
                e.pos = self._clamp_to_wall(_p(e.pos), p.pos + d.normalized() * reach)
            ok = e.pos.dist(p.pos) <= reach + 1.5          # rimasto dietro un angolo o portato via
        if ok:
            self._maw_hold_still(e)
            return True
        if p is not None:
            p.maw_clamp_until = -1.0
        if e is not None:
            e.maw_held_by = -1
            self._maw_fx(e.pos, "mawrelease", 0.7)
        return False

    def _maw_speed_mult(self, p) -> float:
        return p.maw_clamp_speed if p.maw_clamp_until > self.time else 1.0

    # --- ciclo -------------------------------------------------------------------------------------------
    def _update_maw(self, dt: float) -> None:
        if self.maw_winds:
            self._update_maw_winds()
        self._update_maw_jaws(dt)
        now = self.time
        for p in self.world.pokemons():
            if not is_maw(p):
                continue
            if p.maw_saved is not None and now >= p.maw_mega_until:
                self._maw_from_mega(p, quiet=not p.alive)
            if p.chime_armed:
                self._update_maw_stone(p)
            if p.maw_toss_until > 0.0 and now >= p.maw_toss_until:
                self._maw_end_toss(p)

    # --- bot -----------------------------------------------------------------------------------------------
    def _maw_bot_drag(self, p, dt) -> None:
        """Fauci Serrate: il bot trascina il nemico verso la propria base."""
        p.target_id = None
        self._move_towards(p, p.spawn_pos, dt)

    def _maw_clear_shot(self, p, mv, target) -> bool:
        """La mascella arriverebbe al bersaglio prima di chiunque altro?"""
        d = target.pos - p.pos
        dist = d.length()
        if dist < 1e-6 or not self._grab_ok(p, target):
            return False
        o = {"pos": p.pos, "dir": d * (1.0 / dist), "radius": mv.radius, "hit": ()}
        return self._maw_first(p, o, dist)[0] is target

    def _bot_maw_cast(self, p, target) -> bool:
        if not is_maw(p):
            return False

        def ready(slot):
            ms = p.moveset.get(slot)
            return ms.chosen if ms and ms.ready and ms.chosen else None

        q = ready("Q")
        if q is not None and p.maw_toss_until > self.time:
            p.pending_cast = ("Q", p.spawn_pos.x, p.spawn_pos.y)      # verso la propria squadra
            return True
        e = ready("E")
        if e is not None and e.shape == "mawhelp":
            hurt = [a for a in self.world.pokemons()
                    if a is not p and a.team == p.team and a.alive and not a.is_decoy
                    and a.hp < 0.5 * a.max_hp and self.time - a.last_damaged_at < 2.0
                    and a.pos.dist(p.pos) <= e.range]
            if hurt and p.hp > 0.35 * p.max_hp:
                a = min(hurt, key=lambda a: a.hp / max(1.0, a.max_hp))
                p.pending_cast = ("E", a.pos.x, a.pos.y)
                return True
        if not isinstance(target, Pokemon):
            # In corsia: niente mosse sui minion, ma se la linea è libera prova la presa.
            if q is not None and p.hp > 0.4 * p.max_hp:
                seen = self.vision.visible_enemies.get(p.team, ())
                foes = [f for f in self.world.pokemons()
                        if self._maw_foe(p, f) and f.id in seen and f.grab_immune_until <= self.time
                        and 2.0 < p.pos.dist(f.pos) <= q.range - 1.0
                        and self._maw_clear_shot(p, q, f)]
                if foes:
                    f = min(foes, key=lambda f: f.hp / max(1.0, f.max_hp))
                    p.pending_cast = ("Q", f.pos.x, f.pos.y)
            return True
        x, y = target.pos.x, target.pos.y
        d = p.pos.dist(target.pos) - target.radius
        r, w = ready("R"), ready("W")
        cast = None
        if (r is not None and not p.chime_armed and d <= 6.5 and STONE_ID in p.items
                and self._item_ready(p, STONE_ID)):
            self._maw_use_stone(p)
        if r is not None and (self._maw_clamp_target(p, r, target.pos) is not None
                              if r.shape == "mawclamp" and not p.chime_armed else d <= 6.5 and p.hp > 0.25 * p.max_hp):
            cast = "R"
        elif (q is not None and 1.5 < d <= q.range - 0.5 and self._maw_clear_shot(p, q, target)):
            cast = "Q"
        elif e is not None and d <= float(e.effects.get("dash", e.range)) and p.hp > 0.3 * p.max_hp:
            cast = "E"
        elif w is not None and d <= w.range:
            cast = "W"
        if cast is not None:
            p.pending_cast = (cast, x, y)
        return True                      # mai le regole generiche: riproverebbero prese a vuoto
