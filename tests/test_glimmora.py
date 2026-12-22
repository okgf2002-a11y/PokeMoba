"""Linea Glimmet > Glimmora: cristalli, catene, passive e mosse (engine/glimmora.py)."""
import os
import random
import unittest

from engine import evolution, skills
from engine.content import load_map, load_pokemon_def as load_pokemon
from engine.entities import Minion
from engine.match import Match
from engine.stats import CUMULATIVE_XP
from engine.vec import Vec2
from engine.world import World
from net.visual import capture_team_visual

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DT = 1.0 / 30.0


def _load(*parts):
    return load_pokemon(os.path.join(ROOT, *parts))


GLIM = _load("data", "pokemon", "glimmet.json")
FOE = _load("tests", "fixtures", "dummy_foe.json")
FLY = _load("data", "pokemon", "trapinch.json")
CHIME = _load("data", "pokemon", "chingling.json")
Y = 47.5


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


class Base(unittest.TestCase):
    def setUp(self):
        random.seed(5)
        m = load_map(os.path.join(ROOT, "data", "maps", "map_3v3.json"))
        for y in range(30, 60):
            for x in range(10, 60):
                m.grid.tiles[y][x] = 0
        self.world = World(m.grid)
        self.match = Match(self.world, m)
        self.match._wave_timer = 1e9
        self.match.time = 100.0
        self.u = spawn(self.world, GLIM, Vec2(20.5, Y), 0)
        self.match._update_regen = lambda dt: None
        self.rank_all(self.u)

    def foe(self, x, y=Y, d=FOE):
        e = spawn(self.world, d, Vec2(x, y), 1)
        e.max_hp = e.hp = 50000.0
        return e

    def rank_all(self, p):
        for _ in range(20):
            for s in ("R", "Q", "W", "E"):
                if skills.can_rank_up(p, s):
                    skills.rank_up(p, s)

    def level(self, lv):
        self.match._gain_xp(self.u, CUMULATIVE_XP[lv] - self.u.xp + 1.0)
        self.match._update_evolution(0)
        self.rank_all(self.u)
        for e in self.world.pokemons():
            if e.team == 1:
                e.max_hp = e.hp = 50000.0

    def choose(self, slot, idx):
        if slot not in self.u.pending_choices:
            self.u.pending_choices.append(slot)
        evolution.apply_choice(self.u, slot, idx)
        self.rank_all(self.u)

    def cast(self, slot, x, y=Y, who=None, reset=True):
        who = who or self.u
        ms = who.moveset[slot]
        if reset:
            ms.cooldown_remaining = 0.0
            who.channel_until = -1.0
        ms.rank = max(1, ms.rank)
        self.match._combat_hash.rebuild(self.world.combatants())
        self.match._cast(who, slot, x, y)

    def tick(self, sec):
        for _ in range(int(round(sec / DT))):
            self.match.time += DT
            self.match._combat_hash.rebuild(self.world.combatants())
            self.match._update_glim(DT)
            self.match._update_status(DT)
            self.match._update_swine_shoves(DT)

    def crystal(self, x, y=Y, armed=True, garden=None):
        cr = self.match._glim_add(self.u, Vec2(x, y), garden=garden)
        if armed:
            cr["armed_at"] = self.match.time - 0.1
        return cr

    def crystals(self):
        return self.match.glim_crystals


