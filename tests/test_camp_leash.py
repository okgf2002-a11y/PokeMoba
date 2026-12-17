"""Guinzaglio dei campi (JungleSystem.camp_ai): inseguimento, ritorno alla tana
invulnerabile con cura completa, niente farm gratis dalla distanza."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config
from engine.content import load_map, load_pokemon_def
from engine.match import Match
from engine.vec import Vec2
from engine.world import World

FOE = load_pokemon_def(os.path.join(ROOT, "tests", "fixtures", "dummy_foe.json"))
DT = config.TICK_DT


def spawn(world, d, pos, team):
    return world.spawn_pokemon(pos=pos, team=team, dex=d.dex, name=d.name, color=d.color,
                               speed=d.base_speed, is_bot=False, types=d.types,
                               base_stats=d.base_stats, moves=d.moves,
                               evolutions=d.evolutions, role=d.role, passive=d.passive,
                               attack_range=d.attack_range,
                               attack_cooldown=d.attack_cooldown, attack_fx=d.attack_fx)


class TestCampLeash(unittest.TestCase):
    def setUp(self):
        m = load_map(os.path.join(ROOT, "data", "maps", "map_3v3.json"))
        self.world = World(m.grid)
        self.match = Match(self.world, m)
        self.match.time = 100.0
        self.home = Vec2(25.5, 53.5)          # campo piccolo della mappa 3v3
        self.w = self.world.spawn_wild(Vec2(self.home.x, self.home.y), "camp", 900.0, 40.0,
                                       1.6, 1.2, 100.0, 50)
        self.w.home = Vec2(self.home.x, self.home.y)
        self.w.speed = config.CAMP_SPEED

    def free_spot(self, dist):
        """Tile libero a `dist` dalla tana, raggiungibile in linea retta."""
        g = self.world.grid
        import math
        for k in range(16):
            a = k * math.pi / 8
            x, y = self.home.x + dist * math.cos(a), self.home.y + dist * math.sin(a)
            if g.is_walkable(int(x), int(y)) and g.line_of_sight(self.home.x, self.home.y, x, y):
                return Vec2(x, y)
        self.fail("nessun tile libero attorno al campo")

    def tick(self, secs):
        for _ in range(int(secs / DT)):
            self.match.jungle.camp_ai(self.w, DT)
            self.world.tick(DT)
            self.match._update_combat(DT)
            self.match.time += DT
            if not self.w.alive:
                return

    def test_chases_ranged_attacker(self):
        p = spawn(self.world, FOE, self.free_spot(4.0), 0)
        hp0 = p.hp
        self.match._deal_damage(p, self.w, 50.0)
        self.tick(3.0)
        self.assertTrue(self.w.provoked)
        self.assertLess(self.w.pos.dist(p.pos), 2.5)   # gli e' andato addosso
        self.assertLess(p.hp, hp0)                     # e lo colpisce

    def test_kite_out_of_leash_resets_full(self):
        p = spawn(self.world, FOE, self.free_spot(4.0), 0)
        self.match._deal_damage(p, self.w, 300.0)
        self.tick(0.5)
        p.pos = Vec2(self.home.x + 30.0, self.home.y)   # scappa lontano
        self.tick(0.2)
        self.assertTrue(self.w.resetting)
        self.match._deal_damage(p, self.w, 500.0)      # invulnerabile mentre torna
        self.assertGreater(self.w.hp, 500.0)
        self.tick(6.0)
        self.assertFalse(self.w.resetting)
        self.assertEqual(self.w.hp, self.w.max_hp)
        self.assertLess(self.w.pos.dist(self.home), 0.2)

    def test_hit_from_outside_leash_resets(self):
        p = spawn(self.world, FOE, Vec2(self.home.x + 12.0, self.home.y), 0)
        self.match._deal_damage(p, self.w, 200.0)
        self.tick(0.1)                                  # e' gia' nella tana: cura subito
        self.assertEqual(self.w.hp, self.w.max_hp)
        self.assertFalse(self.w.provoked)

    def test_idle_after_chip_heals(self):
        p = spawn(self.world, FOE, self.free_spot(4.0), 0)
        self.match._deal_damage(p, self.w, 200.0)
        p.alive = False                                 # l'attaccante sparisce
        self.tick(config.CAMP_RESET_IDLE + 2.0)
        self.assertEqual(self.w.hp, self.w.max_hp)
        self.assertFalse(self.w.provoked)

    def test_passerby_hit_without_chasing(self):
        p = spawn(self.world, FOE, self.free_spot(1.6), 0)
        self.tick(2.0)
        self.assertFalse(self.w.provoked)
        self.assertLess(self.w.pos.dist(self.home), 0.3)

    def test_smite_ignores_resetting_camp(self):
        p = spawn(self.world, FOE, self.free_spot(2.0), 0)
        p.is_jungler = True
        self.w.resetting = True
        self.assertFalse(self.match.use_smite(p, self.w))
        self.assertEqual(p.smite_charges, 2)

    def test_sprite_from_species(self):
        from game.sprites.spritesheet import wild_sprite_group
        self.assertIsNone(wild_sprite_group(self.w))    # campo generico: cerchio
        self.w.species = "spinarak"
        g = wild_sprite_group(self.w)
        self.assertTrue(g[0][0].endswith("0167"))
        self.w.pos = Vec2(self.home.x + 4.0, self.home.y + 2.0)   # anche lontano dalla tana
        self.assertEqual(wild_sprite_group(self.w), g)

if __name__ == "__main__":
    unittest.main()
