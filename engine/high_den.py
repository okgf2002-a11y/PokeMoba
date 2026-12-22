"""Tana alta: i custodi di Arceus (Unown e Regigigas). Arceus è in engine/jungle.py.

La tana è aperta dall'inizio e ospita in sequenza:
  - UNOWN, 2 ondate da 4 (forme casuali): deboli, ma appena uno ingaggia sparano
    tutti insieme allo stesso bersaglio. La 2ª ondata aspetta che la 1ª sia
    stata sconfitta e non compare più se Regigigas è già comparso. Ogni Unown
    dà alla squadra una LETTERA (massimo 8): +3% di danno alle torri l'una. Da
    4 Lettere, colpire una torre evoca un piccolo Unown che la attacca per 4 s.
  - REGIGIGAS, una volta sola: se nessuno lo sconfigge se ne va. Sconfitto,
    lascia a terra la CHIAVE REGI; chi della squadra la raccoglie ha 4 minuti
    per evocare Regigigas dove si trova.
  - Arceus, quando è la sua ora e la tana è libera (`high_den_free`).

REGIGIGAS EVOCATO è un Minion di tipo REGI_TYPE, così torri, minion e Pokémon
nemici possono colpirlo, ma non segue la corsia: lo guida `_update_regis`.
  slow   - Lentoinizio: pochi secondi lentissimo verso la torre nemica vicina;
  charge - carica in linea retta (attraversa muri e unità), dà una testata alla
           torre e se ne va. I nemici possono solo sconfiggerlo prima.
Il piccolo Unown evocato invece non è un'unità (nessuno può colpirlo): sta in
`unown_allies` e il client lo disegna da lì (game/den_fx.py).
"""
from __future__ import annotations

from engine import rng as random

import config
from .entities import Pokemon, Structure
from .seals import TEAM_NAMES
from .vec import Vec2

UNOWN_FORMS = [*"abcdefghijklmnopqrstuvwxyz", "esclamativo", "domanda"]
UNOWN_SYMBOLS = {"esclamativo": "!", "domanda": "?"}   # le altre: la lettera maiuscola
REGI_TYPE = "regigigas"          # minion_type del Regigigas evocato
CUSTODIANS = ("unown", "regigigas")


def unown_symbol(form: str) -> str:
    return UNOWN_SYMBOLS.get(form, form.upper())


def is_regi(u) -> bool:
    """`u` è un Regigigas evocato?"""
    return getattr(u, "minion_type", "") == REGI_TYPE


