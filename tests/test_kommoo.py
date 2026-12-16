"""Linea Jangmo-o > Hakamo-o > Kommo-o (engine/kommoo.py)."""
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from engine import evolution, skills
from engine.content import load_map, load_pokemon_def
from engine.entities import Minion
from engine.grid import TILE_PILLAR, TILE_WALL
from engine.kommoo import ST_ALONE, ST_CROWD, ST_DUEL
from engine.match import Match
from engine.stats import CUMULATIVE_XP
from engine.vec import Vec2
from engine.world import World

DT = 1 / 30
JAN = load_pokemon_def(os.path.join(ROOT, "data", "pokemon", "jangmoo.json"))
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


class TestKommoo(unittest.TestCase):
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
        self.u = spawn(self.world, JAN, Vec2(20.5, 47.5), 0)
        self.e = spawn(self.world, FOE, Vec2(22.0, 47.5), 1)
        self.e.max_hp = self.e.hp = 50000.0
        self.match._update_regen = lambda dt: None
        self.rank_all()

    # --- aiuti -----------------------------------------------------------------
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
            self.match._update_kommo(DT)
            self.match._update_status(DT)

    # --- evoluzioni e passiva ------------------------------------------------------
    def test_evolutions(self):
        self.assertEqual(self.u.name, "Jangmo-o")
        self.assertEqual(self.u.types, ["Dragon"])
        self.level(4)
        self.assertEqual(self.u.name, "Hakamo-o")
        self.assertEqual(self.u.types, ["Dragon", "Fighting"])
        self.level(8)
        self.assertEqual(self.u.name, "Kommo-o")
        self.assertEqual(self.u.passive_id, "codiceguerriero")

    def test_duel(self):
        self.tick(DT)
        self.assertTrue(self.u.kommo_state & ST_DUEL)
        self.assertTrue(self.u.kommo_state & ST_ALONE)
        self.assertAlmostEqual(self.u.kommo_def_mult, 1.10)
        self.assertAlmostEqual(self.u.kommo_spdef_mult, 1.10)
        hp = self.e.hp
        self.match._deal_damage(self.u, self.e, 100.0)
        self.assertAlmostEqual(hp - self.e.hp, 110.0, delta=0.01)

    def test_crowd_speed(self):
        spawn(self.world, FOE, Vec2(23.0, 49.0), 1)
        self.tick(DT)
        self.assertFalse(self.u.kommo_state & ST_DUEL)
        self.assertTrue(self.u.kommo_state & ST_CROWD)
        self.assertAlmostEqual(self.match._kommo_speed_mult(self.u), 1.15)
        hp = self.e.hp
        self.match._deal_damage(self.u, self.e, 100.0)
        self.assertAlmostEqual(hp - self.e.hp, 100.0, delta=0.01)

    def test_alone_vs_minions(self):
        self.e.pos = Vec2(40.0, 40.0)   # nessun nemico vicino
        mn = Minion(pos=Vec2(21.5, 47.5), team=1)
        self.tick(DT)
        self.assertEqual(self.u.kommo_state, ST_ALONE)
        self.assertAlmostEqual(self.match._kommo_dmg_mult(self.u, mn), 1.25)
        ally = spawn(self.world, JAN, Vec2(25.0, 47.5), 0)
        self.tick(DT)
        self.assertFalse(self.u.kommo_state & ST_ALONE)
        self.assertAlmostEqual(self.match._kommo_dmg_mult(self.u, mn), 1.0)
        self.assertTrue(ally.alive)

    # --- Q -----------------------------------------------------------------------
    def test_claw_and_drain(self):
        hp = self.e.hp
        self.cast("Q", 23.0, 47.5)
        self.assertGreater(hp - self.e.hp, 0)
        self.level(5)
        self.choose("Q", 1)   # Assorbipugno
        self.u.hp = self.u.max_hp * 0.5
        mine = self.u.hp
        hp = self.e.hp
        self.cast("Q", 23.0, 47.5)
        dealt = hp - self.e.hp
        self.assertGreater(dealt, 0)
        self.assertAlmostEqual(self.u.hp - mine, dealt * 0.5, delta=1.0)

    def test_uppercut_airborne_and_anti_air(self):
        self.level(5)
        self.choose("Q", 0)   # Stramontante
        self.cast("Q", 23.0, 47.5)
        self.assertGreater(self.e.airborne_until, self.match.time + 0.6)
        # Bersaglio in volo con il Rimbalzo (non bersagliabile): lo colpisce e lo abbatte.
        self.e.airborne_until = -1.0
        self.e.untargetable_until = self.match.time + 1.0
        self.match.air_landings.append({"pid": self.e.id, "pos": Vec2(30.0, 47.5),
                                        "mv": None, "rank": 1, "at": self.match.time + 1.0})
        hp = self.e.hp
        self.cast("Q", 23.0, 47.5)
        self.assertLess(self.e.hp, hp)
        self.assertFalse(self.match.air_landings)
        self.assertGreater(self.e.airborne_until, self.match.time)

    def test_uppercut_grounds_taxi(self):
        self.level(5)
        self.choose("Q", 0)
        self.e.untargetable_until = self.match.time + 2.0
        self.e.air_z = 1.0
        self.match.taxi_flights.append({"caster_id": self.e.id, "ally_id": None, "phase": "flight",
                                        "origin": Vec2(22.0, 47.5), "src": Vec2(22.0, 47.5),
                                        "dest": Vec2(40.0, 47.5)})
        hp = self.e.hp
        self.cast("Q", 23.0, 47.5)
        self.assertLess(self.e.hp, hp)
        self.assertFalse(self.match.taxi_flights)
        self.assertEqual(self.e.air_z, 0.0)

    # --- W -----------------------------------------------------------------------
    def test_scales_def_down(self):
        d0 = self.e.eff_defense()
        hp = self.e.hp
        self.cast("W", 23.0, 47.5)
        self.tick(DT)
        self.assertGreater(hp - self.e.hp, 0)
        self.assertAlmostEqual(self.e.eff_defense(), d0 * 0.8, delta=0.5)
        self.assertAlmostEqual(self.u.kommo_def_mult, 1.10 * 0.9, delta=1e-6)
        self.tick(4.1)
        self.assertAlmostEqual(self.e.eff_defense(), d0, delta=0.5)

    def test_challenge_tether(self):
        self.level(6)
        self.choose("W", 0)   # Sfida
        self.e.pos = Vec2(24.5, 47.5)
        self.cast("W", 24.5, 47.5)
        self.assertGreater(self.e.taunt_until, self.match.time)
        self.assertEqual(self.e.kommo_tie_src, self.u.id)
        self.e.taunt_until = -1.0
        self.e.pos = Vec2(28.0, 47.5)   # 7,5 tile: oltre il laccio
        self.tick(DT)
        self.assertLessEqual(self.e.pos.dist(self.u.pos), 6.0)
        self.assertLess(self.e.slow_mult, 1.0)
        self.tick(3.2)
        self.assertEqual(self.e.kommo_tie_src, -1)

    def test_challenge_needs_target(self):
        self.level(6)
        self.choose("W", 0)
        self.e.pos = Vec2(40.0, 47.5)
        ms = self.u.moveset["W"]
        ms.cooldown_remaining = 0.0
        self.match._cast(self.u, "W", 40.0, 47.5)
        self.assertEqual(ms.cooldown_remaining, 0.0)

    def test_bulkup_passive_and_buff(self):
        self.level(6)
        a0, d0 = self.u.passive_bonus.get("attack", 0), self.u.passive_bonus.get("defense", 0)
        self.choose("W", 1)   # Granfisico
        self.assertGreater(self.u.passive_bonus.get("attack", 0), a0)
        self.assertGreater(self.u.passive_bonus.get("defense", 0), d0)
        hp = self.e.hp
        self.cast("W", 23.0, 47.5)
        self.assertGreater(hp - self.e.hp, 0)
        self.assertAlmostEqual(self.u.atk_mult, 1.25)
        self.assertAlmostEqual(self.u.def_buff_mult, 1.25)

    # --- E -----------------------------------------------------------------------
    def test_rush_stops_on_first(self):
        self.e.pos = Vec2(23.5, 47.5)
        hp = self.e.hp
        self.cast("E", 30.0, 47.5)
        self.tick(0.5)
        self.assertGreater(hp - self.e.hp, 0)
        self.assertLess(self.u.pos.x, 23.5)
        self.assertFalse(self.match.kommo_rushes)

    def test_dragon_tail_knockback(self):
        self.level(7)
        self.choose("E", 0)   # Codadrago
        self.e.pos = Vec2(23.5, 47.5)
        self.cast("E", 30.0, 47.5)
        self.tick(0.8)
        self.assertGreater(self.e.pos.x, 26.5)

    def test_dragon_tail_on_minion(self):
        """La respinta funziona anche sui minion (senza campi di stato)."""
        self.level(7)
        self.choose("E", 0)
        self.e.pos = Vec2(40.0, 40.0)
        mn = Minion(pos=Vec2(23.5, 47.5), team=1, hp=500.0, max_hp=500.0)
        self.world.add(mn)
        self.cast("E", 30.0, 47.5)
        self.tick(0.8)
        self.assertGreater(mn.pos.x, 26.0)

    def test_double_charge(self):
        self.level(7)
        self.choose("E", 1)   # Doppia carica
        self.e.pos = Vec2(40.0, 40.0)
        ms = self.u.moveset["E"]
        self.match._cast(self.u, "E", 30.0, 47.5)
        self.tick(0.7)
        self.assertTrue(ms.ready)
        self.match._cast(self.u, "E", 10.0, 47.5)
        self.tick(0.7)
        self.assertFalse(ms.ready)
        self.assertEqual(len(self.u.kommo_charge_t), 2)
        self.tick(11.0)
        self.assertTrue(ms.ready)

    # --- R -----------------------------------------------------------------------
    def test_clangorous_soul(self):
        self.level(8)
        self.choose("R", 0)
        self.tick(DT)
        a0 = self.u.eff_attack()
        self.u.hp = self.u.max_hp * 0.2
        self.cast("R", self.u.pos.x, self.u.pos.y)
        self.assertEqual(self.u.hp, 1.0)   # mai sotto 1 HP
        self.tick(DT)
        self.assertAlmostEqual(self.u.eff_attack(), a0 * 1.3, delta=0.5)
        self.assertAlmostEqual(self.match._kommo_speed_mult(self.u), 1.3, delta=1e-6)
        self.tick(8.1)
        self.assertAlmostEqual(self.u.eff_attack(), a0, delta=0.5)

    def test_arena_blocks(self):
        self.level(8)
        self.choose("R", 1)
        self.e.pos = Vec2(23.5, 47.5)
        out = spawn(self.world, FOE, Vec2(32.0, 47.5), 1)
        self.cast("R", 23.5, 47.5)
        self.assertEqual(len(self.match.kommo_arenas), 1)
        ar = self.match.kommo_arenas[0]
        self.assertTrue(any(self.grid.tiles[ty][tx] == TILE_PILLAR for tx, ty, _ in ar["tiles"]))
        tiles = [tuple(t[:2]) for t in ar["tiles"]]
        # Duello forzato anche con un secondo nemico entro 8 tile.
        out.pos = Vec2(28.0, 49.0)
        self.tick(DT)
        self.assertTrue(self.u.kommo_state & ST_DUEL)
        # Un teletrasporto fuori dall'anello viene riportato dentro.
        self.e.pos = Vec2(40.0, 47.5)
        self.tick(DT)
        self.assertLess(self.e.pos.dist(ar["c"]), ar["r"])
        # Uno scatto da fuori si ferma contro il muro.
        dest, _ = self.match._intercept_dash(out, out.pos, Vec2(22.0, 47.5))
        self.assertGreater(dest.dist(ar["c"]), ar["r"])
        self.tick(4.1)
        self.assertFalse(self.match.kommo_arenas)
        self.assertFalse(any(self.grid.tiles[ty][tx] == TILE_PILLAR for tx, ty in tiles))


if __name__ == "__main__":
    unittest.main()
