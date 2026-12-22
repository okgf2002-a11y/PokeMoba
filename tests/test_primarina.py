"""Linea Popplio: Spartito e Finale, bolle, Canto, Bolla di Scena, Assolo e Gran
Finale (engine/primarina.py)."""
import os
import random
import unittest

from engine import evolution, skills
from engine.content import load_map, load_pokemon_def as load_pokemon
from engine.match import Match
from engine.primarina import fly_dest
from engine.stats import CUMULATIVE_XP
from engine.vec import Vec2
from engine.world import World
from game.online_world import MovementModel
from net import protocol as P
from net.snapshot import capture_team, fx_visible
from net.visual import capture_team_visual, capture_visual
from sim.commands import AttackCommand, MoveCommand
from sim.simulation import Simulation

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DT = 1.0 / 30.0
Y, CX = 47.5, 30.5


def _load(*parts):
    return load_pokemon(os.path.join(ROOT, *parts))


def poke(name):
    return _load("data", "pokemon", name + ".json")


PRIM = poke("popplio")
FOE = _load("tests", "fixtures", "dummy_foe.json")


def spawn(world, d, pos, team):
    p = world.spawn_pokemon(pos=pos, team=team, dex=d.dex, name=d.name, color=d.color,
                            speed=d.base_speed, is_bot=False, types=d.types,
                            base_stats=d.base_stats, moves=d.moves, evolutions=d.evolutions,
                            role=d.role, passive=d.passive, attack_range=d.attack_range,
                            attack_cooldown=d.attack_cooldown, attack_fx=d.attack_fx)
    p.radius = d.radius
    p.spawn_pos = Vec2(pos.x, pos.y)
    p.order = "stop"
    p.max_hp = p.hp = 50000.0
    return p


class Base(unittest.TestCase):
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
        self.match.jungle.update = lambda dt: None
        self.match._update_regen = lambda dt: None
        self.match._tower_fire = lambda s: None
        self.n = 0
        self.u = spawn(self.world, PRIM, Vec2(CX, Y), 0)
        self.level(8)

    def rank_all(self, p):
        for _ in range(20):
            for s in ("R", "Q", "W", "E"):
                if skills.can_rank_up(p, s):
                    skills.rank_up(p, s)

    def level(self, lv, p=None):
        p = p or self.u
        self.match._gain_xp(p, CUMULATIVE_XP[lv] - p.xp + 1.0)
        self.match._update_evolution(0)
        self.rank_all(p)
        p.max_hp = p.hp = 50000.0

    def choose(self, slot, idx, p=None):
        p = p or self.u
        if slot not in p.pending_choices:
            p.pending_choices.append(slot)
        evolution.apply_choice(p, slot, idx)
        self.rank_all(p)
        p.max_hp = p.hp = 50000.0

    def cast(self, slot, x, y=Y, who=None, keep_cd=False):
        who = who or self.u
        ms = who.moveset[slot]
        if not keep_cd:
            ms.cooldown_remaining = 0.0
            who.channel_until = -1.0
        ms.rank = max(1, ms.rank)
        self.match._combat_hash.rebuild(self.world.combatants())
        self.match._cast(who, slot, x, y)

    def tick(self, sec):
        for _ in range(max(1, int(round(sec / DT)))):
            self.n += 1
            self.match.update(DT, self.n)

    def foe(self, x, y=Y, d=FOE):
        return spawn(self.world, d, Vec2(x, y), 1)

    def ally(self, x, y=Y, d=FOE):
        return spawn(self.world, d, Vec2(x, y), 0)

    def cd(self, slot="Q"):
        return self.u.moveset[slot].cooldown_remaining

    def wall(self, x):
        for y in range(40, 56):
            self.grid.tiles[y][x] = 1


class Prim(Base):
    def setUp(self):
        super().setUp()
        self.u.attack_timer = 1e9                # attacchi base solo quando li chiede il test
        self.m = self.match

    def land(self, t, who=None):
        m, u = self.m, who or self.u
        m._combat_hash.rebuild(self.world.combatants())
        power, magic = m._aa_power(u)
        m._aa_land(u, t, {"power": power, "magic": magic, "mult": 1.0, "melee": False,
                          "claws": False})

    def hang(self, x, y=Y):
        """Una bolla già sospesa nel punto."""
        self.cast("Q", x, y)
        self.tick(0.6)
        return self.m.prim_bubbles[-1]