class HighDenMixin:
    def _init_high_den(self) -> None:
        big = self.map.team_size >= 5
        self.unown_times = config.UNOWN_WAVES_5V5 if big else config.UNOWN_WAVES_3V3
        self.regi_spawn_at = config.REGI_SPAWN_5V5 if big else config.REGI_SPAWN_3V3
        self.regi_leave_at = config.REGI_LEAVE_5V5 if big else config.REGI_LEAVE_3V3
        self.unown_wave = 0                      # ondate già comparse
        self.regi_appeared = False
        self._unown_target: int | None = None    # bersaglio comune degli Unown
        self.letters: dict[int, list[str]] = {0: [], 1: []}   # forme, in ordine
        self.unown_allies: list[dict] = []       # piccoli Unown evocati sulle torri
        self.regi_keys: list[dict] = []          # Chiavi Regi a terra
        self.regis: list[dict] = []              # Regigigas evocati e la loro fase

    # --- calendario della tana -----------------------------------------------
    def _custodians(self, kind: str | None = None) -> list:
        kinds = (kind,) if kind else CUSTODIANS
        return [w for w in self.world.wilds() if w.alive and w.kind in kinds]

    def high_den_free(self) -> bool:
        return not self._custodians()

    def _update_high_den(self, dt: float) -> None:
        t = self.time
        if not self.regi_appeared:
            if t >= self.regi_spawn_at:
                self.regi_appeared = True
                if t < self.regi_leave_at:
                    for w in self._custodians("unown"):
                        self._vanish(w)          # la tana è una sola
                    self._spawn_regigigas()
            elif (self.unown_wave < len(self.unown_times)
                  and t >= self.unown_times[self.unown_wave] and self.high_den_free()):
                self._spawn_unown_wave()
        elif t >= self.regi_leave_at:
            for w in self._custodians("regigigas"):
                self._vanish(w)
                self.announce("Regigigas ha lasciato la tana alta")
        self._update_unown_allies()
        self._update_regi_keys()

    def _vanish(self, u) -> None:
        """Toglie un'unità dal mondo senza ricompense."""
        u.alive = False
        self.world.remove(u.id)
        self._ai.pop(u.id, None)
        self.fx_events.append({"kind": "buff", "c": (u.pos.x, u.pos.y),
                               "mtype": "Normal", "radius": u.radius + 0.6})

    def _spawn_unown_wave(self) -> None:
        mult = 1.0 + config.UNOWN_WAVE_SCALE * self.unown_wave
        self.unown_wave += 1
        self._unown_target = None
        forms = random.sample(UNOWN_FORMS, len(config.UNOWN_OFFSETS))
        for form, (dx, dy) in zip(forms, config.UNOWN_OFFSETS):
            self.world.spawn_wild(self.jungle.high + Vec2(dx, dy), "unown",
                                  config.UNOWN_HP * mult, config.UNOWN_DMG * mult,
                                  config.UNOWN_RANGE, config.UNOWN_COOLDOWN,
                                  config.UNOWN_XP, config.UNOWN_GOLD, radius=0.45,
                                  form=form, color=(60, 64, 72))
        self.announce("Gli Unown sono comparsi nella tana alta!")

    def _spawn_regigigas(self) -> None:
        self.world.spawn_wild(self.jungle.high, "regigigas", config.REGI_HP, config.REGI_DMG,
                              3.0, 1.3, config.REGI_XP, config.LEGENDARY_TEAM_GOLD,
                              radius=1.2, color=(236, 230, 200))
        self.announce("Regigigas è comparso nella tana alta!")

    def _on_custodian_death(self, victim, killer) -> None:
        """Chiamata da JungleSystem.on_wild_death (oro ed esperienza già dati)."""
        if not isinstance(killer, Pokemon):
            return
        if victim.kind == "unown":
            got = self.letters[killer.team]
            if len(got) < config.LETTERS_MAX:
                got.append(victim.form)
                if len(got) == config.LETTERS_FOR_ALLY:
                    self.announce(f"{len(got)} Lettere alla squadra {TEAM_NAMES[killer.team]}: "
                                  "Unown contro le torri!", killer.team)
        elif victim.kind == "regigigas":
            self.regi_keys.append({"pos": Vec2(victim.pos.x, victim.pos.y),
                                   "team": killer.team, "start": self.time,
                                   "end": self.time + config.REGI_KEY_GROUND})
            self.announce("Regigigas sconfitto: Chiave Regi per la squadra "
                          f"{TEAM_NAMES[killer.team]}!", killer.team)

    # --- Unown: attaccano insieme ---------------------------------------------
    def _unown_ai(self, pack: list) -> None:
        """`pack` = Unown vivi. Un solo bersaglio per tutti: chi entra nella tana
        o chi ne colpisce uno; lo tengono finché resta a tiro."""
        den = self.jungle.high
        reach = config.UNOWN_RANGE - 1.0     # a questa distanza dal centro tirano tutti

        def ok(u, r):
            return (u is not None and getattr(u, "alive", False) and u.team != 2
                    and u.pos.dist(den) <= r
                    and not (isinstance(u, Pokemon) and u.untargetable_until > self.time))

        tgt = self.world.get(self._unown_target) if self._unown_target is not None else None
        if not ok(tgt, reach):
            tgt = None
            for w in pack:                   # prima chi li ha appena colpiti
                a = (self.world.get(w.last_attacker_id)
                     if w.last_attacker_id is not None
                     and self.time - w.last_damaged_at <= 3.0 else None)
                if ok(a, reach):
                    tgt = a
                    break
            if tgt is None:
                near = [p for p in self.world.pokemons() if ok(p, config.UNOWN_AGGRO)]
                if near:
                    tgt = min(near, key=lambda p: p.pos.dist(den))
        self._unown_target = tgt.id if tgt is not None else None
        for w in pack:
            w.target_id = self._unown_target
            if tgt is not None:
                self._face(w, tgt)

    # --- Lettere ---------------------------------------------------------------
    def _letters_mult(self, attacker, target) -> float:
        """+3% di danno alle torri per Lettera (il Regigigas evocato no: ha i suoi
        numeri fissi)."""
        if not isinstance(target, Structure) or target.kind != "tower":
            return 1.0
        got = self.letters.get(getattr(attacker, "team", None))
        if not got or is_regi(attacker):
            return 1.0
        return 1.0 + config.LETTER_TOWER_DMG * len(got)

    def _letters_on_hit(self, attacker, target) -> None:
        """Un Pokémon con 4+ Lettere ha colpito una torre: evoca un piccolo Unown."""
        if (not isinstance(attacker, Pokemon) or attacker.is_decoy
                or not isinstance(target, Structure) or target.kind != "tower"
                or attacker.unown_ready_at > self.time):
            return
        got = self.letters.get(attacker.team, ())
        if len(got) < config.LETTERS_FOR_ALLY:
            return
        attacker.unown_ready_at = self.time + config.UNOWN_ALLY_COOLDOWN
        d = attacker.pos - target.pos
        side = d.normalized() if d.length() > 1e-6 else Vec2(0.0, 1.0)
        self.unown_allies.append({
            "pos": target.pos + side * (target.radius + 1.2), "c": target.pos,
            "team": attacker.team, "form": random.choice(got),
            "start": self.time, "end": self.time + config.UNOWN_ALLY_TIME,
            "src": attacker.id, "tower": target.id, "next": self.time + 0.5})

    def _update_unown_allies(self) -> None:
        if not self.unown_allies:
            return
        keep = []
        for a in self.unown_allies:
            tower, src = self.world.get(a["tower"]), self.world.get(a["src"])
            if (self.time >= a["end"] or src is None or tower is None
                    or not tower.alive):
                continue
            keep.append(a)
            if self.time < a["next"]:
                continue
            a["next"] += config.UNOWN_ALLY_PERIOD
            self.fx_events.append({"kind": "minion_shot", "a": (a["pos"].x, a["pos"].y),
                                   "b": (tower.pos.x, tower.pos.y), "team": a["team"],
                                   "big": False})
            # Il danno è dell'evocatore, ma non lo rende un bersaglio per la torre:
            # può essersene già andato.
            aggro = getattr(src, "_tower_aggro_at", -1e9)
            self._deal_damage(src, tower, config.UNOWN_ALLY_DMG
                              + config.UNOWN_ALLY_DMG_LVL * src.level)
            src._tower_aggro_at = aggro
        self.unown_allies = keep

    # --- Chiave Regi -----------------------------------------------------------
    def _update_regi_keys(self) -> None:
        if not self.regi_keys:
            return
        keep = []
        for k in self.regi_keys:
            if self.time >= k["end"]:
                self.announce("La Chiave Regi è svanita", k["team"], only=k["team"])
                continue
            near = [p for p in self.world.pokemons()
                    if p.alive and p.team == k["team"] and not p.is_decoy
                    and p.pos.dist(k["pos"]) <= config.REGI_KEY_PICKUP + p.radius]
            if not near:
                keep.append(k)
                continue
            p = min(near, key=lambda q: q.pos.dist(k["pos"]))
            p.regi_key_until = self.time + config.REGI_KEY_TIME
            self.announce(f"{p.name} ha raccolto la Chiave Regi", p.team, only=p.team)
            self.fx_events.append({"kind": "buff", "c": (p.pos.x, p.pos.y),
                                   "mtype": "Electric", "radius": 1.0})
        self.regi_keys = keep

    def _nearest_enemy_tower(self, team: int, pos):
        return min((s for s in self.world.structures()
                    if s.alive and s.kind == "tower" and s.team != team),
                   key=lambda s: s.pos.dist(pos), default=None)

    def use_regi_key(self, p) -> bool:
        """Attiva la Chiave Regi: Regigigas compare dov'è il Pokémon. Senza torri
        nemiche da colpire non si può usare."""
        if (not isinstance(p, Pokemon) or not p.alive or p.is_decoy
                or p.regi_key_until <= self.time or self._immobile(p) or p.submerged
                or p.untargetable_until > self.time
                or self._nearest_enemy_tower(p.team, p.pos) is None):
            return False
        p.regi_key_until = -1.0
        p.recalling = False
        m = self.world.spawn_minion(
            Vec2(p.pos.x, p.pos.y), p.team, "mid", [], config.TEAM_COLORS[p.team],
            hp=config.REGI_ALLY_HP, attack_damage=0.0,   # fa danno solo con la testata
            speed=config.REGI_ALLY_SPEED * config.REGI_SLOW_MULT,
            minion_type=REGI_TYPE, radius=0.95, gold=config.REGI_ALLY_GOLD,
            xp=config.REGI_ALLY_XP)
        m.bush_blocks = False
        self._ai[m.id] = {}
        self.regis.append({"id": m.id, "phase": "slow",
                           "until": self.time + config.REGI_SLOW_TIME})
        self.fx_events.append({"kind": "area", "c": (p.pos.x, p.pos.y),
                               "mtype": "Normal", "radius": 2.0})
        self.announce(f"La squadra {TEAM_NAMES[p.team]} ha evocato Regigigas!", p.team)
        return True

    # --- Regigigas evocato -----------------------------------------------------
    def _update_regis(self, dt: float) -> None:
        """Fasi e percorsi (nel passo dell'IA, prima di attacchi e movimento)."""
        keep = []
        for r in self.regis:
            m = self.world.get(r["id"])
            if m is None or not m.alive:
                continue
            if r["phase"] == "slow" and self.time >= r["until"]:
                r["phase"] = "charge"
                r["pos"] = m.pos
                m.ghost = True
                m.stop()
            keep.append(r)
            m.target_id = None
            if r["phase"] == "charge":
                continue                         # si muove in _move_regi_charges
            tower = self._nearest_enemy_tower(m.team, m.pos)
            if tower is None or self._within_attack(m, tower):
                m.stop()
            else:
                self._move_towards(m, tower.pos, dt, use_astar=True)
            if tower is not None:
                self._face(m, tower)
        self.regis = keep

    def _move_regi_charges(self, dt: float) -> None:
        """Carica in linea retta: dopo il movimento normale, perché muri, unità e
        spinte non la fermano. Dopo la testata Regigigas se ne va; se la torre
        cade prima, punta la successiva."""
        for r in list(self.regis):
            m = self.world.get(r["id"])
            if r["phase"] != "charge" or m is None or not m.alive:
                continue
            tower = self._nearest_enemy_tower(m.team, r["pos"])
            if tower is None:                    # niente più torri da colpire
                self._vanish(m)
                self.regis.remove(r)
                continue
            d = tower.pos - r["pos"]
            gap = d.length() - (tower.radius + m.radius)
            step = min(config.REGI_CHARGE_SPEED * dt, max(0.0, gap))
            if step > 0.0:
                r["pos"] = r["pos"] + d.normalized() * step
            m.pos = r["pos"]
            m.moving = True
            self._face(m, tower)
            if gap - step <= 1e-6:
                hit = m.pos + d.normalized() * m.radius      # dove tocca la torre
                self.fx_events.append({"kind": "area", "c": (hit.x, hit.y),
                                       "mtype": "Normal", "radius": 2.4})
                self._deal_damage(m, tower, tower.max_hp * config.REGI_CHARGE_FRAC)
                self._vanish(m)
                self.regis.remove(r)

    # --- bot ---------------------------------------------------------------------
    def _den_bot_step(self, p, dt: float) -> bool:
        """Bot: raccoglie la Chiave Regi vicina (True = è la sua mossa) e, se ce
        l'ha, la usa vicino a una torre nemica o quando sta per scadere."""
        if p.regi_key_until > self.time:
            t = self._nearest_enemy_tower(p.team, p.pos)
            if ((t is not None and t.pos.dist(p.pos) <= config.REGI_BOT_USE_RANGE)
                    or p.regi_key_until - self.time <= 15.0):
                self.use_regi_key(p)
            return False
        for k in self.regi_keys:
            if k["team"] != p.team or p.pos.dist(k["pos"]) > config.REGI_BOT_SEEK_RANGE:
                continue
            if any(q is not p and q.alive and q.team == p.team
                   and q.pos.dist(k["pos"]) < p.pos.dist(k["pos"])
                   for q in self.world.pokemons()):
                continue                         # un compagno è più vicino
            p.target_id = None
            self._move_towards(p, k["pos"], dt, use_astar=True)
            return True
        return False
