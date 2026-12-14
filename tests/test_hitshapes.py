"""Bordi delle mosse (engine/hitshapes.py): conta il corpo del bersaglio, non il centro."""
import math
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config
from engine.content import load_map, load_pokemon_def
from engine.hitshapes import first_contact, in_cone, line_clear, line_hit
from engine.match import Match
from engine.moves import Move
from engine.vec import Vec2
from engine.world import World

O, X = Vec2(0.0, 0.0), Vec2(1.0, 0.0)
FOE = load_pokemon_def(os.path.join(ROOT, "tests", "fixtures", "dummy_foe.json"))


class TestGeometry(unittest.TestCase):
    def test_cone_matches_brute_force(self):
        """Il cerchio tocca il settore <=> un punto fitto del settore sta nel cerchio."""
        rng = random.Random(5)
        for _ in range(250):
            half, r = math.radians(rng.choice((35, 45, 60, 85))), rng.uniform(1.5, 4.0)
            body, a = rng.uniform(0.2, 0.8), rng.uniform(0, 2 * math.pi)
            d = Vec2(math.cos(a), math.sin(a))
            p = Vec2(rng.uniform(-5, 5), rng.uniform(-5, 5))
            best = min(math.hypot(p.x - math.cos(a + half * i / 40) * r * j / 60,
                                  p.y - math.sin(a + half * i / 40) * r * j / 60)
                       for i in range(-40, 41) for j in range(61))
            if abs(best - body) < 0.08:
                continue                                # sul filo: il campionamento non decide
            self.assertEqual(in_cone(p, body, O, d, r, half), best < body, (p, body, r, half, a))

    def test_line_edges(self):
        self.assertIsNotNone(line_hit(Vec2(5.4, 0), 0.45, O, X, 5.0, 0.3))   # corpo in gittata
        self.assertIsNone(line_hit(Vec2(5.5, 0), 0.45, O, X, 5.0, 0.3))
        self.assertIsNotNone(line_hit(Vec2(3, 0.74), 0.45, O, X, 5.0, 0.3))  # di striscio
        self.assertIsNone(line_hit(Vec2(3, 0.76), 0.45, O, X, 5.0, 0.3))
        self.assertIsNone(line_hit(Vec2(-0.1, 0), 0.45, O, X, 5.0, 0.3))     # alle spalle

    def test_first_contact(self):
        self.assertAlmostEqual(first_contact(Vec2(2, 0), 0.5, O, X, 3.0), 1.5)
        self.assertEqual(first_contact(Vec2(0.2, 0), 0.5, O, X, 3.0), 0.0)
        self.assertIsNone(first_contact(Vec2(2, 0), 0.5, O, X, 1.0))         # non ci arriva
        self.assertIsNone(first_contact(Vec2(2, 0.6), 0.5, O, X, 3.0))