class TestLine(Prim):
    def test_forms_and_types(self):
        self.assertEqual([(e["name"], e["dex"], e["level"]) for e in PRIM.evolutions],
                         [("Popplio", 728, 1), ("Brionne", 729, 4), ("Primarina", 730, 8)])
        self.assertEqual((self.u.dex, self.u.types), (730, ["Water", "Fairy"]))
        self.assertEqual(self.u.passive_id, "spartito")
        q = spawn(self.world, PRIM, Vec2(CX, Y + 5), 0)
        self.level(4, q)
        self.assertEqual((q.dex, q.types), (729, ["Water"]))

    def test_basic_attack_is_special(self):
        self.assertTrue(self.m._aa_power(self.u)[1])


class TestSpartito(Prim):
    def test_one_victim_only(self):
        a, b = self.foe(CX + 2), self.foe(CX + 2, Y + 3)
        self.m._prim_verse(self.u, a)
        self.m._prim_verse(self.u, a)
        self.tick(DT)
        self.assertEqual((self.u.prim_strofe, a.prim_mark, b.prim_mark), (2, 2, 0))
        self.m._prim_verse(self.u, b)            # l'altra azzera tutto e riparte da 1
        self.tick(DT)
        self.assertEqual((self.u.prim_strofe, self.u.prim_victim), (1, b.id))
        self.assertEqual((a.prim_mark, b.prim_mark), (0, 1))
        self.assertLessEqual(sum(1 for p in self.world.pokemons() if p.prim_mark), 1)

    def test_every_hit_keeps_a_single_victim(self):
        foes = [self.foe(CX + 3, Y + dy) for dy in (-3, 0, 3)]
        for i in range(12):
            f = foes[(i * 7) % 3]
            self.cast("Q", f.pos.x, f.pos.y)
            self.tick(0.4)
            self.assertLessEqual(sum(1 for p in self.world.pokemons() if p.prim_mark), 1)

    def test_expire_and_refresh(self):
        a = self.foe(CX + 2)
        self.m._prim_verse(self.u, a)
        self.tick(5.0)
        self.m._prim_verse(self.u, a)
        self.tick(5.0)
        self.assertEqual(self.u.prim_strofe, 2)
        self.tick(1.2)
        self.assertEqual((self.u.prim_strofe, a.prim_mark), (0, 0))

    def test_max_three_and_finale(self):
        a = self.foe(CX + 2)
        for _ in range(5):
            self.m._prim_verse(self.u, a)
        self.assertEqual(self.u.prim_strofe, 3)
        a.hp = 10000.0
        base = self.foe(CX + 2, Y + 2)
        base.hp = 10000.0
        self.land(base)                          # su un altro: Strofe intatte
        self.assertEqual(self.u.prim_strofe, 3)
        plain = 10000.0 - base.hp
        self.land(a)
        extra = 10000.0 - a.hp - plain
        want = self.m._mitigate_hit(self.u, a, 0.20 * (50000.0 - 10000.0 + plain), magic=True)
        self.assertAlmostEqual(extra, want, delta=1.0)
        self.assertEqual(self.u.prim_strofe, 0)
        hp = a.hp
        self.land(a)
        self.assertAlmostEqual(hp - a.hp, plain, delta=1.0)

    def test_minions_and_decoys_give_nothing(self):
        d = self.foe(CX + 2)
        d.is_decoy = True
        self.m._prim_verse(self.u, d)
        self.assertEqual(self.u.prim_strofe, 0)

    def test_kill_and_assist_reset_e(self):
        for assist in (False, True):
            a, mate = self.foe(CX + 2), self.ally(CX + 1, Y + 2)
            self.m._prim_verse(self.u, a)
            self.m._deal_damage(self.u, a, 10.0)
            self.u.moveset["E"].cooldown_remaining = 12.0
            self.m._deal_damage(mate if assist else self.u, a, 1e9)
            self.assertEqual((self.cd("E"), self.u.prim_victim), (0.0, 0))

    def test_kill_after_the_finale_still_resets(self):
        a = self.foe(CX + 2)
        for _ in range(3):
            self.m._prim_verse(self.u, a)
        a.hp = 30000.0
        self.land(a)
        self.u.moveset["E"].cooldown_remaining = 12.0
        self.m._deal_damage(self.u, a, 1e9)
        self.assertEqual(self.cd("E"), 0.0)

    def test_other_kills_do_not_reset(self):
        a, b = self.foe(CX + 2), self.foe(CX + 2, Y + 3)
        self.m._prim_verse(self.u, a)
        self.u.moveset["E"].cooldown_remaining = 12.0
        self.m._deal_damage(self.u, b, 1e9)
        self.assertEqual((self.cd("E"), self.u.prim_strofe), (12.0, 1))


