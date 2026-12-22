"""Regole di Dondozo con il compagno Tatsugiri (jungler tank, controllo del fiume).

Puro: nessun pygame. Mixin di Match (engine/match.py): usa lo stesso stato
(self.time, self.world, self.fx_events, _combat_hash, gli _apply_*). I valori da
bilanciare stanno in cima a data/pokemon/dondozo.json (blocchi "bilanciamento" e
"tatsugiri"), letti da `tuning()` e `tatsu_data()`.

TATSUGIRI ha due stati (Pokemon.dozo_tatsu):
  0 in bocca  - non esiste nel mondo: nessuno può colpirlo;
  1 fuori     - è un Minion con un tipo per forma (TATSU_TYPES): torri, minion e
                Pokémon lo colpiscono, ma l'IA dei minion lo salta e lo guida
                `_tatsu_step`. Resta entro 4 tile da dove è caduto, attacca a
                distanza il campo / minion / Pokémon più vicino, mai i mostri
                epici. Chi abbatte lo fa per conto di Dondozo (`_dozo_credit`);
  2 sconfitto - torna in bocca dopo ritorno_tatsugiri.
Sparisce (stato 0) se Dondozo muore, se il suo giocatore si disconnette
(Pokemon.dozo_drop, messo da net/replay.halt) o se Dondozo lascia il mondo. Ogni
volta che esce ha la vita piena.

Passive (tutte nella passiva "comandante"): Comandante, Signore del Fiume, Gran
Boccone (Pokemon.dozo_bites). I moltiplicatori si ricalcolano a ogni tick in
`_dozo_refresh` e li usano Pokemon.eff_* e l'aggancio speed_mult.

FORMA DI TATSUGIRI: scelta al livello 4 come un potenziamento, in un quinto slot
fittizio (FORM_SLOT) con tre opzioni (evolution.apply_choice).

Mosse: Q Surf / Inzuppata / Risacca (dozo_waves, attraversa i muri); W Order Up /
Porzione Doppia / Servizio Lento; E Comanda (dozo_spits in volo) / Guscio Lucido /
Rientro Gustoso; R Marea (dozo_tides: conta come fiume) / Maledizione.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import config
from .entities import Minion, Pokemon, Wild
from .evolution import FORM_SLOT
from .hitshapes import in_cone
from .stats import Stats, derive
from .vec import Vec2

DOZO_ID = "comandante"
FORM_LEVEL = 4
CURLY, DROOPY, STRETCHY = 1, 2, 3        # Pokemon.dozo_form (0 = non ancora scelta)
FORM_NAMES = ("", "Arricciato", "Afflosciato", "Teso")
# minion_type di Tatsugiri fuori, per forma (sprite diversi). Prima della scelta
# è Arricciato, senza bonus.
TATSU_TYPES = ("tatsugiri_arricciato", "tatsugiri_afflosciato", "tatsugiri_teso")
_TATSU_SET = frozenset(TATSU_TYPES)

IN_MOUTH, OUT, AWAY = 0, 1, 2            # Pokemon.dozo_tatsu
RECALL_HURT = 1.0        # s: "sta subendo danni" = colpito da meno di così
REACT_DELAY = 0.5        # s prima di poter richiamare Tatsugiri appena sputato
ATTACK_SHOW = 1.5        # s: dopo un attacco si vede anche nel cespuglio
WAVE_THICK = 0.6         # mezza profondità dell'onda


def _load(name: str) -> dict:
    """Blocco di data/pokemon/dondozo.json (il caricatore del roster ignora i
    campi che non conosce)."""
    d = _CACHE.get("d")
    if d is None:
        path = Path(__file__).resolve().parent.parent / "data" / "pokemon" / "dondozo.json"
        d = _CACHE["d"] = json.loads(path.read_text(encoding="utf-8"))
    return d[name]


_CACHE: dict = {}


def tuning() -> dict:
    return _load("bilanciamento")


def tatsu_data() -> dict:
    return _load("tatsugiri")


def is_dozo(p) -> bool:
    return getattr(p, "passive_id", "") == DOZO_ID


def is_tatsu(u) -> bool:
    """`u` è un Tatsugiri fuori dalla bocca?"""
    return getattr(u, "minion_type", "") in _TATSU_SET


def is_epic(u) -> bool:
    """Mostro epico: tutti i neutrali tranne i campi della giungla."""
    return isinstance(u, Wild) and u.kind != "camp"


def _p(v) -> Vec2:
    return Vec2(v.x, v.y)


class DondozoMixin:
    # Agganci al Match (registro in engine/lines.py).
    LINE = {
        "passives": frozenset({DOZO_ID}),
        "init": "_init_dozo",
        "update": "_update_dozo",
        "precheck": "_dozo_precheck",
        "cast": "_dozo_cast",
        "bot_cast": "_bot_dozo_cast",
        "speed_mult": "_dozo_speed_mult",
        "net": {
            "lists": {"dozo_waves": "pos", "dozo_spits": "b", "dozo_tides": "c"},
            "moving": ("dozo_waves",),
            "unit_flags": {"dozo_form": 0, "dozo_tatsu": 0, "dozo_bites": 0,
                           "dozo_order_stat": "", "dozo_shell_pct": 0},
            "me": ("dozo_tatsu_id",),
        },
    }

    def _init_dozo(self) -> None:
        self.dozo_out: dict[int, dict] = {}   # id Dondozo -> Tatsugiri fuori
        self.dozo_waves: list[dict] = []      # onde di Surf
        self._dozo_returns: list[dict] = []   # Risacca: onde che devono tornare
        self.dozo_spits: list[dict] = []      # Tatsugiri in volo (Comanda)
        self.dozo_tides: list[dict] = []      # Marea
        self._dozo_epic_hits: dict = {}       # (id Dondozo, id epico) -> ultimo danno
        self._dozo_unown: list = [0, set()]   # [ondata, Dondozo che vi hanno partecipato]
        self._dozo_order_hit = False          # il prossimo danno è il colpo di Order Up

    # --- agganci del ciclo ---------------------------------------------------------------
    def _update_dozo(self, dt: float) -> None:
        for p in self.world.pokemons():
            if is_dozo(p) and not p.is_decoy:
                self._dozo_tick(p, dt)
        for pid in [i for i in self.dozo_out if self.world.get(i) is None]:
            m = self.world.get(self.dozo_out.pop(pid)["uid"])   # Dondozo non c'è più
            if m is not None:
                self._vanish(m)
        self._update_dozo_spits()
        self._update_dozo_tides()
        self._update_dozo_waves(dt)

    def _dozo_tick(self, p, dt: float) -> None:
        now = self.time
        if p.dozo_drop or not p.alive:
            p.dozo_drop = False
            self._dozo_drop(p)
        st = self.dozo_out.get(p.id)
        if st is not None:
            m = self.world.get(st["uid"])
            if m is None or not m.alive:
                self._dozo_drop(p)
            else:
                self._tatsu_step(p, m, st, dt)
        if p.dozo_tatsu == AWAY and now >= p.dozo_tatsu_ready_at:
            p.dozo_tatsu = IN_MOUTH
            p.dozo_tatsu_ready_at = -1.0
            if p.alive:
                self._dozo_fx(p.pos, "dozohome", 0.8)
        ms = p.moveset.get("E")
        if ms is not None and p.dozo_tatsu == AWAY:   # la E aspetta che torni
            ms.cooldown_remaining = max(ms.cooldown_remaining, p.dozo_tatsu_ready_at - now)
        self._dozo_refresh(p)

    def _dozo_refresh(self, p) -> None:
        """Moltiplicatori di Attacco, Difesa, Dif. Sp. e velocità."""
        t, now = tuning(), self.time
        atk = de = sd = spd = 1.0
        form = 1.0 + t["bonus_forma"]
        if p.dozo_form == CURLY:
            atk *= form
        elif p.dozo_form == DROOPY:
            de *= form
            sd *= form
        elif p.dozo_form == STRETCHY:
            spd *= form
        if p.dozo_tatsu == IN_MOUTH:   # Comandante
            k = 1.0 + t["bonus_comandante"]
            atk, de, sd = atk * k, de * k, sd * k
        if p.dozo_order_until > now:   # Order Up
            k = 1.0 + p.dozo_order_bonus
            if p.dozo_order_stat == "def":
                de, sd = de * k, sd * k
            elif p.dozo_order_stat == "spd":
                spd *= k
            else:
                atk *= k
        elif p.dozo_order_stat:
            p.dozo_order_stat = ""
        if p.dozo_curse_until > now:   # Maledizione
            atk *= p.dozo_curse_boost
            de *= p.dozo_curse_boost
            spd *= p.dozo_curse_speed
        if self._in_rain(p):           # Signore del Fiume
            spd *= 1.0 + t["velocita_fiume"]
        p.dozo_atk_mult, p.dozo_def_mult, p.dozo_spdef_mult = atk, de, sd
        p.dozo_speed_mult = spd

    def _dozo_speed_mult(self, p) -> float:
        return p.dozo_speed_mult

    def _dozo_fx(self, c, fx, radius, **kw) -> None:
        self.fx_events.append({"kind": "area", "c": (c.x, c.y), "radius": radius,
                               "mtype": "Water", "fx": fx, **kw})

    # --- forma di Tatsugiri (livello 4) -------------------------------------------------------
    def _dozo_offer_form(self, p) -> None:
        if (is_dozo(p) and p.level >= FORM_LEVEL and p.dozo_form == 0
                and FORM_SLOT not in p.offered_slots):
            p.offered_slots.add(FORM_SLOT)
            p.pending_choices.append(FORM_SLOT)

    # --- Gran Boccone -------------------------------------------------------------------------
    def _dozo_hp_mult(self, p) -> float:
        return 1.0 + tuning()["hp_per_boccone"] * p.dozo_bites if p.dozo_bites else 1.0

    def _dozo_track_epic(self, attacker, target) -> None:
        """Dondozo ha danneggiato un mostro epico: conta come partecipazione."""
        if is_dozo(attacker) and is_epic(target):
            self._dozo_epic_hits[(attacker.id, target.id)] = self.time

    def _dozo_on_epic_down(self, victim, killer) -> None:
        """Epico sconfitto dalla squadra: un boccone a chi l'ha colpito negli ultimi
        ASSIST_WINDOW secondi. I 4 Unown di un'ondata sono un boccone solo, dato
        quando cade l'ultimo."""
        if not is_epic(victim):
            return
        hits = {k[0]: t for k, t in self._dozo_epic_hits.items() if k[1] == victim.id}
        for pid in hits:
            del self._dozo_epic_hits[(pid, victim.id)]
        team = getattr(killer, "team", None)
        who = set()
        for pid, t in hits.items():
            p = self.world.get(pid)
            if p is not None and p.team == team and self.time - t <= config.ASSIST_WINDOW:
                who.add(pid)
        if victim.kind == "unown":
            if self._dozo_unown[0] != self.unown_wave:
                self._dozo_unown = [self.unown_wave, set()]
            self._dozo_unown[1] |= who
            if any(w is not victim for w in self._custodians("unown")):
                return
            who, self._dozo_unown[1] = self._dozo_unown[1], set()
        for pid in sorted(who):
            p = self.world.get(pid)
            if p is None or not p.alive or p.dozo_bites >= int(tuning()["bocconi_massimi"]):
                continue
            p.dozo_bites += 1
            self._recompute_stats(p, heal_delta=True)
            self._dozo_fx(p.pos, "dozogulp", 1.2)

    # --- Tatsugiri fuori --------------------------------------------------------------------------
    def _tatsu_stats(self, p, form: int):
        d = derive(Stats.from_dict(tatsu_data()["base_stats"]), p.level, ranged=True)
        hp = d.stats.hp * (1.0 + (tuning()["afflosciato_hp"] if form == DROOPY else 0.0))
        return d, hp

    def _tatsu_level(self, p, m, st) -> None:
        """Statistiche di Tatsugiri al livello di Dondozo (anche se sale mentre è fuori)."""
        d, hp = self._tatsu_stats(p, st["form"])
        st["level"] = p.level
        m.hp += max(0.0, hp - m.max_hp)
        m.max_hp = hp
        m.attack_damage = d.stats.attack
        m.attack_cooldown = d.attack_cooldown
        m.speed = d.move_speed_tiles
        m.dozo_def, m.dozo_spdef = d.stats.defense, d.stats.sp_defense

    def _tatsu_spawn(self, p, pos, form: int, shell: float):
        t = tatsu_data()
        _, hp = self._tatsu_stats(p, form)
        m = self.world.spawn_minion(
            _p(pos), p.team, "", [], config.TEAM_COLORS[p.team], hp=hp,
            attack_range=float(t["gittata"]), minion_type=TATSU_TYPES[max(0, form - 1)],
            radius=0.32, gold=int(t["oro"]), xp=0)
        m.vision = float(t["visione"])
        m.bush_blocks = False
        m.owner_id = p.id
        m.facing = p.facing
        self._ai[m.id] = {}
        st = {"uid": m.id, "anchor": _p(pos), "form": form, "level": 0, "recall": -1.0,
              "shot": -1e9}
        self._tatsu_level(p, m, st)
        m.dozo_shell = hp * shell
        m.dozo_shell_pct = int(round(100 * shell))
        self.dozo_out[p.id] = st
        p.dozo_tatsu, p.dozo_tatsu_id = OUT, m.id
        return m

    def _tatsu_ok(self, m, st, e) -> bool:
        """Bersaglio valido: campo, minion o Pokémon nemico in vista e raggiungibile
        senza uscire dai 4 tile. Mai i mostri epici."""
        if not getattr(e, "alive", False) or e.team == m.team or is_epic(e):
            return False
        if isinstance(e, Pokemon):
            if e.untargetable_until > self.time:
                return False
        elif isinstance(e, Wild):
            if e.resetting:
                return False
        elif not isinstance(e, Minion):
            return False
        reach = float(tatsu_data()["raggio_azione"]) + m.attack_range + e.radius
        return st["anchor"].dist(e.pos) <= reach and self.vision.is_enemy_visible(m.team, e.id)

    def _tatsu_step(self, p, m, st, dt: float) -> None:
        now = self.time
        if st["level"] != p.level:
            self._tatsu_level(p, m, st)
        m.agitated = now - st["shot"] < ATTACK_SHOW   # nel cespuglio si vede se attacca
        if st["recall"] >= 0.0:
            m.stop()
            m.target_id = None
            t = tatsu_data()
            hurt = m.last_damaged_at >= st["recall"] - RECALL_HURT
            end = st["recall"] + float(t["rientro_sotto_attacco" if hurt else "rientro"])
            p.dozo_recall_until = m.dozo_recall_until = end
            ms = p.moveset.get("E")
            if ms is not None:   # sul tasto E il conto alla rovescia del rientro
                ms.cooldown_remaining = max(0.0, end - now)
            if now >= end - 1e-6:
                self._tatsu_back(p, m)
            return
        roam = float(tatsu_data()["raggio_azione"])
        cur = self.world.get(m.target_id) if m.target_id is not None else None
        if cur is None or not self._tatsu_ok(m, st, cur) or not self._within_attack(m, cur):
            cands = [e for e in self._combat_hash.query_radius(
                         st["anchor"].x, st["anchor"].y, roam + m.attack_range + 2.0)
                     if self._tatsu_ok(m, st, e)]
            cur = min(cands, key=lambda e: (m.pos.dist(e.pos), e.id), default=None)
        m.target_id = cur.id if cur is not None else None
        goal = st["anchor"]
        if cur is not None:
            self._face(m, cur)
            if self._within_attack(m, cur) and st["anchor"].dist(m.pos) <= roam + 0.2:
                m.stop()
                return
            d = cur.pos - goal
            goal = cur.pos if d.length() <= roam else goal + d.normalized() * roam
        if m.pos.dist(goal) > 0.2:
            self._move_towards(m, goal, dt, use_astar=True)
        else:
            m.stop()

    def _tatsu_shot(self, m, target) -> None:
        """Tatsugiri tira (da Match._try_attack, prima del danno)."""
        st = self.dozo_out.get(m.owner_id)
        if st is not None:
            st["shot"] = self.time
            m.agitated = True
        if isinstance(target, Pokemon):   # assist: il colpo è di Dondozo
            dmg = getattr(target, "_damagers", None)
            if dmg is None:
                dmg = target._damagers = {}
            dmg[m.owner_id] = self.time
        self.fx_events.append({"kind": "area", "a": (m.pos.x, m.pos.y),
                               "b": (target.pos.x, target.pos.y),
                               "c": (m.pos.x, m.pos.y), "radius": 0.4, "mtype": "Dragon",
                               "fx": "tatsushot", "form": TATSU_TYPES.index(m.minion_type)})
        self.fx_events.append({"eid": m.id, "anim": "Shoot"})

    def _tatsu_power(self, m, target) -> float:
        """Contro i campi metà dell'attacco base di Dondozo; contro minion e
        Pokémon l'Attacco proprio di Tatsugiri."""
        p = self.world.get(m.owner_id)
        if not isinstance(target, Wild) or p is None:
            return m.attack_damage
        t = tuning()
        power = self._aa_power(p)[0] * t["danno_tatsugiri_campi"]
        st = self.dozo_out.get(p.id)
        if st is not None and st["form"] == CURLY:
            power *= 1.0 + t["arricciato_campi"]
        return power

    def _tatsu_shell_absorb(self, m, amount: float) -> float:
        """Guscio Lucido: lo scudo assorbe prima della vita."""
        if m.dozo_shell <= 0.0:
            return amount
        got = min(m.dozo_shell, amount)
        m.dozo_shell -= got
        m.dozo_shell_pct = math.ceil(100 * m.dozo_shell / max(1.0, m.max_hp))
        if m.dozo_shell <= 0.0:
            self._dozo_fx(m.pos, "dozoshellbreak", 0.6)
        return amount - got

    def _dozo_credit(self, killer):
        """Chi abbatte qualcosa con Tatsugiri è Dondozo."""
        if is_tatsu(killer):
            p = self.world.get(killer.owner_id)
            if p is not None:
                return p
        return killer

    def _tatsu_down(self, m) -> None:
        """Tatsugiri sconfitto: torna in bocca dopo ritorno_tatsugiri."""
        p = self.world.get(m.owner_id)
        st = self.dozo_out.pop(m.owner_id, None)
        if p is None or st is None:
            return
        t = tuning()
        wait = t["ritorno_tatsugiri_teso" if p.dozo_form == STRETCHY else "ritorno_tatsugiri"]
        p.dozo_tatsu, p.dozo_tatsu_id = AWAY, -1
        p.dozo_tatsu_ready_at = self.time + float(wait)
        p.dozo_recall_until = -1.0
        ms = p.moveset.get("E")
        if ms is not None:
            ms.cooldown_remaining = max(0.0, p.dozo_e_ready - self.time, float(wait))
        self._dozo_fx(m.pos, "dozodown", 0.8)

    def _dozo_inside(self, p) -> None:
        """Tatsugiri di nuovo in bocca: la E riprende la sua ricarica."""
        p.dozo_tatsu, p.dozo_tatsu_id = IN_MOUTH, -1
        p.dozo_recall_until = -1.0
        ms = p.moveset.get("E")
        if ms is not None:
            ms.cooldown_remaining = max(0.0, p.dozo_e_ready - self.time)

    def _tatsu_back(self, p, m) -> None:
        """Rientro richiesto da Dondozo, da qualsiasi distanza."""
        a = _p(m.pos)
        self.dozo_out.pop(p.id, None)
        m.alive = False
        self.world.remove(m.id)
        self._ai.pop(m.id, None)
        self._dozo_inside(p)
        ms = p.moveset.get("E")
        mv = ms.chosen if ms is not None else None
        heal = float(mv.effects.get("back_heal", 0.0)) if mv is not None else 0.0
        if heal > 0.0:   # Rientro Gustoso
            self._give_heal(p, p, p.max_hp * heal)
        self._dozo_fx(a, "dozoleave", 0.6)
        self._dozo_fx(p.pos, "dozohome", 0.8, heal=heal > 0.0)

    def _dozo_drop(self, p) -> None:
        """Dondozo morto o giocatore disconnesso: Tatsugiri scompare (niente oro)."""
        flying = [s for s in self.dozo_spits if s["caster_id"] == p.id]
        if flying:
            self.dozo_spits = [s for s in self.dozo_spits if s["caster_id"] != p.id]
        st = self.dozo_out.pop(p.id, None)
        if st is not None:
            m = self.world.get(st["uid"])
            if m is not None:
                self._vanish(m)
        if st is not None or flying or p.dozo_tatsu == OUT:
            self._dozo_inside(p)

    # --- mosse: dispatcher ------------------------------------------------------------------------
    def _dozo_precheck(self, p, mv, tgt) -> bool:
        if mv.shape == "dozospit":
            if p.dozo_tatsu == AWAY:
                return False
            if p.dozo_tatsu == OUT:   # fuori: solo se è già atterrato e non sta rientrando
                st = self.dozo_out.get(p.id)
                return st is not None and st["recall"] < 0.0
        return True

    def _dozo_cast(self, p, mv, rank, origin, tgt, dirv) -> bool:
        fn = {"dozosurf": self._cast_dozosurf, "dozoorder": self._cast_dozoorder,
              "dozoarc": self._cast_dozoorder, "dozospit": self._cast_dozospit,
              "dozotide": self._cast_dozotide, "dozocurse": self._cast_dozocurse}.get(mv.shape)
        if fn is None:
            return False
        fn(p, mv, rank, origin, tgt, dirv)
        return True

    # --- Q: Surf / Inzuppata / Risacca --------------------------------------------------------------
    def _cast_dozosurf(self, p, mv, rank, origin, tgt, dirv):
        self.dozo_waves.append({
            "pos": _p(origin), "dir": _p(dirv), "speed": mv.speed,
            "left": mv.range, "w": mv.radius, "len": mv.range, "back": False, "team": p.team,
            "caster_id": p.id, "mv": mv, "rank": rank, "hit": set(), "touched": set()})

    def _update_dozo_waves(self, dt: float) -> None:
        now = self.time
        for r in [r for r in self._dozo_returns if now >= r["at"]]:
            self._dozo_returns.remove(r)
            self.dozo_waves.append(r["wave"])
        keep = []
        for w in self.dozo_waves:
            p = self.world.get(w["caster_id"])
            if p is None:
                continue
            step = min(w["speed"] * dt, w["left"])
            self._dozo_wave_touch(p, w, step)
            w["pos"] = w["pos"] + w["dir"] * step
            w["left"] -= step
            if w["left"] > 1e-6:
                keep.append(w)
                continue
            self._dozo_fx(w["pos"], "dozobreak", w["w"], dir=(w["dir"].x, w["dir"].y),
                          back=w["back"])
            back = w["mv"].effects.get("undertow")
            if back and not w["back"]:   # Risacca
                delay = float(back["delay"])
                self._dozo_returns.append({"at": now + delay, "wave": {
                    **w, "pos": _p(w["pos"]), "dir": w["dir"] * -1.0,
                    "left": w["len"], "back": True, "hit": set(), "touched": w["hit"]}})
                self._dozo_fx(w["pos"], "dozopool", w["w"], dur=delay,
                              dir=(w["dir"].x, w["dir"].y))
        self.dozo_waves = keep

    def _dozo_wave_touch(self, p, w, step: float) -> None:
        """Unità toccate dal fronte dell'onda in questo tick (una volta per onda)."""
        pos, d, fx = w["pos"], w["dir"], w["mv"].effects
        perp = Vec2(-d.y, d.x)
        push = float(fx.get("push", 3.0))
        for e in list(self._combat_hash.query_radius(pos.x, pos.y, w["w"] + push + step + 2.0)):
            if e.id in w["hit"] or e is p or not getattr(e, "alive", False):
                continue
            if not isinstance(e, (Pokemon, Minion, Wild)):
                continue
            rel = e.pos - pos
            along = rel.x * d.x + rel.y * d.y
            side = rel.x * perp.x + rel.y * perp.y
            # La Risacca riprende anche chi l'andata ha già spinto di lato.
            wide = w["w"] + (push if e.id in w["touched"] else 0.0)
            if not (-WAVE_THICK - e.radius <= along <= step + WAVE_THICK + e.radius
                    and abs(side) <= wide + e.radius * 0.5):
                continue
            if e.team == w["team"]:
                if not w["back"] and isinstance(e, Pokemon) and not e.is_decoy:
                    w["hit"].add(e.id)
                    sp = fx.get("ally_speed", {})
                    mult = float(sp.get("mult", 1.2))
                    if e.speed_until <= self.time or e.speed_mult <= mult:
                        self._apply_speed(e, mult, float(sp.get("duration", 2.0)))
                continue
            if isinstance(e, Pokemon) and e.untargetable_until > self.time:
                continue
            w["hit"].add(e.id)
            if w["back"]:
                home = p.pos if p.alive else w["pos"] + d * w["left"]
                to = home - e.pos
                dist = min(float(fx["undertow"]["pull"]), to.length() - e.radius - p.radius)
                if dist > 0.05:
                    self._glim_shove(e, e.pos - to.normalized(), dist)
                self._dozo_fx(e.pos, "dozosplash", 0.6)
                continue
            if not self._hit(p, w["mv"], w["rank"], e) or not e.alive:
                continue
            self._dozo_fx(e.pos, "dozosplash", 0.6)
            soak = float(fx.get("soak", 0.0))
            if soak > 0.0 and isinstance(e, Pokemon) and not e.is_decoy:   # Inzuppata
                self._retype(e, "Water", soak)
            self._glim_shove(e, e.pos - perp * (1.0 if side >= 0.0 else -1.0), push)

    # --- W: Order Up / Porzione Doppia / Servizio Lento ----------------------------------------------
    def _cast_dozoorder(self, p, mv, rank, origin, tgt, dirv):
        arc = mv.shape == "dozoarc"
        half = math.radians(mv.angle)
        found = []
        for e in self._combat_hash.query_radius(origin.x, origin.y, mv.range + 2.0):
            if (self._glim_foe_ok(p.team, e, structures=not arc)
                    and in_cone(e.pos, e.radius, origin, dirv, mv.range, half)):
                # Un solo bersaglio: il più vicino, a parità un Pokémon.
                found.append((origin.dist(e.pos) - e.radius
                              - (1.0 if isinstance(e, Pokemon) else 0.0), e.id, e))
        found.sort(key=lambda k: k[:2])
        for _, _, e in (found if arc else found[:1]):
            self._dozo_order_hit = True
            try:
                self._hit(p, mv, rank, e)
            finally:
                self._dozo_order_hit = False
        self.fx_events.append({"kind": "cone", "o": (origin.x, origin.y),
                               "dir": (dirv.x, dirv.y), "range": mv.range, "angle": mv.angle,
                               "mtype": mv.type, "fx": "dozoorder", "miss": not found})
        if p.dozo_tatsu != IN_MOUTH:
            return
        o = mv.effects["order"]
        p.dozo_order_stat = {DROOPY: "def", STRETCHY: "spd"}.get(p.dozo_form, "atk")
        p.dozo_order_bonus = float(o["bonus"])
        p.dozo_order_until = self.time + float(o["duration"])
        self._dozo_refresh(p)
        if o.get("heal"):
            self._give_heal(p, p, p.max_hp * float(o["heal"]))
        self._dozo_fx(p.pos, "dozoserve", 1.0, stat=p.dozo_order_stat)

    def _dozo_order_bonus_dmg(self, target, amount: float) -> float:
        """Colpo di Order Up su un mostro epico (danno già calcolato): +40%, ma il
        bonus da solo non lo porta mai sotto il 15% della vita."""
        if not self._dozo_order_hit:
            return amount
        self._dozo_order_hit = False      # solo il colpo, non gli effetti degli oggetti
        if not is_epic(target):
            return amount
        t = tuning()
        room = target.hp - t["soglia_epici_order_up"] * target.max_hp
        return max(amount, min(amount * (1.0 + t["danno_epici_order_up"]), room))

    # --- E: Comanda / Guscio Lucido / Rientro Gustoso ---------------------------------------------------
    def _cast_dozospit(self, p, mv, rank, origin, tgt, dirv):
        now, ms = self.time, p.moveset["E"]
        st = self.dozo_out.get(p.id)
        if st is not None:   # riattivata: Tatsugiri comincia a rientrare
            st["recall"] = now
            m = self.world.get(st["uid"])
            if m is not None:
                self._dozo_fx(m.pos, "dozocall", 0.7)
            return
        p.dozo_e_ready = now + ms.cooldown_remaining
        ms.cooldown_remaining = REACT_DELAY
        dest = self._nearest_walkable(self._glim_point(origin, tgt, mv.range), origin)
        fly = max(0.12, origin.dist(dest) / max(1.0, mv.speed))
        p.dozo_tatsu = OUT
        self.dozo_spits.append({"origin": _p(origin), "b": _p(dest), "start": now, "end": now + fly,
                                "team": p.team, "caster_id": p.id, "form": p.dozo_form,
                                "mv": mv, "rank": rank})

    def _update_dozo_spits(self) -> None:
        land = [s for s in self.dozo_spits if self.time >= s["end"] - 1e-6]
        if not land:
            return
        self.dozo_spits = [s for s in self.dozo_spits if s not in land]
        for s in land:
            p = self.world.get(s["caster_id"])
            if p is None or not p.alive:
                continue
            mv, c = s["mv"], self._nearest_walkable(s["b"], s["origin"])
            self._tatsu_spawn(p, c, s["form"], float(mv.effects.get("shell", 0.0)))
            self._dozo_fx(c, "dozoland", mv.radius)
            for e in list(self._combat_hash.query_radius(c.x, c.y, mv.radius + 1.5)):
                if self._glim_foe_ok(p.team, e) and e.pos.dist(c) <= mv.radius + e.radius:
                    self._hit(p, mv, s["rank"], e)

    # --- R: Marea / Maledizione -----------------------------------------------------------------------------
    def _cast_dozotide(self, p, mv, rank, origin, tgt, dirv):
        t = mv.effects["tide"]
        self.dozo_tides = [z for z in self.dozo_tides if z["caster_id"] != p.id]
        self.dozo_tides.append({"c": _p(origin), "radius": mv.radius, "team": p.team,
                                "caster_id": p.id, "start": self.time,
                                "end": self.time + float(t["duration"]), "slow": float(t["slow"])})
        self._dozo_fx(origin, "dozoflood", mv.radius)

    def _update_dozo_tides(self) -> None:
        keep = []
        for z in self.dozo_tides:
            p = self.world.get(z["caster_id"])
            if p is None or not p.alive or self.time >= z["end"]:
                continue
            z["c"] = _p(p.pos)
            for e in self.world.pokemons():
                if (e.team != z["team"] and e.alive and e.untargetable_until <= self.time
                        and e.pos.dist(z["c"]) <= z["radius"]):
                    self._apply_slow(e, z["slow"], 0.25)
            keep.append(z)
        self.dozo_tides = keep

    def _in_tide(self, pos, team=None) -> bool:
        """Dentro una Marea (di `team`, o di chiunque)?"""
        return any((team is None or z["team"] == team) and pos.dist(z["c"]) <= z["radius"]
                   for z in self.dozo_tides)

    def _cast_dozocurse(self, p, mv, rank, origin, tgt, dirv):
        c = mv.effects["curse"]
        p.dozo_curse_until = self.time + float(c["duration"])
        p.dozo_curse_speed, p.dozo_curse_boost = float(c["speed"]), float(c["boost"])
        p.dozo_curse_stun = float(c["stun"])
        self.swine_shoves = [s for s in self.swine_shoves if s["id"] != p.id]
        self._dozo_refresh(p)
        self._dozo_fx(origin, "dozocurse", 1.4)

    def _unmovable(self, e) -> bool:
        """Maledizione: spinte, trascinamenti, lanci e prese non lo spostano."""
        return getattr(e, "dozo_curse_until", -1.0) > self.time

    # --- bot --------------------------------------------------------------------------------------------------
    def _bot_dozo_cast(self, p, target) -> bool:
        if not is_dozo(p):
            return False
        d = p.pos.dist(target.pos) - target.radius
        champ = isinstance(target, Pokemon)

        def ready(slot):
            ms = p.moveset.get(slot)
            return ms.chosen if ms is not None and ms.ready and ms.rank > 0 else None

        def cast(slot):
            p.pending_cast = (slot, target.pos.x, target.pos.y)
            return True

        mv = ready("R")
        if mv is not None and champ and d <= (5.0 if mv.shape == "dozotide" else 2.5):
            return cast("R")
        mv = ready("W")
        if mv is not None and d <= mv.range - 0.2:
            return cast("W")
        mv = ready("Q")
        if mv is not None and d <= mv.range - 1.0:
            return cast("Q")
        mv = ready("E")
        if mv is None:
            return False
        st = self.dozo_out.get(p.id)
        if st is not None:   # lo riprende quando è rimasto indietro
            return st["recall"] < 0.0 and st["anchor"].dist(p.pos) > 9.0 and cast("E")
        return (p.dozo_tatsu == IN_MOUTH and not is_epic(target)
                and d <= mv.range - 0.5 and cast("E"))