class TestChain(Base):
    def spread(self, xs, foe_x, foe_y=Y + 1.5):
        """Cristalli a `xs`; il nemico è nell'esplosione ma fuori dal contatto."""
        e = self.foe(foe_x, foe_y)
        return e, [self.crystal(x) for x in xs]

    def test_chain_of_six_is_two_and_a_half_times_one(self):
        """6 cristalli in catena sullo stesso bersaglio = 2,5 volte una esplosione."""
        def damage(xs):
            self.setUp()
            self.level(8)
            e, crs = self.spread(xs, 30.0)
            self.match._glim_detonate(crs[0])
            self.tick(1.5)
            self.assertEqual(self.crystals(), [])
            self.assertLessEqual(e.poison_until, self.match.time)   # nessun contatto
            return 50000.0 - e.hp
        one = damage([30.0])
        six = damage([29.0, 29.4, 29.8, 30.2, 30.6, 31.0])
        self.assertGreater(one, 10.0)
        self.assertAlmostEqual(six / one, 2.5, delta=0.01)

    def test_chain_delay_and_reach(self):
        self.level(8)
        crs = [self.crystal(x) for x in (28.0, 30.9, 35.0)]
        self.match._glim_detonate(crs[0])
        self.tick(DT)
        self.assertEqual(len(self.crystals()), 2)      # il primo subito
        self.tick(0.1)
        self.assertEqual(len(self.crystals()), 2)      # il secondo dopo 0,2 s
        self.tick(0.15)
        self.assertEqual(self.crystals(), [crs[2]])    # oltre 3 tile: resta
        self.tick(1.0)
        self.assertEqual(self.crystals(), [crs[2]])

    def test_each_target_has_its_own_first_hit(self):
        self.level(8)
        a, b = self.foe(28.0, Y + 1.5), self.foe(30.9, Y + 1.5)
        crs = [self.crystal(28.0), self.crystal(30.9)]
        self.match._glim_detonate(crs[0])
        self.tick(1.0)
        self.assertAlmostEqual(a.hp, b.hp, delta=0.5)

    def test_unarmed_does_not_detonate(self):
        cr = self.crystal(28.0, armed=False)
        self.assertFalse(self.match._glim_detonate(cr))
        self.tick(0.55)
        self.assertTrue(self.match._glim_detonate(cr))

    def test_only_own_crystals_chain(self):
        other = spawn(self.world, GLIM, Vec2(20.5, 40.5), 0)
        cr = self.crystal(28.0)
        k = self.match._glim_add(other, Vec2(29.0, Y))
        k["armed_at"] = 0.0
        self.match._glim_detonate(cr)
        self.tick(1.0)
        self.assertEqual(self.crystals(), [k])

    def test_detonation_hits_steel_levitating_and_minions(self):
        self.level(8)
        steel = self.foe(28.0, Y + 1.4)
        steel.types = ["Steel"]
        lev = self.foe(28.0, Y - 1.4, d=CHIME)
        mn = Minion(id=9999, pos=Vec2(29.2, Y), team=1, hp=5000.0, max_hp=5000.0)
        self.world.add(mn) if hasattr(self.world, "add") else self.world.entities.__setitem__(9999, mn)
        self.match._glim_detonate(self.crystal(28.0))
        self.tick(0.1)
        for t, full in ((steel, 50000.0), (lev, 50000.0), (mn, 5000.0)):
            self.assertLess(t.hp, full)


