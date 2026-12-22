"""Mawile: passiva, presa, potenziamenti, Mega Mawile, Fauci Serrate, Mawilite e
regole comuni delle prese (engine/mawile.py)."""
import json
import os
import random
import unittest

from engine import evolution, skills
from engine.content import load_map, load_pokemon_def as load_pokemon
from engine.entities import Minion
from engine.mawile import MEGA_DEX, STONE_ID, mega_data
from engine.match import Match
from engine.stats import CUMULATIVE_XP
from engine.vec import DIR_VECTORS, Vec2
from engine.world import World
from net.visual import capture_team_visual

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DT = 1.0 / 30.0
Y, CX = 47.5, 30.5


def _load(*parts):
    return load_pokemon(os.path.join(ROOT, *parts))


def poke(name):
    return _load("data", "pokemon", name + ".json")


MAW = poke("mawile")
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
        self.u = spawn(self.world, MAW, Vec2(CX, Y), 0)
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


class TestData(Base):
    def test_line(self):
        self.assertEqual((self.u.dex, self.u.types), (303, ["Steel", "Fairy"]))
        ids = [m["id"] for s in MAW.moves.values()
               for m in ([s["base"]] if "base" in s else []) + s["upgrades"]]
        self.assertTrue(all(i.startswith("mawile_") for i in ids))
        self.assertEqual(len(ids), len(set(ids)))
        with open(os.path.join(ROOT, "data", "items.json"), encoding="utf-8") as f:
            items = json.load(f)
        known = {i["id"] for v in items.values() if isinstance(v, list)
                 for i in v if isinstance(i, dict)}
        self.assertLessEqual(set(MAW.recommended_items), known)


class TestInnocent(Base):
    def test_first_hit_slows_and_shields_then_recharges(self):
        e = self.foe(CX + 6)
        self.match._maw_on_hit(self.u, e)
        self.assertAlmostEqual(e.slow_mult, 0.7)
        self.assertAlmostEqual(e.slow_until - self.match.time, 1.5)
        self.assertAlmostEqual(self.u.shield, 0.08 * self.u.max_hp)
        self.u.shield = 0.0
        self.tick(4.0)
        self.match._maw_on_hit(self.u, e)          # non ancora pronta: riparte da qui
        self.assertEqual(self.u.shield, 0.0)
        self.tick(4.0)
        self.match._maw_on_hit(self.u, e)
        self.assertEqual(self.u.shield, 0.0)
        self.tick(5.1)
        self.match._maw_on_hit(self.u, e)
        self.assertGreater(self.u.shield, 0.0)

    def test_enemies_see_when_it_is_ready(self):
        e = self.foe(CX + 1)
        self.tick(DT)
        self.match._maw_on_hit(self.u, e)
        st = capture_team_visual(self.match, 1)["u"][self.u.id]
        self.assertIn("maw_innocent_ready_at", st)

    def test_basic_attack_triggers_it(self):
        e = self.foe(CX + 1)
        self.u.order, self.u.order_target_id = "attack", e.id
        self.tick(1.0)
        self.assertGreater(self.u.shield, 0.0)


