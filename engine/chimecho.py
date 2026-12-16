"""Regole della linea Chingling > Chimecho (con Mega Chimecho, forma temporanea
della R): enchanter Psico che amplifica, protegge e cura gli alleati col suono.

Puro: nessun pygame. Mixin di Match (engine/match.py) come Delibird/Pichu: usa
lo stesso stato (self.time, self.world, self.fx_events, _combat_hash, _hit...).
Il client legge la lista `chime_waves` del Match (Echeggiavoce ripetuta, in
arrivo) e i campi `chime_*` delle unità.

Passive:
  - Levitazione (tutta la linea, anche Mega): immune alle mosse di tipo Terra e
    agli effetti delle zone a terra (pozze della pioggia di Kyogre, schegge di
    Kleavor, Levitoroccia, Punte di Delibird).
  - Eco (Chimecho e Mega Chimecho): quando una sua mossa colpisce o protegge un
    Pokémon ALLEATO (cura, scudo, velocità, Desiderio Curativo), per 4 s la
    prossima mossa di quell'alleato che colpisce un nemico fa +15% di danno.

Mosse (cure e scudi = (base + rapporto × Att. Sp. degli oggetti) × moltiplicatore
abilità dell'Att. Sp. di specie × potere cure; il danno è basso):
  Q Echeggiavoce: onda in linea retta di 8 tile che attraversa tutto: danno ai
    nemici, piccola cura agli alleati. Ogni uso entro 4 s dal precedente +25%
    (max 3 volte). Extrasensoriale (Psico): +40% danno e 0,5 s di stordimento al
    primo nemico colpito. Rintocco Dolce: +40% cura e toglie uno stato alterato
    agli alleati attraversati.
  W Salvaguardia: scudo e immunità ai NUOVI stati alterati per 3 s a un alleato
    entro 7 tile (o a sé). Scudo Corale: anche agli alleati entro 3 tile dal
    bersaglio. Risonanza: al bersaglio anche +30% velocità d'attacco.
  E Vento Sonoro: scatto verso un alleato entro 7 tile; entrambi +25% velocità
    per 3 s. Avvolgibotta / Sbadiglio: lo scatto può andare anche su un Pokémon
    nemico, che resta immobilizzato 1,5 s / si addormenta per 1,5 s dopo 1,5 s
    (se non subisce danni prima).
  R (liv.8, a scelta): Megaevoluzione (8 s di Mega Chimecho: raggi e aree ×2,
    cure e scudi +40%, Echeggiavoce ripetuta dopo 0,5 s, ricariche -60%) o
    Desiderio Curativo (perde il 50% degli HP attuali; un alleato entro 8 tile
    torna a vita piena e perde stati alterati e controlli).

Chimechite (oggetto, data/items.json): solo Chimecho con la R sbloccata (e la R
scelta diversa dalla Megaevoluzione). Il tasto dello slot va TENUTO 10 s (il
client manda l'uso alla pressione e di nuovo al rilascio: un secondo uso durante
la carica la annulla); a carica piena la pietra è "armata" e la prossima R
lanciata diventa la Megaevoluzione, con la ricarica della R scelta. Ricarica
della pietra 90 s.
"""
from __future__ import annotations

import json

from .entities import Minion, Pokemon, Structure, Wild
from .hitshapes import line_hit
from .stats import Stats
from .vec import Vec2

CHING_ID = "levitazione"
CHIME_ID = "eco"
CHIME_PASSIVES = {CHING_ID, CHIME_ID}

MEGA_DEX = 10358                 # dex interno di Mega Chimecho (sprite 0358/Mega)
ECHO_DUR = 4.0                   # Eco: durata del bonus sull'alleato
ECHO_MULT = 1.15                 # ...+15% alla prossima mossa che colpisce un nemico
STATUS_GUARD = 3.0               # Salvaguardia: immunità ai nuovi stati
STONE_ID = "chimechite"
STONE_HOLD = 10.0                # s di tasto tenuto per armarla
STONE_CD = 90.0
MEGA_DEFAULTS = {"duration": 8.0, "radius_mult": 2.0, "support_mult": 1.4,
                 "echo_delay": 0.5, "cooldown_mult": 0.4}