class TestBubble(Prim):
    def test_flies_hangs_and_bursts(self):
        b = self.hang(CX + 4)
        self.assertEqual(b["speed"], 0.0)
        self.assertAlmostEqual(b["pos"].x, CX + 4, delta=0.05)
        f = self.foe(CX + 4)
        self.tick(DT)
        self.assertLess(f.hp, 50000)
        self.assertFalse(self.m.prim_bubbles or self.world.bubbles())
        self.assertEqual(self.u.prim_strofe, 1)

    def test_range_life_and_max(self):
        self.assertAlmostEqual(self.hang(CX + 20)["pos"].x, CX + 6, delta=0.05)
        first = self.m.prim_bubbles[0]
        for y in (Y - 2, Y + 2, Y + 4):
            self.hang(CX + 3, y)
        self.assertEqual(len(self.m.prim_bubbles), 3)
        self.assertNotIn(first, self.m.prim_bubbles)
        self.assertEqual(len(self.world.bubbles()), 3)
        self.tick(8.2)
        self.assertFalse(self.m.prim_bubbles or self.world.bubbles())

    def test_wall_stops_it(self):
        self.wall(int(CX) + 3)
        self.assertLess(self.hang(CX + 6)["pos"].x, CX + 3)

    def test_hits_only_the_first(self):
        a, b = self.foe(CX + 2), self.foe(CX + 4)
        self.cast("Q", CX + 6)
        self.tick(0.6)
        self.assertLess(a.hp, 50000)
        self.assertEqual(b.hp, 50000)

    def test_thick_and_twins(self):
        self.choose("Q", 0)
        f = self.foe(CX + 3)
        self.cast("Q", CX + 3)
        self.tick(0.4)
        self.assertAlmostEqual(f.slow_mult, 0.65, delta=0.01)
        whole = 50000 - f.hp
        self.assertGreater(whole, 0)
        self.setUp()
        self.choose("Q", 1)
        self.hang(CX + 4)
        self.assertEqual(len(self.m.prim_bubbles), 2)
        self.hang(CX + 4, Y + 3)
        self.assertEqual(len(self.m.prim_bubbles), 3)
        mv = self.u.moveset["Q"]
        self.assertEqual(mv.chosen.power_at(4), round(mv.base.power_at(4) * 0.6))

    def test_enemy_basic_attack_breaks_it(self):
        b = self.hang(CX + 5)
        f = self.foe(CX + 9)
        f.attack_range, f.is_bot, gold = 6.0, False, f.gold
        self.m.vision.update(self.world, 1)
        sim = Simulation(self.world, DT, self.m)
        self.assertTrue(self.m._ward_attackable(f, self.world.get(b["wid"])))
        self.assertFalse(self.m._ward_attackable(self.u, self.world.get(b["wid"])))
        sim._apply(AttackCommand(seq=1, entity_id=f.id, target_id=b["wid"]))
        self.tick(1.0)
        self.assertFalse(self.m.prim_bubbles or self.world.bubbles())
        self.assertEqual(f.hp, 50000)            # niente danno, niente oro (solo quello passivo)
        self.assertLess(f.gold - gold, 10)

    def test_bot_breaks_it(self):
        self.hang(CX + 5)
        self.u.pos = Vec2(CX - 12, Y)
        f = self.foe(CX + 7)
        f.is_bot, f.attack_range = True, 5.0
        self.m._bot_utility_step = self.m._ai_bot = lambda *a: None
        self.tick(1.5)
        self.assertFalse(self.world.bubbles())

    def test_not_a_ward(self):
        b = self.hang(CX + 5)
        self.assertEqual(self.world.wards(), [])
        self.assertEqual(self.world.get(b["wid"]).vision, 0.0)

    def test_bubbles_vanish_when_she_dies(self):
        self.choose("R", 1)
        self.hang(CX + 5)
        self.hang(CX + 4, Y + 2)
        self.cast("Q", CX + 5, Y - 3)            # una ancora in volo
        self.cast("R", CX)
        f = self.foe(CX + 1, Y + 4)
        self.m._deal_damage(f, self.u, 1e9)
        self.assertFalse(self.u.alive)
        self.assertFalse(self.m.prim_bubbles or self.m.prim_homing or self.world.bubbles())
        self.assertEqual(self.u.prim_orbit_n, 0)
        f.pos, hp = Vec2(CX + 5, Y), f.hp        # dove c'era una bolla: niente danno
        self.tick(0.5)
        self.assertFalse(self.m.prim_bubbles or self.world.bubbles())
        self.assertGreaterEqual(f.hp, hp)

    def test_dead_mid_burst_does_not_bring_them_back(self):
        self.hang(CX + 5)
        f = self.foe(CX + 3, Y + 2)
        self.m.__dict__["_hit"] = lambda c, *a, **k: self.m._deal_damage(f, c, 1e9)
        self.cast("Q", CX + 3, Y + 2)
        self.tick(0.6)
        self.assertFalse(self.u.alive or self.m.prim_bubbles or self.world.bubbles())


