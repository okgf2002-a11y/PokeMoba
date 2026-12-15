import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from engine import evolution, skills
from engine.content import load_map, load_pokemon_def
from engine.grid import TILE_RIVER
from engine.match import Match
from engine.stats import CUMULATIVE_XP
from engine.vec import Vec2
from engine.world import World

DT = 1 / 30
PICHU = load_pokemon_def(os.path.join(ROOT, "data", "pokemon", "pichu.json"))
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


class TestPichuLine(unittest.TestCase):
    def setUp(self):
        random.seed(3)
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
        self.u = spawn(self.world, PICHU, Vec2(20.5, 47.5), 0)
        self.e = spawn(self.world, FOE, Vec2(24.0, 47.5), 1)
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
            self.match._update_pika(DT)
            self.match._update_evolution(0)

    def to_pikachu_8(self, styles=0):
        self.level(7)
        for s in ("Q", "W", "E"):
            self.choose(s, 0)
        self.level(8)
        self.choose("R", styles)

    def evolve_with_stone(self, river=False):
        if river:
            x, y = int(self.u.pos.x), int(self.u.pos.y)
            self.grid.tiles[y][x] = TILE_RIVER
        self.match.shop_buy(self.u, "thunder_stone")
        self.assertTrue(self.match.use_item(self.u, self.u.items.index("thunder_stone")))
        self.tick(1.6)

    # --- evoluzioni e scelte --------------------------------------------------------
    def test_level4_pikachu_upgrades_at_5_6_7(self):
        self.assertEqual(self.u.name, "Pichu")
        self.level(4)
        self.assertEqual(self.u.name, "Pikachu")
        self.assertEqual(sorted(self.u.pending_choices), [])
        # Potenziamenti come per tutti: Q al 5, W al 6, E al 7.
        for lv, slots in ((5, ["Q"]), (6, ["Q", "W"]), (7, ["E", "Q", "W"])):
            self.level(lv)
            self.assertEqual(sorted(self.u.pending_choices), slots)

    def test_pichu_at_8_stops_at_pikachu(self):
        self.level(8)
        self.assertEqual(self.u.name, "Pikachu")
        self.assertIn("R", self.u.pending_choices)
        self.assertEqual([m.name for m in self.u.moveset["R"].upgrades],
                         ["Locomovolt", "Diecimilavolt"])

    def test_stone_raichu_keeps_style_rank_cooldown(self):
        self.to_pikachu_8(styles=1)
        r = self.u.moveset["R"]
        r.cooldown_remaining = 33.0
        self.evolve_with_stone()
        self.assertEqual(self.u.name, "Raichu")
        self.assertNotIn("thunder_stone", self.u.items)
        r = self.u.moveset["R"]
        self.assertEqual(r.chosen.name, "Megavolt")
        self.assertGreaterEqual(r.rank, 1)
        self.assertTrue(r.unlocked)
        self.assertGreater(r.cooldown_remaining, 30.0)
        self.assertNotIn("R", self.u.pending_choices)

    def test_stone_in_river_alola(self):
        self.to_pikachu_8(styles=0)
        self.evolve_with_stone(river=True)
        self.assertEqual(self.u.name, "Raichu di Alola")
        self.assertEqual(self.u.types, ["Electric", "Psychic"])
        self.assertEqual(self.u.moveset["R"].chosen.name, "Cavalcaonda")

    def test_stone_rules(self):
        self.level(4)
        self.match.shop_buy(self.u, "thunder_stone")
        self.assertFalse(self.match.use_item(self.u, self.u.items.index("thunder_stone")))  # liv.4
        self.level(8)
        self.match.shop_buy(self.u, "everstone")
        self.assertFalse(self.match.use_item(self.u, self.u.items.index("thunder_stone")))

    def test_stone_interrupted_by_cc(self):
        self.to_pikachu_8()
        self.match.shop_buy(self.u, "thunder_stone")
        self.match.use_item(self.u, self.u.items.index("thunder_stone"))
        self.tick(0.5)
        self.match._apply_stun(self.u, 0.5)
        self.tick(1.5)
        self.assertEqual(self.u.name, "Pikachu")
        self.assertIn("thunder_stone", self.u.items)

    def test_eviolite_works_on_pikachu(self):
        self.to_pikachu_8()
        self.match.shop_buy(self.u, "eviolite")
        self.assertGreater(self.u.evio_mult, 1.0)

    def test_light_ball_only_pikachu(self):
        self.to_pikachu_8()
        self.match.shop_buy(self.u, "light_ball")
        self.assertTrue(self.u.pika_ball)
        self.assertAlmostEqual(self.match._pika_spa_mult(self.u), 1.5)
        self.evolve_with_stone()
        self.assertFalse(self.u.pika_ball)

    # --- passive ---------------------------------------------------------------------
    def test_cheeks_boost_and_consume(self):
        self.level(4)
        hp0 = self.e.hp
        self.cast("Q", self.e.pos.x, self.e.pos.y)
        self.tick(0.5)
        plain = hp0 - self.e.hp
        self.assertGreater(plain, 0)
        self.assertAlmostEqual(self.u.pika_cheeks, 10.0)
        self.u.pika_cheeks = 100.0
        hp1 = self.e.hp
        self.cast("Q", self.e.pos.x, self.e.pos.y)
        self.tick(0.5)
        self.assertAlmostEqual((hp1 - self.e.hp) / plain, 1.4, places=2)
        self.assertAlmostEqual(self.u.pika_cheeks, 10.0)

    def test_cheeks_from_movement(self):
        self.u.pika_last_x, self.u.pika_last_y = self.u.pos.x, self.u.pos.y
        for _ in range(30):
            self.u.pos = Vec2(self.u.pos.x, self.u.pos.y + 0.1)
            self.tick(DT)
        self.assertAlmostEqual(self.u.pika_cheeks, 4.0, delta=0.3)

    def test_static_paralyzes_melee(self):
        self.e.attack_range = 1.0
        random.seed(1)
        hits = 0
        for i in range(40):
            self.u.pika_static_cd.clear()
            self.e.root_until = -1.0
            self.match._pika_after_aa(self.e, self.u)
            hits += self.e.root_until > self.match.time
        self.assertTrue(4 <= hits <= 18)
        self.u.pika_static_cd.clear()
        random.seed(0)
        while not self.u.pika_static_cd:
            self.match._pika_after_aa(self.e, self.u)
        self.e.root_until = -1.0
        for _ in range(30):
            self.match._pika_after_aa(self.e, self.u)
        self.assertLess(self.e.root_until, self.match.time)   # una volta ogni 6 s

    def test_pichu_wild_electricity_never_kills(self):
        self.u.hp = 1.0
        for _ in range(30):
            self.cast("W", self.e.pos.x, self.e.pos.y)
        self.assertGreaterEqual(self.u.hp, 1.0)

    def test_lightning_rod_absorbs(self):
        self.to_pikachu_8()
        self.evolve_with_stone()
        foe = spawn(self.world, PICHU, Vec2(28.0, 47.5), 1)
        foe.level = 5
        self.match._recompute_stats(foe)
        self.rank_foe(foe)
        ally = spawn(self.world, FOE, Vec2(22.0, 47.5), 0)
        hp_a, hp_r = ally.hp, self.u.hp
        self.cast("W", ally.pos.x, ally.pos.y, who=foe)
        self.assertEqual(ally.hp, hp_a)
        self.assertEqual(self.u.hp, hp_r)
        self.assertGreater(self.u.pika_rod_until, self.match.time)

    def rank_foe(self, foe):
        for s in ("Q", "W", "E"):
            foe.moveset[s].rank = 1

    def test_surf_alola(self):
        self.to_pikachu_8()
        self.evolve_with_stone(river=True)
        self.match._update_pika(DT)
        self.assertTrue(self.u.pika_surf)
        self.assertAlmostEqual(self.match._pika_speed_mult(self.u), 1.4)

    # --- mosse ----------------------------------------------------------------------------
    def test_shockwave_homing(self):
        self.level(7)
        self.choose("Q", 1)
        self.choose("W", 0)
        self.choose("E", 0)
        hp0 = self.e.hp
        self.cast("Q", self.e.pos.x + 2.0, self.e.pos.y + 2.0)   # mira storta: insegue
        self.e.pos = Vec2(self.e.pos.x, self.e.pos.y - 1.5)
        self.tick(1.0)
        self.assertLess(self.e.hp, hp0)

    def test_thunder_delay_and_rain(self):
        self.level(7)
        self.choose("W", 0)
        hp0 = self.e.hp
        self.cast("W", self.e.pos.x, self.e.pos.y)
        self.assertEqual(self.e.hp, hp0)
        self.tick(0.8)
        self.assertLess(self.e.hp, hp0)
        self.match.jungle.weather = "rain"
        hp1 = self.e.hp
        self.cast("W", self.e.pos.x, self.e.pos.y)
        self.assertLess(self.e.hp, hp1)

    def test_irontail_def_down(self):
        self.level(7)
        self.choose("W", 1)
        self.e.pos = Vec2(21.8, 47.5)
        self.cast("W", self.e.pos.x, self.e.pos.y)
        self.assertGreater(self.e.def_debuff_until, self.match.time)
        self.assertAlmostEqual(self.e.def_debuff_mult, 0.75)

    def test_doubleteam_clone(self):
        self.level(7)
        self.choose("E", 1)
        self.cast("E", 26.0, 47.5)
        self.assertTrue(any(q.is_decoy for q in self.world.pokemons()))

    def test_volttackle_first_pokemon_and_recoil(self):
        self.to_pikachu_8(styles=0)
        hp_u, hp0 = self.u.hp, self.e.hp
        self.cast("R", self.e.pos.x, self.e.pos.y)
        self.tick(0.6)
        self.assertLess(self.e.hp, hp0)
        self.assertLess(self.u.hp, hp_u)
        self.assertGreater(self.e.root_until, self.match.time - 0.6)
        self.assertLess(self.u.pos.dist(self.e.pos), 1.5)

    def test_10mvolt_beam(self):
        self.to_pikachu_8(styles=1)
        self.e.pos = Vec2(33.0, 47.5)
        hp0 = self.e.hp
        self.cast("R", 40.0, 47.5)
        self.tick(0.3)
        self.assertEqual(self.e.hp, hp0)
        self.tick(0.3)
        self.assertLess(self.e.hp, hp0)

    def test_discharge_ticks(self):
        self.to_pikachu_8(styles=0)
        self.evolve_with_stone()
        self.e.pos = Vec2(22.0, 47.5)
        hp0 = self.e.hp
        self.cast("R", self.u.pos.x, self.u.pos.y)
        self.tick(3.1)
        self.assertLess(self.e.hp, hp0)
        self.assertAlmostEqual(self.match._pika_speed_mult(self.u), 1.0)

    def test_zapcannon_bonus_on_paralyzed(self):
        self.to_pikachu_8(styles=1)
        self.evolve_with_stone()
        hp0 = self.e.hp
        self.cast("R", self.e.pos.x, self.e.pos.y)
        d1 = hp0 - self.e.hp
        self.match._apply_root(self.e, 2.0)
        hp1 = self.e.hp
        self.cast("R", self.e.pos.x, self.e.pos.y)
        self.assertAlmostEqual((hp1 - self.e.hp) / d1, 1.5, places=2)

    def test_zapcannon_needs_target(self):
        self.to_pikachu_8(styles=1)
        self.evolve_with_stone()
        self.e.pos = Vec2(40.0, 47.5)
        ms = self.u.moveset["R"]
        ms.cooldown_remaining = 0.0
        self.match._combat_hash.rebuild(self.world.combatants())
        self.match._cast(self.u, "R", 40.0, 47.5)
        self.assertEqual(ms.cooldown_remaining, 0.0)

    def test_sparksurfer_and_psychic(self):
        self.to_pikachu_8(styles=0)
        self.evolve_with_stone(river=True)
        hp0 = self.e.hp
        x0 = self.u.pos.x
        self.cast("R", 40.0, 47.5)
        self.tick(1.0)
        self.assertLess(self.e.hp, hp0)
        self.assertGreater(self.u.pos.x - x0, 11.0)   # nel fiume: 12 tile
        # Psichico: sollevati in aria
        self.u.moveset["R"].chosen = self.u.moveset["R"].upgrades[1]
        self.e.pos = Vec2(self.u.pos.x + 3.0, self.u.pos.y)
        self.cast("R", self.e.pos.x, self.e.pos.y)
        self.tick(0.6)
        self.assertGreater(self.e.airborne_until, self.match.time)


if __name__ == "__main__":
    unittest.main()
