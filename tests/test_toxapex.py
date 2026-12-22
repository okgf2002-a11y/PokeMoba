"""Linea Mareanie > Toxapex: veleno, passive, scudi e cupole contro i proiettili
(engine/toxapex.py)."""
import inspect
import os
import random
import re
import unittest

from engine import evolution, skills
from engine.content import load_map, load_pokemon_def as load_pokemon
from engine.entities import Minion
from engine.lines import net_table
from engine.match import Match
from engine.moves import Move
from engine.stats import CUMULATIVE_XP
from engine.toxapex import dome_cut
from engine.vec import Vec2
from engine.world import World
from net.visual import capture_team_visual

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DT = 1.0 / 30.0


def _load(*parts):
    return load_pokemon(os.path.join(ROOT, *parts))


def poke(name):
    return _load("data", "pokemon", name + ".json")


TOX = poke("mareanie")
FOE = _load("tests", "fixtures", "dummy_foe.json")
Y = 47.5
CX = 30.5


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
        self.world = World(m.grid)
        self.match = Match(self.world, m)
        self.match._wave_timer = 1e9
        self.match.time = 100.0
        self.match.jungle.update = lambda dt: None
        self.match._update_regen = lambda dt: None
        self.match._tower_fire = lambda s: None
        self.n = 0
        self.u = spawn(self.world, TOX, Vec2(CX, Y), 0)
        self.rank_all(self.u)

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

    def cast(self, slot, x, y=Y, who=None):
        who = who or self.u
        ms = who.moveset[slot]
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

    def dome(self):
        return self.match.tox_domes[0]

    def blocks(self):
        return [e for e in self.match.fx_events if e.get("fx") == "toxblock"]


class TestData(Base):
    def test_line(self):
        self.assertEqual((self.u.dex, self.u.types), (747, ["Poison", "Water"]))
        self.level(7)
        self.assertEqual(self.u.dex, 747)
        self.level(8)
        self.assertEqual((self.u.dex, self.u.passive_id), (748, "spietatezza"))
        ids = [m["id"] for s in TOX.moves.values()
               for m in ([s["base"]] if "base" in s else []) + s["upgrades"]]
        self.assertTrue(all(i.startswith("toxapex_") for i in ids))
        self.assertEqual(len(ids), len(set(ids)))


class TestPoison(Base):
    def test_stacks_cap_refresh_and_expire(self):
        e = self.foe(40.5)
        for want in (1, 2, 3, 3):
            self.match._add_tox(self.u, e)
            self.assertEqual(e.tox_stacks, want)
        self.tick(3.0)
        self.match._add_tox(self.u, e)
        self.tick(3.0)
        self.assertEqual(e.tox_stacks, 3)
        self.tick(1.2)
        self.assertEqual(e.tox_stacks, 0)
        self.assertLessEqual(e.poison_until, self.match.time)

    def test_damage_grows_with_stacks(self):
        a, b = self.foe(40.5), self.foe(45.5)
        self.match._add_tox(self.u, a)
        self.match._add_tox(self.u, b, 3)
        self.tick(1.0)
        self.assertAlmostEqual((50000 - b.hp) / (50000 - a.hp), 3.0, places=1)

    def test_old_poison_does_not_leak(self):
        e = self.foe(40.5)
        self.match._apply_poison(e, self.u, 500.0, 0.1)
        self.tick(0.3)
        self.match._add_tox(self.u, e)
        self.assertLess(e.poison_dps, 10.0)


