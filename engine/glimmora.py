"""Regole della linea Glimmet > Glimmora (maga di controllo della zona da mid).

Puro: nessun pygame. Mixin di Match (engine/match.py) come Cinccino: usa lo stesso
stato (self.time, self.world, self.fx_events, _combat_hash, gli _apply_*). Il
client legge le liste `glim_crystals` e `glim_beams` (visibili a TUTTI),
`glim_shots` (schegge in volo) e i campi `glim_*` delle unità.

CRISTALLI (entità a terra, non bloccano il movimento): raggio 1 tile, si armano
dopo 0,5 s e durano 20 s. Al massimo 4 con Glimmet e 6 con Glimmora: oltre,
sparisce il più vecchio (quelli di Giardino di Cristallo non contano).
  - contatto: un Pokémon nemico è avvelenato per 2 s e rallentato del 15%; al
    massimo una volta al secondo per nemico, anche con più cristalli. Il cristallo
    resta. Niente contatto per Acciaio, chi levita e chi è in aria;
  - detonazione: danno Roccia speciale in 2 tile, poi il cristallo sparisce e dopo
    0,2 s fa detonare i propri entro 3 tile (a catena). Nella stessa catena ogni
    esplosione dopo la prima sullo stesso bersaglio fa il 30% del danno: 6
    cristalli = 2,5 volte. Un cristallo non ancora armato non detona;
  - le mosse che tolgono le zone a terra (Scacciabruma, Colpo di Scopa) li
    eliminano senza farli detonare (_glim_sweep).

Passive: Mantossina (tutta la linea): il danno fisico di un Pokémon nemico lascia
un cristallo ai suoi piedi (ricarica 5 s, 3 con Glimmora). Fioritura Minerale
(Glimmora): +5% Difesa e Dif. Sp. per ogni proprio cristallo entro 5 tile, fino a
+20% (Pokemon.glim_bloom).

Mosse: Q Scheggia (primo nemico; detona il primo proprio cristallo toccato) /
Gemmoforza (attraversa, detona tutti) / Acidobomba (-20% Dif. Sp. anche
sull'Acciaio, che non subisce il danno); W Semina Tossica (2 cariche) / Grappolo
(2 cristalli) / Radice Profonda (35 s, -30%); E Agodifesa (0,75 s: ferma, niente
danni; chi la colpisce in corpo a corpo è avvelenato e respinto) / Rotazione
Tossica / Scambio Minerale; R Raggiometeora / Giardino di Cristallo.
"""
from __future__ import annotations

import math

from .basic_attack import is_melee
from .chimecho import levitates
from .entities import Minion, Pokemon, Structure, Wild
from .flygon import flygon_levitates
from .hitshapes import first_contact, free_length
from .moves import Move
from .vec import Vec2

DEBRIS_ID = "mantossina"             # Glimmet
BLOOM_ID = "fiorituraminerale"       # Glimmora: Mantossina + Fioritura Minerale
GLIM_PASSIVES = {DEBRIS_ID, BLOOM_ID}

CRYSTAL_R = 1.0             # raggio del contatto
CRYSTAL_BODY = 0.65         # corpo toccato da Scheggia e Raggiometeora
CRYSTAL_LIFE = 20.0
CRYSTAL_ARM = 0.5
CRYSTAL_MAX = (4, 6)        # Glimmet, Glimmora
TOUCH_DUR = 2.0             # veleno e rallentamento del contatto
TOUCH_SLOW = 0.85
TOUCH_EVERY = 1.0           # una volta al secondo per nemico
POISON_BASE = 10.0          # veleno al secondo: 10 + 2 per livello + 6% Att. Sp.
POISON_LVL = 2.0
POISON_SPA = 0.06
BOOM_R = 2.0                # detonazione
CHAIN_R = 3.0               # la catena raggiunge i propri cristalli entro 3 tile...
CHAIN_DELAY = 0.2           # ...dopo 0,2 s
CHAIN_MULT = 0.3            # stesso bersaglio, stessa catena: 30% dopo la prima
DEBRIS_CD = (5.0, 3.0)      # Mantossina: ricarica con Glimmet e Glimmora
BLOOM_R = 5.0               # Fioritura Minerale
BLOOM_MAX = 4               # 4 x 5% = +20%
MELEE_REACH = 1.8           # mosse fisiche "in corpo a corpo": bordo entro questa distanza
SHOVE_SPEED = 11.0          # tile/s delle respinte
AA_MULT = 0.9               # attacco base speciale, penalità da distanza (come linea Pichu)