class TestJaw(Base):
    def test_turns_waits_and_pulls_five_tiles(self):
        e = self.foe(CX + 7)
        self.cast("Q", CX + 7)
        self.assertLess(DIR_VECTORS[self.u.facing].x, 0)      # di spalle
        self.tick(0.3)
        self.assertEqual((e.hp, len(self.match.maw_jaws)), (50000.0, 0))
        self.tick(1.2)
        self.assertLess(e.hp, 50000.0)
        self.assertAlmostEqual(e.pos.x, CX + 2, delta=0.1)
        self.assertAlmostEqual(self.cd(), 16 - 3 - 1.5, delta=0.1)

    def test_miss_keeps_full_cooldown_and_range(self):
        e = self.foe(CX + 9.5)
        self.cast("Q", CX + 9)
        self.tick(1.5)
        self.assertEqual(e.hp, 50000.0)
        self.assertAlmostEqual(self.cd(), 14.5, delta=0.1)

    def test_stops_next_to_her(self):
        e = self.foe(CX + 3)
        self.cast("Q", CX + 3)
        self.tick(1.0)
        self.assertGreaterEqual(e.pos.dist(self.u.pos), self.u.radius + e.radius - 0.01)
        self.assertLess(e.pos.dist(self.u.pos), 1.5)

    def test_stun_during_windup_cancels(self):
        e = self.foe(CX + 5)
        self.cast("Q", CX + 5)
        self.tick(0.1)
        self.match._apply_stun(self.u, 0.5)
        self.tick(1.0)
        self.assertEqual(e.hp, 50000.0)

    def test_first_enemy_only(self):
        a, b = self.foe(CX + 3), self.foe(CX + 6)
        self.cast("Q", CX + 6)
        self.tick(1.2)
        self.assertLess(a.hp, 50000.0)
        self.assertEqual(b.hp, 50000.0)

    def test_pulls_minions_without_refund(self):
        self.choose("Q", 0)
        m = Minion(id=self.world.new_id() if hasattr(self.world, "new_id") else 9001,
                   pos=Vec2(CX + 7, Y), team=1, radius=0.3, max_hp=9000.0, hp=9000.0, speed=0.0)
        self.world.add(m)
        self.cast("Q", CX + 7)
        self.tick(1.2)
        self.assertAlmostEqual(m.pos.x, CX + 2, delta=0.3)
        self.assertAlmostEqual(self.cd(), 16 - 1.2, delta=0.1)

    def test_wall_stops_it(self):
        e = self.foe(CX + 6)
        self.wall(int(CX + 3))
        self.cast("Q", CX + 6)
        self.tick(1.2)
        self.assertEqual((e.hp, e.pos.x), (50000.0, CX + 6))

    def test_bunker_stops_it(self):
        e = self.foe(CX + 6, d=poke("mareanie"))
        self.level(8, e)
        self.cast("E", CX, who=e)
        self.tick(DT)
        self.assertTrue(self.match.tox_domes)
        self.cast("Q", CX + 6)
        self.tick(1.0)
        self.assertEqual(e.hp, 50000.0)
        self.assertAlmostEqual(e.pos.x, CX + 6, delta=0.05)

    def test_grab_immunity_three_seconds(self):
        e = self.foe(CX + 7)
        self.cast("Q", CX + 7)
        self.tick(1.2)
        x, hp = e.pos.x, e.hp
        self.cast("Q", CX + 7)
        self.tick(1.2)
        self.assertLess(e.hp, hp)                              # il danno passa
        self.assertAlmostEqual(e.pos.x, x, delta=0.05)         # la presa no
        self.tick(2.0)
        self.assertTrue(self.match._grab_ok(self.u, e))

    def test_vise_roots(self):
        self.choose("Q", 0)
        e = self.foe(CX + 7)
        self.cast("Q", CX + 7)
        while not e.root_until > self.match.time:
            self.tick(DT)
        self.assertAlmostEqual(e.root_until - self.match.time, 0.75, delta=0.05)

    def test_toss(self):
        self.choose("Q", 1)
        e = self.foe(CX + 7)
        self.cast("Q", CX + 7)
        while self.u.maw_toss_until < 0:
            self.tick(DT)
        self.assertEqual(self.cd(), 0.0)
        at = e.pos.x
        self.cast("Q", CX - 5, keep_cd=True)
        self.assertGreater(self.cd(), 10.0)
        self.tick(0.6)
        self.assertAlmostEqual(e.pos.x, at - 3, delta=0.15)

    def test_toss_window_expires(self):
        self.choose("Q", 1)
        self.foe(CX + 7)
        self.cast("Q", CX + 7)
        self.tick(2.4)
        self.assertEqual(self.u.maw_toss_until, -1.0)
        self.assertAlmostEqual(self.cd(), 16 - 3 - 2.4, delta=0.1)


class TestTears(Base):
    def test_base_needs_a_target(self):
        self.foe(CX + 8)
        self.tick(DT)
        self.cast("W", CX + 8)
        self.assertEqual(self.cd("W"), 0.0)

    def test_contagious(self):
        self.choose("W", 0)
        a, b, c = self.foe(CX + 4), self.foe(CX + 5.5), self.foe(CX + 4, Y + 5)
        d0 = a.eff_sp_defense()
        self.tick(DT)
        self.cast("W", CX + 4)
        self.tick(DT)
        self.assertAlmostEqual(a.eff_sp_defense(), d0 * 0.8, places=3)
        self.assertAlmostEqual(b.eff_sp_defense(), d0 * 0.8, places=3)
        self.assertAlmostEqual(c.eff_sp_defense(), d0, places=3)
        self.tick(4.1)
        self.assertAlmostEqual(a.eff_sp_defense(), d0, places=3)

    def test_crocodile_next_allied_attack(self):
        self.choose("W", 1)
        a, e = self.ally(CX + 1), self.foe(CX + 4)
        d0 = e.eff_defense()
        self.tick(DT)
        self.cast("W", CX + 4)
        self.tick(DT)
        self.assertAlmostEqual(e.eff_defense(), d0 * 0.8, places=3)
        self.assertEqual(self.match._maw_tear_mult(self.u, e), 1.0)   # non lei
        self.assertEqual(self.match._maw_tear_mult(a, e), 1.1)
        self.assertEqual(self.match._maw_tear_mult(a, e), 1.0)


