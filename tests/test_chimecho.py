"""Linea Chingling > Chimecho (engine/chimecho.py) e animazioni sostitutive del
loader degli sprite (game/sprites/spritesheet.py)."""
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from engine import evolution, skills
from engine.chimecho import MEGA_DEX, STONE_CD, STONE_WINDOW, mega_data
from engine.content import load_map, load_pokemon_def
from engine.match import Match
from engine.moves import Move
from engine.stats import CUMULATIVE_XP
from engine.vec import Vec2
from engine.world import World

DT = 1 / 30
CHING = load_pokemon_def(os.path.join(ROOT, "data", "pokemon", "chingling.json"))
FOE = load_pokemon_def(os.path.join(ROOT, "tests", "fixtures", "dummy_foe.json"))


def spawn(world, d, pos, team):
    p = world.spawn_pokemon(pos=pos, team=team, dex=d.dex, name=d.name, color=d.color,
                            speed=d.base_speed, is_bot=False, types=d.types,
                            base_stats=d.base_stats, moves=d.moves, evolutions=d.evolutions,
                            role=d.role, passive=d.passive, attack_range=d.attack_range,
                            attack_cooldown=d.attack_cooldown, attack_fx=d.attack_fx)
    p.radius = d.radius
    p.spawn_pos = Vec2(pos.x, pos.y)
    p.order = "idle"
    return p