class TestSong(Prim):
    def test_needs_a_target(self):
        self.cast("W", CX + 3)
        self.assertEqual((self.cd("W"), self.u.prim_song_until), (0.0, -1.0))
        self.foe(CX + 8)
        self.cast("W", CX + 8)
        self.assertEqual(self.cd("W"), 0.0)

    def test_sings_then_hits_and_pulls(self):
        self.hang(CX - 3)
        self.hang(CX - 2, Y + 3)
        f, other = self.foe(CX + 4), self.foe(CX + 1, Y - 4)
        self.tick(DT)
        self.cast("W", CX + 4)
        self.tick(1.4)
        self.assertEqual(f.hp, 50000)
        self.assertEqual(len(self.m.prim_bubbles), 2)
        self.tick(0.2)
        self.assertLess(f.hp, 50000)
        self.assertEqual((len(self.m.prim_bubbles), len(self.m.prim_homing)), (0, 2))
        self.assertFalse(self.world.bubbles())
        self.tick(1.2)
        self.assertFalse(self.m.prim_homing)
        self.assertEqual((self.u.prim_strofe, other.hp), (3, 50000))

    def test_only_near_bubbles(self):
        self.hang(CX - 6)
        f = self.foe(CX + 5.5)
        self.tick(DT)
        self.cast("W", CX + 5)
        self.tick(1.6)
        self.assertLess(f.hp, 50000)
        self.assertEqual(len(self.m.prim_bubbles), 1)      # a 11,5 tile dalla vittima

    def test_moves_but_does_nothing_else(self):
        self.foe(CX + 4)
        self.tick(DT)
        self.cast("W", CX + 4)
        self.cast("Q", CX + 4, keep_cd=True)
        self.assertFalse(self.m.prim_bubbles)
        self.assertEqual(self.cd("Q"), 0.0)
        self.assertFalse(self.m._prim_swing_ok(self.u))
        x = self.u.pos.x
        self.u.order, self.u.move_dest = "move", Vec2(CX - 5, Y)
        self.u.set_path([Vec2(CX - 5, Y)])
        self.tick(0.5)
        self.assertLess(self.u.pos.x, x - 1.0)
        self.assertGreater(self.u.prim_song_until, self.m.time)

    def test_stun_interrupts(self):
        f = self.foe(CX + 4)
        self.tick(DT)
        self.cast("W", CX + 4)
        self.tick(0.5)
        self.m._apply_stun(self.u, 0.3)
        self.tick(2.0)
        self.assertEqual((f.hp, self.u.prim_song_until), (50000, -1.0))
        self.assertGreater(self.cd("W"), 0.0)

    def test_escape_beyond_nine_tiles(self):
        f = self.foe(CX + 4)
        self.tick(DT)
        self.cast("W", CX + 4)
        f.pos = Vec2(CX + 10, Y)
        self.tick(1.7)
        self.assertEqual(f.hp, 50000)

    def test_lullaby_needs_three(self):
        for n in (2, 3):
            self.setUp()
            self.choose("W", 0)
            for i in range(n):
                self.hang(CX - 3, Y + 2 * i - 2)
            f = self.foe(CX + 3)
            self.tick(DT)
            self.cast("W", CX + 3)
            self.tick(1.55)
            slept = 0.0
            for _ in range(60):
                self.tick(DT)
                slept += DT * (f.sleep_until > self.m.time)
            if n == 3:
                self.assertAlmostEqual(slept, 1.0, delta=0.1)
            else:
                self.assertEqual(slept, 0.0)

    def test_last_bubble_doubles(self):
        self.choose("W", 1)
        seen = []
        self.hang(CX - 3)
        self.hang(CX - 3, Y + 3)
        self.foe(CX + 3)
        self.tick(DT)
        real = self.m._hit

        def spy(c, mv, rank, t, mult=1.0):
            seen.append((mv.shape, mult))
            return real(c, mv, rank, t, mult=mult)
        self.m.__dict__["_hit"] = spy
        self.cast("W", CX + 3)
        self.tick(2.6)
        self.assertEqual(seen, [("primsong", 1.0), ("primbubble", 1.0), ("primbubble", 2.0)])