class TestHead(Base):
    def test_dash_stun_and_interrupt(self):
        e = self.foe(CX + 2.5)
        e.channel_until = self.match.time + 3.0
        self.cast("E", CX + 6)
        self.assertLessEqual(e.channel_until, self.match.time)
        self.assertAlmostEqual(e.stun_until - self.match.time, 0.5, delta=0.01)
        self.assertLess(self.u.pos.x, e.pos.x)

    def test_empty_dash_is_three_tiles(self):
        self.cast("E", CX + 9)
        self.assertAlmostEqual(self.u.pos.x, CX + 3, delta=0.01)

    def test_rescue_ally_or_headbutt(self):
        self.choose("E", 0)
        a = self.ally(CX + 5.5)
        self.cast("E", CX + 5.5)
        self.assertAlmostEqual(self.u.pos.dist(a.pos), self.u.radius + a.radius + 0.1, delta=0.02)
        self.assertGreater(a.shield, 0.0)
        self.assertEqual(a.shield, self.u.shield)
        self.u.pos = Vec2(CX, Y)
        e = self.foe(CX - 2.5)
        self.cast("E", CX - 2.5)
        self.assertLess(e.hp, 50000.0)
        self.assertGreater(e.stun_until, self.match.time)

    def test_sucker_punch_doubles_on_casters(self):
        self.choose("E", 1)
        e = self.foe(CX + 4.5)
        self.cast("E", CX + 5)
        plain = 50000.0 - e.hp
        self.u.pos, e.hp = Vec2(CX, Y), 50000.0
        e.channel_until = self.match.time + 1.0
        self.cast("E", CX + 5)
        self.assertAlmostEqual((50000.0 - e.hp) / plain, 2.0, delta=0.02)


class TestMega(Base):
    def setUp(self):
        super().setUp()
        self.arm()

    def arm(self):
        """Mawilite premuta: la prossima R è la Megaevoluzione."""
        self.u.items = [STONE_ID]
        self.u.item_cd.clear()
        self.assertTrue(self.match.use_item(self.u, 0))

    def test_form_keeps_hp_ratio_and_resets_q(self):
        self.match._recompute_stats(self.u)
        self.u.hp = 0.5 * self.u.max_hp
        self.u.moveset["Q"].cooldown_remaining = 9.0
        atk, df = self.u.stats.attack, self.u.stats.defense
        self.cast("R", CX)
        self.assertEqual((self.u.dex, self.u.name), (MEGA_DEX, "Mega Mawile"))
        self.assertAlmostEqual(self.u.hp / self.u.max_hp, 0.5, places=3)
        self.assertEqual(self.cd(), 0.0)
        self.assertGreater(self.u.stats.attack, atk)
        self.assertGreater(self.u.stats.defense, df)
        self.assertEqual(self.match._maw_aa_mult(self.u), 1.5)
        self.tick(7.8)
        self.assertEqual(self.u.dex, MEGA_DEX)
        self.tick(0.4)
        self.assertEqual((self.u.dex, self.u.stats.attack), (303, atk))
        self.assertEqual(self.match._maw_aa_mult(self.u), 1.0)

    def test_two_jaws_clash(self):
        a, b = self.foe(CX + 5.8, Y - 1.55), self.foe(CX + 5.8, Y + 1.55)
        self.cast("R", CX)
        self.cast("Q", CX + 6)
        self.tick(0.45)
        self.assertEqual(len(self.match.maw_jaws), 2)
        for _ in range(60):
            self.tick(DT)
            if any(e.get("fx") == "mawclash" for e in self.match.fx_events):
                break
        self.assertLess(a.pos.dist(b.pos), a.radius + b.radius + 0.3)
        for e in (a, b):
            self.assertAlmostEqual(e.stun_until - self.match.time, 0.75, delta=0.05)

    def test_two_jaws_never_hit_the_same_enemy_twice(self):
        e = self.foe(CX + 1.5)
        self.cast("R", CX)
        hits = []
        real = self.match._hit
        self.match._hit = lambda *a, **k: (hits.append(a[3].id), real(*a, **k))[1]
        self.cast("Q", CX + 2)
        self.tick(1.0)
        self.assertEqual(hits, [e.id])

    def test_death_restores_mawile(self):
        self.cast("R", CX)
        e = self.foe(CX + 1)
        self.match._deal_damage(e, self.u, 1e9)
        self.assertEqual((self.u.alive, self.u.dex, self.u.maw_saved), (False, 303, None))

    def test_data(self):
        from game.sprites.spritesheet import sprite_dir_for_dex
        self.assertEqual(sprite_dir_for_dex(MEGA_DEX), mega_data()["sprite_dir"])
        self.assertTrue(os.path.isdir(os.path.join(ROOT, mega_data()["sprite_dir"])))