class TestPassives(Base):
    def test_melee_attack_poisons(self):
        e = self.foe(CX + 1.2)
        snap = {"claws": False, "mult": 1.0, "power": 50.0, "magic": False, "melee": True}
        self.match._aa_land(e, self.u, snap)
        self.assertEqual(e.tox_stacks, 1)

    def test_ranged_attack_does_not(self):
        e = self.foe(CX + 5)
        snap = {"claws": False, "mult": 1.0, "power": 50.0, "magic": False, "melee": False}
        self.match._aa_land(e, self.u, snap)
        self.assertEqual(e.tox_stacks, 0)

    def test_merciless_crit(self):
        self.level(8)
        a, e = self.ally(CX + 4.9), self.foe(CX + 5.9)
        bonus = self.match._tox_crit_bonus
        self.assertEqual(bonus(a, e), 0.0)           # non avvelenato
        self.match._add_tox(self.u, e)
        self.assertAlmostEqual(bonus(a, e), 0.15)
        self.assertEqual(bonus(self.u, e), 0.0)      # solo gli alleati
        a.pos = Vec2(CX + 5.2, Y)
        self.assertEqual(bonus(a, e), 0.0)           # oltre 5 tile

    def test_mareanie_has_no_merciless(self):
        a, e = self.ally(CX + 2), self.foe(CX + 3)
        self.match._add_tox(self.u, e)
        self.assertEqual(self.match._tox_crit_bonus(a, e), 0.0)


class TestQ(Base):
    def test_spike(self):
        e = self.foe(CX + 5)
        self.cast("Q", CX + 5)
        self.tick(0.5)
        self.assertLess(e.hp, 50000)
        self.assertEqual(e.tox_stacks, 1)
        self.assertAlmostEqual(e.slow_mult, 0.75)

    def test_range(self):
        e = self.foe(CX + 8.5)
        self.cast("Q", CX + 8)
        self.tick(1.0)
        self.assertEqual(e.tox_stacks, 0)

    def test_venoshock_eats_stacks(self):
        self.choose("Q", 0)
        got = []
        for n in (0, 1, 3):
            e = self.foe(CX + 3)
            self.match._add_tox(self.u, e, n)
            mults = []
            real = self.match._hit
            self.match._hit = lambda c, mv, r, t, mult=1.0: mults.append(mult) or real(c, mv, r, t, mult)
            self.cast("Q", CX + 3)
            self.tick(0.3)
            self.match._hit = real
            got.append(round(mults[0], 2))
            self.assertEqual(e.tox_stacks, 1)        # consumate; resta quella del colpo
            e.alive = False
            self.world.remove(e.id) if hasattr(self.world, "remove") else None
        self.assertEqual(got, [1.0, 1.3, 1.9])

    def test_clamp_roots_within_four(self):
        self.choose("Q", 1)
        e, far = self.foe(CX + 3.5), self.foe(CX, Y + 5.5)
        self.cast("Q", CX + 3.5)
        self.cast("Q", CX, Y + 5.5)
        self.tick(0.4)
        self.assertGreater(e.root_until, self.match.time)
        self.assertLess(far.root_until, self.match.time)


class TestShelter(Base):
    def test_moves_and_shields_both(self):
        a = self.ally(CX + 5)
        self.cast("W", CX + 5)
        self.assertLess(self.u.pos.dist(a.pos), 1.2)
        self.assertGreater(a.shield, 0)
        self.assertAlmostEqual(a.shield, self.u.shield)
        self.assertAlmostEqual(a.shield_until - self.match.time, 3.0)

    def test_needs_an_ally(self):
        self.ally(CX + 6.5)
        self.cast("W", CX + 5)
        self.assertEqual(self.u.moveset["W"].cooldown_remaining, 0.0)
        self.assertEqual(self.u.pos.x, CX)

    def test_shield_scales_with_defenses_not_hp(self):
        fx = self.u.moveset["W"].chosen.effects
        base = self.match._tox_shield(self.u, fx, 1)
        self.u.max_hp = self.u.hp = 90000.0
        self.assertEqual(self.match._tox_shield(self.u, fx, 1), base)
        self.u.item_bonus["defense"] = self.u.item_bonus.get("defense", 0) + 100
        d = self.match._tox_shield(self.u, fx, 1)
        self.u.item_bonus["sp_defense"] = self.u.item_bonus.get("sp_defense", 0) + 100
        self.assertGreater(d, base)
        self.assertGreater(self.match._tox_shield(self.u, fx, 1), d)

    def test_shared_armor(self):
        self.choose("W", 0)
        a = self.ally(CX + 3)
        d0, s0 = a.eff_defense(), a.eff_sp_defense()
        self.cast("W", CX + 3)
        self.assertAlmostEqual(a.eff_defense(), d0 + 0.2 * self.u.eff_defense())
        self.assertAlmostEqual(a.eff_sp_defense(), s0 + 0.2 * self.u.eff_sp_defense())
        self.tick(3.1)
        self.assertAlmostEqual(a.eff_defense(), d0)

    def test_calm_waters(self):
        self.choose("W", 1)
        a, e = self.ally(CX + 3), self.foe(CX + 20, d=TOX)
        self.match._apply_slow(a, 0.5, 5.0)
        self.match._add_tox(e, a, 3)
        self.cast("W", CX + 3)
        self.tick(DT)
        self.assertEqual((a.slow_mult, a.tox_stacks), (1.0, 0))
        self.assertLess(a.poison_until, self.match.time)