class TestInMatch(unittest.TestCase):
    def setUp(self):
        random.seed(3)
        m = load_map(os.path.join(ROOT, config.DEFAULT_MAP))
        for y in range(30, 60):
            for x in range(10, 60):
                m.grid.tiles[y][x] = 0
        self.grid = m.grid
        self.world = World(m.grid)
        self.match = Match(self.world, m)
        self.match.time = 100.0
        self.hit = []
        self.match._hit = lambda caster, mv, rank, e, mult=1.0: self.hit.append(e.id)
        self.me = self.spawn(30.5, 45.5, 0)

    def spawn(self, x, y, team=1, radius=0.45):
        d = FOE
        p = self.world.spawn_pokemon(pos=Vec2(x, y), team=team, dex=d.dex, name=d.name,
                                     color=d.color, speed=d.base_speed, is_bot=False,
                                     types=d.types, base_stats=d.base_stats, growth=d.growth,
                                     moves=d.moves, evolutions=d.evolutions, role=d.role,
                                     passive=d.passive, attack_range=d.attack_range,
                                     attack_cooldown=d.attack_cooldown, attack_fx=d.attack_fx)
        p.radius = radius
        return p

    def index(self, *order):
        self.match._combat_hash.rebuild(list(order))

    def wall(self, x, y):
        from engine.grid import TILE_WALL
        self.grid.tiles[y][x] = TILE_WALL
        self.grid._ver = getattr(self.grid, "_ver", 0) + 1

    def fly(self, seconds=1.5):
        for _ in range(int(seconds * 30)):
            self.match._update_projectiles(1 / 30)

    def test_projectile_takes_the_nearest(self):
        """Due nemici sovrapposti: prende quello davanti, in qualunque ordine."""
        near, far = self.spawn(33.0, 45.5), self.spawn(33.1, 45.5)
        mv = Move("Q", 5, {"shape": "bubble", "range": 6.0, "radius": 0.3, "speed": 12.0})
        for order in ((near, far), (far, near)):
            self.hit.clear()
            self.index(*order)
            self.match._cast_bubble(self.me, mv, 1, self.me.pos, X)
            self.fly()
            self.assertEqual(self.hit, [near.id])

    def test_projectile_hits_enemy_before_the_wall(self):
        """Nemico e muro nello stesso passo: prima il nemico."""
        self.wall(34, 45)
        foe = self.spawn(33.95, 45.5)
        self.index(foe)
        for off in range(8):                            # fasi diverse del passo
            self.hit.clear()
            mv = Move("Q", 5, {"shape": "bubble", "range": 6.0, "radius": 0.1, "speed": 12.0})
            self.match._cast_bubble(self.me, mv, 1, Vec2(30.5 + off * 0.05, 45.5), X)
            self.fly()
            self.assertEqual(self.hit, [foe.id])

    def test_projectile_stopped_by_wall_and_range(self):
        foe = self.spawn(36.0, 45.5)
        self.index(foe)
        short = Move("Q", 5, {"shape": "bubble", "range": 4.0, "radius": 0.3, "speed": 12.0})
        self.match._cast_bubble(self.me, short, 1, self.me.pos, X)
        self.fly()
        self.assertEqual((self.hit, self.match.projectiles), ([], []))
        self.wall(33, 45)
        long = Move("Q", 5, {"shape": "bubble", "range": 9.0, "radius": 0.3, "speed": 12.0})
        self.match._cast_bubble(self.me, long, 1, self.me.pos, X)
        self.fly()
        self.assertEqual((self.hit, self.match.projectiles), ([], []))

    def test_instant_shot_range_and_corner(self):
        mv = Move("Q", 5, {"shape": "projectile", "range": 5.0, "radius": 0.3})
        foe = self.spawn(35.9, 45.5)                    # centro a 5,4: corpo in gittata
        self.index(foe)
        self.match._cast_projectile(self.me, mv, 1, self.me.pos, X)
        self.assertEqual(self.hit, [foe.id])

    def test_body_sticking_out_of_a_corner(self):
        """Centro coperto dal muro, ma la parte sporgente è sulla linea di tiro."""
        for x in range(32, 34):
            self.wall(x, 47)                            # la sagoma sale di ~0,8 tile
        pos = Vec2(34.4, 46.3)
        self.assertFalse(self.grid.line_of_sight(30.5, 45.8, pos.x, pos.y))
        self.assertTrue(line_clear(self.grid, pos, 0.45, Vec2(30.5, 45.8), X))
        self.wall(33, 46)                               # linea di tiro chiusa: coperto
        self.assertFalse(line_clear(self.grid, pos, 0.45, Vec2(30.5, 45.8), X))

    def test_cone_takes_body_not_center(self):
        mv = Move("Q", 5, {"shape": "cone", "range": 3.0, "angle": 45})
        a = math.radians(52)                            # centro fuori dai 45 gradi
        big = self.spawn(30.5 + 2 * math.cos(a), 45.5 + 2 * math.sin(a))
        a = math.radians(75)
        out = self.spawn(30.5 + 2 * math.cos(a), 45.5 + 2 * math.sin(a))
        self.index(big, out)
        self.match._cast_cone(self.me, mv, 1, self.me.pos, X)
        self.assertEqual(self.hit, [big.id])


if __name__ == "__main__":
    unittest.main()
