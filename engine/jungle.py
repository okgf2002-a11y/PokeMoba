"""Giungla, Pokémon neutrali, leggendario meteo e Arceus (Fase 7).

Due tane sul fiume:
  - bassa: leggendario METEO (il primo, casuale, alle 5:00). Appena COMPARE
    cambia il meteo di tutta la mappa e TRASFORMA la giungla in uno dei 3 stati
    evoluti (Sole/Pioggia/Vento). 5 min dopo la sconfitta ne compare un altro,
    di meteo DIVERSO. Sconfiggerlo non tocca il meteo, che resta finché non
    compare il successivo. 4 stati totali: base + 3 evoluti. Chi lo sconfigge
    dà alla squadra un Sigillo permanente; al terzo, l'Archeorisveglio
    (engine/seals.py).
  - alta (sempre aperta): prima i custodi, Unown e Regigigas (engine/high_den.py),
    poi ARCEUS, dal min 15 (3v3) o 20 (5v5) e solo a tana libera. Lastra di
    tipo casuale; chi lo sconfigge ottiene il buff "Giudizio" (3 min): il tipo
    della lastra come tipo aggiuntivo (STAB) e i propri minion fanno doppio
    danno alle torri. Perso morendo. Ricompare 6 min dopo.

Stati giungla (il meteo trasforma il terreno):
  Sole  -> i cespugli si seccano e spariscono.
  Pioggia -> compaiono pozze che rallentano i non-Acqua.
  Vento -> si aprono passaggi nei muri di giungla.
"""
from __future__ import annotations

from engine import rng as random

import config
from .entities import Pokemon, Structure, Wild
from .chimecho import levitates
from .flygon import flygon_levitates
from .grid import TILE_BUSH, TILE_FLOOR, TILE_JUNGLE_WALL, TILE_PUDDLE
from .seals import TEAM_NAMES
from .vec import Vec2, direction_index

MUTA_LARVA_XP_MULT = 1.25   # Muta: da Nincada (stage 0) +25% esperienza dai Pokémon neutrali
# Buff dei campi grandi: specie -> (campo del Pokémon, tipo dell'effetto).
CAMP_BUFFS = {"slowbro": ("slowbro_buff_until", "Water"),
              "magmortar": ("magmortar_buff_until", "Fire")}

WEATHERS = ["sun", "rain", "wind"]
WEATHER_NAMES = {"clear": "Sereno", "sun": "Sole (Groudon)",
                 "rain": "Pioggia (Kyogre)", "wind": "Vento forte (Rayquaza)"}
LEGENDARY_BY_WEATHER = {"sun": "Groudon", "rain": "Kyogre", "wind": "Rayquaza"}
PLATE_NAMES = {"Fire": "Fuoco", "Water": "Acqua", "Grass": "Erba", "Electric": "Elettro",
               "Psychic": "Psico", "Ghost": "Spettro", "Dragon": "Drago", "Steel": "Acciaio"}
WEATHER_CODE = {"clear": 0, "sun": 1, "rain": 2, "wind": 3}
CODE_WEATHER = {v: k for k, v in WEATHER_CODE.items()}


def _disc(grid, cx, cy, r, src, dst):
    for y in range(max(0, cy - r), min(grid.height, cy + r + 1)):
        row = grid.tiles[y]
        for x in range(max(0, cx - r), min(grid.width, cx + r + 1)):
            if (x - cx) ** 2 + (y - cy) ** 2 <= r * r and row[x] == src:
                row[x] = dst


