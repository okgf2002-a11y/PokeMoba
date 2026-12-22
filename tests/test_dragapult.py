"""Linea Dreepy: Equipaggio, Dragofrecce, Spettrovento, Intangibile, Stormo e
Bombardamento (engine/dragapult.py)."""
import os
import random
import unittest

from engine import evolution, skills
from engine.content import load_map, load_pokemon_def as load_pokemon
from engine.dragapult import crew_max
from engine.match import Match
from engine.stats import CUMULATIVE_XP
from engine.vec import Vec2
from engine.world import World
from net.visual import capture_team_visual

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DT = 1.0 / 30.0
Y, CX = 47.5, 30.5


def _load(*parts):
    return load_pokemon(os.path.join(ROOT, *parts))


def poke(name):
    return _load("data", "pokemon", name + ".json")


DRAG = poke("dreepy")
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
        self.u = spawn(self.world, DRAG, Vec2(CX, Y), 0)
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


class TestCrew(Base):
    def out(self, p=None):
        p = p or self.u
        m = self.match
        return sum(o["caster_id"] == p.id and not o.get("free")
                   for lst in (m.drag_shots, m.drag_ground, m._drag_queue) for o in lst)

    def check(self):
        self.assertLessEqual(self.u.drag_aboard + self.out(), crew_max(self.u.level))
        self.assertGreaterEqual(self.u.drag_aboard, 0)

    def test_line(self):
        self.assertEqual([(e["level"], e["dex"]) for e in DRAG.evolutions],
                         [(1, 885), (4, 886), (8, 887)])
        self.assertEqual((self.u.dex, self.u.attack_range, self.u.types), (887, 6.5, ["Dragon", "Ghost"]))
        self.assertEqual(DRAG.recommended_items, ["choice_band", "quick_claw", "iron_plate", "zoom_lens"])
        ids = [m["id"] for s in DRAG.moves.values()
               for m in ([s["base"]] if s.get("base") else []) + s["upgrades"]]
        self.assertEqual(len(ids), 11)
        self.assertTrue(all(i.startswith("dragapult_") for i in ids))

    def test_max_by_level(self):
        self.assertEqual([crew_max(lv) for lv in (1, 3, 4, 7, 8, 11, 12, 18)],
                         [1, 1, 2, 2, 3, 3, 4, 4])
        self.tick(DT)
        self.assertEqual(self.u.drag_aboard, 3)
        self.level(12)
        self.tick(DT)
        self.assertEqual(self.u.drag_aboard, 4)

    def test_bonuses(self):
        m, u = self.match, self.u
        self.tick(DT)
        full, sp = m._eff_attack_speed(u), u.speed
        u.drag_aboard = 0
        self.assertAlmostEqual(full / m._eff_attack_speed(u), (1 + u.as_bonus + .3) / (1 + u.as_bonus), places=3)
        self.assertEqual(m._drag_aa_mult(u), 1.0)
        m._update_status(DT)
        self.assertAlmostEqual(sp / u.speed, 1 - 0.18, places=4)
        u.drag_aboard = 3
        self.assertAlmostEqual(m._drag_aa_mult(u), 1.12)

    def test_never_over_the_max(self):
        """Lanci, richiami, livelli, morti a caso: la somma non sfora mai."""
        self.choose("Q", 0)
        self.choose("W", 1)
        self.foe(CX + 5)
        self.foe(CX + 6, Y + 1.5)
        rng = random.Random(3)
        for i in range(400):
            if rng.random() < 0.2:
                self.cast("Q", CX + 5, Y + rng.uniform(-4, 4))
            if rng.random() < 0.05:
                self.cast("W", CX + 5)
            if i == 150:
                self.level(12)
            if rng.random() < 0.2:
                self.u.pos = Vec2(CX + rng.uniform(-1, 1), Y)
            self.tick(DT)
            self.check()
        self.assertEqual(self.u.drag_aboard + self.out(), 4)

    def test_lands_and_returns_after_six_seconds(self):
        self.cast("Q", CX - 9)                    # nessuno sulla linea
        self.assertEqual(self.u.drag_aboard, 1)
        self.tick(0.8)
        self.assertEqual(len(self.match.drag_ground), 2)
        for g in self.match.drag_ground:
            self.assertAlmostEqual(g["c"].x, CX - 9, delta=0.1)
        self.tick(5.5)
        self.assertEqual(self.u.drag_aboard, 1)
        self.tick(0.6)
        self.assertEqual((self.u.drag_aboard, self.match.drag_ground), (3, []))

    def test_walk_over_picks_up(self):
        self.cast("Q", CX - 9)
        self.tick(0.9)
        self.u.pos = Vec2(CX - 8.6, Y)
        self.tick(DT)
        self.assertEqual(self.u.drag_aboard, 3)

    def test_death_brings_all_aboard(self):
        self.cast("Q", CX - 9)
        self.tick(0.9)
        self.cast("Q", CX - 9)                    # uno a terra, uno ancora in volo
        self.tick(DT)
        self.assertEqual(self.u.drag_aboard, 0)
        self.match._on_death(self.u, None)
        self.tick(DT)
        self.assertEqual((self.u.drag_aboard, self.out()), (3, 0))

    def test_slower_than_ninjask(self):
        nin = spawn(self.world, poke("nincada"), Vec2(CX, Y + 5), 0)
        for lv in (8, 10, 12, 15):
            self.level(lv)
            self.level(lv, nin)
            self.assertEqual(nin.name, "Ninjask")
            self.assertLess(self.u.move_speed_base, nin.move_speed_base)   # anche a bordo vuoto
            self.tick(DT)
            self.assertLess(self.u.speed, nin.speed)


