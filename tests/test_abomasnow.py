"""Linea Snover: Bufera Personale, Semebomba, Assorbilinfa, Sentiero Innevato, Grande
Inverno e Velaurora (engine/abomasnow.py)."""
import os
import random
import unittest

from engine import evolution, skills
from engine.content import load_map, load_pokemon_def as load_pokemon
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


ABO = poke("snover")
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
        self.u = spawn(self.world, ABO, Vec2(CX, Y), 0)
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


class Line(Base):
    def fight(self):
        self.match._abo_fight(self.u)

    def stay(self, f, sec, keep=True):
        """`f` resta dov'è, la bufera resta accesa; ritorna i colpi (tempo, danno)."""
        hits, hp = [], f.hp
        for _ in range(int(round(sec / DT))):
            if keep:
                self.fight()
            f.stop()
            self.u.stop()
            self.u.aa_active = f.aa_active = False
            self.u.target_id = f.target_id = None
            self.tick(DT)
            if f.hp < hp - 1e-6:
                hits.append((self.match.time, hp - f.hp))
            hp = f.hp
        return hits

    def still(self, *us):
        for q in us or (self.u,):
            q.attack_timer = 1e9
            q.order = "stop"


class TestStorm(Line):
    def test_line(self):
        self.assertEqual([(e["level"], e["dex"]) for e in ABO.evolutions], [(1, 459), (8, 460)])
        self.assertEqual((self.u.dex, self.u.types, self.u.ranged), (460, ["Grass", "Ice"], False))
        self.assertEqual(ABO.recommended_items,
                         ["honey", "charcoal", "big_root", "leftovers", "never_melt_ice"])
        ids = [m["id"] for s in ABO.moves.values()
               for m in ([s["base"]] if s.get("base") else []) + s["upgrades"]]
        self.assertEqual(len(ids), 11)
        self.assertTrue(all(i.startswith("abomasnow_") for i in ids))
        self.assertTrue(self.match._aa_power(self.u)[1])      # attacchi base speciali

    def test_on_while_fighting_and_three_seconds_after(self):
        self.still()
        self.tick(1.0)
        self.assertEqual(self.u.abo_radius, 0.0)
        self.fight()
        self.tick(2.8)
        self.assertEqual(self.u.abo_radius, 3.0)
        self.tick(0.4)
        self.assertEqual(self.u.abo_radius, 0.0)

    def test_taking_damage_turns_it_on(self):
        f = self.foe(CX + 8)
        self.still(self.u, f)
        self.match._deal_damage(f, self.u, 10.0)
        self.tick(DT)
        self.assertEqual(self.u.abo_radius, 3.0)

    def test_own_ticks_do_not_keep_it_on(self):
        f = self.foe(CX + 2)
        self.still(self.u, f)
        self.fight()
        hits = self.stay(f, 6.0, keep=False)
        self.assertGreaterEqual(len(hits), 3)
        self.assertEqual(self.u.abo_radius, 0.0)

    def test_ramp_to_75(self):
        f = self.foe(CX + 2)
        self.still(self.u, f)
        d = [h[1] for h in self.stay(f, 8.2)]
        self.assertEqual(len(d), 9)
        for i, v in enumerate(d):
            self.assertAlmostEqual(v / d[0], 1.0 + min(0.75, 0.15 * i), places=2)

    def test_resets_after_two_seconds_out(self):
        f = self.foe(CX + 2)
        self.still(self.u, f)
        d = [h[1] for h in self.stay(f, 4.2)]
        f.pos = Vec2(CX + 8, Y)
        self.assertEqual(self.stay(f, 1.5), [])
        f.pos = Vec2(CX + 2, Y)
        back = self.stay(f, 0.2)
        self.assertGreater(back[0][1], d[-1] * 1.01)          # 1,5 s fuori: continua
        f.pos = Vec2(CX + 8, Y)
        self.stay(f, 2.1)
        self.assertEqual(f.abo_chill, 0)
        f.pos = Vec2(CX + 2, Y)
        self.assertAlmostEqual(self.stay(f, 0.2)[0][1], d[0], places=3)   # riparte

    def test_no_faster_by_stepping_out_and_in(self):
        f = self.foe(CX + 2)
        self.still(self.u, f)
        n = 0
        for i in range(30):
            f.pos = Vec2(CX + (2 if i % 2 else 8), Y)
            n += len(self.stay(f, 0.1))
        self.assertLessEqual(n, 3)

    def test_wild_bonus(self):
        a = self.foe(CX + 1.5)
        a.types = []
        m = self.match
        calls = []
        m._deal_damage = lambda s, t, amt, **k: calls.append(amt)
        m._mitigate_hit = lambda c, t, raw, **k: raw
        from engine.entities import Wild
        w = Wild.__new__(Wild)
        w.pos, w.id = Vec2(CX, Y), 999999
        m._abo_storm_hit(self.u, a, 0)
        m._abo_storm_hit(self.u, w, 0)
        self.assertAlmostEqual(calls[1] / calls[0], 1.5 / m.types.moba_multiplier("Ice", []))

    def test_sun_shrinks_and_never_freezes(self):
        f = self.foe(CX + 1)
        self.still(self.u, f)
        self.match.jungle.weather = "sun"
        self.stay(f, 5.0)
        self.assertEqual(self.u.abo_radius, 2.0)
        self.assertLessEqual(f.frozen_until, self.match.time)
        self.assertEqual(self.match.jungle.weather, "sun")

    def test_charcoal_and_storm_apart(self):
        self.u.items = ["charcoal"]
        f = self.foe(CX + 2)
        self.still(self.u, f)
        self.stay(f, 3.0)
        self.assertLess(f.ember_until, 0.0)                   # la bufera non brucia
        self.tick(3.2)
        self.assertEqual(self.u.abo_radius, 0.0)
        f.ember_until, f.ember_src = self.match.time + 3.0, self.u.id
        hp = f.hp
        self.tick(1.0)
        self.assertLess(f.hp, hp)
        self.assertEqual(self.u.abo_radius, 0.0)              # la bruciatura non la accende
        self.cast("W", CX)
        self.assertGreater(f.ember_until, self.match.time)    # una mossa vera sì

    def test_death_ends_it_at_once(self):
        self.choose("R", 0)
        f, a = self.foe(CX + 2), self.foe(CX + 7)
        self.still(self.u, f, a)
        self.cast("R", CX)
        self.stay(f, 3.5)
        self.assertEqual(self.u.abo_radius, 6.0)
        self.match._deal_damage(a, self.u, 1e9)
        self.assertFalse(self.u.alive)
        self.assertEqual((self.u.abo_radius, self.match.abo_storms), (0.0, []))
        hp = f.hp
        self.tick(2.0)
        self.assertEqual((f.hp, self.match.abo_storms, f.abo_chill), (hp, [], 0))