class TestStage(Prim):
    def run_to(self, x, y=Y):
        Simulation(self.world, DT, self.m)._apply(MoveCommand(seq=1, entity_id=self.u.id, x=x, y=y))

    def test_speed_and_walls(self):
        self.tick(DT)
        v = self.u.speed
        for x in range(int(CX) + 2, int(CX) + 5):
            self.wall(x)
        self.cast("E", CX)
        self.run_to(CX + 8)
        self.tick(2 * DT)
        self.assertAlmostEqual(self.u.speed, v * 1.4, delta=0.01)
        self.tick(8.0 / (v * 1.4) + 0.1)
        self.assertAlmostEqual(self.u.pos.x, CX + 8, delta=0.3)
        self.assertAlmostEqual(self.u.pos.y, Y, delta=0.1)

    def test_ends_over_a_wall(self):
        for x in range(int(CX) + 1, int(CX) + 9):
            self.wall(x)
        self.cast("E", CX)
        self.run_to(CX + 12)
        self.tick(0.7)
        self.assertFalse(self.grid.is_walkable_point(self.u.pos.x, self.u.pos.y))
        self.run_to(CX - 4)                      # un ordine da sopra il muro vale
        self.assertAlmostEqual(self.u.move_dest.x, CX - 4, delta=0.1)
        self.cast("E", CX, keep_cd=True)          # esce lì sopra: torna a terra accanto
        self.tick(0.1)
        self.assertTrue(self.grid.is_walkable_point(self.u.pos.x, self.u.pos.y))
        self.assertEqual(self.u.air_z, 0.0)

    def seen_by(self, team):
        return self.m.vision.is_enemy_visible(team, self.u.id)

    def test_invisible_beyond_four_tiles(self):
        f = self.foe(CX + 6)
        self.tick(DT)
        self.assertTrue(self.seen_by(1))
        self.cast("E", CX)
        self.tick(DT)
        self.assertFalse(self.seen_by(1))
        f.pos = Vec2(CX + 3.8, Y)
        self.tick(DT)
        self.assertTrue(self.seen_by(1))
        f.pos = Vec2(CX + 4.3, Y)
        self.tick(DT)
        self.assertFalse(self.seen_by(1))
        self.tick(2.6)
        self.assertTrue(self.seen_by(1))

    def test_server_decides_invisibility(self):
        """Il pacchetto dei nemici non contiene lei, né i suoi stati, né i suoi eventi."""
        self.foe(CX + 6)
        self.tick(DT)
        self.assertIn(self.u.id, capture_team(self.m, 1))
        self.cast("E", CX)
        self.tick(DT)
        self.assertNotIn(self.u.id, capture_team(self.m, 1))
        self.assertNotIn(self.u.id, capture_team_visual(self.m, 1)["u"])
        self.assertFalse(fx_visible(self.m, 1, {"eid": self.u.id, "anim": "Walk"}))
        self.assertIn(self.u.id, capture_team(self.m, 0))        # la sua squadra sì
        self.assertIn("prim_stage_until", capture_team_visual(self.m, 0)["u"][self.u.id])

    def test_damage_pops_it(self):
        f = self.foe(CX + 3)
        w = self.world.spawn_wild(Vec2(CX - 3, Y), "camp", 100.0, 1.0, 1.0, 1.0, 1.0, 1)
        self.cast("E", CX)
        self.m._deal_damage(w, self.u, 10.0)     # neutrali e minion no
        self.assertGreater(self.u.prim_stage_until, self.m.time)
        self.m._apply_shield(self.u, 500.0, 5.0)
        self.m._deal_damage(f, self.u, 10.0)     # anche se lo scudo assorbe
        self.assertLess(self.u.prim_stage_until, self.m.time)
        self.assertGreater(self.cd("E"), 5.0)

    def test_cooldown_and_early_exit(self):
        self.cast("E", CX)
        self.assertEqual(self.cd("E"), 0.0)
        self.tick(1.0)
        self.cast("E", CX, keep_cd=True)
        self.assertLess(self.u.prim_stage_until, self.m.time)
        cd = self.u.moveset["E"].chosen.cooldown_at(self.u.moveset["E"].rank)
        self.assertAlmostEqual(self.cd("E"), cd - 1.0, delta=0.1)

    def test_casting_leaves_the_bubble(self):
        self.cast("E", CX)
        self.cast("Q", CX + 3)
        self.assertLess(self.u.prim_stage_until, self.m.time)
        self.assertEqual(len(self.m.prim_bubbles), 1)

    def test_attack_order_leaves_only_in_reach(self):
        f = self.foe(CX + 3)
        self.tick(DT)
        self.cast("E", CX)
        self.assertFalse(self.m._prim_swing_ok(self.u))
        self.u.order, self.u.order_target_id = "attack", f.id
        f.pos = Vec2(CX + 12, Y)
        self.assertFalse(self.m._prim_swing_ok(self.u))
        f.pos = Vec2(CX + 3, Y)
        self.assertTrue(self.m._prim_swing_ok(self.u))
        self.assertLess(self.u.prim_stage_until, self.m.time)

    def test_surprise(self):
        self.choose("E", 0)
        f = self.foe(CX + 3)
        self.cast("E", CX)
        self.tick(1.0)
        self.cast("E", CX, keep_cd=True)
        self.cast("Q", CX + 3)
        self.tick(0.4)
        self.assertEqual(self.u.prim_strofe, 2)
        self.cast("Q", CX + 3)
        self.tick(0.4)
        self.assertEqual(self.u.prim_strofe, 3)
        self.setUp()
        self.choose("E", 0)
        f = self.foe(CX + 3)
        self.cast("E", CX)
        self.cast("E", CX, keep_cd=True)
        self.land(f)                             # il primo colpo può essere un attacco base
        self.assertEqual(self.u.prim_strofe, 2)

    def test_encore_once(self):
        self.choose("E", 1)
        f = self.foe(CX + 3)
        self.cast("E", CX)
        self.m._deal_damage(f, self.u, 10.0)     # scoppiata: il rientro resta
        self.assertEqual(self.cd("E"), 0.0)
        self.tick(1.0)
        self.cast("E", CX, keep_cd=True)
        self.assertGreater(self.u.prim_stage_until, self.m.time)
        self.cast("E", CX, keep_cd=True)
        self.assertGreater(self.cd("E"), 5.0)    # una volta sola
        self.setUp()
        self.choose("E", 1)
        self.cast("E", CX)
        self.cast("E", CX, keep_cd=True)
        self.tick(3.9)
        self.assertEqual(self.cd("E"), 0.0)
        self.tick(0.3)
        self.assertGreater(self.cd("E"), 5.0)    # finestra scaduta

    def test_prediction_flies_straight(self):
        for x in range(int(CX) + 2, int(CX) + 5):
            self.wall(x)
        mm = MovementModel(self.grid)
        self.assertGreater(len(mm.plan((CX, Y), P.CMD_MOVE, (CX + 8, Y))), 1)
        mm.fly = True
        path = mm.plan((CX, Y), P.CMD_MOVE, (CX + 8, Y))
        self.assertEqual(path, (fly_dest(self.grid, (CX, Y), (CX + 8, Y)),))
        pos = (CX, Y)
        for _ in range(60):
            pos, path, _f = mm.advance(pos, path, 6.0, DT)
        self.assertAlmostEqual(pos[0], CX + 8, delta=0.1)