class TestCrystals(Base):
    def test_limit_four_then_six(self):
        for i in range(6):
            self.crystal(22.0 + i * 4)
        self.assertEqual([k["c"].x for k in self.crystals()], [30.0, 34.0, 38.0, 42.0])
        self.level(8)
        for i in range(6):
            self.crystal(22.0 + i * 4)
        self.assertEqual(len(self.crystals()), 6)

    def test_life(self):
        self.crystal(30.0)
        self.tick(19.8)
        self.assertEqual(len(self.crystals()), 1)
        self.tick(0.4)
        self.assertEqual(self.crystals(), [])

    def test_contact_once_per_second_even_with_more(self):
        e = self.foe(30.0)
        hits, orig = [], self.match._apply_poison
        self.match._apply_poison = lambda p, *a: (hits.append(self.match.time), orig(p, *a))
        self.crystal(30.0, armed=False)
        self.crystal(30.3, armed=False)
        self.tick(0.4)
        self.assertEqual(hits, [])                       # non ancora armati
        self.tick(0.2)
        self.assertEqual(len(hits), 1)
        self.assertAlmostEqual(e.slow_mult, 0.85)
        self.assertAlmostEqual(e.poison_until - hits[0], 2.0, places=5)
        self.tick(2.0)
        self.assertEqual(len(hits), 3)
        self.assertEqual(len(self.crystals()), 2)        # il cristallo resta

    def test_contact_ignores_steel_and_levitation(self):
        steel = self.foe(30.0)
        steel.types = ["Steel", "Rock"]
        lev = self.foe(30.2, d=CHIME)
        vib = self.foe(30.4, d=FLY)
        vib.passive_id = "trappoarena_lev"
        self.crystal(30.2)
        self.tick(0.3)
        for e in (steel, lev, vib):
            self.assertLess(e.poison_until, self.match.time, e.name)
            self.assertEqual(e.slow_mult, 1.0)

    def test_allies_untouched_and_walkable(self):
        a = self.foe(30.0)
        a.team = 0
        self.crystal(30.0)
        self.tick(0.3)
        self.assertLess(a.poison_until, 0.0)
        self.assertTrue(self.world.grid.is_walkable_point(30.0, Y))

    def test_sweeps_remove_without_detonating(self):
        e = self.foe(30.0, Y + 1.6)
        self.crystal(30.0)
        self.crystal(31.0, garden=(self.u.moveset["R"].upgrades[1], 1, self.match.time + 3.0))
        far = self.crystal(40.0)
        self.assertEqual(self.match._glim_sweep(1, Vec2(30.0, Y), 3.0), 2)
        self.tick(1.0)
        self.assertEqual(self.crystals(), [far])
        self.assertEqual(e.hp, 50000.0)
        self.assertEqual(self.match._glim_sweep(0, Vec2(40.0, Y), 3.0), 0)   # i propri restano

    def test_broom_and_defog_use_sweep(self):
        for name in ("minccino", "rookidee"):
            with self.subTest(name):
                self.setUp()
                p = spawn(self.world, _load("data", "pokemon", name + ".json"), Vec2(30.0, Y), 1)
                self.crystal(31.5)
                if name == "minccino":
                    self.match._cinc_sweep(p, 3.0)
                else:
                    from engine.moves import Move
                    mv = Move("W", 4, {"id": "defog", "type": "Flying", "range": 6, "radius": 3.0})
                    self.match._cast_defog(p, mv, 1, p.pos, Vec2(31.0, Y), Vec2(1.0, 0.0))
                self.assertEqual(self.crystals(), [])

    def test_visible_to_both_teams(self):
        self.crystal(30.0)
        self.match.vision.is_tile_visible = lambda *a: False
        self.match.vision.is_enemy_visible = lambda *a: False
        for team in (0, 1):
            out = capture_team_visual(self.match, team)
            self.assertEqual(len(out["glim_crystals"]), 1)
            self.assertNotIn("mv", out["glim_crystals"][0])