class TestChimechoLine(unittest.TestCase):
    def setUp(self):
        random.seed(5)
        m = load_map(os.path.join(ROOT, "data", "maps", "map_3v3.json"))
        for y in range(30, 60):
            for x in range(10, 60):
                m.grid.tiles[y][x] = 0
        self.grid = m.grid
        self.world = World(m.grid)
        self.match = Match(self.world, m)
        self.match._wave_timer = 1e9
        self.match.time = 100.0
        self.match.jungle.weather = "clear"
        self.u = spawn(self.world, CHING, Vec2(20.5, 47.5), 0)
        self.ally = spawn(self.world, FOE, Vec2(22.5, 47.5), 0)
        self.e = spawn(self.world, FOE, Vec2(25.0, 47.5), 1)
        self.e.max_hp = self.e.hp = 50000.0
        self.match._update_regen = lambda dt: None
        self.match.vision.is_enemy_visible = lambda team, uid: True
        self.u.gold = 99999
        self.rank_all()

    # --- aiuti -----------------------------------------------------------------
    def level(self, lv):
        self.match._gain_xp(self.u, CUMULATIVE_XP[lv] - self.u.xp + 1.0)
        self.match._update_evolution(0)
        self.rank_all()

    def choose(self, slot, idx):
        evolution.apply_choice(self.u, slot, idx)
        self.rank_all()

    def rank_all(self):
        for _ in range(20):
            for s in ("R", "Q", "W", "E"):
                if skills.can_rank_up(self.u, s):
                    skills.rank_up(self.u, s)

    def cast(self, slot, x, y, who=None):
        p = who or self.u
        ms = p.moveset[slot]
        ms.cooldown_remaining = 0.0
        ms.rank = max(1, ms.rank)
        self.match._combat_hash.rebuild(self.world.combatants())
        self.match._cast(p, slot, x, y)

    def tick(self, sec):
        for _ in range(int(round(sec / DT))):
            self.match.time += DT
            self.match._combat_hash.rebuild(self.world.combatants())
            self.match._update_chime(DT)
            self.match._update_evolution(0)

    def to_chimecho_8(self, q=None, w=None, e=None):
        self.level(7)
        for s, i in (("Q", q), ("W", w), ("E", e)):
            self.choose(s, 0 if i is None else i)
        self.level(8)   # la R (Desiderio Curativo) si applica da sola

    def mega(self):
        """Chimechite premuta, poi R: Megaevoluzione."""
        if "chimechite" not in self.u.items:
            self.match.shop_buy(self.u, "chimechite")
        self.u.item_cd.pop("chimechite", None)
        self.assertTrue(self.match.use_item(self.u, self.u.items.index("chimechite")))
        self.cast("R", self.u.pos.x, self.u.pos.y)

    def foe_move(self, mtype):
        return Move(slot="Q", max_rank=4, d={
            "id": "t_" + mtype, "name": "Prova", "type": mtype, "category": "special",
            "shape": "projectile", "power": [100, 100, 100, 100], "ratio": 0.5,
            "cooldown": [1], "range": 5})

    # --- evoluzione e scelte -----------------------------------------------------
    def test_evolution_at_8_and_upgrades_5_6_7(self):
        self.assertEqual(self.u.name, "Chingling")
        self.assertEqual(self.u.passive_id, "levitazione")
        for lv, slots in ((5, ["Q"]), (6, ["Q", "W"]), (7, ["E", "Q", "W"])):
            self.level(lv)
            self.assertEqual(sorted(self.u.pending_choices), slots)
            self.assertEqual(self.u.name, "Chingling")
        self.level(8)
        self.assertEqual(self.u.name, "Chimecho")
        self.assertEqual(self.u.passive_id, "eco")
        self.assertEqual(self.u.types, ["Psychic"])
        # Ultimate unica, applicata senza scelta.
        self.assertEqual([m.name for m in self.u.moveset["R"].upgrades], ["Desiderio Curativo"])
        self.assertEqual(self.u.moveset["R"].chosen.name, "Desiderio Curativo")
        self.assertNotIn("R", self.u.pending_choices)

    # --- passive -----------------------------------------------------------------
    def test_levitation_no_ground_immunity(self):
        hp = self.u.hp
        self.match._hit(self.e, self.foe_move("Ground"), 1, self.u)
        self.assertLess(self.u.hp, hp)   # le mosse Terra lo colpiscono

    def test_levitation_puddles(self):
        from engine.grid import TILE_PUDDLE
        x, y = int(self.u.pos.x), int(self.u.pos.y)
        self.grid.tiles[y][x] = TILE_PUDDLE
        self.assertEqual(self.match.jungle.terrain_speed_mult(self.u), 1.0)
        self.grid.tiles[y][int(self.ally.pos.x)] = TILE_PUDDLE
        self.ally.types = ["Normal"]   # (Squirtle e' Acqua: le pozze non lo rallentano)
        self.assertLess(self.match.jungle.terrain_speed_mult(self.ally), 1.0)
        # Le altre zone a terra (Punte di Delibird) lo colpiscono come tutti.
        mv = self.foe_move("Ice")
        self.match.deli_spikes.append({"c": Vec2(self.u.pos.x, self.u.pos.y), "r": 0.6,
                                       "end": self.match.time + 10.0, "team": 1,
                                       "caster_id": self.e.id, "mv": mv, "rank": 1})
        hp = self.u.hp
        self.match._combat_hash.rebuild(self.world.combatants())
        self.match._update_spikes()
        self.assertLess(self.u.hp, hp)

    def test_eco_bonus_once(self):
        self.to_chimecho_8()
        self.ally.hp = self.ally.max_hp * 0.5
        self.cast("Q", 30.0, 47.5)   # l'onda attraversa l'alleato: Eco
        self.assertGreater(self.ally.chime_echo_until, self.match.time)
        mv = self.foe_move("Water")
        self.assertAlmostEqual(self.match._chime_move_mult(self.ally, self.e, mv), 1.15)
        self.match.time += 0.1   # mossa successiva: niente bonus
        self.assertEqual(self.match._chime_move_mult(self.ally, self.e, mv), 1.0)

    def test_chingling_has_no_eco(self):
        self.cast("Q", 30.0, 47.5)
        self.assertLess(self.ally.chime_echo_until, self.match.time)

    # --- Q -------------------------------------------------------------------------
    def test_echoed_voice_damage_heal_and_stacks(self):
        self.ally.hp = self.ally.max_hp * 0.5
        hp_e, hp_a = self.e.hp, self.ally.hp
        self.cast("Q", 30.0, 47.5)
        d1, h1 = hp_e - self.e.hp, self.ally.hp - hp_a
        self.assertGreater(d1, 0.0)
        self.assertGreater(h1, 0.0)
        for k in range(1, 5):   # +25% a uso, massimo 3 volte
            self.match.time += 1.0
            hp_e = self.e.hp
            self.cast("Q", 30.0, 47.5)
            self.assertEqual(self.u.chime_q_stacks, min(3, k))
        self.assertAlmostEqual((hp_e - self.e.hp) / d1, 1.75, delta=0.02)
        self.match.time += 5.0   # oltre 4 s: si riparte
        self.cast("Q", 30.0, 47.5)
        self.assertEqual(self.u.chime_q_stacks, 0)

    def test_extrasensory_stuns_first(self):
        self.to_chimecho_8(q=0)
        far = spawn(self.world, FOE, Vec2(27.0, 47.5), 1)
        self.cast("Q", 30.0, 47.5)
        self.assertGreater(self.e.stun_until, self.match.time)
        self.assertLessEqual(far.stun_until, self.match.time)
        self.assertEqual(self.u.moveset["Q"].chosen.type, "Psychic")

    def test_heal_bell_removes_one_status(self):
        self.to_chimecho_8(q=1)
        t = self.match.time
        self.ally.stun_until = t + 3.0
        self.ally.slow_until = t + 3.0
        self.cast("Q", 30.0, 47.5)
        self.assertLessEqual(self.ally.stun_until, t)
        self.assertGreater(self.ally.slow_until, t)

    # --- W -------------------------------------------------------------------------
    def test_safeguard_shield_and_status_immunity(self):
        self.cast("W", self.ally.pos.x, self.ally.pos.y)
        self.assertGreater(self.ally.shield, 0.0)
        self.assertLessEqual(self.u.shield_until, self.match.time)   # solo il bersaglio
        self.match._apply_stun(self.ally, 1.0)
        self.match._apply_poison(self.ally, self.e, 10.0, 3.0)
        self.assertLessEqual(self.ally.stun_until, self.match.time)
        self.assertLessEqual(self.ally.poison_until, self.match.time)
        self.cast("W", 0.0, 0.0)   # nessun alleato vicino al mirino: su di sé
        self.assertGreater(self.u.shield, 0.0)

    def test_chorus_and_resonance(self):
        self.to_chimecho_8(w=0)
        self.cast("W", self.u.pos.x, self.u.pos.y)   # su di sé: l'alleato a 2 tile anche
        self.assertGreater(self.ally.shield, 0.0)
        self.u.moveset["W"].chosen = self.u.moveset["W"].upgrades[1]
        base = self.match._eff_attack_speed(self.ally)
        self.cast("W", self.ally.pos.x, self.ally.pos.y)
        self.assertGreater(self.match._eff_attack_speed(self.ally), base * 1.2)

    def test_shield_scales_with_sp_attack(self):
        self.cast("W", self.ally.pos.x, self.ally.pos.y)
        s0 = self.ally.shield
        self.ally.shield = 0.0
        self.u.ap += 100.0
        self.cast("W", self.ally.pos.x, self.ally.pos.y)
        self.assertGreater(self.ally.shield, s0 + 20.0)

    # --- E -------------------------------------------------------------------------
    def test_sound_wind_dash_to_ally(self):
        self.ally.pos = Vec2(26.0, 44.0)
        self.cast("E", 26.0, 44.0)
        self.assertLess(self.u.pos.dist(self.ally.pos), 1.2)
        self.assertGreater(self.u.speed_until, self.match.time)
        self.assertGreater(self.ally.speed_until, self.match.time)
        # Base: verso un nemico non parte (ricarica non spesa).
        self.ally.pos = Vec2(10.0, 10.0)
        self.u.pos = Vec2(20.5, 47.5)
        self.u.moveset["E"].cooldown_remaining = 0.0
        self.match._combat_hash.rebuild(self.world.combatants())
        self.match._cast(self.u, "E", self.e.pos.x, self.e.pos.y)
        self.assertEqual(self.u.moveset["E"].cooldown_remaining, 0.0)

    def test_wrap_binds_enemy(self):
        self.to_chimecho_8(e=0)
        self.cast("E", self.e.pos.x, self.e.pos.y)
        self.assertGreater(self.e.root_until, self.match.time + 1.3)
        self.assertLess(self.u.pos.dist(self.e.pos), 1.3)

    def test_yawn_sleeps_unless_damaged(self):
        self.to_chimecho_8(e=1)
        self.cast("E", self.e.pos.x, self.e.pos.y)
        self.tick(1.0)
        self.assertLessEqual(self.e.sleep_until, self.match.time)
        self.tick(0.6)
        self.assertGreater(self.e.sleep_until, self.match.time)
        # Con un danno prima della fine dell'attesa: niente sonno.
        self.e.sleep_until = -1.0
        self.cast("E", self.e.pos.x, self.e.pos.y)
        self.tick(0.5)
        self.match._deal_damage(self.ally, self.e, 10.0)
        self.tick(1.5)
        self.assertLessEqual(self.e.sleep_until, self.match.time)

    # --- R -------------------------------------------------------------------------
    def test_mega_evolution(self):
        self.to_chimecho_8()
        self.u.hp = self.u.max_hp * 0.5
        st = self.u.stats.sp_attack
        self.mega()
        self.assertEqual(self.u.name, "Mega Chimecho")
        self.assertEqual(self.u.dex, MEGA_DEX)
        self.assertEqual(self.u.types, ["Psychic", "Steel"])
        self.assertAlmostEqual(self.u.hp / self.u.max_hp, 0.5, delta=0.01)
        self.assertGreater(self.u.stats.sp_attack, st)
        self.assertEqual(mega_data()["base_stats"]["sp_attack"], 135)
        # Ricariche -60%, Echeggiavoce ripetuta dopo 0,5 s.
        q = self.u.moveset["Q"]
        self.cast("Q", 30.0, 47.5)
        self.assertAlmostEqual(q.cooldown_remaining, q.chosen.cooldown_at(q.rank) * 0.4,
                               delta=0.3)
        hp = self.e.hp
        self.tick(0.6)
        self.assertLess(self.e.hp, hp)
        # Alla fine torna Chimecho.
        self.tick(8.0)
        self.assertEqual(self.u.name, "Chimecho")
        self.assertEqual(self.u.dex, 358)

    def test_mega_shields_bigger(self):
        self.to_chimecho_8()
        self.cast("W", self.ally.pos.x, self.ally.pos.y)
        s0 = self.ally.shield
        self.ally.shield = 0.0
        self.mega()
        self.cast("W", self.ally.pos.x, self.ally.pos.y)
        self.assertGreater(self.ally.shield, s0 * 1.4)

    def test_mega_death_reverts(self):
        self.to_chimecho_8()
        self.mega()
        self.match._on_death(self.u, self.e)
        self.assertEqual(self.u.dex, 358)
        self.assertEqual(self.u.name, "Chimecho")

    def test_healing_wish(self):
        self.to_chimecho_8()
        self.ally.hp = 10.0
        self.ally.stun_until = self.match.time + 5.0
        hp = self.u.hp
        self.cast("R", self.ally.pos.x, self.ally.pos.y)
        self.assertEqual(self.ally.hp, self.ally.max_hp)
        self.assertLessEqual(self.ally.stun_until, self.match.time)
        self.assertAlmostEqual(self.u.hp, hp * 0.5, delta=1.0)

    def test_healing_wish_needs_ally(self):
        self.to_chimecho_8()
        self.ally.pos = Vec2(45.0, 47.5)
        self.u.moveset["R"].cooldown_remaining = 0.0
        self.match._combat_hash.rebuild(self.world.combatants())
        self.match._cast(self.u, "R", self.ally.pos.x, self.ally.pos.y)
        self.assertEqual(self.u.moveset["R"].cooldown_remaining, 0.0)

    # --- Chimechite --------------------------------------------------------------
    def test_fuse_follows_the_stone_window(self):
        """Il bordo-miccia della R segue i 10 s; i suoi dati arrivano anche online."""
        from game.chime_fx import mega_window
        from net.visual import _unit_state
        self.assertEqual(mega_window(self.u, self.match.time), 0.0)
        self.u.chime_armed = True
        self.u.chime_stone_until = self.match.time + 10.0
        self.assertAlmostEqual(mega_window(self.u, self.match.time), 1.0)
        self.assertAlmostEqual(mega_window(self.u, self.match.time + 7.5), 0.25)
        self.assertEqual(mega_window(self.u, self.match.time + 11), 0.0)
        state = _unit_state(self.u, self.match.time)
        self.assertTrue(state["chime_armed"])
        self.assertIn("chime_stone_until", state)
        self.u.chime_armed = False
        self.assertEqual(mega_window(self.u, self.match.time), 0.0)

    def test_stone_press_opens_mega_window(self):
        self.to_chimecho_8()
        self.match.shop_buy(self.u, "chimechite")
        slot = self.u.items.index("chimechite")
        self.assertTrue(self.match.use_item(self.u, slot))   # una pressione
        self.assertTrue(self.u.chime_armed)
        self.assertGreater(self.u.item_cd["chimechite"], self.match.time + STONE_CD - 1.0)
        self.assertFalse(self.match.use_item(self.u, slot))  # ricarica di 90 s
        self.tick(STONE_WINDOW - 1.0)
        self.assertTrue(self.u.chime_armed)                  # ancora nella finestra
        r = self.u.moveset["R"]
        self.ally.hp = 10.0
        self.cast("R", self.ally.pos.x, self.ally.pos.y)
        self.assertEqual(self.u.name, "Mega Chimecho")   # Mega al posto del Desiderio
        self.assertEqual(self.ally.hp, 10.0)
        self.assertFalse(self.u.chime_armed)
        self.assertGreater(r.cooldown_remaining, 50.0)   # stessa ricarica della R

    def test_stone_window_expires(self):
        self.to_chimecho_8()
        self.match.shop_buy(self.u, "chimechite")
        self.assertTrue(self.match.use_item(self.u, self.u.items.index("chimechite")))
        self.tick(STONE_WINDOW + 0.1)
        self.assertFalse(self.u.chime_armed)   # occasione persa
        self.ally.hp = 10.0
        self.cast("R", self.ally.pos.x, self.ally.pos.y)
        self.assertEqual(self.u.name, "Chimecho")   # torna il Desiderio Curativo
        self.assertEqual(self.ally.hp, self.ally.max_hp)

    def test_bot_uses_stone_then_mega(self):
        self.to_chimecho_8()
        self.match.shop_buy(self.u, "chimechite")
        self.u.moveset["R"].cooldown_remaining = 0.0
        self.assertTrue(self.match._bot_chime_cast(self.u, self.e))
        self.assertTrue(self.u.chime_armed)
        self.assertTrue(self.match._bot_chime_cast(self.u, self.e))
        self.assertEqual(self.u.pending_cast[0], "R")

    def test_stone_rules(self):
        self.match.shop_buy(self.u, "chimechite")
        import json
        with open(os.path.join(ROOT, "data", "items.json"), encoding="utf-8") as f:
            it = next(i for k in ("base", "intermediate", "completed")
                      for i in json.load(f).get(k, []) if i["id"] == "chimechite")
        self.assertEqual((it["price"], it["stats"]), (200, {}))
        slot = self.u.items.index("chimechite")
        self.assertFalse(self.match.use_item(self.u, slot))   # Chingling: no
        self.level(7)
        self.assertFalse(self.match.use_item(self.u, slot))   # senza R sbloccata: no


