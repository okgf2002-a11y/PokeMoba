"""Regole della linea Mareanie > Toxapex (supporto tank che protegge).

Puro: nessun pygame. Mixin di Match (engine/match.py) come Glimmora: usa lo stesso
stato (self.time, self.world, self.fx_events, _combat_hash, gli _apply_*). Il
client legge `tox_domes` (visibili a TUTTI), `tox_shots`, `tox_tides` e i campi
`tox_*` delle unità.

CARICHE DI VELENO (Pokemon.tox_stacks): max 3, 4 s, rinnovate insieme; veleno al
secondo = cariche x (3 + 0,7 per livello di chi le dà). Chi perde il veleno (cure,
purificazioni) perde le cariche.

Passive: Spine Tossiche (tutta la linea): un Pokémon che la colpisce in corpo a
corpo (attacco base, o mossa fisica da vicino) prende 1 carica. Spietatezza
(Toxapex): gli attacchi base degli ALLEATI entro 5 tile hanno +15% brutto colpo
contro i bersagli avvelenati (qualunque veleno); lui stesso non ne beneficia.

CUPOLE (Fortino, Barriera Corallina): fermano i proiettili nemici che ENTRANO da
fuori. Quelli tirati da dentro (anche dai nemici) funzionano, gli alleati passano
sempre. Regola unica, tre porte d'ingresso:
  - proiettili in volo: ogni lista chiama _tox_screen appena prima di muoversi.
    Ogni colpo ricorda ("tox") se era dentro o fuori da ogni cupola: vale anche se
    è la cupola a spostarsi. Un colpo fermato sparisce, quindi una volta sola;
  - colpi istantanei (INSTANT_SHOTS): _hit_core chiede _tox_blocks_hit e _cast
    accorcia il disegno (_tox_trim);
  - tiri a distanza di torri, minion e neutrali: _tox_blocks_aa.
I lanci ad arco (LOBS: Sporcolancio, Bolla) si fermano se atterrano dentro.
Passano: suono (SOUND_IDS e tutte le onde), aree a terra, coni, raggi, onde.
UNA MOSSA NUOVA con un proiettile in volo deve chiamare _tox_screen.

Mosse: Q Aculeo / Velenoshock (consuma le cariche, +30% l'una, poi lascia la sua) /
Tenaglia; W Riparo / Corazza Condivisa / Acque Calme; E Fortino (chi attraversa il
bordo, in entrata o in uscita, prende 1 carica) / Cupola Mobile / Muro di Spine;
R Barriera Corallina (la cupola resta dov'è; finisce se Toxapex è a più di 3 tile
dal centro) / Marea Tossica. Gli scudi scalano con Difesa + Dif. Sp.
"""
from __future__ import annotations

import math

from .basic_attack import is_melee
from .dondozo import is_tatsu
from .entities import Minion, Pokemon, Structure, Wild
from .hitshapes import first_contact, free_length
from .vec import Vec2

SPINES_ID = "spinetossiche"          # Mareanie
MERCILESS_ID = "spietatezza"         # Toxapex: Spine Tossiche + Spietatezza
TOX_PASSIVES = {SPINES_ID, MERCILESS_ID}

STACK_MAX = 3
STACK_DUR = 4.0
POISON_BASE = 3.0           # veleno al secondo PER CARICA: 3 + 0,7 per livello
POISON_LVL = 0.7
MERCI_R = 5.0
MERCI_CRIT = 0.15
MELEE_REACH = 1.8           # mosse fisiche "in corpo a corpo" (come Agodifesa)
CROSS_EVERY = 0.5           # stesso nemico, stessa cupola: una carica ogni 0,5 s
BODY_PAD = 0.3              # chi sta appena dentro il bordo è già coperto

# Forme istantanee che sono proiettili (le altre istantanee sono coni, aree, raggi).
INSTANT_SHOTS = frozenset({"projectile", "fan", "bolt", "flashcannon", "pikazap"})
SOUND_IDS = frozenset({"supersonic"})
# Neutrali che tirano da lontano (vedi Match._try_attack).
RANGED_WILD = ("ariados",)


def is_tox_line(p) -> bool:
    return getattr(p, "passive_id", "") in TOX_PASSIVES


def _p(v) -> Vec2:
    return Vec2(v.x, v.y)