class TestUltimates(Prim):
    def test_solo_blocks_heals_and_shields(self):
        self.choose("R", 0)
        f = self.foe(CX + 3)
        mate = self.foe(CX + 5)
        self.tick(DT)
        self.cast("R", CX + 3)
        f.hp = 1000.0
        self.m._give_heal(mate, f, 500.0)
        self.m._apply_shield(f, 300.0, 5.0)
        self.assertEqual((f.hp, f.shield), (1000.0, 0.0))
        f.spawn_pos = Vec2(f.pos.x, f.pos.y)
        type(self.m)._update_regen(self.m, 1.0)                  # nemmeno la fontana
        self.assertEqual(f.hp, 1000.0)
        self.assertFalse(self.m._immobile(f))
        self.tick(2.6)
        self.m._give_heal(mate, f, 500.0)
        self.assertGreater(f.hp, 1000.0)

    def test_solo_hides_from_teammates_only(self):
        self.choose("R", 0)
        f, mate = self.foe(CX + 3), self.foe(CX + 5)
        self.tick(DT)
        self.cast("R", CX + 3)
        m = self.m
        hid = m.prim_isolated(1, mate.id)
        self.assertEqual((hid, m.prim_isolated(1, f.id), m.prim_isolated(0, self.u.id)),
                         ({f.id}, frozenset(), frozenset()))
        self.assertNotIn(f.id, capture_team(m, 1, hidden=hid))
        self.assertIn(f.id, capture_team(m, 1))
        self.assertIn(f.id, capture_team(m, 0))                  # chi la caccia la vede
        self.assertNotIn(f.id, capture_visual(m, 1, mate)["u"])
        self.assertIn(f.id, capture_visual(m, 1, f)["u"])
        self.assertFalse(fx_visible(m, 1, {"eid": f.id, "anim": "Walk"}, hid))
        self.assertTrue(fx_visible(m, 1, {"eid": f.id, "anim": "Walk"}))

    def test_solo_range_target_and_her_death(self):
        self.choose("R", 0)
        self.foe(CX + 8)
        self.tick(DT)
        self.cast("R", CX + 8)
        self.assertEqual(self.cd("R"), 0.0)
        f = self.foe(CX + 3)
        self.tick(DT)
        self.cast("R", CX + 3)
        self.assertTrue(self.m._prim_solo(f))
        self.m._deal_damage(f, self.u, 1e9)
        self.assertFalse(self.m._prim_solo(f))

    def test_grand_finale(self):
        self.choose("R", 1)
        self.hang(CX - 3)
        f = self.foe(CX + 1)                     # dentro l'orbita: non scoppiano
        self.cast("R", CX)
        self.tick(0.5)
        self.assertEqual((self.u.prim_orbit_n, f.hp), (5, 50000))
        self.assertEqual(len(self.m.prim_bubbles), 1)
        self.cast("W", CX + 1)
        self.tick(1.55)
        self.assertEqual((self.u.prim_orbit_n, len(self.m.prim_homing) >= 4), (0, True))
        hp = f.hp
        self.tick(2.0)
        self.assertLess(f.hp, hp)                # le bolle lanciate fanno danno
        self.tick(1.5)
        self.assertEqual(self.u.prim_strofe, 3)

    def test_grand_finale_expires(self):
        self.choose("R", 1)
        self.cast("R", CX)
        self.tick(5.1)
        self.assertEqual(self.u.prim_orbit_n, 0)