class TestMoves(Base):
    def test_darts_need_crew(self):
        self.level(8)
        self.cast("Q", CX - 9)
        self.cast("Q", CX - 9)
        self.assertEqual(self.u.drag_aboard, 0)
        self.cast("Q", CX - 9)
        self.assertEqual(self.cd("Q"), 0.0)       # non parte, ricarica non spesa

    def test_both_hit_the_first(self):
        a, b = self.foe(CX + 5), self.foe(CX + 7)
        self.cast("Q", CX + 9)
        self.tick(0.7)
        self.assertLess(a.hp, 50000.0)
        self.assertEqual(b.hp, 50000.0)
        one = self.hits(a)
        self.assertEqual(one, 2)
        self.assertEqual(len(self.match.drag_ground), 2)

    def hits(self, e):
        return sum(1 for ev in self.log if ev.get("fx") == "dragdarthit" and ev.get("tgt") == e.id)

    def tick(self, sec):
        self.log = getattr(self, "log", [])
        for _ in range(max(1, int(round(sec / DT)))):
            super().tick(DT)
            self.log += list(self.match.fx_events)
            self.match.fx_events.clear()

    def test_split(self):
        self.choose("Q", 0)
        for x in (1.5, 6.0):                      # secondo Dreepy in partenza o già in volo
            self.setUp()
            self.log = []
            self.choose("Q", 0)
            a, b = self.foe(CX + x), self.foe(CX + x, Y + 2.5)
            far = self.foe(CX + x, Y - 5)
            self.tick(DT)
            self.cast("Q", CX + 9)
            self.tick(0.8)
            self.assertEqual((self.hits(a), self.hits(b), self.hits(far)), (1, 1, 0))

    def test_focus(self):
        q = DRAG.moves["Q"]
        self.assertAlmostEqual(q["upgrades"][1]["power"][3] / q["base"]["power"][3], 1.3, delta=0.02)
        self.assertAlmostEqual(q["upgrades"][1]["ratio"] / q["base"]["ratio"], 1.3)
        self.choose("Q", 1)
        a = self.foe(CX + 5)
        self.cast("Q", CX + 9)
        for _ in range(30):
            self.tick(DT)
            if self.hits(a) == 1:
                a.pos = Vec2(CX + 5, Y + 2)       # si sposta: il secondo lo insegue
        self.assertEqual(self.hits(a), 2)

    def test_wall_stops_darts(self):
        self.wall(int(CX + 4))
        e = self.foe(CX + 7)
        self.cast("Q", CX + 9)
        self.tick(0.8)
        self.assertEqual(e.hp, 50000.0)
        for g in self.match.drag_ground:
            self.assertTrue(self.grid.is_walkable_point(g["c"].x, g["c"].y))

    def test_wind(self):
        self.u.attack_timer = 1e9                 # solo il vento
        a, out = self.foe(CX + 2.5), self.foe(CX - 2.5)
        self.cast("W", CX + 3)
        self.tick(0.5)
        self.assertAlmostEqual(a.pos.x, CX + 4.5, delta=0.15)
        self.assertEqual(out.hp, 50000.0)
        self.assertLess(a.slow_until, self.match.time)

    def test_brivido(self):
        self.choose("W", 0)
        a = self.foe(CX + 2.5)
        self.cast("W", CX + 3)
        self.assertAlmostEqual(a.slow_mult, 0.65)
        self.assertAlmostEqual(a.slow_until - self.match.time, 2.0, delta=0.05)

    def test_recall_hurts_on_the_way(self):
        self.choose("W", 1)
        self.cast("Q", CX - 9)
        self.tick(0.9)
        e = self.foe(CX - 5)
        self.cast("W", CX + 3)                    # il cono va dall'altra parte
        self.assertEqual(self.match.drag_ground, [])
        self.tick(0.8)
        self.assertLess(e.hp, 50000.0)
        self.assertEqual((self.u.drag_aboard, self.match.drag_shots), (3, []))

    def test_phase(self):
        e = self.foe(CX + 1)
        self.cast("E", CX)
        self.tick(DT)
        self.assertTrue(self.u.ghost)
        self.assertTrue(self.match._cinc_dodge(e, self.u))
        self.assertTrue(self.match._hit(e, self.u.moveset["Q"].base, 1, self.u))   # le mosse no
        self.assertLess(self.u.hp, 50000.0)
        self.tick(1.05)
        self.assertFalse(self.u.ghost)
        self.assertFalse(self.match._cinc_dodge(e, self.u))

    def test_clear_body(self):
        self.choose("E", 0)
        self.match._apply_slow(self.u, 0.5, 5.0)
        self.cast("E", CX)
        self.assertEqual(self.u.slow_mult, 1.0)
        self.match._apply_slow(self.u, 0.5, 1.0)
        self.assertEqual(self.u.slow_mult, 1.0)
        self.tick(2.1)
        self.match._apply_slow(self.u, 0.5, 1.0)
        self.assertEqual(self.u.slow_mult, 0.5)

    def test_hunt_range(self):
        self.choose("E", 1)
        r = self.match._auto_reach(self.u)
        self.cast("E", CX)
        self.assertAlmostEqual(self.match._auto_reach(self.u), r + 1.0)
        e = self.foe(CX + 5)
        snap = lambda: self.match._aa_release(self.u, e)
        for _ in range(3):
            self.assertAlmostEqual(self.match._auto_reach(self.u), r + 1.0)
            snap()
        self.assertAlmostEqual(self.match._auto_reach(self.u), r)

    def test_hunt_range_is_used(self):
        """La portata in più vale anche per decidere se attaccare, non solo sulla carta."""
        self.choose("E", 1)
        e = self.foe(CX + 7.0 + self.u.radius)
        self.assertFalse(self.match._within_attack(self.u, e))
        self.cast("E", CX)
        self.assertTrue(self.match._within_attack(self.u, e))


