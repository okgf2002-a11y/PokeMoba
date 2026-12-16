"""Linea Trapinch > Vibrava > Flygon (engine/flygon.py)."""
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from engine import evolution, skills
from engine.content import load_map, load_pokemon_def
from engine.entities import Minion
from engine.flygon import pit_visible
from engine.grid import TILE_BUSH, TILE_WALL
from engine.match import Match
from engine.stats import CUMULATIVE_XP
from engine.vec import Vec2
from engine.world import World

DT = 1 / 30
TRA = load_pokemon_def(os.path.join(ROOT, "data", "pokemon", "trapinch.json"))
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


class TestFlygon(unittest.TestCase):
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
        self.u = spawn(self.world, TRA, Vec2(20.5, 47.5), 0)
        self.e = spawn(self.world, FOE, Vec2(26.5, 47.5), 1)
        self.e.max_hp = self.e.hp = 50000.0
        self.match._update_regen = lambda dt: None
        self.rank_all()

    def level(self, lv):
        self.match._gain_xp(self.u, CUMULATIVE_XP[lv] - self.u.xp + 1.0)
        self.match._update_evolution(0)
        self.rank_all()

    def choose(self, slot, idx):
        if slot not in self.u.pending_choices:
            self.u.pending_choices.append(slot)
        evolution.apply_choice(self.u, slot, idx)
        self.rank_all()

    def rank_all(self):
        for _ in range(20):
            for s in ("R", "Q", "W", "E"):
                if skills.can_rank_up(self.u, s):
                    skills.rank_up(self.u, s)

    def cast(self, slot, x, y, who=None):
        who = who or self.u
        ms = who.moveset[slot]
        ms.cooldown_remaining = 0.0
        ms.rank = max(1, ms.rank)
        self.match._combat_hash.rebuild(self.world.combatants())
        self.match._cast(who, slot, x, y)

    def tick(self, sec):
        for _ in range(int(round(sec / DT))):
            self.match.time += DT
            self.match._combat_hash.rebuild(self.world.combatants())
            self.match._update_flygon(DT)
            self.match._update_status(DT)

    # --- evoluzioni --------------------------------------------------------------------
    def test_evolutions_and_types(self):
        self.assertEqual((self.u.name, self.u.types), ("Trapinch", ["Ground"]))
        self.level(4)
        self.assertEqual((self.u.name, self.u.types), ("Vibrava", ["Ground", "Dragon"]))
        self.assertEqual(self.u.moveset["Q"].chosen.id, "flygon_sandpit")
        self.level(8)
        self.assertEqual(self.u.name, "Flygon")
        q = self.u.moveset["Q"]
        self.assertEqual(q.chosen.id, "flygon_earthpower")
        self.assertGreaterEqual(q.rank, 1)   # il grado si conserva

    def test_trapinch_speed_playable(self):
        # Velocità base 10: la formula (pavimento 315 + pavimento morbido) la
        # tiene sopra l'80% della velocità di un Pokémon medio (~3,6 tile/s).
        self.assertGreater(self.u.move_speed_base, 0.8 * 3.6)

    # --- fosse -------------------------------------------------------------------------
    def test_pit_arms_triggers_pulls_and_locks(self):
        self.cast("Q", 26.5, 47.5)
        self.assertEqual(len(self.match.sand_pits), 1)
        self.tick(0.5)   # non ancora armata (1 s a Trapinch liv.1)
        self.assertLess(self.match.sand_pits[0]["active_until"], 0)
        self.e.pos = Vec2(25.9, 47.5)
        self.tick(0.6)
        pit = self.match.sand_pits[0]
        self.assertGreater(pit["active_until"], 0)
        self.assertGreater(self.e.dashlock_until, self.match.time)   # Trappoarena
        self.assertLess(self.e.slow_mult, 0.7)
        d0 = self.e.pos.dist(pit["c"])
        self.tick(0.3)
        self.assertLess(self.e.pos.dist(pit["c"]), d0)   # trascinato al centro
        self.tick(2.0)
        self.assertEqual(self.match.sand_pits, [])     # attiva 2 s, poi sparisce

    def test_minions_do_not_trigger(self):
        self.cast("Q", 30.5, 47.5)
        self.e.pos = Vec2(40.5, 40.5)
        mn = self.world.spawn_minion(pos=Vec2(30.5, 47.5), team=1, lane="mid",
                                     lane_points=[], color=(200, 0, 0))
        self.assertIsInstance(mn, Minion)
        self.tick(1.5)
        self.assertLess(self.match.sand_pits[0]["active_until"], 0)

    def test_pit_limit(self):
        for i in range(4):
            self.cast("Q", 22.5 + i, 44.5)
        self.assertEqual(len(self.match.sand_pits), 3)   # Trapinch: 3
        self.level(4)
        self.cast("Q", 23.5, 50.5)
        self.assertEqual(len(self.match.sand_pits), 2)   # Vibrava: 2
        self.assertAlmostEqual(self.match.sand_pits[-1]["armed_at"] - self.match.time, 0.5)

    def test_bush_pit_hidden_until_revealed(self):
        for y in range(46, 50):
            for x in range(23, 27):
                self.grid.tiles[y][x] = TILE_BUSH
        self.cast("Q", 24.5, 47.5)
        pit = self.match.sand_pits[0]
        self.assertTrue(pit["hid"])
        always = lambda c: True
        self.assertTrue(pit_visible(pit, 0, always))
        self.assertFalse(pit_visible(pit, 1, always))
        self.e.pos = Vec2(24.5, 52.5)          # fuori dalla fossa
        self.e.sweep_until = self.match.time + 5   # Spettrosonda
        self.tick(0.1)
        self.assertTrue(pit_visible(pit, 1, always))

    def test_pits_vanish_with_flygon(self):
        self.cast("Q", 30.5, 40.5)
        self.level(8)
        self.tick(0.1)
        self.assertEqual(self.match.sand_pits, [])

    # --- W -----------------------------------------------------------------------------
    def test_bite_double_and_stun_in_pit(self):
        self.e.pos = Vec2(21.8, 47.5)
        self.cast("W", 22.0, 47.5)
        normal = self.e.max_hp - self.e.hp
        self.assertGreater(normal, 0)
        self.e.hp = self.e.max_hp
        self.e.flygon_pitted_until = self.match.time + 1.0
        self.cast("W", 22.0, 47.5)
        self.assertAlmostEqual(self.e.max_hp - self.e.hp, 2 * normal, delta=normal * 0.05)
        self.assertGreater(self.e.stun_until, self.match.time)

    def test_supersonic_confuses_longer_in_pit(self):
        self.level(6)
        self.choose("W", 0)
        self.e.pos = Vec2(23.0, 47.5)
        self.cast("W", 23.0, 47.5)
        c1 = self.e.confuse_until - self.match.time
        self.assertGreater(c1, 1.0)
        self.e.confuse_until = -1
        self.e.flygon_pitted_until = self.match.time + 1.0
        self.cast("W", 23.0, 47.5)
        self.assertGreater(self.e.confuse_until - self.match.time, c1 + 0.5)

    def test_crunch_lowers_defense(self):
        self.level(6)
        self.choose("W", 1)
        self.e.pos = Vec2(21.8, 47.5)
        d0 = self.e.eff_defense()
        self.cast("W", 22.0, 47.5)
        self.tick(0.05)
        self.assertLess(self.e.eff_defense(), d0 * 0.8)

    # --- E -----------------------------------------------------------------------------
    def test_dig_untargetable_then_emerges(self):
        self.e.pos = Vec2(25.5, 47.5)
        self.cast("E", 25.5, 47.5)
        self.tick(0.3)
        self.assertGreater(self.u.untargetable_until, self.match.time)
        hp = self.e.hp
        self.tick(1.0)
        self.assertLess(self.u.pos.dist(Vec2(25.5, 47.5)), 0.3)
        self.assertLess(self.e.hp, hp)

    def test_digtrap_leaves_pit_then_sand(self):
        self.level(7)
        self.choose("E", 0)
        self.cast("E", 25.5, 40.5)
        self.tick(1.2)
        self.assertEqual(len(self.match.sand_pits), 1)
        self.level(8)
        self.tick(0.1)
        self.cast("E", 30.5, 40.5)
        self.tick(1.2)
        self.assertEqual(self.match.sand_pits, [])
        self.assertEqual(len(self.match.flygon_sands), 1)

    def test_wingbeat_hops_thin_wall_not_thick(self):
        self.level(7)
        self.choose("E", 1)
        for y in range(40, 56):
            self.grid.tiles[y][23] = TILE_WALL
            self.grid.tiles[y][24] = TILE_WALL
        self.grid._ver = getattr(self.grid, "_ver", 0)
        self.cast("E", 25.5, 47.5)
        self.tick(0.6)
        self.assertGreater(self.u.pos.x, 24.5)   # 2 tile di muro: scavalcato
        for y in range(40, 56):
            for x in range(27, 31):
                self.grid.tiles[y][x] = TILE_WALL
        self.cast("E", 31.5, 47.5)
        self.tick(0.6)
        self.assertLess(self.u.pos.x, 27.0)      # 4 tile: si ferma prima

    # --- Flygon ------------------------------------------------------------------------
    def test_earthpower_delay_and_flying_immune(self):
        self.level(8)
        hp = self.e.hp
        self.cast("Q", 26.5, 47.5)
        self.tick(0.3)
        self.assertEqual(self.e.hp, hp)
        self.tick(0.3)
        self.assertLess(self.e.hp, hp)
        self.e.hp = hp
        self.e.types = ["Flying"]
        self.cast("Q", 26.5, 47.5)
        self.tick(0.7)
        self.assertEqual(self.e.hp, hp)

    def test_sandstorm_hides_flygon(self):
        self.level(8)
        self.choose("R", 0)
        self.e.pos = Vec2(30.5, 47.5)
        self.cast("R", 22.5, 47.5)
        self.tick(0.1)
        self.assertIsNotNone(self.u.desert_hide)
        self.assertTrue(self.u.flygon_ambush)
        vis = self.match.vision
        vis.update(self.world, 1)
        self.assertNotIn(self.u.id, vis.visible_enemies.get(1, ()))
        self.assertGreater(self.u.speed, self.u.move_speed_base * 1.2)
        # nemico dentro ed entro 2 tile: lo vede
        self.e.pos = Vec2(21.5, 46.5)
        self.tick(0.1)
        self.assertGreater(self.e.sandblind_until, self.match.time)
        self.assertLessEqual(self.e.vision, 2.0)
        vis.update(self.world, 1)
        self.assertIn(self.u.id, vis.visible_enemies.get(1, ()))
        # attaccare: +40% e visibile 1 s
        hp = self.e.hp
        self.match._deal_damage(self.u, self.e, 100.0)
        self.assertAlmostEqual(hp - self.e.hp, 140.0, delta=1.0)
        self.assertFalse(self.u.flygon_ambush)
        self.tick(0.1)
        self.assertIsNone(self.u.desert_hide)

    def test_big_sandtomb_pulls_and_locks(self):
        self.level(8)
        self.choose("R", 1)
        self.e.pos = Vec2(29.0, 47.5)
        self.cast("R", 26.5, 47.5)
        d0 = self.e.pos.dist(Vec2(26.5, 47.5))
        self.tick(0.5)
        self.assertLess(self.e.pos.dist(Vec2(26.5, 47.5)), d0)
        self.assertGreater(self.e.dashlock_until, self.match.time)
        self.tick(3.0)
        self.assertEqual(self.match.sand_pits, [])

    def test_levitation_ignores_enemy_pits(self):
        self.level(4)   # Vibrava levita
        foe = spawn(self.world, TRA, Vec2(24.5, 47.5), 1)
        self.cast("Q", 22.5, 47.5, who=foe)
        self.u.pos = Vec2(22.5, 47.5)
        self.match.sand_pits[0]["armed_at"] = self.match.time
        self.tick(0.5)
        self.assertLess(self.match.sand_pits[0]["active_until"], 0)


if __name__ == "__main__":
    unittest.main()