class TestMoves(Line):
    def test_seed(self):
        near, far = self.foe(CX + 6), self.foe(CX + 9.5)
        self.still(self.u, near, far)
        self.cast("Q", CX + 12)                               # oltre la gittata: a 6 tile
        self.assertAlmostEqual(self.match.abo_seeds[0]["c"].x, CX + 6)
        self.tick(0.4)
        self.assertEqual(near.hp, 50000.0)
        self.tick(0.2)
        self.assertLess(near.hp, 50000.0)
        self.assertEqual((far.hp, self.match.abo_seeds), (50000.0, []))

    def test_roots_only_the_center(self):
        self.choose("Q", 0)
        a, b = self.foe(CX + 4), self.foe(CX + 5.7)
        self.still(self.u, a, b)
        self.cast("Q", CX + 4)
        self.tick(0.55)
        self.assertGreater(a.root_until, self.match.time + 0.8)
        self.assertLess(b.root_until, self.match.time)
        self.assertLess(b.hp, 50000.0)

    def test_twin_seed(self):
        self.choose("Q", 1)
        a = self.foe(CX + 5)
        self.still(self.u, a)
        self.cast("Q", CX + 5)
        self.tick(0.55)
        one = 50000.0 - a.hp
        self.tick(0.9)
        self.assertAlmostEqual(50000.0 - a.hp, one)
        self.tick(0.15)
        self.assertAlmostEqual((50000.0 - a.hp - one) / one, 0.6, places=2)
        self.assertEqual(self.match.abo_seeds, [])

    def leech(self):
        f = self.foe(CX + 2.5)
        self.still(self.u, f)
        self.u.hp = 1000.0
        self.cast("W", CX)
        return (self.u.hp - 1000.0) / (50000.0 - f.hp)

    def test_leech(self):
        out = self.foe(CX + 5)
        self.assertAlmostEqual(self.leech(), 0.30, places=3)
        self.assertEqual(out.hp, 50000.0)
        self.tick(DT)
        self.assertEqual(self.u.abo_radius, 3.0)              # la accende

    def test_leech_deep(self):
        self.choose("W", 0)
        self.assertAlmostEqual(self.leech(), 0.45, places=3)

    def test_bark(self):
        d = self.u.eff_defense()
        self.choose("W", 1)
        self.cast("W", CX)
        self.tick(DT)
        self.assertAlmostEqual(self.u.eff_defense() / d, 1.25, places=3)
        self.tick(3.1)
        self.assertAlmostEqual(self.u.eff_defense(), d)

    def walk(self, sec=1.0):
        for _ in range(int(sec / DT)):
            self.u.pos = Vec2(self.u.pos.x + 0.12, Y)
            self.tick(DT)

    def test_trail(self):
        self.still()
        self.tick(DT)
        v = self.u.speed
        self.cast("E", CX)
        self.tick(DT)
        self.assertAlmostEqual(self.u.speed / v, 1.35, places=3)
        self.walk()
        f, a = self.foe(CX + 1), self.ally(CX + 1)
        self.still(f, a)
        self.tick(2 * DT)
        self.assertAlmostEqual(f.slow_mult, 0.75)
        self.assertLess(a.abo_path_until, self.match.time)
        self.tick(3.5)
        self.assertEqual((self.match.abo_trails, f.slow_mult), ([], 1.0))

    def test_shared_path(self):
        self.choose("E", 0)
        a = self.ally(CX + 1)
        self.still(self.u, a)
        self.tick(DT)
        v = a.speed
        self.cast("E", CX)
        self.walk()
        self.assertAlmostEqual(a.speed / v, 1.2, places=3)

    def test_ice_punch(self):
        self.choose("E", 1)
        f = self.foe(CX + 1.2)
        self.still(self.u, f)
        self.cast("E", CX)
        for want in (True, False):
            f.stun_until = -1.0
            self.match._aa_land(self.u, f, self.match._aa_snapshot(self.u, f))
            self.assertEqual(f.stun_until > self.match.time + 0.5, want)