class TestBunker(Base):
    def up(self, idx=None):
        if idx is not None:
            self.choose("E", idx)
        self.cast("E", CX + 1)
        return self.dome()

    def test_duration_cooldown_and_still(self):
        z = self.up()
        self.assertEqual(z["r"], 2.5)
        self.assertAlmostEqual(self.u.moveset["E"].cooldown_remaining, 18.0, places=3)
        self.u.set_path([Vec2(CX + 6, Y)]) if hasattr(self.u, "set_path") else None
        self.tick(1.9)
        self.assertAlmostEqual(self.u.pos.x, CX, places=2)
        self.assertTrue(self.match.tox_domes)
        self.tick(0.2)
        self.assertFalse(self.match.tox_domes)

    def test_mobile_is_half_speed(self):
        self.tick(DT)
        full = self.u.speed
        self.up(0)
        self.tick(DT)
        self.assertAlmostEqual(self.u.speed, full * 0.5, places=3)
        self.u.pos = Vec2(CX + 1, Y)
        self.tick(DT)
        self.assertAlmostEqual(self.dome()["c"].x, CX + 1, places=2)

    def test_crossing_gives_a_stack(self):
        inside, e = self.foe(CX + 1.5), self.foe(CX + 3.5)
        inside.attack_timer = e.attack_timer = 1e9   # niente Spine Tossiche
        self.up()
        self.tick(DT)
        self.assertEqual((inside.tox_stacks, e.tox_stacks), (0, 0))
        e.pos = Vec2(CX + 2.2, Y)
        self.tick(DT)
        self.assertEqual(e.tox_stacks, 1)
        self.tick(0.6)
        inside.pos = Vec2(CX, Y + 3.0)             # anche uscire è attraversare
        self.tick(DT)
        self.assertEqual(inside.tox_stacks, 1)

    def test_dash_through_counts(self):
        e = self.foe(CX + 4)
        self.up()
        self.tick(DT)
        e.pos = Vec2(CX - 4, Y + 0.3)
        self.tick(DT)
        self.assertEqual(e.tox_stacks, 1)

    def test_spike_wall_pushes_once(self):
        e = self.foe(CX + 3.5)
        self.up(1)
        self.tick(DT)
        e.pos = Vec2(CX + 2.3, Y)
        self.tick(0.4)
        self.assertAlmostEqual(e.pos.x, CX + 4.3, delta=0.25)
        e.pos = Vec2(CX + 2.3, Y)
        self.tick(0.4)
        self.assertAlmostEqual(e.pos.x, CX + 2.3, delta=0.1)

    def test_no_shelter_from_inside(self):
        self.ally(CX + 4)
        self.up()
        self.cast("W", CX + 4)
        self.assertEqual(self.u.pos.x, CX)

    def test_ends_on_death(self):
        self.up()
        self.u.alive = False
        self.match._update_tox(DT)
        self.assertFalse(self.match.tox_domes)