def apply_weather(grid, base_tiles, weather, puddles=None, puddle_spots=None,
                  wind_passages=None):
    """Trasforma la griglia nello stato di giungla del meteo (puro, riusabile da
    server e client).

    - Sole: i cespugli si seccano (BUSH -> FLOOR).
    - Pioggia: poche pozze GRANDI nei quadranti (dischi da `puddle_spots`); se non
      definiti, ripiega sul vecchio reticolo `puddles`.
    - Vento: si aprono POCHI varchi nei muri di giungla (dischi da `wind_passages`);
      se non definiti, apre tutti i muri di giungla (vecchio comportamento)."""
    grid.tiles = [row[:] for row in base_tiles]
    if weather == "sun":
        for y in range(grid.height):
            row = grid.tiles[y]
            for x in range(grid.width):
                if row[x] == TILE_BUSH:
                    row[x] = TILE_FLOOR
    elif weather == "rain":
        if puddle_spots:
            for sp in puddle_spots:
                cx, cy = sp["pos"]
                _disc(grid, int(cx), int(cy), int(sp.get("r", 4)), TILE_FLOOR, TILE_PUDDLE)
        elif puddles:
            for (x, y) in puddles:
                if grid.in_bounds(x, y) and grid.tiles[y][x] == TILE_FLOOR:
                    grid.tiles[y][x] = TILE_PUDDLE
    elif weather == "wind":
        if wind_passages:
            for sp in wind_passages:
                cx, cy = sp["pos"]
                _disc(grid, int(cx), int(cy), int(sp.get("r", 3)), TILE_JUNGLE_WALL, TILE_FLOOR)
        else:
            for y in range(grid.height):
                row = grid.tiles[y]
                for x in range(grid.width):
                    if row[x] == TILE_JUNGLE_WALL:
                        row[x] = TILE_FLOOR


# Campi della giungla: ogni Pokémon ha i suoi membri e un comportamento.
#   specie -> [(specie del membro, frazione HP, frazione danno, frazione ricompensa,
#               raggio, gittata, dx, dy in tile dal centro del campo)]
# Le frazioni sono rispetto al campo singolo (CAMP_HP/CAMP_DMG, x CAMP_BIG_MULT
# per i grandi); la somma delle ricompense resta 1.
#   carnivine : liana che attira chi lo colpisce da lontano (anti-kite)
#   tangela   : tre unita' vere e piccole, premia chi colpisce ad area
#   ariados   : uno grande che sputa ragnatele da lontano + tre Spinarak; i colpi rallentano
#   hoppip    : due unita' veloci che scappano quando vengono colpite
CAMP_SPECIES = {
    "slowbro": [("slowbro", 1.0, 1.0, 1.0, 0.95, 1.6, 0.0, 0.0)],
    "magmortar": [("magmortar", 1.0, 1.0, 1.0, 0.95, 1.6, 0.0, 0.0)],
    "carnivine": [("carnivine", 1.0, 1.0, 1.0, 0.7, 1.6, 0.0, 0.0)],
    "tangela": [("tangela", 0.40, 0.40, 1 / 3, 0.45, 1.5, 0.0, 0.0),
                ("tangela", 0.40, 0.40, 1 / 3, 0.45, 1.5, -1.0, 0.25),
                ("tangela", 0.40, 0.40, 1 / 3, 0.45, 1.5, 1.0, 0.35)],
    "ariados": [("ariados", 0.55, 0.50, 0.55, 0.6, 3.5, 0.0, 0.0),
                ("spinarak", 0.20, 0.20, 0.15, 0.4, 1.3, -1.15, 0.35),
                ("spinarak", 0.20, 0.20, 0.15, 0.4, 1.3, 1.15, 0.3),
                ("spinarak", 0.20, 0.20, 0.15, 0.4, 1.3, 0.0, 1.1)],
    "hoppip": [("hoppip", 0.45, 0.35, 0.5, 0.45, 1.5, -0.55, -0.1),
               ("hoppip", 0.45, 0.35, 0.5, 0.45, 1.5, 0.55, 0.25)],
}
_GENERIC = [("", 1.0, 1.0, 1.0, None, 1.6, 0.0, 0.0)]   # campo senza specie (mappa di prova)