class TestClamp(Base):
    def test_fixed_ultimate_without_the_stone(self):
        """Come Chimecho: una sola R, nessuna scelta al livello 8."""
        self.assertEqual([m.id for m in self.u.moveset["R"].upgrades], ["mawile_fauciserrate"])
        self.assertEqual(self.u.moveset["R"].chosen.id, "mawile_fauciserrate")
        self.assertNotIn("R", self.u.pending_choices)

    def test_drags_at_sixty_percent(self):
        e = self.foe(CX + 1.5)
        self.cast("R", CX + 1.5)
        self.assertLess(e.hp, 50000.0)
        self.tick(DT)
        free = self.match._maw_speed_mult(self.u)
        self.assertEqual(free, 0.6)
        self.u.order, self.u.path = "move", [Vec2(CX - 10, Y)]
        self.tick(1.2)
        self.assertLess(self.u.pos.x, CX - 0.8)
        self.assertLess(e.pos.dist(self.u.pos), self.u.radius + e.radius + 0.2)
        self.assertGreater(e.stun_until, self.match.time)
        self.assertGreater(e.grab_immune_until, self.match.time + 3.0)
        self.tick(0.6)
        self.assertLess(e.stun_until, self.match.time)
        self.assertEqual(e.maw_held_by, -1)

    def test_ends_when_she_is_stunned(self):
        e = self.foe(CX + 1.5)
        self.cast("R", CX + 1.5)
        self.tick(0.2)
        self.match._apply_stun(self.u, 0.3)
        self.tick(DT * 2)
        self.assertEqual((e.maw_held_by, self.u.maw_clamp_until), (-1, -1.0))

    def test_no_target_no_cast(self):
        self.foe(CX + 5)
        self.cast("R", CX + 5)
        self.assertEqual(self.cd("R"), 0.0)

    def test_stone_like_chimechite(self):
        self.u.gold = 1000
        self.match._near_base = lambda *a: True
        self.u.items = [STONE_ID]
        self.assertTrue(self.match.use_item(self.u, 0))
        self.assertAlmostEqual(self.u.chime_stone_until - self.match.time, 10.0)
        self.assertGreater(self.u.item_cd[STONE_ID], self.match.time + 89.0)
        self.cast("R", CX + 1)                                 # nessun bersaglio: è la Mega
        self.assertEqual(self.u.dex, MEGA_DEX)
        self.assertAlmostEqual(self.u.maw_mega_until - self.match.time, 8.0)
        self.assertAlmostEqual(self.cd("R"), self.u.moveset["R"].chosen.cooldown_at(
            self.u.moveset["R"].rank), delta=0.5)
        self.assertFalse(self.match.use_item(self.u, 0))

    def test_stone_window_expires(self):
        self.u.items = [STONE_ID]
        self.assertTrue(self.match.use_item(self.u, 0))
        self.tick(10.1)
        self.assertFalse(self.u.chime_armed)
        self.foe(CX + 1.5)
        self.cast("R", CX + 1.5)                               # di nuovo Fauci Serrate
        self.assertGreater(self.u.maw_clamp_until, self.match.time)
        self.assertEqual(self.u.dex, 303)

    def test_shop_section(self):
        cat = self.match.item_catalog
        self.assertIn(("mega", "Megapietre"), [tuple(c) for c in cat.categories])
        self.assertEqual(set(cat.in_category("mega")), {"chimechite", STONE_ID})
        self.assertEqual(cat.get(STONE_ID).price, cat.get("chimechite").price)