class TestPassives(Base):
    def aa(self, a, b):
        self.match._combat_hash.rebuild(self.world.combatants())
        self.match._aa_land(a, b, self.match._aa_snapshot(a, b))

    def test_debris_on_physical_hit(self):
        e = self.foe(23.5)
        self.aa(e, self.u)
        self.assertEqual([(k["c"].x, k["c"].y) for k in self.crystals()], [(e.pos.x, e.pos.y)])
        self.aa(e, self.u)
        self.assertEqual(len(self.crystals()), 1)       # ricarica
        self.assertAlmostEqual(self.u.glim_debris_ready_at - self.match.time, 5.0)
        self.level(8)
        self.u.glim_debris_ready_at = -1.0
        self.aa(e, self.u)
        self.assertAlmostEqual(self.u.glim_debris_ready_at - self.match.time, 3.0)

    def test_debris_not_from_special(self):
        other = spawn(self.world, GLIM, Vec2(23.5, Y), 1)
        self.aa(other, self.u)                          # attacco base speciale
        self.assertEqual(self.crystals(), [])

    def test_bloom_defenses(self):
        self.crystal(21.0)
        self.tick(DT)
        self.assertEqual(self.u.glim_bloom, 0)          # solo Glimmora
        self.level(8)
        self.match.glim_crystals = []
        self.tick(DT)
        d, s = self.u.eff_defense(), self.u.eff_sp_defense()
        for n, x in enumerate((21.0, 22.0, 23.0, 24.0, 25.0), 1):
            self.crystal(x)
            self.tick(DT)
            k = 1.0 + 0.05 * min(4, n)
            self.assertAlmostEqual(self.u.eff_defense() / d, k)
            self.assertAlmostEqual(self.u.eff_sp_defense() / s, k)
        self.match.glim_crystals = []
        self.crystal(40.0)
        self.tick(DT)
        self.assertEqual(self.u.glim_bloom, 0)

    def test_basic_attack_is_special(self):
        self.assertTrue(self.match._aa_power(self.u)[1])
        self.assertEqual(self.u.attack_range, 5.0)


class TestQ(Base):
    def test_first_enemy_only(self):
        a, b = self.foe(24.5), self.foe(26.5)
        self.cast("Q", 27.0)
        self.tick(1.0)
        self.assertLess(a.hp, 50000.0)
        self.assertEqual(b.hp, 50000.0)

    def test_base_detonates_first_crystal_only(self):
        c1, c2 = self.crystal(22.0), self.crystal(27.5)
        self.cast("Q", 30.0)
        self.tick(1.0)
        self.assertNotIn(c1, self.crystals())
        self.assertIn(c2, self.crystals())

    def test_power_gem_pierces_one_chain(self):
        self.level(8)
        base = self.u.moveset["Q"].base
        self.choose("Q", 0)
        mv = self.u.moveset["Q"].chosen
        for r in range(1, 5):
            self.assertAlmostEqual(mv.power_at(r) / base.power_at(r), 1.2, delta=0.001)
        self.assertAlmostEqual(mv.ratio / base.ratio, 1.2)
        a, b = self.foe(24.5), self.foe(26.5)
        for x in (22.0, 27.4):
            self.crystal(x)
        self.cast("Q", 30.0)
        self.tick(1.0)
        self.assertLess(a.hp, 50000.0)
        self.assertLess(b.hp, 50000.0)
        self.assertEqual(self.crystals(), [])

    def test_acid_spray(self):
        self.choose("Q", 1)
        a, b = self.foe(24.5), self.foe(24.5, Y + 4)
        b.types = ["Steel"]
        for e in (a, b):
            self.tick(DT)
            before = e.eff_sp_defense()
            self.cast("Q", e.pos.x, e.pos.y)
            self.tick(1.0)
            self.assertAlmostEqual(e.eff_sp_defense() / before, 0.8)
            self.assertAlmostEqual(e.spdef_debuff_until, self.match.time, delta=4.0)
        self.assertLess(a.hp, 50000.0)
        self.assertEqual(b.hp, 50000.0)


class TestW(Base):
    def test_plant_and_charges(self):
        self.tick(DT)
        self.cast("W", 40.0)
        self.assertAlmostEqual(self.crystals()[0]["c"].x, 27.5)      # portata 7
        self.cast("W", 23.0)
        ms = self.u.moveset["W"]
        self.assertLess(ms.charges_cur, 1.0)
        self.cast("W", 25.0)
        self.assertEqual(len(self.crystals()), 2)       # cariche finite
        self.tick(8.1)
        self.assertGreaterEqual(ms.charges_cur, 1.0)

    def test_cluster(self):
        self.choose("W", 0)
        self.cast("W", 25.0)
        a, b = self.crystals()
        self.assertLessEqual(a["c"].dist(b["c"]), 3.0)  # stessa catena

    def test_deep_root(self):
        self.choose("W", 1)
        e = self.foe(25.0)
        self.cast("W", 25.0)
        self.tick(0.6)
        self.assertAlmostEqual(e.slow_mult, 0.7)
        self.tick(34.0)
        self.assertEqual(len(self.crystals()), 1)
        self.tick(1.0)
        self.assertEqual(self.crystals(), [])