BOT_WISH_HP = 0.3                # i bot usano Desiderio Curativo su un alleato sotto il 30%

CHIME_SHAPES = ("chimeecho", "chimeguard", "chimedash", "chimemega", "chimewish")
_TARGETS = (Pokemon, Minion, Structure, Wild)
# Stati alterati che Rintocco Dolce può togliere, nell'ordine (il più grave per primo).
_STATUS_ORDER = ("stun_until", "sleep_until", "frozen_until", "charm_until", "fear_until",
                 "taunt_until", "silence_until", "root_until", "confuse_until",
                 "blind_until", "poison_until", "burn_until", "slow_until",
                 "def_debuff_until", "spdef_debuff_until", "atk_debuff_until",
                 "healcut_until", "dashlock_until")

_MEGA_CACHE: dict = {}


def mega_data() -> dict:
    """Blocco "mega" di data/pokemon/chingling.json (il caricatore del roster
    scarta le chiavi che non conosce, quindi lo si legge qui, una volta)."""
    if "d" not in _MEGA_CACHE:
        import os
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "data", "pokemon", "chingling.json")
        try:
            with open(path, encoding="utf-8") as f:
                _MEGA_CACHE["d"] = json.load(f).get("mega", {})
        except OSError:
            _MEGA_CACHE["d"] = {}
    return _MEGA_CACHE["d"]


def is_chime(p) -> bool:
    """Linea Chingling (Levitazione vale per tutte le forme, Mega compresa)."""
    return getattr(p, "passive_id", "") in CHIME_PASSIVES


def levitates(p) -> bool:
    return is_chime(p)


def is_mega(p) -> bool:
    return getattr(p, "chime_saved", None) is not None