class TestBlock(Base):
    """Le tre regole chieste: gli alleati tirano fuori, chi è dentro tira, un
    proiettile è bloccato una volta sola."""

    def shoot(self, name, slot, x0, x1, idx=None, team=1, lv=8, sec=1.2, y=Y):
        p = spawn(self.world, poke(name), Vec2(x0, y), team)
        self.level(lv, p)
        if idx is not None:
            self.choose(slot, idx, p)
        self.cast(slot, x1, y, who=p)
        self.tick(sec)
        return p

    def up(self):
        self.cast("E", CX + 1)
        self.dome()["end"] += 60.0
        self.u.tox_bunker_until = self.dome()["end"]

    def test_enemy_shot_blocked_once(self):
        self.up()
        self.shoot("glimmet", "Q", CX + 6, CX)
        self.assertEqual(self.u.hp, 50000)
        self.assertEqual((self.dome()["blocked"], len(self.blocks())), (1, 1))
        self.assertFalse(self.match.glim_shots)
        self.tick(1.0)
        self.assertEqual(self.dome()["blocked"], 1)

    def test_blocked_once_by_two_domes(self):
        b = spawn(self.world, TOX, Vec2(CX + 0.8, Y), 0)
        self.up()
        self.cast("E", CX, who=b)
        self.match.tox_domes[1]["end"] += 60
        self.shoot("glimmet", "Q", CX + 7, CX)
        self.assertEqual(sum(z["blocked"] for z in self.match.tox_domes), 1)

    def test_same_shot_hits_without_dome(self):
        self.shoot("glimmet", "Q", CX + 6, CX)
        self.assertLess(self.u.hp, 50000)

    def test_ally_shot_leaves(self):
        e = self.foe(CX + 6)
        self.up()
        self.shoot("glimmet", "Q", CX + 1, CX + 6, team=0, sec=0.8)
        self.assertLess(e.hp, 50000)
        self.assertEqual(self.dome()["blocked"], 0)

    def test_own_spike_leaves(self):
        e = self.foe(CX + 5)
        self.up()
        self.cast("Q", CX + 5)
        self.tick(0.5)
        self.assertEqual(e.tox_stacks, 1)

    def test_ally_shot_enters_too(self):
        e = self.foe(CX + 1.5)
        self.up()
        self.shoot("glimmet", "Q", CX + 6, CX, team=0)
        self.assertLess(e.hp, 50000)

    def test_enemy_inside_can_shoot(self):
        self.up()
        self.shoot("glimmet", "Q", CX + 1.8, CX)
        self.assertLess(self.u.hp, 50000)
        self.assertEqual(self.dome()["blocked"], 0)

    def test_enemy_inside_can_shoot_out(self):
        a = self.ally(CX + 6)
        self.up()
        self.shoot("glimmet", "Q", CX + 1.8, CX + 6)
        self.assertLess(a.hp, 50000)

    def test_every_flying_shot_and_instant_shot(self):
        cases = (("glimmet", "Q", 0), ("remoraid", "Q", None), ("remoraid", "Q", 0),
                 ("remoraid", "Q", 1), ("magnemite", "Q", None), ("magnemite", "Q", 1),
                 ("pichu", "Q", None), ("hatenna", "E", None), ("hatenna", "E", 1),
                 ("delibird", "Q", None), ("spiritomb", "Q", None), ("duraludon", "Q", None),
                 ("rowlet", "Q", None), ("snivy", "Q", None), ("mareanie", "Q", None),
                 ("minccino", "Q", 0), ("charcadet", "Q", None))
        shapes = set()
        for name, slot, idx in cases:
            with self.subTest(name=name, idx=idx):
                self.setUp()
                self.up()
                p = spawn(self.world, poke(name), Vec2(CX + 4.5, Y), 1)
                self.level(5 if name == "charcadet" else 8, p)
                if idx is not None:
                    self.choose(slot, idx, p)
                shapes.add(p.moveset[slot].chosen.shape)
                self.cast(slot, CX, who=p)
                self.tick(1.5)
                self.assertEqual(self.u.hp, 50000, p.moveset[slot].chosen.name)
        self.assertGreater(len(shapes), 9, shapes)

    def test_basic_attacks(self):
        self.up()
        p = spawn(self.world, poke("glimmet"), Vec2(CX + 4, Y), 1)
        near = spawn(self.world, poke("glimmet"), Vec2(CX - 2, Y), 1)
        snap = {"claws": False, "mult": 1.0, "power": 50.0, "magic": True, "melee": False}
        for q in (p, near):
            q.attack_timer = 1e9
            self.match._aa_release(q, self.u)
        self.tick(0.6)
        self.assertEqual(self.dome()["blocked"], 1)
        self.assertLess(self.u.hp, 50000)            # quello da dentro arriva
        hp = self.u.hp
        self.match._aa_land(self.foe(CX + 1), self.u, {**snap, "melee": True, "magic": False})
        self.assertLess(self.u.hp, hp)               # il corpo a corpo passa

    def test_towers_and_minions(self):
        self.up()
        tower = next(s for s in self.world.structures() if s.kind == "tower" and s.team == 1)
        tower.pos, tower.attack_timer = Vec2(CX + 5, Y), 0.0
        self.match._try_attack(tower, self.u)
        self.assertEqual((self.u.hp, self.dome()["blocked"]), (50000, 1))
        kw = dict(hp=500, attack_damage=20, attack_range=1.5)
        for mtype, blocked in (("caster", 2), ("melee", 2)):
            m = self.world.spawn_minion(Vec2(CX + 3, Y), 1, "mid", [Vec2(CX, Y)], (0, 0, 0),
                                        minion_type=mtype, **kw)
            m.attack_timer = 0.0
            self.match._try_attack(m, self.u)
            self.assertEqual(self.dome()["blocked"], blocked)
        self.assertLess(self.u.hp, 50000)

    def test_sound_areas_and_beams_pass(self):
        for name, slot, idx, lv in (("noibat", "Q", None, 1), ("pichu", "W", None, 8),
                                    ("glimmet", "R", 0, 8), ("venonat", "Q", None, 8)):
            with self.subTest(name=name):
                self.setUp()
                self.up()
                self.shoot(name, slot, CX + 4, CX, idx=idx, lv=lv, sec=2.0)
                self.assertLess(self.u.hp, 50000)

    def test_lobs(self):
        for x0, hurt in ((CX + 5, False), (CX + 2, True)):
            with self.subTest(x0=x0):
                self.setUp()
                self.up()
                p = self.foe(x0)
                lob = next(m for s in poke("sneasel").evolutions[2]["moves"].values()
                           for m in s.get("upgrades", ()) if m["shape"] == "sludgelob")
                self.match._cast_sludgelob(p, Move("Q", 4, lob), 1, Vec2(x0, Y), Vec2(CX, Y),
                                           Vec2(-1, 0))
                self.tick(1.0)
                self.assertEqual(self.u.hp < 50000, hurt)

    def test_target_in_front_is_still_hit(self):
        a = self.ally(CX + 4.2)
        self.up()
        self.shoot("glimmet", "Q", CX + 6.5, CX, idx=0)   # Gemmoforza: attraversa
        self.assertLess(a.hp, 50000)
        self.assertEqual(self.u.hp, 50000)

    def test_moving_dome_catches_shots(self):
        self.choose("E", 0)
        self.up()
        sh = {"pos": Vec2(CX + 3, Y), "dir": Vec2(0.0, 1.0), "speed": 0.0, "team": 1, "left": 9.0}
        self.assertEqual(self.match._tox_screen([sh], DT), [sh])
        self.dome()["c"] = Vec2(CX + 1.5, Y)
        self.assertEqual(self.match._tox_screen([sh], DT), [])

    def test_dome_raised_over_a_shot_lets_it_go(self):
        self.up()
        sh = {"pos": Vec2(CX + 2, Y), "dir": Vec2(-1.0, 0.0), "speed": 15.0, "team": 1, "left": 9.0}
        self.assertEqual(self.match._tox_screen([sh], DT), [sh])

    def test_every_flying_list_is_screened(self):
        """Una linea nuova con proiettili in volo deve chiamare _tox_screen."""
        src = "".join(inspect.getsource(c) for c in Match.__mro__[:-1])
        screened = set(re.findall(r"_tox_screen\(self\.(\w+)", src))
        waves = {"dozo_waves", "expl_waves"}   # onde, non proiettili
        self.assertEqual(set(net_table("moving")) - waves - screened, set())
        self.assertTrue({"projectiles", "aa_projectiles", "cinc_shots", "shades"} <= screened)