class TestAnimFallback(unittest.TestCase):
    """Animazioni sostitutive del loader (servono pygame e una finestra minima)."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        import pygame
        pygame.display.init()
        pygame.display.set_mode((8, 8))

    def test_mega_folder_fallbacks(self):
        from game.sprites import spritesheet as ss
        a = ss.load_pokemon_animations("assets/pokemon/0358/Mega")
        self.assertIsNotNone(a)
        self.assertTrue(a.levitate)
        self.assertEqual(a.get("Walk").fx, "bob")
        self.assertIs(a.get("Attack").frames, a.get("Rotate").frames)
        self.assertEqual(a.get("Hurt").fx, "hurt")
        self.assertEqual(a.get("Faint").fx, "faint")
        self.assertTrue(any("0358/Mega: manca Walk" in m for m in ss.FALLBACK_LOG))
        self.assertEqual(ss.sprite_dir_for_dex(MEGA_DEX), "assets/pokemon/0358/Mega")

    def test_non_levitating_walk_hops(self):
        from game.sprites import spritesheet as ss
        a = ss.load_pokemon_animations("assets/pokemon/0358/Mega", levitate=False)
        self.assertEqual(a.get("Walk").fx, "hop")

    def test_fx_offsets(self):
        from game.sprites.animator import SpriteAnimator
        from game.sprites import spritesheet as ss
        a = ss.load_pokemon_animations("assets/pokemon/0358/Mega")
        an = SpriteAnimator(a)
        an._st = 0.25   # dondolio: +2 px a un quarto di ciclo
        self.assertEqual(an.fx_mods(a.get("Walk"))[1], 2)
        an._st = 0.3
        dx, dy, _, _, al = an.fx_mods(a.get("Faint"))
        self.assertEqual(dy, 3)
        self.assertAlmostEqual(al, 0.5)
        an._st = 0.05
        self.assertEqual(abs(an.fx_mods(a.get("Hurt"))[0]), 2)

    def test_single_direction_flipped_left(self):
        import pygame
        from game.sprites.spritesheet import _cut_frames
        sheet = pygame.Surface((4, 2), pygame.SRCALPHA)
        sheet.fill((0, 0, 0, 0))
        sheet.set_at((0, 0), (255, 0, 0, 255))   # pixel a sinistra nel fotogramma 2x2
        fr = _cut_frames(sheet, 2, 2, 2)
        self.assertEqual(len(fr), 8)
        self.assertEqual(fr[2][0].get_at((0, 0)).r, 255)   # Destra: come nel foglio
        self.assertEqual(fr[6][0].get_at((1, 0)).r, 255)   # Sinistra: ribaltato

    def test_death_mega_uses_chimecho_faint(self):
        from game.sprites.animator import SpriteAnimator, make_death_animator
        from game.sprites import spritesheet as ss
        cache = {}

        def load(d):
            if d not in cache:
                cache[d] = ss.load_pokemon_animations(d)
            return cache[d]
        mega = SpriteAnimator(load("assets/pokemon/0358/Mega"))
        death = make_death_animator(mega, 0, load)
        self.assertEqual(death.anim_set.key, "0358")
        self.assertEqual(death.state, "Faint")


if __name__ == "__main__":
    unittest.main()