class TestUlt(Line):
    def radii(self, sec):
        out = []
        for _ in range(int(round(sec / DT))):
            self.tick(DT)
            out.append(self.u.abo_radius)
        return out

    def test_winter_radius(self):
        self.choose("R", 0)
        self.still()
        self.cast("R", CX)
        r = self.radii(10.0)
        self.assertLess(r[0], 3.1)
        self.assertAlmostEqual(r[29], 4.0, places=1)
        self.assertAlmostEqual(r[95], 6.0)
        self.assertLessEqual(max(r), 6.0)
        self.assertAlmostEqual(r[int(8.5 / DT)], 4.5, delta=0.15)   # torna normale in 1 s
        self.assertLessEqual(r[-1], 3.0)

    def test_winter_recast_never_over_six(self):
        self.choose("R", 0)
        self.still()
        top = 0.0
        for _ in range(4):
            self.cast("R", CX)
            top = max(top, *self.radii(5.0))
        self.assertLessEqual(top, 6.0)

    def test_winter_in_the_sun(self):
        self.choose("R", 0)
        self.still()
        self.match.jungle.weather = "sun"
        self.cast("R", CX)
        self.assertAlmostEqual(max(self.radii(7.0)), 4.0)

    def test_winter_effects(self):
        self.choose("R", 0)
        f = self.foe(CX + 2)
        self.still(self.u, f)
        self.tick(DT)
        d, s, v = self.u.eff_defense(), self.u.eff_sp_defense(), self.u.speed
        self.cast("R", CX)
        self.tick(2 * DT)
        self.assertAlmostEqual(self.u.eff_defense() / d, 1.3, places=3)
        self.assertAlmostEqual(self.u.eff_sp_defense() / s, 1.3, places=3)
        self.assertAlmostEqual(self.u.speed / v, 0.7, places=3)
        self.assertAlmostEqual(f.slow_mult, 0.8)
        self.cast("E", CX)
        self.tick(DT)
        self.assertAlmostEqual(self.u.speed / v, 0.7 * 1.15, places=3)
        self.match._apply_slow(self.u, 0.6, 1.0)
        self.assertAlmostEqual(self.u.slow_mult, 0.8)

    def test_winter_ramp_to_120(self):
        self.choose("R", 0)
        f = self.foe(CX + 2)
        self.still(self.u, f)
        base = [h[1] for h in self.stay(f, 5.2)]
        self.cast("R", CX)
        d = [h[1] for h in self.stay(f, 7.0)]
        self.assertAlmostEqual(max(d) / base[0], 2.2, places=2)
        self.stay(f, 1.5)
        self.assertAlmostEqual(self.stay(f, 1.1)[-1][1] / base[0], 1.75, places=2)

    def test_aurora(self):
        self.choose("R", 1)
        near, far, e = self.ally(CX - 2), self.ally(CX - 6), self.foe(CX + 9)
        self.still(self.u, near, far, e)
        self.cast("R", CX)
        self.tick(DT)
        self.assertEqual(self.u.abo_radius, 3.0)              # accesa anche senza combattere
        took = []
        for q in (near, far, self.u, e):
            hp = q.hp
            self.match._deal_damage(e if q is not e else self.u, q, 100.0)
            took.append(hp - q.hp)
        for got, want in zip(took, (55.0, 100.0, 55.0, 100.0)):
            self.assertAlmostEqual(got, want, places=3)
        self.tick(5.1)
        hp = near.hp
        self.match._deal_damage(e, near, 100.0)
        self.assertAlmostEqual(hp - near.hp, 100.0, places=3)

    def test_both_teams_see_the_circle(self):
        f = self.foe(CX + 2)
        self.still(self.u, f)
        self.fight()
        self.tick(0.3)
        for team in (0, 1):
            z = capture_team_visual(self.match, team).get("abo_storms", ())
            self.assertEqual(len(z), 1)
        f.pos = Vec2(CX + 25, Y)
        self.fight()
        self.tick(0.5)
        self.assertEqual(len(capture_team_visual(self.match, 1).get("abo_storms", ())), 0)


if __name__ == "__main__":
    unittest.main()