class JungleSystem:
    def __init__(self, match):
        self.m = match
        self.world = match.world
        self.map = match.map
        self.grid = self.world.grid
        self.puddles = list(self.map.puddles)
        self.weather = "clear"

        self.low = self._den("low")
        self.high = self._den("high")
        # Le trasformazioni meteo ripartono da questa copia.
        self.base_tiles = [row[:] for row in self.grid.tiles]

        self._pending_weather = random.choice(WEATHERS)  # primo leggendario casuale
        self._meteo = None
        self._next_meteo = config.WEATHER_FIRST_SPAWN
        self._arceus = None
        # Arceus compare più tardi sul 5v5 (mappa più grande).
        self._next_arceus = (config.ARCEUS_OPEN_5V5 if self.map.team_size >= 5
                             else config.ARCEUS_OPEN_3V3)
        self._camps = [{"pos": s["pos"], "type": s["type"], "species": s["species"],
                        "flip": s["flip"], "ids": [], "next": 25.0}
                       for s in self._camp_spots()]
        self._pulls = []   # liane di Carnivine in corso
        self.announcements = match.announcements

    # --- setup ---------------------------------------------------------------
    def _den(self, name):
        p = self.map.dens.get(name, (50, 50))
        return Vec2(p[0] + 0.5, p[1] + 0.5)

    def _camp_spots(self):
        """Campi dei Pokémon minori: presi dalla mappa (data-driven). Ripiego su
        quattro posizioni fisse se la mappa non li definisce."""
        out = []
        for c in getattr(self.map, "camps", []) or []:
            x, y = c["pos"]
            sp = c.get("species", "")
            out.append({"pos": Vec2(x + 0.5, y + 0.5), "type": c.get("type", "small"),
                        "species": sp if sp in CAMP_SPECIES else "",
                        "flip": bool(c.get("flip", False))})
        if not out:
            for (x, y) in [(30, 62), (62, 30), (40, 42), (60, 58)]:
                out.append({"pos": Vec2(x + 0.5, y + 0.5), "type": "small",
                            "species": "", "flip": False})
        return out

    # --- meteo / trasformazione giungla -------------------------------------
    def set_weather(self, weather):
        self.weather = weather
        self._transform()
        self.announcements.append((self.m.time, f"Meteo: {WEATHER_NAMES.get(weather, weather)}"))

    def _transform(self):
        apply_weather(self.grid, self.base_tiles, self.weather, puddles=self.puddles,
                      puddle_spots=getattr(self.map, "puddle_spots", None),
                      wind_passages=getattr(self.map, "wind_passages", None))

    def weather_damage_mult(self, move_type):
        return config.WEATHER_DMG.get(self.weather, {}).get(move_type, 1.0)

    def terrain_speed_mult(self, p):
        tx, ty = int(p.pos.x), int(p.pos.y)
        m = 1.0
        if (self.grid.tile_at(tx, ty) == TILE_PUDDLE and "Water" not in p.types
                and not levitates(p) and not flygon_levitates(p)):   # Levitazione (Chingling, Vibrava/Flygon)
            m *= config.PUDDLE_SLOW
        if self.weather == "wind" and "Flying" in p.types:
            m *= config.WIND_FLYING_SPEED
        return m

    def team_has_judgment(self, team):
        return any(isinstance(p, Pokemon) and p.team == team and p.alive
                   and p.judgment_until > self.m.time for p in self.world.pokemons())

    # --- ciclo ---------------------------------------------------------------
    def update(self, dt):
        t = self.m.time
        # Leggendario meteo (tana bassa).
        if self._meteo is None and t >= self._next_meteo:
            self._spawn_meteo()
        # Tana alta: Unown e Regigigas, poi Arceus quando non c'è più nessuno dei due.
        self.m._update_high_den(dt)
        if self._arceus is None and t >= self._next_arceus and self.m.high_den_free():
            self._spawn_arceus()
        # Campi neutrali.
        for slot, camp in enumerate(self._camps):
            if not camp["ids"] and t >= camp["next"]:
                self._spawn_camp(slot, camp)
        self._update_pulls(dt)
        self._update_burns(dt)

    def _spawn_camp(self, slot, camp):
        """Fa comparire i membri del campo (uno per i campi singoli), ognuno con la
        sua tana attorno al centro del campo."""
        big = camp.get("type") == "big"
        hp = config.CAMP_HP * (config.CAMP_BIG_MULT if big else 1.0)
        dmg = config.CAMP_DMG * (config.CAMP_BIG_MULT if big else 1.0)
        rw = config.CAMP_BIG_REWARD_MULT if big else 1.0
        gold = config.CAMP_GOLD_BIG if big else config.CAMP_GOLD_SMALL
        col = (210, 180, 90) if big else (170, 160, 120)
        c = camp["pos"]
        sgn = -1.0 if camp.get("flip") else 1.0
        placed = []
        for (sp, fhp, fdmg, frw, rad, rng, dx, dy) in CAMP_SPECIES.get(camp["species"], _GENERIC):
            rad = rad if rad is not None else (0.95 if big else 0.7)
            home = self._member_home(c, dx * sgn, dy * sgn, rad, placed)
            placed.append((home, rad))
            w = self.world.spawn_wild(Vec2(home.x, home.y), "camp", hp * fhp, dmg * fdmg,
                                      rng, 1.2, config.CAMP_XP * rw * frw, gold * frw,
                                      radius=rad, color=col)
            w.home = home
            w.species = sp
            w.camp_slot = slot
            w.speed = self._member_speed(w)
            camp["ids"].append(w.id)

    def _member_home(self, c, dx, dy, rad, placed):
        """Tana di un membro: spostata di (dx, dy) dal centro. Se finisce in un muro
        (le sagome dei muri lasciano libero ~1 tile attorno ai campi) o addosso a un
        altro membro, ruota attorno al centro e poi si allontana un po'."""
        import math
        r0 = math.hypot(dx, dy)
        if r0 < 1e-6:
            return self._fit(Vec2(c.x, c.y), rad) or Vec2(c.x, c.y)
        a0 = math.atan2(dy, dx)
        for r in (r0, r0 + 0.3, r0 + 0.6):
            for da in (0, 20, -20, 40, -40, 60, -60, 90, -90, 120, -120, 150, -150, 180):
                a = a0 + math.radians(da)
                p = self._fit(Vec2(c.x + r * math.cos(a), c.y + r * math.sin(a)), rad)
                if p is not None and all(p.dist(q) >= rad + qr for q, qr in placed):
                    return p
        return Vec2(c.x, c.y)

    def _fit(self, p, rad):
        """Punto in cui il corpo (cerchio di raggio `rad`) sta fermo senza essere
        spinto via dai muri; None se e' nel muro o se la spinta lo sposta troppo."""
        from types import SimpleNamespace
        from .movement import _keep_off_walls
        if not self.grid.is_walkable_point(p.x, p.y):
            return None
        probe = SimpleNamespace(pos=Vec2(p.x, p.y), radius=rad)
        for _ in range(4):
            _keep_off_walls(probe, self.grid, False)
        q = probe.pos
        if q.dist(p) > 0.3 or not self.grid.is_walkable_point(q.x, q.y):
            return None
        _keep_off_walls(probe, self.grid, False)
        return q if probe.pos.dist(q) < 0.01 else None

    @staticmethod
    def _member_speed(w):
        return config.HOPPIP_SPEED if w.species == "hoppip" else config.CAMP_SPEED

    def camp_members(self, w):
        """Membri vivi dello stesso campo di `w` (lui compreso)."""
        if w.camp_slot < 0 or w.camp_slot >= len(self._camps):
            return [w]
        out = []
        for i in self._camps[w.camp_slot]["ids"]:
            e = self.world.get(i)
            if e is not None and e.alive:
                out.append(e)
        return out or [w]

    def camp_cleared_by(self, victim) -> bool:
        """`victim` era l'ultimo membro vivo del suo campo (vasetto di miele, Mielino)."""
        if getattr(victim, "kind", "") != "camp":
            return True
        return all(e is victim for e in self.camp_members(victim))

    # --- IA dei campi: inseguimento, guinzaglio e ritorno --------------------
    _HOME_EPS = 0.15   # tile: "arrivato alla tana"
    _PASSERBY_REACH = 2.1   # tile: portata di un campo non provocato (mischia + 0,5)

    def camp_ai(self, w, dt):
        """Un campo colpito insegue chi l'ha colpito. Se viene trascinato oltre
        CAMP_LEASH dalla tana, se il bersaglio esce dalla zona del guinzaglio o
        se resta CAMP_RESET_IDLE s senza bersaglio e senza danni, torna alla tana
        invulnerabile e recupera tutta la vita. Non provocato colpisce solo chi
        gli arriva a tiro, senza muoversi (come prima).

        I membri di un campo (Tangela, ragni, Hoppip) combattono insieme: il colpo
        a uno provoca tutti, e il reset di uno riporta a casa tutto il gruppo."""
        m = self.m
        home = w.home
        if home is None:                 # campo senza tana (vecchie partite): fermo
            w.home = home = Vec2(w.pos.x, w.pos.y)
        if w.resetting:
            self._camp_return(w, dt)
            return
        if w.pos.dist(home) > config.CAMP_LEASH:
            self._camp_start_reset(w)    # trascinato (o spinto) troppo lontano
            return
        hit_new = w.last_damaged_at > w.seen_hit_at
        w.seen_hit_at = w.last_damaged_at
        tgt = self._camp_valid(w, m.world.get(w.target_id)) if w.target_id is not None else None
        if tgt is None and w.provoked and w.target_id is not None:
            old = m.world.get(w.target_id)
            if old is not None and getattr(old, "alive", False) and old.team != 2:
                self._camp_start_reset(w)   # il bersaglio e' scappato oltre il guinzaglio
                return
        hit_at, hit_by = self._group_hit(w)
        recent = m.time - hit_at <= config.CAMP_RESET_IDLE
        if tgt is None and recent and hit_by is not None:
            att = m.world.get(hit_by)
            tgt = self._camp_valid(w, att)
            if tgt is not None:
                w.provoked = True
            elif att is not None and getattr(att, "alive", False) and att.team != 2:
                self._camp_start_reset(w)   # colpito da fuori dal guinzaglio
                return
        if tgt is None:
            # Chi e' a tiro (non provocato: colpisce senza inseguire; provocato:
            # il bersaglio e' morto, si passa a un altro nemico vicino).
            tgt = self._camp_valid(w, m._nearest_wild_target(w))
            if (tgt is not None and not w.provoked
                    and w.pos.dist(tgt.pos) > self._PASSERBY_REACH + tgt.radius):
                tgt = None   # da fermo colpisce solo da vicino (Ariados non spara a chi passa)
        if tgt is None:
            w.target_id = None
            # Fuori combattimento: si cura tornando (anche se solo "graffiato"
            # da lontano o da danni nel tempo, senza essere stato provocato).
            if ((w.provoked or w.hp < w.max_hp) and not recent) or w.pos.dist(home) > 0.6:
                self._camp_start_reset(w)
            else:
                w.stop()
            return
        # Comportamento del Pokémon del campo.
        if w.species == "carnivine" and hit_new and self._carnivine_pull(w):
            pass
        elif w.species == "hoppip" and self._hoppip_flee(w, tgt, hit_new, dt):
            return
        w.target_id = tgt.id
        if m._within_attack(w, tgt) or not w.provoked:
            w.stop()
        else:
            m._move_towards(w, tgt.pos, dt, use_astar=True)
        m._face(w, tgt)

    def _group_hit(self, w):
        """Ultimo colpo subito dal gruppo: (istante, id dell'attaccante)."""
        best = w
        for e in self.camp_members(w):
            if e.last_damaged_at > best.last_damaged_at:
                best = e
        return best.last_damaged_at, best.last_attacker_id

    def _camp_valid(self, w, t):
        """Bersaglio inseguibile: vivo, non neutrale, dentro la zona del guinzaglio."""
        from .entities import Minion
        if t is None or not getattr(t, "alive", False) or t.team == 2:
            return None
        if not isinstance(t, (Pokemon, Minion)):
            return None
        reach = w.attack_range + getattr(t, "radius", 0.0)
        if t.pos.dist(w.home) > config.CAMP_LEASH + reach:
            return None
        return t

    def _camp_start_reset(self, w):
        for e in self.camp_members(w):
            e.resetting = True
            e.provoked = False
            e.target_id = None
            e.flee_until = -1.0
            e.speed = self._member_speed(e) * config.CAMP_RETURN_SPEED_MULT
        self._pulls = [pl for pl in self._pulls if pl["src"] not in
                       {e.id for e in self.camp_members(w)}]

    def _camp_return(self, w, dt):
        w.target_id = None
        w.hp = min(w.max_hp, w.hp + w.max_hp * config.CAMP_RESET_REGEN * dt)
        home = w.home
        if w.pos.dist(home) <= self._HOME_EPS:
            w.pos = Vec2(home.x, home.y)
            w.stop()
            w.hp = w.max_hp
            w.resetting = False
            w.speed = self._member_speed(w)
            w.last_attacker_id = None
            w.seen_hit_at = w.last_damaged_at
            return
        self.m._move_towards(w, home, dt, use_astar=True)
        w.facing = direction_index(home.x - w.pos.x, home.y - w.pos.y)

    # --- Carnivine: liana che attira chi colpisce da lontano --------------------
    def _carnivine_pull(self, w) -> bool:
        m = self.m
        att = m.world.get(w.last_attacker_id) if w.last_attacker_id is not None else None
        if (m.time < w.skill_ready_at or not isinstance(att, Pokemon) or not att.alive
                or self._camp_valid(w, att) is None
                or att.pos.dist(w.pos) < config.CARNIVINE_PULL_MIN):
            return False
        w.skill_ready_at = m.time + config.CARNIVINE_PULL_CD
        m.fx_events.append({"kind": "projectile", "a": (w.pos.x, w.pos.y),
                            "b": (att.pos.x, att.pos.y), "mtype": "Grass"})
        if m._cc_immune(att) or m._unmovable(att):
            return True                   # liana lanciata ma senza effetto
        stop = w.radius + att.radius + 0.3
        dur = max(0.0, att.pos.dist(w.pos) - stop) / config.CARNIVINE_PULL_SPEED
        m._apply_stun(att, dur + 0.25)
        self._pulls.append({"id": att.id, "src": w.id, "stop": stop, "end": m.time + dur + 0.3})
        return True

    def _update_pulls(self, dt):
        m = self.m
        left = []
        for pl in self._pulls:
            e, src = m.world.get(pl["id"]), m.world.get(pl["src"])
            if (e is None or src is None or not e.alive or not src.alive
                    or m.time > pl["end"]):
                continue
            to = src.pos - e.pos
            d = to.length() - pl["stop"]
            if d <= 0.02:
                continue
            step = min(d, config.CARNIVINE_PULL_SPEED * dt)
            a = Vec2(e.pos.x, e.pos.y)
            dest = m._clamp_to_wall(a, a + to * (step / to.length()))
            if dest.dist(a) < 1e-4:
                continue                   # bloccato da un muro
            e.pos = dest
            e.stop()
            if isinstance(e, Pokemon):
                e.aa_active = False
                e.recalling = False
            left.append(pl)
        self._pulls = left

    # --- Hoppip: scappano quando vengono colpiti -------------------------------
    def _hoppip_flee(self, w, tgt, hit_new, dt) -> bool:
        m = self.m
        if hit_new and m.time >= w.skill_ready_at:
            w.flee_until = m.time + config.HOPPIP_FLEE
            w.skill_ready_at = m.time + config.HOPPIP_FLEE_CD
        if m.time >= w.flee_until:
            return False
        w.provoked = True
        w.target_id = None                # in fuga non attacca
        away = w.pos - tgt.pos
        if away.length() < 1e-6:
            away = w.pos - w.home if w.pos.dist(w.home) > 1e-6 else Vec2(1.0, 0.0)
        dest = w.pos + away.normalized() * 3.0
        r = config.CAMP_LEASH - 1.0       # resta dentro il guinzaglio
        off = dest - w.home
        if off.length() > r:
            dest = w.home + off.normalized() * r
        m._move_towards(w, dest, dt, use_astar=True)
        w.facing = direction_index(dest.x - w.pos.x, dest.y - w.pos.y)
        return True

    def on_camp_attack(self, attacker, target) -> None:
        """Dopo un attacco base di un campo: le ragnatele dei ragni rallentano."""
        web = config.SPIDER_WEB_SLOW.get(attacker.species)
        if web is not None and isinstance(target, Pokemon) and target.alive:
            self.m._apply_slow(target, web[0], web[1])

    # --- buff dei campi grandi (Slowbro, Magmortar) ---------------------------
    # Li prende chi da' l'ultimo colpo al campo (anche con lo Smite). Chi uccide
    # il portatore li ruba per il tempo che resta; morendo in altro modo si perdono.
    def _grant_camp_buff(self, p, species, duration):
        field = CAMP_BUFFS[species][0]
        setattr(p, field, max(getattr(p, field), self.m.time + duration))
        self.m.fx_events.append({"kind": "buff", "c": (p.pos.x, p.pos.y), "radius": 1.0,
                                 "mtype": CAMP_BUFFS[species][1]})

    def on_pokemon_death(self, victim, killer) -> None:
        """Il portatore muore: i buff passano a chi l'ha ucciso, se e' un campione nemico."""
        now = self.m.time
        thief = (killer if isinstance(killer, Pokemon) and killer.alive
                 and killer.team != victim.team else None)
        for species, (field, _t) in CAMP_BUFFS.items():
            left = getattr(victim, field) - now
            setattr(victim, field, -1.0)
            if left > 0.0 and thief is not None:
                self._grant_camp_buff(thief, species, left)
        victim.magma_burn_until = -1.0

    def buff_haste(self, p) -> float:
        """Velocita' di ricarica in piu' dal buff di Slowbro."""
        return config.SLOWBRO_BUFF_HASTE if p.slowbro_buff_until > self.m.time else 0.0

    def buff_on_aa(self, attacker, target) -> None:
        """Attacco base a segno di chi ha il buff di Magmortar: brucia il campione colpito."""
        if (isinstance(attacker, Pokemon) and attacker.magmortar_buff_until > self.m.time
                and isinstance(target, Pokemon) and target.alive
                and target.team != attacker.team):
            target.magma_burn_until = self.m.time + config.MAGMA_BURN_DUR
            target.magma_burn_src = attacker.id

    def _update_burns(self, dt):
        now = self.m.time
        for p in self.world.pokemons():
            if p.magma_burn_until <= now or not p.alive or p.magma_burn_src is None:
                continue
            src = self.world.get(p.magma_burn_src)
            if src is None:
                continue
            dps = config.MAGMA_BURN_BASE + config.MAGMA_BURN_PER_LEVEL * getattr(src, "level", 1)
            self.m._deal_damage(src, p, dps * dt)

    def _spawn_meteo(self):
        w = self._pending_weather
        leg = self.world.spawn_wild(self.low, "meteo", config.LEGENDARY_HP,
                                    config.LEGENDARY_DMG, 3.0, 1.1, config.LEGENDARY_XP,
                                    config.LEGENDARY_GOLD, radius=1.1, weather=w,
                                    color=(220, 180, 80))
        self._meteo = leg.id
        self.m.announce(f"{LEGENDARY_BY_WEATHER[w]} è comparso nella tana bassa! "
                        f"Meteo: {WEATHER_NAMES[w].split(' (')[0]}")
        self.set_weather(w)   # il meteo arriva col leggendario, non alla sua morte

    def _spawn_arceus(self):
        plate = random.choice(config.ARCEUS_PLATES)
        a = self.world.spawn_wild(self.high, "arceus", config.ARCEUS_HP, config.ARCEUS_DMG,
                                  3.5, 1.2, config.ARCEUS_XP, config.ARCEUS_GOLD,
                                  radius=1.3, plate=plate, color=(230, 220, 240))
        self._arceus = a.id
        self.m.announce(f"Arceus ({PLATE_NAMES[plate]}) è comparso nella tana alta!")

    def _team_gold(self, team):
        """Oro di squadra di un leggendario (raddoppiato dalla taglia di recupero)."""
        gold = config.LEGENDARY_TEAM_GOLD * self.m._comeback_mult(team)
        for p in self.world.pokemons():
            if p.team == team:
                p.gold += gold
                self.m._track_gold(p, gold, "wild")

    # --- morte dei neutrali --------------------------------------------------
    def on_wild_death(self, victim, killer, remote=None):
        """`remote`: Dondozo, se ha pulito Tatsugiri: prende l'esperienza anche da lontano."""
        # Ricompensa: oro all'ultimo colpo, XP alla squadra del killer vicina.
        if isinstance(killer, Pokemon):
            # Oro al last-hit SOLO per i campi (e gli Unown): +2% per livello
            # medio dei giocatori, raddoppiato dalla taglia di recupero se la
            # squadra è indietro. I leggendari danno oro di squadra (sotto).
            if self.camp_cleared_by(victim):        # una volta per campo, non per membro
                self.m._item_on_wild_kill(killer)   # Mielino: cura il 6% degli HP max
            if victim.kind in ("camp", "unown"):
                killer.stat_cs += 1
                gold = victim.reward_gold
                gold *= 1.0 + config.CAMP_GOLD_PER_LEVEL * self.m._avg_player_level()
                gold *= self.m._comeback_mult(killer.team)
                killer.gold += gold
                self.m.fx_events.append({"kind": "gold", "who": killer.id,   # cosmetico: "+oro"
                                         "c": (victim.pos.x, victim.pos.y), "g": round(gold)})
                self.m._track_gold(killer, gold, "wild")   # Sole e Luna (Sneasel)
            # I campi danno +3% XP per ogni livello medio dei giocatori; chi e' 2+
            # livelli sotto la media prende il bonus recupero (+15%).
            lvl_mult = (1.0 + 0.03 * self.m._avg_player_level()
                        if victim.kind == "camp" else 1.0)
            for p in self.world.pokemons():
                if (p.alive and p.team == killer.team
                        and (p is remote or p.pos.dist(victim.pos) <= 10.0)):
                    amt = victim.reward_xp * lvl_mult
                    if victim.kind == "camp":
                        amt *= self.m._recovery_mult(p)
                    if p.passive_id == "muta" and p.stage == 0:
                        amt *= MUTA_LARVA_XP_MULT   # Muta: Nincada cresce in giungla
                    self.m._gain_xp(p, amt)

        self.m._on_custodian_death(victim, killer)   # Lettere, Chiave Regi
        if victim.kind == "meteo":
            self._meteo = None
            self._next_meteo = self.m.time + config.WEATHER_RESPAWN
            # Prossimo leggendario: meteo DIVERSO da quello in corso.
            self._pending_weather = random.choice([w for w in WEATHERS if w != victim.weather])
            if isinstance(killer, Pokemon):
                self._team_gold(killer.team)
                self.m.grant_seal(killer.team, victim.weather)   # bonus permanente
        elif victim.kind == "regigigas":
            if isinstance(killer, Pokemon):
                self._team_gold(killer.team)
        elif victim.kind == "arceus":
            self._arceus = None
            self._next_arceus = self.m.time + config.ARCEUS_RESPAWN
            if isinstance(killer, Pokemon):
                self._team_gold(killer.team)
                for p in self.world.pokemons():
                    if p.team == killer.team and p.alive:
                        p.judgment_until = self.m.time + config.JUDGMENT_DURATION
                        p.judgment_plate = victim.plate
                self.m.announce(f"Giudizio ({PLATE_NAMES[victim.plate]}) alla squadra "
                                f"{TEAM_NAMES[killer.team]}!", killer.team)
        elif victim.kind == "camp":
            for camp in self._camps:
                if victim.id in camp["ids"]:
                    camp["ids"].remove(victim.id)
                    if not camp["ids"]:   # ricompare quando li hai sconfitti tutti
                        camp["next"] = self.m.time + config.CAMP_RESPAWN
            if isinstance(killer, Pokemon) and victim.species in CAMP_BUFFS:
                self._grant_camp_buff(killer, victim.species, config.CAMP_BUFF_DURATION)