class TestCommonRules(Base):
    """Le regole della presa valgono per ogni presa del gioco."""
    GRABS = (("litten", "R", "incingrab"), ("remoraid", "R", "octigrab"))

    def grabber(self, name, slot, shape):
        p = spawn(self.world, poke(name), Vec2(CX, Y + 4), 0)
        self.level(8, p)
        for i, m in enumerate(poke(name).moves.get(slot, {}).get("upgrades", [])):
            if m["shape"] == shape:
                self.choose(slot, i, p)
        for ev in p.evolutions or ():
            for i, m in enumerate((ev.get("moves") or {}).get(slot, {}).get("upgrades", [])):
                if m["shape"] == shape:
                    self.choose(slot, i, p)
        self.assertEqual(p.moveset[slot].chosen.shape, shape)
        return p

    def test_immune_and_walls(self):
        for name, slot, shape in self.GRABS:
            with self.subTest(shape):
                p = self.grabber(name, slot, shape)
                e = self.foe(CX + 1.2, Y + 4)
                e.grab_immune_until = self.match.time + 2.0
                self.cast(slot, e.pos.x, e.pos.y, who=p)
                self.assertEqual(p.moveset[slot].cooldown_remaining, 0.0)   # non parte
                e.grab_immune_until = -1.0
                self.cast(slot, e.pos.x, e.pos.y, who=p)
                self.assertGreaterEqual(e.grab_immune_until, self.match.time + 3.0)
                p.alive = e.alive = False

    def test_circle_throw(self):
        """Ribaltiro: immune = solo danno; dietro un muro non lo prende."""
        from engine.moves import Move
        mv = Move("Q", 4, {"id": "t", "name": "Ribaltiro", "type": "Fighting", "category": "physical",
                           "shape": "throwback", "power": [50] * 4, "cooldown": [1] * 4,
                           "range": 2.0, "effects": {}})
        e = self.foe(CX + 1.8)
        go = lambda: (self.match._combat_hash.rebuild(self.world.combatants()),
                      self.match._cast_throwback(self.u, mv, 1, self.u.pos, e.pos, Vec2(1.0, 0.0)))
        e.grab_immune_until = self.match.time + 1.0
        go()
        self.assertEqual((e.hp < 50000.0, self.match.tosses), (True, []))
        e.grab_immune_until, hp = -1.0, e.hp
        self.wall(int(CX + 1))
        go()
        self.assertEqual((e.hp, self.match.tosses), (hp, []))
        for y in range(40, 56):
            self.grid.tiles[y][int(CX + 1)] = 0
        go()
        self.assertEqual(len(self.match.tosses), 1)
        self.assertFalse(self.match._grab_ok(self.u, e))

    def test_grab_ok_targets(self):
        from engine.entities import Wild
        ok = self.match._grab_ok
        e = self.foe(CX + 2)
        self.assertTrue(ok(self.u, e))
        e.untargetable_until = self.match.time + 1.0
        self.assertFalse(ok(self.u, e))
        kw = dict(pos=Vec2(CX + 2, Y), team=2, hp=10.0, max_hp=10.0)
        self.assertTrue(ok(self.u, Wild(id=901, kind="camp", **kw)))
        for kind in ("meteo", "unown", "regigigas", "arceus"):
            self.assertFalse(ok(self.u, Wild(id=902, kind=kind, **kw)))
        for s in self.world.structures():
            self.assertFalse(ok(self.u, s, path=False))


class TestBot(Base):
    def test_bot_uses_its_moves(self):
        e = self.foe(CX + 5)
        self.tick(DT)
        self.match._combat_hash.rebuild(self.world.combatants())
        self.assertTrue(self.match._bot_maw_cast(self.u, e))
        self.assertEqual(self.u.pending_cast[0], "Q")
        e.pos = Vec2(CX + 1.3, Y)
        self.match._combat_hash.rebuild(self.world.combatants())
        self.match._bot_maw_cast(self.u, e)
        self.assertEqual(self.u.pending_cast[0], "R")


if __name__ == "__main__":
    unittest.main()