class TestUltimates(Base):
    def setUp(self):
        super().setUp()
        self.level(8)

    def test_reef(self):
        self.choose("R", 0)
        a, out = self.ally(CX + 4), self.ally(CX + 6)
        e = self.foe(CX + 20)
        self.cast("R", CX)
        self.assertEqual(self.dome()["r"], 5.0)
        for p in (a, out):
            self.match._deal_damage(e, p, 100.0)
        self.assertAlmostEqual(50000 - a.hp, 80.0)
        self.assertAlmostEqual(50000 - out.hp, 100.0)
        g = spawn(self.world, poke("glimmet"), Vec2(CX + 7, Y + 3), 1)
        hp = a.hp
        self.cast("Q", CX + 4, who=g)
        self.tick(0.5)
        self.assertEqual((a.hp, self.dome()["blocked"]), (hp, 1))
        self.tick(3.6)
        self.assertFalse(self.match.tox_domes)

    def test_reef_stays_and_breaks_beyond_three_tiles(self):
        self.choose("R", 0)
        self.cast("R", CX)
        self.u.pos = Vec2(CX + 2.9, Y)
        self.tick(DT)
        self.assertEqual(self.dome()["c"].x, CX)
        self.u.pos = Vec2(CX + 3.1, Y)
        self.tick(DT)
        self.assertFalse(self.match.tox_domes)

    def test_tide(self):
        self.choose("R", 1)
        e, far = self.foe(CX + 5.5), self.foe(CX - 7)
        self.cast("R", CX)
        self.tick(0.6)
        self.assertEqual((e.tox_stacks, far.tox_stacks), (3, 0))
        self.assertAlmostEqual(self.match._healcut_mult(e), 0.6)
        self.assertGreater(e.healcut_until - self.match.time, 4.3)
        self.assertLessEqual(e.healcut_until - self.match.time, 5.0)