def dome_cut(c, r, pad, a, d, length):
    """Dove un colpo che va da `a` per `length` lungo `d` entra nel cerchio (c, r):
    distanza percorsa, o None. Chi parte da dentro non entra. `pad` = quanto prima
    del bordo si ferma."""
    rx, ry = a.x - c.x, a.y - c.y
    d2 = rx * rx + ry * ry
    if d2 <= r * r:
        return None
    b = rx * d.x + ry * d.y
    near2 = d2 - b * b
    if b >= 0.0 or near2 >= r * r:
        return None                       # si allontana, o passa di fianco
    out = r + pad
    if d2 <= out * out:
        t = 0.0
    else:
        t = -b - math.sqrt(out * out - near2)
    return t if t <= length else None


class ToxapexMixin:
    # Agganci al Match (registro in engine/lines.py).
    LINE = {
        "passives": frozenset(TOX_PASSIVES),
        "init": "_init_tox",
        "update": "_update_tox",
        "precheck": "_tox_precheck",
        "cast": "_tox_cast",
        "bot_cast": "_bot_tox_cast",
        "speed_mult": "_tox_speed_mult",
        "net": {
            "lists": {"tox_shots": "pos", "tox_tides": "c"},
            "shared": ("tox_domes",),        # le cupole le vedono tutte e due le squadre
            "moving": ("tox_shots",),
            "unit_flags": {"tox_stacks": 0},
        },
    }

    def _init_tox(self) -> None:
        # Cupola: {"id","kind" (bunker|reef),"c","r","team","caster_id","start","end",
        # "blocked"}; "touched" (chi è dentro) e "hit" (già respinti) non vanno in rete.
        self.tox_domes: list[dict] = []
        self.tox_shots: list[dict] = []
        self.tox_tides: list[dict] = []
        self._tox_seq = 0

    # --- dispatcher --------------------------------------------------------------
    def _tox_cast(self, p, mv, rank, origin, tgt, dirv) -> bool:
        fn = {"toxspike": self._cast_toxspike, "toxshelter": self._cast_toxshelter,
              "toxbunker": self._cast_toxbunker, "toxreef": self._cast_toxreef,
              "toxtide": self._cast_toxtide}.get(mv.shape)
        if fn is None:
            return False
        fn(p, mv, rank, origin, tgt, dirv)
        return True

    def _tox_precheck(self, p, mv, tgt) -> bool:
        """Riparo: serve un alleato a portata, e non parte con gli scatti bloccati né
        da dentro il proprio Fortino (Toxapex è fermo)."""
        if mv.shape != "toxshelter":
            return True
        return (p.dashlock_until <= self.time and p.tox_bunker_until <= self.time
                and self._tox_ally(p, mv, tgt) is not None)

    def _tox_fx(self, c, fx, radius, mtype="Poison", **kw) -> None:
        self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": radius,
                               "mtype": mtype, "fx": fx, **kw})

    # --- cariche di veleno ---------------------------------------------------------
    def _add_tox(self, src, e, n: int = 1) -> bool:
        """`n` cariche di veleno su un Pokémon nemico (max 3), tutte rinnovate."""
        now = self.time
        if (n <= 0 or not isinstance(e, Pokemon) or not e.alive or e.is_decoy
                or e.team == src.team or e.untargetable_until > now):
            return False
        if e.poison_until <= now:
            e.poison_dps = 0.0            # avanzo di un veleno già finito
        k = min(STACK_MAX, (e.tox_stacks if e.tox_until > now else 0) + n)
        dps = k * (POISON_BASE + POISON_LVL * getattr(src, "level", 1))
        self._apply_poison(e, src, dps, STACK_DUR)
        if e.poison_until <= now:         # immune agli stati (Nebbia, Salvaguardia)
            return False
        e.tox_stacks, e.tox_until = k, now + STACK_DUR
        self._tox_fx(e.pos, "toxstack", 0.5, n=k)
        return True

    def _tox_consume(self, e) -> int:
        """Velenoshock: toglie le cariche (e il loro veleno); ritorna quante erano."""
        if not isinstance(e, Pokemon) or e.tox_until <= self.time:
            return 0
        n = e.tox_stacks
        e.tox_stacks, e.tox_until = 0, -1.0
        e.poison_until, e.poison_dps = -1.0, 0.0
        return n

    # --- passive ----------------------------------------------------------------------
    def _tox_on_contact(self, attacker, target) -> None:
        """Spine Tossiche: `attacker` ha colpito `target` in corpo a corpo."""
        if (is_tox_line(target) and isinstance(attacker, Pokemon)
                and not target.is_decoy):
            self._add_tox(target, attacker)

    def _tox_on_move(self, caster, target, mv) -> None:
        """Spine Tossiche contro le mosse: fisiche, da vicino, non proiettili."""
        if is_tox_line(target) and self._is_contact_move(caster, target, mv):
            self._tox_on_contact(caster, target)

    @staticmethod
    def _is_contact_move(caster, target, mv) -> bool:
        """Mossa fisica "in corpo a corpo": da vicino e non un proiettile."""
        from .mienshao import PROJ_SHAPES
        if mv.category != "physical" or mv.shape in PROJ_SHAPES:
            return False
        gap = caster.pos.dist(target.pos) - target.radius - getattr(caster, "radius", 0.0)
        return gap <= MELEE_REACH

    def _tox_crit_bonus(self, u, tgt) -> float:
        """Spietatezza: +15% agli attacchi base degli alleati di Toxapex vicini."""
        if (not isinstance(u, Pokemon) or not isinstance(tgt, Pokemon)
                or tgt.poison_until <= self.time or u.team == tgt.team):
            return 0.0
        for q in self.world.pokemons():
            if (q is not u and q.passive_id == MERCILESS_ID and q.team == u.team and q.alive
                    and not q.is_decoy and q.pos.dist(u.pos) <= MERCI_R):
                return MERCI_CRIT
        return 0.0

    def _tox_dmg_mult(self, target) -> float:
        """Barriera Corallina: -20% ai danni subiti dagli alleati dentro."""
        if self.tox_domes and isinstance(target, Pokemon):
            for z in self.tox_domes:
                if (z["cut"] < 1.0 and z["team"] == target.team
                        and z["c"].dist(target.pos) <= z["r"]):
                    return z["cut"]
        return 1.0

    def _tox_speed_mult(self, p) -> float:
        return p.tox_bunker_speed if p.tox_bunker_until > self.time else 1.0

    # --- cupole contro i proiettili ------------------------------------------------------
    def _tox_block(self, z, pos) -> None:
        """Un colpo fermato: lampo sul bordo della cupola, davanti a `pos`."""
        z["blocked"] += 1
        d = pos - z["c"]
        u = d.normalized() if d.length() > 1e-6 else Vec2(0.0, -1.0)
        self._tox_fx(z["c"] + u * z["r"], "toxblock", 0.5, reef=z["kind"] == "reef")

    def _tox_first(self, team, a, b):
        """(cupola nemica, distanza) in cui il colpo dritto a -> b entra per prima."""
        d = b - a
        length = d.length()
        if length < 1e-6:
            return None
        d, best = d * (1.0 / length), None
        for z in self.tox_domes:
            if z["team"] == team:
                continue
            t = dome_cut(z["c"], z["r"], 0.0, a, d, length)
            if t is not None and (best is None or t < best[1]):
                best = (z, t)
        return best

    def _tox_screen(self, shots, dt: float) -> list:
        """Toglie da `shots` i proiettili che in questo tick entrano in una cupola
        nemica. Da chiamare subito prima di farli avanzare."""
        if not self.tox_domes or not shots:
            return shots
        return [o for o in shots if not self._tox_stops(o, dt)]

    def _tox_stops(self, o, dt) -> bool:
        if o.get("start", -1.0) > self.time:
            return False                  # non ancora partito (Comete)
        src = o.get("src")
        team = o["team"] if "team" in o else src.team
        a, length = o["pos"], o["speed"] * dt
        tid = next((o[k] for k in ("tgt_id", "tid", "target_id", "homing")
                    if o.get(k) is not None), None)
        tgt = self.world.get(tid) if tid is not None else None
        if tgt is not None:               # a ricerca: va dritto sul bersaglio
            to = tgt.pos - a
            dist = to.length()
            d = to * (1.0 / dist) if dist > 1e-6 else Vec2(1.0, 0.0)
            length, pad = min(length, dist), 0.0
        elif "dir" in o:
            d, pad = o["dir"], float(o.get("radius", o.get("r", 0.2))) + BODY_PAD
        else:
            return False
        was, now_in = o.get("tox", {}), {}
        for z in self.tox_domes:
            if z["team"] == team:
                continue
            inside = a.dist(z["c"]) <= z["r"]
            if inside and was.get(z["id"]) is False:
                self._tox_block(z, a)     # era fuori: è entrato (o la cupola gli è andata addosso)
                return True
            now_in[z["id"]] = inside
            if inside:
                continue
            t = dome_cut(z["c"], z["r"], pad, a, d, length)
            if t is None:
                continue
            if tgt is None and self._tox_hits_before(team, a, d, t, o):
                if "left" in o:           # colpisce prima qualcuno fuori: poi finisce lì
                    o["left"] = min(o["left"], max(t, 1e-3))
                continue
            self._tox_block(z, a + d * t)
            return True
        o["tox"] = now_in
        return False

    def _tox_hits_before(self, team, a, d, t, o) -> bool:
        """C'è un bersaglio FUORI dalle cupole prima del bordo?"""
        r = float(o.get("radius", o.get("r", 0.2)))
        for e in self._combat_hash.query_radius(a.x, a.y, t + r + 2.0):
            if (e.team == team or not getattr(e, "alive", False)
                    or e.id in (o.get("hit") or ())
                    or (isinstance(e, Pokemon) and e.untargetable_until > self.time)
                    or any(z["team"] != team and z["c"].dist(e.pos) <= z["r"]
                           for z in self.tox_domes)):
                continue
            if first_contact(e.pos, r + getattr(e, "radius", 0.0), a, d, t) is not None:
                return True
        return False

    @staticmethod
    def _tox_instant(mv) -> bool:
        return mv.shape in INSTANT_SHOTS and mv.id not in SOUND_IDS

    def _tox_blocks_hit(self, caster, mv, target) -> bool:
        """Colpo istantaneo di una mossa: la cupola è in mezzo? (il lampo lo fa
        _tox_trim, una volta per proiettile disegnato)."""
        return self._tox_instant(mv) and self._tox_first(caster.team, caster.pos,
                                                         target.pos) is not None

    def _tox_trim(self, p, mv, ev) -> None:
        """Disegno di un colpo istantaneo fermato: finisce sul bordo della cupola."""
        if ev.get("kind") != "projectile" or not self._tox_instant(mv):
            return
        a, b = Vec2(*ev["a"]), Vec2(*ev["b"])
        got = self._tox_first(p.team, a, b)
        if got is None:
            return
        z, t = got
        pt = a + (b - a).normalized() * t
        ev["b"], ev["hit"] = (pt.x, pt.y), False
        ev.pop("hit_id", None)
        self._tox_block(z, pt)

    def _tox_blocks_aa(self, attacker, target) -> bool:
        """Tiro a distanza di torri, minion e neutrali (istantanei): True = fermato."""
        if not self.tox_domes:
            return False
        if isinstance(attacker, Minion):
            ranged = attacker.minion_type in ("caster", "cannon") or is_tatsu(attacker)
        elif isinstance(attacker, Wild):
            ranged = attacker.kind == "unown" or attacker.species in RANGED_WILD
        else:
            ranged = isinstance(attacker, Structure)
        got = self._tox_first(attacker.team, attacker.pos, target.pos) if ranged else None
        if got is None:
            return False
        z, t = got
        pt = attacker.pos + (target.pos - attacker.pos).normalized() * t
        for ev in reversed(self.fx_events[-3:]):   # il tiro appena disegnato
            if ev.get("b") == (target.pos.x, target.pos.y):
                ev["b"] = (pt.x, pt.y)
                break
        self._tox_block(z, pt)
        return True

    def _tox_blocks_lob(self, team, a, c) -> bool:
        """Lancio ad arco da `a` che atterra in `c`: fermato se atterra dentro una
        cupola nemica ed è partito da fuori."""
        for z in self.tox_domes:
            if (z["team"] != team and c.dist(z["c"]) <= z["r"] < a.dist(z["c"])):
                self._tox_block(z, a)
                return True
        return False

    # --- Q: Aculeo / Velenoshock / Tenaglia -------------------------------------------------
    def _cast_toxspike(self, p, mv, rank, origin, tgt, dirv):
        self.tox_shots.append({"pos": _p(origin), "origin": _p(origin), "dir": _p(dirv),
                               "speed": mv.speed, "left": mv.range, "radius": mv.radius,
                               "team": p.team, "caster_id": p.id, "mv": mv, "rank": rank,
                               "fx": mv.fx})

    def _update_tox_shots(self, dt: float) -> None:
        self.tox_shots = self._tox_screen(self.tox_shots, dt)
        keep = []
        for sh in self.tox_shots:
            p, mv, prev = self.world.get(sh["caster_id"]), sh["mv"], _p(sh["pos"])
            if p is None:
                continue
            step = min(sh["speed"] * dt, sh["left"])
            free = free_length(self.world.grid, prev, sh["dir"], step)
            hit, go = None, free
            for e in self._combat_hash.query_radius(prev.x, prev.y, step + sh["radius"] + 2.0):
                if not self._glim_foe_ok(sh["team"], e, structures=True):
                    continue
                t = first_contact(e.pos, sh["radius"] + getattr(e, "radius", 0.0), prev,
                                  sh["dir"], free)
                if t is not None and (hit is None or t < go):
                    hit, go = e, t
            sh["pos"] = prev + sh["dir"] * go
            sh["left"] -= step
            if hit is not None:
                per = float(mv.effects.get("per_stack", 0.0))
                n = self._tox_consume(hit) if per > 0.0 else 0
                if self._hit(p, mv, sh["rank"], hit, mult=1.0 + per * n):
                    self._add_tox(p, hit, int(mv.effects.get("stacks", 1)))
                self._tox_fx(hit.pos, mv.fx + "hit", 0.5, mv.type, n=n)
            elif free < step or sh["left"] <= 1e-6:
                self._tox_fx(sh["pos"], "toxfizz", 0.35, mv.type)
            else:
                keep.append(sh)
        self.tox_shots = keep

    # --- W: Riparo / Corazza Condivisa / Acque Calme -------------------------------------------
    def _tox_ally(self, p, mv, tgt):
        """L'alleato (Pokémon) più vicino al cursore entro la portata."""
        mine = [a for a in self.world.pokemons()
                if a is not p and a.team == p.team and a.alive and not a.is_decoy
                and a.untargetable_until <= self.time and a.pos.dist(p.pos) <= mv.range]
        return min(mine, key=lambda a: a.pos.dist(tgt)) if mine else None

    def _tox_shield(self, p, fx, rank) -> float:
        """Scudo = base del grado + quota di Difesa + Dif. Sp. (mai gli HP)."""
        return ((self._rank_val(fx.get("shield", []), rank)
                 + float(fx.get("def_ratio", 0.0)) * (p.eff_defense() + p.eff_sp_defense()))
                * p.heal_power)

    def _cast_toxshelter(self, p, mv, rank, origin, tgt, dirv):
        a, fx, now = self._tox_ally(p, mv, tgt), mv.effects, self.time
        if a is None:
            return
        to = a.pos - origin
        d = to.length()
        stop = max(0.0, d - (a.radius + p.radius + 0.1))
        dirn = to * (1.0 / d) if d > 1e-6 else dirv
        dest = self._clamp_to_wall(origin, origin + dirn * stop)
        dest, _ = self._intercept_dash(p, origin, dest)
        p.pos = dest
        p.stop()
        dur, amt = float(fx.get("duration", 3.0)), self._tox_shield(p, fx, rank)
        for q in (p, a):
            self._give_shield(p, q, amt, dur)
        share = float(fx.get("share", 0.0))
        if share > 0.0:                   # Corazza Condivisa
            a.tox_share_def = share * p.eff_defense()
            a.tox_share_spdef = share * p.eff_sp_defense()
            a.tox_share_until = now + dur
        if fx.get("cleanse"):             # Acque Calme
            a.slow_until, a.slow_mult = -1.0, 1.0
            a.poison_until, a.poison_dps = -1.0, 0.0
            a.tox_stacks, a.tox_until = 0, -1.0
            self._venom.pop(a.id, None)   # Scaglie Velenose (linea Venonat)
            a.venom_stacks = 0
            self._tox_fx(a.pos, "toxcalm", 1.0, "Water")
        self.fx_events.append({"kind": "dash", "a": (origin.x, origin.y), "b": (dest.x, dest.y),
                               "mtype": mv.type, "t": (a.pos.x, a.pos.y)})

    # --- E / R: cupole --------------------------------------------------------------------------
    def _tox_dome(self, p, mv, kind, cut=1.0) -> dict:
        self.tox_domes = [z for z in self.tox_domes
                          if (z["caster_id"], z["kind"]) != (p.id, kind)]
        self._tox_seq += 1
        z = {"id": self._tox_seq, "kind": kind, "c": _p(p.pos), "r": mv.radius, "team": p.team,
             "caster_id": p.id, "start": self.time, "cut": cut, "blocked": 0, "mv": mv,
             "end": self.time + float(mv.effects.get("duration", 2.0)),
             "touched": {}, "hit": set()}
        self.tox_domes.append(z)
        return z

    def _cast_toxbunker(self, p, mv, rank, origin, tgt, dirv):
        z = self._tox_dome(p, mv, "bunker")
        p.tox_bunker_until = z["end"]
        p.tox_bunker_speed = float(mv.effects.get("move", 0.0))
        if p.tox_bunker_speed <= 0.0:
            p.stop()
        # Zampe chiuse per tutta la cupola (28 tempi PMD = 0,93 s a velocita' 1);
        # Mareanie non ha "Withdraw": gira su se stesso.
        self.fx_events.append({"eid": p.id, "anim": "Withdraw", "anim_speed": 0.46}
                              if p.dex == 748 else
                              {"eid": p.id, "anim": "Rotate", "anim_speed": 1.0})
        self._tox_crossings(z, p)         # chi è già dentro non l'ha attraversata
        self._tox_fx(origin, mv.fx, mv.radius)

    def _cast_toxreef(self, p, mv, rank, origin, tgt, dirv):
        self._tox_dome(p, mv, "reef", float(mv.effects.get("damage_taken", 0.8)))
        self._tox_fx(origin, mv.fx, mv.radius, mv.type)

    def _tox_crossings(self, z, p) -> None:
        """Fortino: chi attraversa il bordo prende 1 carica; Muro di Spine respinge
        chi entra, una volta per cupola."""
        now, c, r, seen = self.time, z["c"], z["r"], z["touched"]
        push = float(z["mv"].effects.get("push", 0.0))
        foes = [e for e in self.world.pokemons() if e.team != z["team"] and e.alive]
        if push > 0.0:
            foes += [e for e in self._combat_hash.query_radius(c.x, c.y, r + 2.5)
                     if isinstance(e, (Minion, Wild)) and e.team != z["team"] and e.alive]
        for e in foes:
            rel = e.pos - c
            inside = rel.length() <= r
            old = seen.get(e.id)
            seen[e.id] = [rel, inside, old[2] if old else -1.0]
            if old is None or (isinstance(e, Pokemon) and e.untargetable_until > now):
                continue
            crossed = inside != old[1]
            if not crossed and not inside:   # scatto che passa da parte a parte
                crossed = (rel.dist(old[0]) > 0.5
                           and self._point_seg_dist(Vec2(0.0, 0.0), old[0], rel) < r)
            if crossed and now >= old[2]:
                seen[e.id][2] = now + CROSS_EVERY
                self._add_tox(p, e)
            if push > 0.0 and inside and not old[1] and e.id not in z["hit"]:
                z["hit"].add(e.id)
                self._glim_shove(e, c, push)
                self._tox_fx(e.pos, "toxpush", 0.7)

    def _update_tox_domes(self) -> None:
        keep = []
        for z in self.tox_domes:
            p = self.world.get(z["caster_id"])
            gone = p is None or not p.alive or self.time >= z["end"] - 1e-6
            if not gone and z["kind"] == "reef":
                gone = p.pos.dist(z["c"]) > float(z["mv"].effects.get("leash", 3.0))
            if gone:
                if p is not None and z["kind"] == "bunker":
                    p.tox_bunker_until = -1.0
                self._tox_fx(z["c"], "toxdomeend", z["r"], reef=z["kind"] == "reef")
                continue
            if z["kind"] == "bunker":
                z["c"] = _p(p.pos)        # segue Toxapex (Cupola Mobile, spinte)
                self._tox_crossings(z, p)
            keep.append(z)
        self.tox_domes = keep

    # --- R: Marea Tossica --------------------------------------------------------------------------
    def _cast_toxtide(self, p, mv, rank, origin, tgt, dirv):
        self.tox_tides.append({"c": _p(origin), "r": 0.6, "max": mv.radius, "speed": mv.speed,
                               "team": p.team, "caster_id": p.id, "mv": mv, "rank": rank,
                               "start": self.time, "hit": set()})
        self._tox_fx(origin, mv.fx, mv.radius)

    def _update_tox_tides(self, dt: float) -> None:
        keep = []
        for w in self.tox_tides:
            p = self.world.get(w["caster_id"])
            if p is None:
                continue
            w["r"] = min(w["max"], w["r"] + w["speed"] * dt)
            c, r = w["c"], w["r"]
            for e in list(self._combat_hash.query_radius(c.x, c.y, r + 1.5)):
                if (e.id in w["hit"] or not self._glim_foe_ok(w["team"], e)
                        or e.pos.dist(c) > r + e.radius):
                    continue
                w["hit"].add(e.id)
                if self._hit(p, w["mv"], w["rank"], e):   # danno + cure ridotte
                    self._add_tox(p, e, int(w["mv"].effects.get("stacks", 3)))
            if r < w["max"]:
                keep.append(w)
        self.tox_tides = keep

    # --- aggiornamento ---------------------------------------------------------------------------
    def _update_tox(self, dt: float) -> None:
        now = self.time
        if self.tox_domes:
            self._update_tox_domes()
        if self.tox_shots:
            self._update_tox_shots(dt)
        if self.tox_tides:
            self._update_tox_tides(dt)
        for p in self.world.pokemons():
            if p.tox_stacks and (p.tox_until <= now or p.poison_until <= now or not p.alive):
                p.tox_stacks, p.tox_until = 0, -1.0
            if p.tox_share_def and (p.tox_share_until <= now or not p.alive):
                p.tox_share_def = p.tox_share_spdef = 0.0

    # --- bot ----------------------------------------------------------------------------------------
    def _bot_tox_cast(self, p, target) -> bool:
        """Copre l'alleato sotto attacco, alza la cupola davanti ai tiratori, usa la R
        quando la mischia è attorno."""
        if not is_tox_line(p) or not isinstance(target, Pokemon):
            return False
        d = p.pos.dist(target.pos)

        def ready(slot):
            ms = p.moveset.get(slot)
            return ms.chosen if ms is not None and ms.ready and ms.rank > 0 else None

        def cast(slot, pt):
            p.pending_cast = (slot, pt.x, pt.y)
            return True

        def count(team, r):
            return sum(1 for q in self.world.pokemons()
                       if q.team == team and q.alive and q is not p and not q.is_decoy
                       and q.pos.dist(p.pos) <= r)
        mv = ready("R")
        if mv is not None:
            if mv.shape == "toxtide" and d <= mv.radius - 1.0 and (
                    count(target.team, mv.radius) >= 2 or target.hp < 0.6 * target.max_hp):
                return cast("R", target.pos)
            if mv.shape == "toxreef" and d <= 8.0 and count(p.team, mv.radius) >= 1:
                return cast("R", p.pos)
        mv = ready("W")
        if mv is not None and p.tox_bunker_until <= self.time:
            hurt = [a for a in self.world.pokemons()
                    if a is not p and a.team == p.team and a.alive and not a.is_decoy
                    and a.hp < 0.8 * a.max_hp and a.shield_until <= self.time
                    and a.pos.dist(p.pos) <= mv.range and a.pos.dist(target.pos) <= 7.0]
            if hurt:
                return cast("W", min(hurt, key=lambda a: a.hp / a.max_hp).pos)
        mv = ready("E")
        if mv is not None and ((d <= 7.0 and not is_melee(target)
                                and (p.hp < 0.75 * p.max_hp or count(p.team, mv.radius)))
                               or (d <= mv.radius + 0.6 and p.hp < 0.6 * p.max_hp)):
            return cast("E", target.pos)
        mv = ready("Q")
        if mv is not None and d <= mv.range:
            return cast("Q", target.pos)
        return False