class ChimechoMixin:
    LINE = {
        "passives": frozenset(CHIME_PASSIVES),
        "init": "_init_chime",
        "update": "_update_chime",
        "precheck": "_chime_precheck",
        "cast": "_chime_cast",
        "bot_cast": "_bot_chime_cast",
        "net": {
            "lists": {"chime_waves": "pos"},
            "unit_flags": {"chime_armed": False},
            "me": ("chime_q_stacks",),
        },
    }

    def _init_chime(self) -> None:
        self.chime_waves: list[dict] = []   # Echeggiavoce ripetute (Mega) in arrivo

    # --- passive ------------------------------------------------------------------------
    def _chime_ground_immune(self, target, mv) -> bool:
        """Levitazione: le mosse di tipo Terra non toccano la linea."""
        if mv.type == "Ground" and isinstance(target, Pokemon) and levitates(target):
            self.fx_events.append({"kind": "buff", "c": (target.pos.x, target.pos.y),
                                   "radius": 0.6, "mtype": "Psychic", "fx": "chimelevitate"})
            return True
        return False

    def _chime_status_immune(self, p) -> bool:
        """Salvaguardia: niente nuovi veleni o scottature (i controlli li ferma
        cc_immune_until)."""
        return getattr(p, "chime_guard_until", -1.0) > self.time

    def _chime_as_bonus(self, u) -> float:
        if isinstance(u, Pokemon) and u.chime_reso_until > self.time:
            return float(getattr(u, "chime_reso_amt", 0.3))   # Risonanza
        return 0.0

    def _chime_echo(self, caster, ally) -> None:
        """Eco: la mossa di Chimecho ha colpito o protetto un alleato."""
        if (not isinstance(caster, Pokemon) or caster.passive_id != CHIME_ID
                or not isinstance(ally, Pokemon) or ally is caster or ally.is_decoy
                or ally.team != caster.team or not ally.alive):
            return
        fresh = ally.chime_echo_until <= self.time
        ally.chime_echo_until = self.time + ECHO_DUR
        ally.chime_echo_mv = ""
        if fresh:
            self.fx_events.append({"kind": "buff", "c": (ally.pos.x, ally.pos.y),
                                   "radius": 0.8, "mtype": "Psychic", "fx": "chimeecho_on",
                                   "src": ally.id})

    def _chime_move_mult(self, caster, target, mv) -> float:
        """Eco ricevuto: +15% alla prossima mossa che colpisce un nemico (tutti i
        bersagli della stessa mossa nello stesso istante)."""
        if not isinstance(caster, Pokemon) or getattr(target, "team", caster.team) == caster.team:
            return 1.0
        now = self.time
        if caster.chime_echo_until > now:
            caster.chime_echo_until = -1.0
            caster.chime_echo_mv, caster.chime_echo_tick = mv.id, now
            tp = getattr(target, "pos", caster.pos)
            self.fx_events.append({"kind": "buff", "c": (tp.x, tp.y), "radius": 0.9,
                                   "mtype": "Psychic", "fx": "chimeecho_burst",
                                   "a": (caster.pos.x, caster.pos.y)})
            return ECHO_MULT
        if caster.chime_echo_mv == mv.id and caster.chime_echo_tick == now:
            return ECHO_MULT
        return 1.0

    def _chime_on_death(self, p) -> None:
        """Sconfitto durante la Mega: torna subito Chimecho (sprite e Faint di
        Chimecho); la carica della pietra si perde."""
        if not is_chime(p):
            return
        if is_mega(p):
            self._chime_from_mega(p, quiet=True)
        p.chime_stone_until = -1.0
        p.chime_q_stacks = 0

    # --- valori -----------------------------------------------------------------------------
    def _chime_mega_fx(self, p) -> dict:
        ms = p.moveset.get("R")
        for mv in (ms.upgrades if ms else ()):
            if mv.shape == "chimemega":
                return {**MEGA_DEFAULTS, **mv.effects}
        return dict(MEGA_DEFAULTS)

    def _chime_power(self, p, base, ratio, rank) -> float:
        """Cura o scudo: (base + rapporto × Att. Sp. degli oggetti) × moltiplicatore
        abilità (Att. Sp. di specie) × potere cure; +40% durante la Mega."""
        b = base[min(max(1, rank), len(base)) - 1] if isinstance(base, list) else float(base)
        amt = (float(b) + float(ratio) * p.eff_sp_attack()) * p.ability_mult * p.heal_power
        if is_mega(p):
            amt *= float(self._chime_mega_fx(p).get("support_mult", 1.4))
        return amt

    def _chime_radius_mult(self, p) -> float:
        return float(self._chime_mega_fx(p).get("radius_mult", 2.0)) if is_mega(p) else 1.0

    def _chime_ally_near(self, p, c, rng, max_from_c, include_self=False):
        """Alleato (Pokémon) entro `rng` da p più vicino al punto c (entro
        max_from_c da c, corpo compreso)."""
        best, bd = None, max_from_c + 1e-6
        for a in self.world.pokemons():
            if (a.team != p.team or not a.alive or a.is_decoy
                    or (a is p and not include_self)
                    or a.pos.dist(p.pos) > rng + a.radius):
                continue
            d = a.pos.dist(c) - a.radius
            if d <= bd:
                best, bd = a, d
        return best

    def _chime_foe_near(self, p, c, rng, max_from_c):
        best, bd = None, max_from_c + 1e-6
        for e in self.world.pokemons():
            if (e.team == p.team or not e.alive or e.untargetable_until > self.time
                    or not self.vision.is_enemy_visible(p.team, e.id)
                    or e.pos.dist(p.pos) > rng + e.radius):
                continue
            d = e.pos.dist(c) - e.radius
            if d <= bd:
                best, bd = e, d
        return best

    def _chime_dash_target(self, p, mv, tgt):
        """Vento Sonoro: l'alleato più vicino al mirino; con Avvolgibotta/Sbadiglio
        anche un Pokémon nemico (vince il più vicino al mirino)."""
        snap = max(mv.radius, 1.5)
        a = self._chime_ally_near(p, tgt, mv.range, snap)
        if not mv.effects.get("foe"):
            return a
        e = self._chime_foe_near(p, tgt, mv.range, snap)
        if a is None or (e is not None and e.pos.dist(tgt) < a.pos.dist(tgt)):
            return e
        return a

    # --- lancio ----------------------------------------------------------------------------
    def _chime_precheck(self, p, mv, tgt) -> bool:
        if mv.shape not in CHIME_SHAPES:
            return True
        if mv.shape == "chimedash":
            return p.dashlock_until <= self.time and self._chime_dash_target(p, mv, tgt) is not None
        if mv.shape == "chimewish" and not p.chime_armed:
            return self._chime_ally_near(p, tgt, mv.range, mv.range * 2) is not None
        return True

    def _chime_cast(self, p, mv, rank, origin, tgt, dirv) -> bool:
        fn = {"chimeecho": self._cast_chimeecho, "chimeguard": self._cast_chimeguard,
              "chimedash": self._cast_chimedash, "chimemega": self._cast_chimemega,
              "chimewish": self._cast_chimewish}.get(mv.shape)
        if fn is None:
            return False
        if mv.slot == "R" and p.chime_armed:
            # Chimechite armata: questa R e' la Megaevoluzione (ricarica gia' spesa).
            p.chime_armed = False
            self._cast_chimemega(p, mv, rank, origin, tgt, dirv)
            return True
        fn(p, mv, rank, origin, tgt, dirv)
        if is_mega(p) and mv.slot in ("Q", "W", "E"):
            ms = p.moveset.get(mv.slot)
            if ms is not None:   # ricariche -60% durante la forma
                ms.cooldown_remaining *= float(self._chime_mega_fx(p).get("cooldown_mult", 0.4))
        return True

    # --- Q: Echeggiavoce / Extrasensoriale / Rintocco Dolce --------------------------------
    def _cast_chimeecho(self, p, mv, rank, origin, tgt, dirv):
        now = self.time
        eff = mv.effects
        if now - p.chime_q_last <= float(eff.get("stack_window", 4.0)):
            p.chime_q_stacks = min(int(eff.get("stack_max", 3)), p.chime_q_stacks + 1)
        else:
            p.chime_q_stacks = 0
        p.chime_q_last = now
        mult = 1.0 + float(eff.get("stack", 0.25)) * p.chime_q_stacks
        self._chime_wave(p, mv, rank, origin, dirv, mult)
        if is_mega(p):   # Mega: l'onda si ripete da sola dopo 0,5 s
            self.chime_waves.append({"pos": Vec2(origin.x, origin.y), "dir": Vec2(dirv.x, dirv.y),
                                     "at": now + float(self._chime_mega_fx(p).get("echo_delay", 0.5)),
                                     "start": now, "team": p.team, "caster_id": p.id,
                                     "mv": mv, "rank": rank, "mult": mult})

    def _chime_wave(self, p, mv, rank, origin, dirv, mult) -> None:
        """L'onda: linea di mv.range tile che attraversa unità e muri."""
        eff = mv.effects
        w = mv.radius * self._chime_radius_mult(p)
        length = mv.range
        first = None
        healed = []
        mid = origin + dirv * (length / 2)
        for e in self._combat_hash.query_radius(mid.x, mid.y, length / 2 + w + 1.5):
            if not getattr(e, "alive", False) or not isinstance(e, _TARGETS):
                continue
            t = line_hit(e.pos, getattr(e, "radius", 0.0), origin, dirv, length, w)
            if t is None:
                continue
            if e.team == p.team:
                if isinstance(e, Pokemon) and e is not p and not e.is_decoy:
                    healed.append(e)
                continue
            if isinstance(e, Pokemon) and e.untargetable_until > self.time:
                continue
            self._hit(p, mv, rank, e, mult)
            if isinstance(e, Pokemon) and (first is None or t < first[0]):
                first = (t, e)
        stun = float(eff.get("first_stun", 0.0))
        if stun > 0.0 and first is not None and first[1].alive:
            self._apply_stun(first[1], stun)   # Extrasensoriale
            self.fx_events.append({"kind": "buff", "c": (first[1].pos.x, first[1].pos.y),
                                   "radius": 0.6, "mtype": "Psychic", "fx": "chimestun"})
        amt = self._chime_power(p, eff.get("heal", [0]), eff.get("heal_ratio", 0.0), rank) * mult
        for a in healed:
            self._give_heal(p, a, amt)
            if eff.get("cleanse_one"):
                self._chime_cleanse_one(a)
            self._chime_echo(p, a)
        end = origin + dirv * length
        self.fx_events.append({"kind": "projectile", "a": (origin.x, origin.y),
                               "b": (end.x, end.y), "mtype": mv.type, "fx": mv.fx or "chimeecho",
                               "w": w, "stacks": p.chime_q_stacks, "mega": is_mega(p)})

    def _chime_cleanse_one(self, a) -> None:
        """Rintocco Dolce: toglie UNO stato alterato (il più grave)."""
        now = self.time
        for attr in _STATUS_ORDER:
            if getattr(a, attr, -1.0) > now:
                setattr(a, attr, -1.0)
                if attr == "slow_until":
                    a.slow_mult = 1.0
                if attr == "sleep_until":
                    a.sleep_arm_at = -1.0
                self.fx_events.append({"kind": "buff", "c": (a.pos.x, a.pos.y), "radius": 0.7,
                                       "mtype": "Normal", "fx": "chimecleanse"})
                return
        if a.sleep_arm_at > now:   # sonno in arrivo (Sbadiglio, Ipnosi)
            a.sleep_arm_at = -1.0

    def _update_chime_waves(self) -> None:
        now = self.time
        keep = []
        for w in self.chime_waves:
            if now < w["at"]:
                keep.append(w)
                continue
            p = self.world.get(w["caster_id"])
            if p is None or not p.alive:
                continue
            o = Vec2(p.pos.x, p.pos.y)   # l'eco parte da dove si trova ora
            self._chime_wave(p, w["mv"], w["rank"], o, w["dir"], w["mult"])
        self.chime_waves = keep

    # --- W: Salvaguardia / Scudo Corale / Risonanza ----------------------------------------
    def _cast_chimeguard(self, p, mv, rank, origin, tgt, dirv):
        eff = mv.effects
        main = self._chime_ally_near(p, tgt, mv.range, max(mv.radius, 1.5), include_self=True) or p
        targets = [main]
        cr = float(eff.get("chorus_radius", 0.0)) * self._chime_radius_mult(p)
        if cr > 0.0:   # Scudo Corale
            for a in self.world.pokemons():
                if (a.team == p.team and a.alive and not a.is_decoy and a not in targets
                        and a.pos.dist(main.pos) <= cr + a.radius):
                    targets.append(a)
        dur = float(eff.get("duration", STATUS_GUARD))
        amt = self._chime_power(p, eff.get("shield", [0]), eff.get("shield_ratio", 0.0), rank)
        now = self.time
        for a in targets:
            self._give_shield(p, a, amt, dur)
            a.cc_immune_until = max(a.cc_immune_until, now + dur)
            a.chime_guard_until = max(a.chime_guard_until, now + dur)
            self._chime_echo(p, a)
        aspd = float(eff.get("attack_speed", 0.0))
        if aspd > 0.0:   # Risonanza: solo il bersaglio
            main.chime_reso_until = now + dur
            main.chime_reso_amt = aspd
        self.fx_events.append({"kind": "buff", "c": (main.pos.x, main.pos.y),
                               "radius": max(1.0, cr), "mtype": mv.type, "fx": mv.fx or "chimeguard",
                               "a": (origin.x, origin.y), "n": len(targets),
                               "pts": [(a.pos.x, a.pos.y) for a in targets]})

    # --- E: Vento Sonoro / Avvolgibotta / Sbadiglio --------------------------------------
    def _cast_chimedash(self, p, mv, rank, origin, tgt, dirv):
        t = self._chime_dash_target(p, mv, tgt)
        if t is None or p.dashlock_until > self.time:
            return
        to = t.pos - origin
        d = to.length()
        stop = max(0.0, d - (t.radius + p.radius + 0.1))
        dirn = to.normalized() if d > 1e-6 else dirv
        dest = self._clamp_to_wall(origin, origin + dirn * stop)
        dest, _ = self._intercept_dash(p, origin, dest)
        p.pos = dest
        p.stop()
        eff = mv.effects
        spd = eff.get("speed") or {}
        mult, dur = float(spd.get("mult", 1.25)), float(spd.get("duration", 3.0))
        self._apply_speed(p, mult, dur)
        if t.team == p.team:
            self._apply_speed(t, mult, dur)
            self._chime_echo(p, t)
        else:
            if mv.power_at(rank) > 0:
                self._hit(p, mv, rank, t)
            if eff.get("foe") == "bind" and t.alive:   # Avvolgibotta: immobilizzato
                self._apply_root(t, float(eff.get("bind", 1.5)))
            elif eff.get("foe") == "yawn" and t.alive and not self._cc_immune(t):
                y = eff.get("yawn") or {}
                t.chime_yawn_until = self.time + float(y.get("delay", 1.5))
                t.chime_yawn_from = self.time
                t.chime_yawn_dur = float(y.get("duration", 1.5))
        self.fx_events.append({"kind": "dash", "a": (origin.x, origin.y), "b": (dest.x, dest.y),
                               "mtype": mv.type, "fx": mv.fx or "chimedash",
                               "t": (t.pos.x, t.pos.y), "foe": t.team != p.team})

    def _chime_yawn_tick(self, e) -> None:
        now = self.time
        if not e.alive or e.last_damaged_at > e.chime_yawn_from:
            e.chime_yawn_until = -1.0   # un danno prima del sonno lo annulla
            return
        if now >= e.chime_yawn_until:
            e.chime_yawn_until = -1.0
            if self._chime_status_immune(e):
                return
            self._apply_sleep(e, e.chime_yawn_dur)
            self.fx_events.append({"kind": "buff", "c": (e.pos.x, e.pos.y), "radius": 0.7,
                                   "mtype": "Normal", "fx": "chimesleep"})

    # --- R: Megaevoluzione / Desiderio Curativo ---------------------------------------------
    def _cast_chimemega(self, p, mv, rank, origin, tgt, dirv):
        dur = float(self._chime_mega_fx(p).get("duration", 8.0))
        if is_mega(p):
            p.chime_mega_until = max(p.chime_mega_until, self.time + dur)
            return
        self._chime_to_mega(p, dur)
        self.fx_events.append({"kind": "buff", "c": (origin.x, origin.y), "radius": 1.6,
                               "mtype": "Psychic", "fx": "chimemega", "src": p.id})

    def _chime_to_mega(self, p, dur: float) -> None:
        md = mega_data()
        if not md:
            return
        p.chime_saved = {"name": p.name, "dex": p.dex, "types": list(p.types),
                         "base_stats": p.base_stats, "radius": p.radius}
        p.name = md.get("name", "Mega Chimecho")
        p.dex = int(md.get("dex", MEGA_DEX))
        p.types = list(md.get("types", ["Psychic", "Steel"]))
        p.base_stats = Stats.from_dict(md["base_stats"])
        p.radius = float(md.get("radius", p.radius))
        p.chime_mega_until = self.time + dur
        self._recompute_stats(p, preserve_ratio=True)   # HP: stessa percentuale

    def _chime_from_mega(self, p, quiet: bool = False) -> None:
        sv = p.chime_saved
        p.chime_saved = None
        p.chime_mega_until = -1.0
        if not sv:
            return
        p.name, p.dex, p.types = sv["name"], sv["dex"], list(sv["types"])
        p.base_stats = sv["base_stats"]
        p.radius = sv["radius"]
        if p.alive:
            self._recompute_stats(p, preserve_ratio=True)
        if not quiet:
            self.fx_events.append({"kind": "buff", "c": (p.pos.x, p.pos.y), "radius": 1.2,
                                   "mtype": "Psychic", "fx": "chimemegaend", "src": p.id})

    def _cast_chimewish(self, p, mv, rank, origin, tgt, dirv):
        a = self._chime_ally_near(p, tgt, mv.range, mv.range * 2)
        if a is None:
            return
        cost = float(mv.effects.get("hp_cost", 0.5))
        p.hp = max(1.0, p.hp * (1.0 - cost))
        p.last_damaged_at = self.time
        self._cleanse(a)
        a.airborne_until = a.airborne_start = -1.0
        a.air_z = 0.0
        a.sleep_arm_at = a.chime_yawn_until = -1.0
        a.hp = a.max_hp
        self._chime_echo(p, a)
        self.fx_events.append({"kind": "projectile", "a": (origin.x, origin.y),
                               "b": (a.pos.x, a.pos.y), "mtype": "Psychic", "fx": "chimewish",
                               "src": p.id})

    # --- Chimechite ------------------------------------------------------------------------------
    def _chime_stone_ok(self, p) -> bool:
        ms = p.moveset.get("R")
        return (p.passive_id == CHIME_ID and p.alive and ms is not None and ms.rank > 0
                and ms.chosen is not None and ms.chosen.shape != "chimemega"
                and not p.chime_armed and not is_mega(p))

    def _chime_use_stone(self, p) -> bool:
        """Uso della Chimechite (da use_item). Alla pressione del tasto parte la
        carica di 10 s; un secondo uso prima della fine (tasto rilasciato) la
        annulla. La ricarica di 90 s parte quando la pietra si arma."""
        now = self.time
        if p.chime_stone_until > now:
            p.chime_stone_until = -1.0   # rilasciato prima: annullata
            self.fx_events.append({"kind": "buff", "c": (p.pos.x, p.pos.y), "radius": 0.8,
                                   "mtype": "Psychic", "fx": "chimestonefail"})
            return True
        if not self._chime_stone_ok(p):
            return False
        p.chime_stone_until = now + STONE_HOLD
        self.fx_events.append({"kind": "buff", "c": (p.pos.x, p.pos.y), "radius": 1.0,
                               "mtype": "Psychic", "fx": "chimestone"})
        return True

    def _update_chime_stone(self, p) -> None:
        now = self.time
        if STONE_ID not in p.items or not p.alive:
            p.chime_stone_until = -1.0
            return
        if now < p.chime_stone_until:
            return
        p.chime_stone_until = -1.0
        p.chime_armed = True
        p.item_cd[STONE_ID] = now + STONE_CD
        self.fx_events.append({"kind": "buff", "c": (p.pos.x, p.pos.y), "radius": 1.4,
                               "mtype": "Psychic", "fx": "chimearmed"})

    # --- ciclo -------------------------------------------------------------------------------------
    def _update_chime(self, dt: float) -> None:
        if self.chime_waves:
            self._update_chime_waves()
        now = self.time
        for p in self.world.pokemons():
            if p.chime_yawn_until > 0.0:
                self._chime_yawn_tick(p)
            if not is_chime(p) or p.is_decoy:
                continue
            if p.chime_stone_until > 0.0:
                self._update_chime_stone(p)
            if is_mega(p) and (not p.alive or p.chime_mega_until <= now):
                self._chime_from_mega(p, quiet=not p.alive)
            if p.chime_armed and STONE_ID not in p.items:
                p.chime_armed = False   # pietra venduta: niente Mega
            if p.chime_q_stacks and now - p.chime_q_last > 4.0:
                p.chime_q_stacks = 0

    # --- bot ------------------------------------------------------------------------------------
    def _bot_chime_cast(self, p, target) -> bool:
        if not is_chime(p):
            return False
        allies = [a for a in self.world.pokemons()
                  if a.team == p.team and a.alive and not a.is_decoy and a is not p
                  and a.pos.dist(p.pos) <= 7.0]
        d = p.pos.dist(target.pos)
        for slot in ("R", "W", "Q", "E"):
            ms = p.moveset.get(slot)
            if not (ms and ms.ready and ms.chosen):
                continue
            mv = ms.chosen
            if mv.shape == "chimemega" and d <= 6.0:
                p.pending_cast = (slot, p.pos.x, p.pos.y)
                return True
            if mv.shape == "chimewish":
                low = [a for a in allies if a.hp < a.max_hp * BOT_WISH_HP
                       and a.pos.dist(p.pos) <= mv.range]
                if low and p.hp > p.max_hp * 0.4:
                    a = min(low, key=lambda q: q.hp / max(1.0, q.max_hp))
                    p.pending_cast = (slot, a.pos.x, a.pos.y)
                    return True
            if mv.shape == "chimeguard" and d <= 7.0:
                pool = allies + [p]
                a = min(pool, key=lambda q: q.hp / max(1.0, q.max_hp))
                p.pending_cast = (slot, a.pos.x, a.pos.y)
                return True
            if mv.shape == "chimeecho" and d <= mv.range:
                p.pending_cast = (slot, target.pos.x, target.pos.y)
                return True
            if mv.shape == "chimedash":
                if mv.effects.get("foe") and d <= mv.range and allies:
                    p.pending_cast = (slot, target.pos.x, target.pos.y)
                    return True
                far = [a for a in allies if a.pos.dist(target.pos) < d and a.pos.dist(p.pos) > 3.0]
                if far:
                    p.pending_cast = (slot, far[0].pos.x, far[0].pos.y)
                    return True
        return False