class TestUltimates(Base):
    def test_swarm(self):
        self.choose("R", 0)
        e = self.foe(CX + 5)
        self.cast("R", CX)
        self.assertAlmostEqual(self.u.drag_swarm_until - self.match.time, 6.0)
        for i in range(1, 7):
            self.match._aa_release(self.u, e)
            self.assertEqual(len(self.match.drag_shots), i // 3)
        ex = self.match.drag_shots[0]
        self.assertEqual((ex["mv"].ratio, ex["mv"].onhit), (0.5, 0.35))
        self.tick(0.5)
        self.assertEqual((self.u.drag_aboard, self.match.drag_ground), (3, []))
        self.u.drag_swarm_until = -1.0
        for _ in range(3):
            self.match._aa_release(self.u, e)
        self.assertEqual(self.match.drag_shots, [])

    def bomb(self):
        self.choose("R", 1)
        e = self.foe(CX + 12)
        self.cast("R", CX + 12)
        return e

    def test_bombs(self):
        e = self.bomb()
        hp, drops = e.hp, 0
        self.u.order, self.u.path = "move", [Vec2(CX - 5, Y)]
        for _ in range(66):
            self.tick(DT)
            drops, hp = drops + (e.hp < hp), e.hp
        self.assertEqual(drops, 4)
        self.assertEqual((self.match.drag_bombs, self.u.drag_aboard), ([], 3))

    def test_range_and_still(self):
        self.choose("R", 1)
        self.cast("R", CX - 19)
        self.assertAlmostEqual(self.match.drag_bombs[0]["c"].x, CX - 13)
        self.u.order, self.u.path = "move", [Vec2(CX + 5, Y)]
        self.tick(1.5)
        self.assertAlmostEqual(self.u.pos.x, CX, delta=0.05)

    def test_control_interrupts(self):
        m = self.match
        for hit in (lambda: m._apply_stun(self.u, 0.5), lambda: m._apply_silence(self.u, 1.0),
                    lambda: m._apply_fear(self.u, Vec2(CX + 2, Y), 1.0),
                    lambda: m._glim_shove(self.u, Vec2(CX + 2, Y), 2.0)):
            self.bomb()
            self.tick(0.6)
            hit()
            self.tick(0.3)
            self.assertEqual(m.drag_bombs, [])
            self.assertLessEqual(self.u.channel_until, m.time)
            self.tick(1.5)
            self.u.pos = Vec2(CX, Y)

    def test_enemies_see_it(self):
        self.bomb()
        m = self.match
        m.vision.visible_enemies = {0: set(), 1: set()}
        vis = capture_team_visual(m, 1)
        self.assertIn("drag_bombs", str(vis))


class TestBot(Base):
    def test_bot(self):
        e = self.foe(CX + 6)
        self.tick(DT)
        self.assertTrue(self.match._bot_drag_cast(self.u, e))
        self.assertEqual(self.u.pending_cast[0], "Q")


if __name__ == "__main__":
    unittest.main()