class TestE(Base):
    def test_blocks_damage_and_punishes_melee(self):
        e = self.foe(21.8)
        e.attack_range = 1.5
        self.tick(DT)
        self.cast("E", 20.5)
        hp = self.u.hp
        x = e.pos.x
        self.match._aa_land(e, self.u, self.match._aa_snapshot(e, self.u))
        self.assertEqual(self.u.hp, hp)
        self.assertEqual(self.crystals(), [])           # nessun danno: niente Mantossina
        self.assertGreater(e.poison_until, self.match.time)
        self.tick(0.4)
        self.assertAlmostEqual(e.pos.x - x, 2.0, delta=0.05)
        self.assertEqual(self.u.speed, 0.0)
        self.tick(0.5)
        self.assertGreater(self.u.speed, 0.0)
        self.match._aa_land(e, self.u, self.match._aa_snapshot(e, self.u))
        self.assertLess(self.u.hp, hp)

    def test_ranged_blocked_not_punished(self):
        e = self.foe(24.0)
        e.attack_range = 5.0
        self.cast("E", 20.5)
        hp = self.u.hp
        self.match._aa_land(e, self.u, self.match._aa_snapshot(e, self.u))
        self.tick(0.3)
        self.assertEqual((self.u.hp, e.pos.x), (hp, 24.0))
        self.assertLess(e.poison_until, self.match.time)

    def test_spin_pushes_and_frees(self):
        self.choose("E", 0)
        near, far = self.foe(22.5), self.foe(25.5)
        self.cast("E", 20.5)
        self.match._apply_root(self.u, 5.0)
        self.match._apply_slow(self.u, 0.4, 5.0)
        self.tick(1.2)
        self.assertAlmostEqual(near.pos.x, 24.5, delta=0.05)
        self.assertEqual(far.pos.x, 25.5)
        self.assertEqual(self.u.slow_mult, 1.0)
        self.assertGreater(self.u.speed, 0.0)

    def test_swap(self):
        self.choose("E", 1)
        cr = self.crystal(27.0)
        self.crystal(24.0)
        self.crystal(35.0)                              # oltre 8 tile
        self.cast("E", 20.5)
        total = self.u.glim_swap_ready - self.match.time
        self.assertGreater(total, 5.0)
        self.cast("E", 36.0, reset=False)
        self.assertEqual(self.u.pos.x, 20.5)            # ancora ferma nello scudo
        self.tick(0.8)
        self.cast("E", 36.0, reset=False)
        self.assertAlmostEqual(self.u.pos.x, 27.0)
        self.assertNotIn(cr, self.crystals())
        self.assertEqual(len(self.crystals()), 2)
        self.assertAlmostEqual(self.u.moveset["E"].cooldown_remaining, total - 0.8, delta=0.05)

    def test_swap_expires_and_needs_crystal(self):
        self.choose("E", 1)
        self.cast("E", 20.5)
        total = self.u.glim_swap_ready - self.match.time
        self.tick(1.0)
        self.cast("E", 25.0, reset=False)               # nessun cristallo: resta pronta
        self.assertGreater(self.u.glim_swap_until, self.match.time)
        self.tick(2.1)
        self.assertLess(self.u.glim_swap_until, 0.0)
        self.assertAlmostEqual(self.u.moveset["E"].cooldown_remaining, total - 3.1, delta=0.1)