class TestNetAndBot(Base):
    def test_visual(self):
        self.level(8)
        e = self.foe(CX + 5)
        self.match._add_tox(self.u, e, 2)
        self.cast("E", CX)
        self.cast("Q", CX + 5)
        self.tick(DT)
        for team in (0, 1):
            vis = capture_team_visual(self.match, team)
            z = vis["tox_domes"][0]
            self.assertFalse({"mv", "hit", "touched"} & set(z))
        self.assertEqual(vis["u"][e.id]["tox_stacks"], 2)

    def test_bot(self):
        self.level(8)
        self.choose("R", 1)
        self.foe(CX + 3)
        e = self.foe(CX + 4)
        a = self.ally(CX + 2)
        a.hp = 1000.0
        used = set()
        for _ in range(6):
            if self.match._bot_tox_cast(self.u, e):
                slot, x, y = self.u.pending_cast
                used.add(slot)
                self.u.pending_cast = None
                self.match._cast(self.u, slot, x, y)
                self.tick(DT)
        self.assertTrue({"R", "W", "Q"} <= used, used)


class TestCut(unittest.TestCase):
    def test_geometry(self):
        c, d = Vec2(0, 0), Vec2(1, 0)
        self.assertAlmostEqual(dome_cut(c, 2.0, 0.0, Vec2(-5, 0), d, 9), 3.0)
        self.assertIsNone(dome_cut(c, 2.0, 0.0, Vec2(-5, 0), d, 2.9))
        self.assertIsNone(dome_cut(c, 2.0, 0.0, Vec2(-1, 0), d, 9))    # da dentro
        self.assertIsNone(dome_cut(c, 2.0, 0.0, Vec2(5, 0), d, 9))     # si allontana
        self.assertIsNone(dome_cut(c, 2.0, 0.5, Vec2(-5, 2.1), d, 9))  # passa di fianco


if __name__ == "__main__":
    unittest.main()