class TestNet(Prim):
    def test_lists_and_codec(self):
        self.foe(CX + 5, Y + 1)
        b = self.hang(CX + 4, Y - 1)
        self.tick(DT)
        for team in (0, 1):
            v = capture_team_visual(self.m, team)
            self.assertEqual(len(v["prim_bubbles"]), 1)
            self.assertNotIn("mv", v["prim_bubbles"][0])
            P.pack_vis(*P.vis_delta(P.vis_items(v), None), full=True, vseq=1)
        ents = capture_team(self.m, 1)
        self.assertTrue(ents[b["wid"]][P.E_EXTRA] & P.WARD_BUBBLE)
        self.m._prim_verse(self.u, next(p for p in self.world.pokemons() if p.team == 1))
        self.tick(DT)
        foe = next(p for p in self.world.pokemons() if p.team == 1)
        self.assertEqual(capture_team_visual(self.m, 1)["u"][foe.id]["prim_mark"], 1)


class TestBot(Base):
    def test_ranks_every_move_then_song(self):
        """I bot della linea hanno il Canto già ai primi livelli."""
        for level in (3, 7):
            p = spawn(self.world, PRIM, Vec2(CX, Y + 6), 0)
            p.level = level
            self.match._bot_spend_points(p)
            self.assertEqual(skills.available_points(p), 0)
            for slot in "QWE":
                self.assertGreater(p.moveset[slot].rank, 0, (level, slot))


if __name__ == "__main__":
    unittest.main()