def is_glim_line(p) -> bool:
    return getattr(p, "passive_id", "") in GLIM_PASSIVES


def _p(v) -> Vec2:
    return Vec2(v.x, v.y)


class GlimmoraMixin:
    # Agganci al Match (registro in engine/lines.py).
    LINE = {
        "passives": frozenset(GLIM_PASSIVES),
        "init": "_init_glim",
        "update": "_update_glim",
        "precheck": "_glim_precheck",
        "cast": "_glim_cast",
        "bot_cast": "_bot_glim_cast",
        "speed_mult": "_glim_speed_mult",
        "net": {
            "lists": {"glim_shots": "pos"},
            # Cristalli e carica di Raggiometeora: li vedono tutte e due le squadre.
            "shared": ("glim_crystals", "glim_beams"),
            "moving": ("glim_shots",),
            "unit_flags": {"glim_bloom": 0},
        },
    }

    def _init_glim(self) -> None:
        # Cristallo: {"c","team","caster_id","born","armed_at","end","slow","garden",
        # "boom_at","seed"}; "mv"/"rank" (Giardino) non passano in rete.
        self.glim_crystals: list[dict] = []
        self.glim_shots: list[dict] = []      # Scheggia / Gemmoforza / Acidobomba
        self.glim_beams: list[dict] = []      # Raggiometeora in carica
        self._glim_chains: dict = {}          # id(cristallo) -> catena che lo farà detonare
        self._glim_touch: dict = {}           # (lanciatore, nemico) -> prossimo contatto
        self._glim_guards: list[dict] = []    # Agodifesa in corso
        self._glim_seq = 0

    # --- dispatcher --------------------------------------------------------------
    def _glim_cast(self, p, mv, rank, origin, tgt, dirv) -> bool:
        fn = {"glimshard": self._cast_glimshard, "glimgem": self._cast_glimshard,
              "glimseed": self._cast_glimseed, "glimguard": self._cast_glimguard,
              "glimswap": self._cast_glimguard, "glimbeam": self._cast_glimbeam,
              "glimgarden": self._cast_glimgarden}.get(mv.shape)
        if fn is None:
            return False
        fn(p, mv, rank, origin, tgt, dirv)
        return True

    def _glim_precheck(self, p, mv, tgt) -> bool:
        """Scambio Minerale riattivato: senza un cristallo a portata (o con i
        teletrasporti bloccati) non succede niente e la finestra resta aperta."""
        if mv.shape == "glimswap" and p.glim_swap_until > self.time:
            return (p.dashlock_until <= self.time
                    and self._glim_pick(p, tgt, mv.range) is not None)
        return True

    @staticmethod
    def _glim_point(origin, tgt, rng) -> Vec2:
        to = tgt - origin
        return _p(tgt) if to.length() <= rng else origin + to.normalized() * rng

    def _glim_foe_ok(self, team, e, structures=False) -> bool:
        kinds = (Pokemon, Minion, Wild, Structure) if structures else (Pokemon, Minion, Wild)
        return (e.team != team and getattr(e, "alive", False) and isinstance(e, kinds)
                and not (isinstance(e, Pokemon) and e.untargetable_until > self.time))

    # --- cristalli -----------------------------------------------------------------
    def _glim_boom_move(self, p) -> tuple:
        """(mossa, grado) della detonazione: danno da W (effects.boom), grado di W."""
        ms = p.moveset.get("W")
        mv = ms.chosen or ms.base if ms is not None else None
        boom = mv.effects.get("boom", {}) if mv is not None else {}
        d = {"id": "glimmora_cristallo", "name": "Cristallo", "type": "Rock",
             "category": "special", "shape": "glimboom", "target": "area",
             "power": boom.get("power", [40]), "ratio": boom.get("ratio", 0.35), "effects": {}}
        return Move("W", 4, d), max(1, ms.rank if ms is not None else 1)

    def _glim_add(self, p, c, garden=None) -> dict:
        """Nuovo cristallo di `p`. `garden` = (mossa, grado, istante) del Giardino."""
        ms = p.moveset.get("W")
        fx = ms.chosen.effects if ms is not None and ms.chosen is not None else {}
        now = self.time
        self._glim_seq += 1
        cr = {"c": _p(c), "team": p.team, "caster_id": p.id, "born": now,
              "armed_at": now + CRYSTAL_ARM, "end": now + float(fx.get("life", CRYSTAL_LIFE)),
              "slow": float(fx.get("touch_slow", TOUCH_SLOW)), "garden": garden is not None,
              "boom_at": -1.0, "seed": self._glim_seq & 0xFFFF}
        if garden is not None:
            cr["mv"], cr["rank"], cr["bloom_at"] = garden
            cr["end"] = max(cr["end"], garden[2] + 1.0)
        self.glim_crystals.append(cr)
        if garden is None:
            cap = CRYSTAL_MAX[1 if p.passive_id == BLOOM_ID else 0]
            # Chi sta già per detonare non occupa un posto e non si toglie.
            mine = [k for k in self.glim_crystals if k["caster_id"] == p.id
                    and not k["garden"] and k["boom_at"] < 0.0]
            for old in mine[:max(0, len(mine) - cap)]:
                self._glim_remove(old)
        return cr

    def _glim_remove(self, cr, fx="glimgone") -> None:
        """Toglie un cristallo senza farlo detonare."""
        self.glim_crystals = [k for k in self.glim_crystals if k is not cr]
        self._glim_chains.pop(id(cr), None)
        self.fx_events.append({"kind": "area", "c": (cr["c"].x, cr["c"].y), "radius": 0.6,
                               "mtype": "Rock", "fx": fx, "team": cr["team"]})

    def _glim_sweep(self, team, c, r) -> int:
        """Scacciabruma / Colpo di Scopa: i cristalli nemici di `team` entro `r`
        spariscono senza detonare (anche quelli del Giardino)."""
        gone = [k for k in self.glim_crystals
                if k["team"] != team and k["c"].dist(c) <= r + CRYSTAL_R]
        for k in gone:
            self._glim_remove(k)
        return len(gone)

    def _glim_detonate(self, cr, chain=None, delay=0.0) -> bool:
        """Mette in detonazione un cristallo armato. `chain` = bersagli già colpiti
        dalla catena (condiviso); None = catena nuova."""
        if cr["boom_at"] >= 0.0 or self.time < cr["armed_at"]:
            return False
        cr["boom_at"] = self.time + delay
        self._glim_chains[id(cr)] = set() if chain is None else chain
        return True

    def _glim_explode(self, cr, chain) -> None:
        c = cr["c"]
        p = self.world.get(cr["caster_id"])
        final = cr["garden"] and self.time >= cr["bloom_at"] - 1e-6
        if p is not None:
            mv, rank = (cr["mv"], cr["rank"]) if cr["garden"] else self._glim_boom_move(p)
            if cr["garden"] and not final:   # detonato prima del tempo: niente stordimento
                mv = Move(mv.slot, mv.max_rank, {**mv.d, "effects": {}})
            for e in list(self._combat_hash.query_radius(c.x, c.y, BOOM_R + 1.5)):
                if not self._glim_foe_ok(cr["team"], e) or e.pos.dist(c) > BOOM_R + e.radius:
                    continue
                if self._hit(p, mv, rank, e, mult=CHAIN_MULT if e.id in chain else 1.0):
                    chain.add(e.id)
        self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": BOOM_R,
                               "mtype": "Rock", "fx": "glimboom", "team": cr["team"],
                               "garden": final})
        for k in self.glim_crystals:
            if k is not cr and k["caster_id"] == cr["caster_id"] and k["c"].dist(c) <= CHAIN_R:
                self._glim_detonate(k, chain, CHAIN_DELAY)

    def _glim_touch_ok(self, e) -> bool:
        """Chi risente del contatto: Pokémon a terra, non Acciaio, non levitanti."""
        return (isinstance(e, Pokemon) and e.alive and not e.is_decoy
                and e.untargetable_until <= self.time and e.air_z <= 0.05
                and "Steel" not in e.types and not levitates(e) and not flygon_levitates(e))

    def _glim_poison(self, src, e) -> None:
        self._apply_poison(e, src, POISON_BASE + POISON_LVL * getattr(src, "level", 1)
                           + POISON_SPA * src.eff_sp_attack(), TOUCH_DUR)

    def _update_crystals(self) -> None:
        now = self.time
        # Giardino: i suoi cristalli detonano tutti insieme, in un'unica catena.
        groups: dict = {}
        for cr in self.glim_crystals:
            if cr["garden"] and cr["boom_at"] < 0.0 and now >= cr["bloom_at"] - 1e-6:
                chain = groups.setdefault((cr["caster_id"], cr["bloom_at"]), set())
                self._glim_detonate(cr, chain)
        for cr in [k for k in self.glim_crystals if 0.0 <= k["boom_at"] <= now + 1e-9]:
            chain = self._glim_chains.pop(id(cr), None)
            self.glim_crystals = [k for k in self.glim_crystals if k is not cr]
            self._glim_explode(cr, set() if chain is None else chain)
        old = [k for k in self.glim_crystals if k["boom_at"] < 0.0 and now >= k["end"]]
        for cr in old:
            self._glim_remove(cr)
        pokes = self.world.pokemons()
        for cr in self.glim_crystals:
            if now < cr["armed_at"]:
                continue
            for e in pokes:
                if (e.team == cr["team"] or e.pos.dist(cr["c"]) > CRYSTAL_R + e.radius * 0.5
                        or not self._glim_touch_ok(e)):
                    continue
                key = (cr["caster_id"], e.id)
                if now < self._glim_touch.get(key, -1.0) - 1e-9:
                    continue
                src = self.world.get(cr["caster_id"])
                if src is None:
                    continue
                self._glim_touch[key] = now + TOUCH_EVERY
                self._glim_poison(src, e)
                self._apply_slow(e, cr["slow"], TOUCH_DUR)
                self.fx_events.append({"kind": "area", "c": (e.pos.x, e.pos.y), "radius": 0.6,
                                       "mtype": "Poison", "fx": "glimtouch", "tgt": e.id})

    # --- passive ----------------------------------------------------------------------
    def _glim_on_physical(self, attacker, target) -> None:
        """Mantossina: danno fisico subito da un Pokémon nemico."""
        if (not is_glim_line(target) or not isinstance(attacker, Pokemon) or not target.alive
                or attacker.team == target.team or attacker.is_decoy or target.is_decoy
                or self.time < target.glim_debris_ready_at):
            return
        target.glim_debris_ready_at = self.time + DEBRIS_CD[1 if target.passive_id == BLOOM_ID else 0]
        cr = self._glim_add(target, attacker.pos)
        self.fx_events.append({"kind": "area", "c": (cr["c"].x, cr["c"].y), "radius": 0.7,
                               "mtype": "Poison", "fx": "glimdebris"})

    def _glim_aa_power(self, u) -> float:
        return (u.stats.sp_attack * AA_MULT + u.eff_sp_attack()) * self._glim_spa_mult(u)

    def _glim_spa_mult(self, p) -> float:
        """Raggiometeora: +20% Att. Sp. per 5 s dalla carica."""
        if isinstance(p, Pokemon) and p.glim_spa_until > self.time:
            return p.glim_spa_mult
        return 1.0

    def _glim_speed_mult(self, p) -> float:
        return 0.0 if (p.glim_guard_until > self.time or p.glim_beam_until > self.time) else 1.0

    # --- Q: Scheggia / Gemmoforza / Acidobomba -------------------------------------------
    def _cast_glimshard(self, p, mv, rank, origin, tgt, dirv):
        self.glim_shots.append({"pos": _p(origin), "origin": _p(origin), "dir": _p(dirv),
                                "speed": mv.speed, "left": mv.range, "radius": mv.radius,
                                "team": p.team, "caster_id": p.id, "mv": mv, "rank": rank,
                                "fx": mv.fx, "hit": set(), "touched": set(), "caught": set()})   # caught = catena
        # (hit/touched/caught non passano in rete: net/visual.SKIP)

    def _glim_shot_hit(self, sh, e) -> None:
        p, mv = self.world.get(sh["caster_id"]), sh["mv"]
        if p is None:
            return
        no = mv.effects.get("no_damage_types")
        if no and isinstance(e, Pokemon) and any(t in no for t in e.types):
            # Acidobomba sull'Acciaio: solo la riduzione della Dif. Sp.
            mv = Move(mv.slot, mv.max_rank, {**mv.d, "power": [0], "ratio": 0.0})
        self._hit(p, mv, sh["rank"], e)
        self.fx_events.append({"kind": "area", "c": (e.pos.x, e.pos.y), "radius": 0.5,
                               "mtype": mv.type, "fx": mv.fx + "hit", "src": p.id})

    def _update_glim_shots(self, dt: float) -> None:
        self.glim_shots = self._tox_screen(self.glim_shots, dt)   # cupole (linea Mareanie)
        keep = []
        for sh in self.glim_shots:
            prev, pierce = _p(sh["pos"]), bool(sh["mv"].effects.get("pierce"))
            step = min(sh["speed"] * dt, sh["left"])
            free = free_length(self.world.grid, prev, sh["dir"], step)
            found = []
            for e in self._combat_hash.query_radius(prev.x, prev.y, step + sh["radius"] + 2.0):
                if e.id in sh["hit"] or not self._glim_foe_ok(sh["team"], e, structures=True):
                    continue
                t = first_contact(e.pos, sh["radius"] + getattr(e, "radius", 0.0), prev,
                                  sh["dir"], free)
                if t is not None:
                    found.append((t, e))
            found.sort(key=lambda k: k[0])
            go, stopped = free, free < step
            if found and not pierce:   # si ferma sul primo nemico
                found = found[:1]
                go, stopped = found[0][0], True
            # Propri cristalli toccati prima di fermarsi: il primo solo, o tutti (Gemmoforza).
            touch = []
            if pierce or not sh["touched"]:
                for k in self.glim_crystals:
                    if (k["caster_id"] != sh["caster_id"] or k["seed"] in sh["touched"]
                            or k["boom_at"] >= 0.0 or self.time < k["armed_at"]):
                        continue
                    t = first_contact(k["c"], sh["radius"] + CRYSTAL_BODY, prev, sh["dir"], go)
                    if t is not None:
                        touch.append((t, k["seed"], k))
            touch.sort(key=lambda k: k[:2])
            for _, _, k in (touch if pierce else touch[:1]):
                sh["touched"].add(k["seed"])
                self._glim_detonate(k, sh["caught"])   # stesso lancio = stessa catena
            for _, e in found:
                sh["hit"].add(e.id)
                self._glim_shot_hit(sh, e)
            sh["pos"] = prev + sh["dir"] * go
            sh["left"] -= step
            if not stopped and sh["left"] > 1e-6:
                keep.append(sh)
            elif not found:
                self.fx_events.append({"kind": "area", "c": (sh["pos"].x, sh["pos"].y),
                                       "radius": 0.35, "mtype": sh["mv"].type, "fx": "glimfizz"})
        self.glim_shots = keep

    # --- W: Semina Tossica / Grappolo / Radice Profonda -----------------------------------
    def _cast_glimseed(self, p, mv, rank, origin, tgt, dirv):
        c = self._nearest_walkable(self._glim_point(origin, tgt, mv.range), origin)
        n = int(mv.effects.get("count", 1))
        gap = float(mv.effects.get("spread", 1.8))
        for i in range(n):   # Grappolo: affiancati, di traverso rispetto al lancio
            off = (i - (n - 1) / 2.0) * gap
            pt = c + Vec2(-dirv.y, dirv.x) * off
            if off:
                pt = self._clamp_to_wall(c, pt)
            cr = self._glim_add(p, pt)
            self.fx_events.append({"kind": "area", "c": (cr["c"].x, cr["c"].y),
                                   "radius": mv.radius, "mtype": mv.type})

    # --- E: Agodifesa / Rotazione Tossica / Scambio Minerale --------------------------------
    def _cast_glimguard(self, p, mv, rank, origin, tgt, dirv):
        ms = p.moveset.get("E")
        now = self.time
        if mv.shape == "glimswap" and p.glim_swap_until > now:
            self._glim_swap(p, mv, origin, tgt)
            return
        dur = float(mv.effects.get("guard", 0.75))
        p.stop()
        p.aa_active = False
        p.glim_guard_until = p.channel_until = now + dur
        self._glim_guards = [g for g in self._glim_guards if g["pid"] != p.id]
        self._glim_guards.append({"pid": p.id, "end": now + dur, "mv": mv, "hit": set()})
        win = float(mv.effects.get("swap", 0.0))
        if win > 0.0 and ms is not None:   # Scambio Minerale: E di nuovo pronta per 3 s
            p.glim_swap_until = now + win
            p.glim_swap_ready = now + ms.cooldown_remaining   # quando tornerà la E vera
            ms.cooldown_remaining = 0.0
        self.fx_events.append({"kind": "buff", "c": (origin.x, origin.y), "radius": 1.0,
                               "mtype": mv.type, "dur": dur})

    def _glim_end_swap(self, p) -> None:
        """Finestra usata o scaduta: la E riprende la sua ricarica."""
        p.glim_swap_until = -1.0
        ms = p.moveset.get("E")
        if ms is not None:
            ms.cooldown_remaining = max(0.0, p.glim_swap_ready - self.time)

    def _glim_pick(self, p, tgt, rng):
        """Il proprio cristallo più vicino al cursore entro `rng` da `p`."""
        mine = [k for k in self.glim_crystals if k["caster_id"] == p.id
                and k["boom_at"] < 0.0 and k["c"].dist(p.pos) <= rng]
        return min(mine, key=lambda k: k["c"].dist(tgt)) if mine else None

    def _glim_swap(self, p, mv, origin, tgt) -> None:
        cr = self._glim_pick(p, tgt, mv.range)
        self._glim_end_swap(p)
        if cr is None:
            return
        dest = self._nearest_walkable(cr["c"], origin)
        if self.kommo_arenas:   # Arena del Guerriero: nessuno entra né esce
            dest = self._kommo_clip_dash(p, origin, dest)
        self._glim_remove(cr)
        p.pos = _p(dest)
        p.stop()
        self.fx_events.append({"kind": "blink", "a": (origin.x, origin.y),
                               "b": (dest.x, dest.y), "mtype": mv.type, "fx": "glimswap"})

    def _glim_guarded(self, target) -> bool:
        return isinstance(target, Pokemon) and target.glim_guard_until > self.time

    def _glim_block(self, attacker, target, contact: bool) -> None:
        """Agodifesa ha fermato un colpo; `contact` = in corpo a corpo: chi l'ha
        dato è avvelenato e respinto di 2 tile (una volta per lancio)."""
        self.fx_events.append({"kind": "area", "c": (target.pos.x, target.pos.y), "radius": 0.7,
                               "mtype": "Grass", "fx": "glimblock"})
        g = next((g for g in self._glim_guards if g["pid"] == target.id), None)
        if (not contact or g is None or not isinstance(attacker, (Pokemon, Minion, Wild))
                or not attacker.alive or attacker.id in g["hit"]):
            return
        g["hit"].add(attacker.id)
        if isinstance(attacker, Pokemon):
            self._glim_poison(target, attacker)
        self._glim_shove(attacker, target.pos, float(g["mv"].effects.get("push", 2.0)))

    def _glim_guard_aa(self, attacker, target) -> bool:
        """Attacco base contro Agodifesa: True = bloccato."""
        if not self._glim_guarded(target) or attacker.team == target.team:
            return False
        if isinstance(attacker, Structure):
            contact = False
        elif isinstance(attacker, Minion):
            contact = attacker.minion_type not in ("caster", "cannon")
        else:
            contact = is_melee(attacker)
        self._glim_block(attacker, target, contact)
        return True

    def _glim_guard_move(self, caster, target, mv) -> bool:
        """Mossa contro Agodifesa: True = niente danno (i controlli passano). Contano
        come corpo a corpo le mosse fisiche date da vicino, non i proiettili."""
        if not self._glim_guarded(target) or caster.team == target.team:
            return False
        from .mienshao import PROJ_SHAPES
        near = caster.pos.dist(target.pos) - target.radius - getattr(caster, "radius", 0.0)
        if mv.power_at(1) > 0 or mv.d.get("pure_ratio"):
            self._glim_block(caster, target, mv.category == "physical"
                             and mv.shape not in PROJ_SHAPES and near <= MELEE_REACH)
        return True

    def _glim_shove(self, e, src, dist: float) -> None:
        """Respinta in linea retta (stesso scorrimento di Riduttore)."""
        if self._cc_immune(e) or (isinstance(e, Wild) and e.kind != "camp"):
            return
        if isinstance(e, Pokemon):
            if "iron_ball" in self._fx_items(e):
                from .item_effects import IRONBALL_MULT
                dist *= IRONBALL_MULT
            dist *= self._octi_disp_mult(e)   # Ventose
        if dist <= 0.0:   # Maledizione (Dondozo): non si sposta
            return
        d = e.pos - src
        dirv = d.normalized() if d.length() > 1e-6 else Vec2(1.0, 0.0)
        self.swine_shoves = [s for s in self.swine_shoves if s["id"] != e.id]
        self.swine_shoves.append({"id": e.id, "dir": dirv, "left": dist, "a": _p(e.pos),
                                  "c": _p(e.pos), "team": e.team, "start": self.time,
                                  "end": self.time + dist / SHOVE_SPEED + 0.25})

    def _update_glim_guards(self) -> None:
        keep = []
        for g in self._glim_guards:
            p = self.world.get(g["pid"])
            if p is None or not p.alive:
                if p is not None:
                    p.glim_guard_until = -1.0
                continue
            if self.time < g["end"]:
                p.stop()
                keep.append(g)
                continue
            spin = g["mv"].effects.get("spin")
            if spin:   # Rotazione Tossica
                p.slow_until = p.root_until = p.stun_until = p.frozen_until = -1.0
                p.slow_mult = 1.0
                r = float(spin.get("radius", 3.0))
                for e in list(self._combat_hash.query_radius(p.pos.x, p.pos.y, r + 1.5)):
                    if self._glim_foe_ok(p.team, e) and e.pos.dist(p.pos) <= r + e.radius:
                        self._glim_shove(e, p.pos, float(spin.get("push", 2.0)))
                self.fx_events.append({"kind": "area", "c": (p.pos.x, p.pos.y), "radius": r,
                                       "mtype": "Poison", "fx": "glimspin"})
                self.fx_events.append({"eid": p.id, "anim": "Rotate"})
        self._glim_guards = keep

    # --- R: Raggiometeora / Giardino di Cristallo ----------------------------------------------
    def _cast_glimbeam(self, p, mv, rank, origin, tgt, dirv):
        fx, now = mv.effects, self.time
        charge = float(fx.get("charge", 1.25))
        p.glim_spa_mult = float(fx.get("spa_mult", 1.2))
        p.glim_spa_until = now + float(fx.get("spa_dur", 5.0))
        p.stop()
        p.aa_active = False
        p.channel_until = p.glim_beam_until = now + charge
        ms = p.moveset.get("R")
        self.glim_beams = [b for b in self.glim_beams if b["caster_id"] != p.id]
        self.glim_beams.append({"pos": _p(origin), "dir": _p(dirv), "len": mv.range,
                                "w": mv.radius, "team": p.team, "caster_id": p.id,
                                "start": now, "at": now + charge, "mv": mv, "rank": rank,
                                "cd": ms.cooldown_remaining if ms is not None else 0.0})

    def _update_glim_beams(self) -> None:
        now, keep = self.time, []
        for b in self.glim_beams:
            p, mv = self.world.get(b["caster_id"]), b["mv"]
            if p is None:
                continue
            if not p.alive or self._immobile(p):   # interrotta: metà ricarica
                p.channel_until = min(p.channel_until, now)
                p.glim_beam_until = -1.0
                ms = p.moveset.get("R")
                if ms is not None:
                    ms.cooldown_remaining = max(0.0, ms.cooldown_remaining
                                                - b["cd"] * float(mv.effects.get("refund", 0.5)))
                self.fx_events.append({"kind": "area", "c": (p.pos.x, p.pos.y), "radius": 0.8,
                                       "mtype": "Rock", "fx": "glimfizz"})
                continue
            if now < b["at"]:
                keep.append(b)
                continue
            self._glim_fire_beam(p, b)
        self.glim_beams = keep

    def _glim_fire_beam(self, p, b) -> None:
        """Raggio dritto che attraversa tutto (anche i muri, come Elettroraggio)."""
        mv, d, a = b["mv"], b["dir"], _p(p.pos)
        end = a + d * mv.range
        mid = (a + end) * 0.5
        chain: set = set()   # tutti i cristalli toccati: una catena sola
        for k in list(self.glim_crystals):
            if (k["caster_id"] == p.id
                    and self._point_seg_dist(k["c"], a, end) <= mv.radius + CRYSTAL_BODY):
                self._glim_detonate(k, chain)
        for e in list(self._combat_hash.query_radius(mid.x, mid.y, mv.range * 0.5 + 2.5)):
            if (self._glim_foe_ok(p.team, e, structures=True)
                    and self._point_seg_dist(e.pos, a, end) <= mv.radius + getattr(e, "radius", 0.0)):
                self._hit(p, mv, b["rank"], e)
        self.fx_events.append({"kind": "beam", "a": (a.x, a.y), "b": (end.x, end.y),
                               "c": (mid.x, mid.y), "mtype": mv.type, "fx": "glimbeam",
                               "radius": mv.radius, "side": p.team, "src": p.id})
        self.fx_events.append({"eid": p.id, "anim": "Shoot" if p.dex == 970 else "Attack"})

    def _cast_glimgarden(self, p, mv, rank, origin, tgt, dirv):
        c = self._glim_point(origin, tgt, mv.range)
        n = int(mv.effects.get("count", 8))
        at = self.time + float(mv.effects.get("delay", 3.0))
        for i in range(n):
            an = i * math.tau / n + math.pi / 8
            u = Vec2(math.cos(an), math.sin(an))
            pt = c + u * mv.radius
            for k in range(1, 5):   # dentro un muro: un po' più verso il centro
                if self.world.grid.is_walkable_point(pt.x, pt.y):
                    break
                pt = c + u * (mv.radius - 0.5 * k)
            else:
                if not self.world.grid.is_walkable_point(pt.x, pt.y):
                    pt = c + u * mv.radius   # tutto muro: resta sul cerchio
            self._glim_add(p, pt, garden=(mv, rank, at))
        self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": mv.radius,
                               "mtype": mv.type})

    # --- aggiornamento ---------------------------------------------------------------------------
    def _update_glim(self, dt: float) -> None:
        if self._glim_guards:
            self._update_glim_guards()
        if self.glim_beams:
            self._update_glim_beams()
        if self.glim_shots:
            self._update_glim_shots(dt)
        if self.glim_crystals:
            self._update_crystals()
        for p in self.world.pokemons():
            if not is_glim_line(p):
                continue
            if 0.0 < p.glim_swap_until <= self.time or (p.glim_swap_until > 0.0 and not p.alive):
                self._glim_end_swap(p)
            n = 0
            if p.passive_id == BLOOM_ID and p.alive:
                n = sum(1 for k in self.glim_crystals
                        if k["caster_id"] == p.id and k["c"].dist(p.pos) <= BLOOM_R)
            p.glim_bloom = min(BLOOM_MAX, n)

    # --- bot ----------------------------------------------------------------------------------------
    def _bot_glim_cast(self, p, target) -> bool:
        """Semina sul bersaglio, scheggia attraverso i cristalli, E se è incalzata,
        R quando il bersaglio è a tiro."""
        if not is_glim_line(p) or not isinstance(target, Pokemon):
            return False
        now = self.time
        d = p.pos.dist(target.pos)

        def ready(slot):
            ms = p.moveset.get(slot)
            if ms is None or not ms.ready or ms.rank <= 0:
                return None
            return ms.chosen

        def cast(slot, pt):
            p.pending_cast = (slot, pt.x, pt.y)
            return True

        mv = ready("E")
        if mv is not None:
            if p.glim_swap_until > now:   # Scambio: solo per scappare
                away = p.pos + (p.pos - target.pos).normalized() * mv.range
                k = self._glim_pick(p, away, mv.range)
                if (k is not None and p.glim_guard_until <= now
                        and k["c"].dist(target.pos) > d + 2.0):
                    return cast("E", k["c"])
            elif d <= 2.6 and (is_melee(target) or p.hp < 0.4 * p.max_hp):
                return cast("E", target.pos)
        near = [k for k in self.glim_crystals if k["caster_id"] == p.id
                and k["boom_at"] < 0.0 and k["c"].dist(target.pos) <= BOOM_R + target.radius]
        mv = ready("R")
        if mv is not None and d > 2.5:
            if mv.shape == "glimgarden" and d <= mv.range:
                # Il centro del cerchio non è coperto: il bersaglio va sull'anello.
                return cast("R", target.pos + (p.pos - target.pos).normalized() * mv.radius)
            if mv.shape == "glimbeam" and d <= 9.0 and (near or target.hp < 0.6 * target.max_hp):
                return cast("R", target.pos)
        mv = ready("W")
        if mv is not None and d <= mv.range and len(near) < 2:
            return cast("W", target.pos)
        mv = ready("Q")
        if mv is not None and d <= mv.range:
            armed = [k for k in near if now >= k["armed_at"]]
            if armed:   # la scheggia passa dal cristallo più vicino a sé
                return cast("Q", min(armed, key=lambda k: k["c"].dist(p.pos))["c"])
            if not near:
                return cast("Q", target.pos)
        return False