class TestR(Base):
    def setUp(self):
        super().setUp()
        self.level(8)

    def test_beam_after_charge_detonates_all(self):
        self.choose("R", 0)
        e, off = self.foe(33.0), self.foe(33.0, Y + 3.0)
        for x in (24.0, 28.0, 32.0):
            self.crystal(x, Y + 1.2)
        self.cast("R", 30.0)
        self.assertAlmostEqual(self.match._glim_spa_mult(self.u), 1.2)
        self.tick(1.2)
        self.assertEqual(len(self.crystals()), 3)
        self.assertEqual(len(capture_team_visual(self.match, 1)["glim_beams"]), 1)
        self.tick(0.1)
        self.assertLess(e.hp, 50000.0)
        self.tick(0.1)
        self.assertEqual(self.crystals(), [])
        self.assertLess(50000.0 - off.hp, 50000.0 - e.hp)
        self.tick(3.7)
        self.assertEqual(self.match._glim_spa_mult(self.u), 1.0)

    def test_beam_interrupted_refunds_half(self):
        self.choose("R", 0)
        e = self.foe(30.0)
        self.cast("R", 30.0)
        full = self.u.moveset["R"].cooldown_remaining
        self.tick(0.5)
        self.match._apply_stun(self.u, 0.5)
        self.tick(1.0)
        self.assertEqual(e.hp, 50000.0)
        self.assertEqual(self.match.glim_beams, [])
        self.assertAlmostEqual(self.u.moveset["R"].cooldown_remaining, full * 0.5 - 1.5, delta=0.1)

    def test_garden(self):
        self.choose("R", 1)
        for i in range(6):
            self.crystal(45.0 + i * 0.1, 33.0)
        mid, edge = self.foe(28.5), self.foe(32.2, Y + 1.6)
        self.cast("R", 28.5)
        garden = [k for k in self.crystals() if k["garden"]]
        self.assertEqual((len(garden), len(self.crystals())), (8, 14))   # oltre il limite
        for k in garden:
            self.assertAlmostEqual(k["c"].dist(Vec2(28.5, Y)), 4.0)
        self.tick(2.9)
        self.assertEqual(sum(k["garden"] for k in self.crystals()), 8)
        self.assertLess(edge.stun_until, self.match.time)
        self.tick(0.15)
        self.assertEqual(sum(k["garden"] for k in self.crystals()), 0)
        self.assertGreater(edge.stun_until, self.match.time)
        self.assertLess(mid.stun_until, self.match.time)
        self.assertEqual(mid.hp, 50000.0)
        self.assertEqual(len(self.crystals()), 6)       # lontani: non in catena


class TestBot(Base):
    def test_bot_casts(self):
        self.level(8)
        for s in ("Q", "W", "E", "R"):
            self.choose(s, 0)
        e = self.foe(26.0)
        used = set()
        for _ in range(12):
            self.u.pending_cast = None
            if self.match._bot_glim_cast(self.u, e):
                slot, x, y = self.u.pending_cast
                used.add(slot)
                self.cast(slot, x, y, reset=False)
            self.tick(0.7)
        self.assertLessEqual({"Q", "W", "R"}, used)
        e.pos = Vec2(self.u.pos.x + 1.5, Y)
        e.attack_range = 1.5
        self.u.moveset["E"].cooldown_remaining = 0.0
        self.assertTrue(self.match._bot_glim_cast(self.u, e))
        self.assertEqual(self.u.pending_cast[0], "E")

    def test_bot_garden_hits_target(self):
        self.level(8)
        self.choose("R", 1)
        e = self.foe(26.5)
        self.u.moveset["R"].cooldown_remaining = 0.0
        self.assertTrue(self.match._bot_glim_cast(self.u, e))
        slot, x, y = self.u.pending_cast
        self.assertEqual(slot, "R")
        self.cast(slot, x, y)
        self.tick(3.1)
        self.assertLess(e.hp, 50000.0)
        self.assertGreater(e.stun_until, self.match.time)


if __name__ == "__main__":
    unittest.main()
