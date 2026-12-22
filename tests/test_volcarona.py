"""Linea Larvesta > Volcarona, Elettroseme, campo elettrico e regole dei paradossi
(engine/volcarona.py, engine/paradox.py, engine/item_effects.py)."""
import json
import os
import random
import unittest
from unittest import mock

from engine import evolution, paradox, skills
from engine.content import load_map, load_pokemon_def as load_pokemon
from engine.grid import TILE_WALL
from engine.match import Match
from engine.moves import Move
from engine.stats import CUMULATIVE_XP
from engine.vec import Vec2
from engine.volcarona import BRACI_DECAY
from engine.world import World
from net.visual import capture_own_visual, capture_team_visual

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DT = 1.0 / 30.0
Y, CX = 47.5, 30.5


def poke(name):
    return load_pokemon(os.path.join(ROOT, "data", "pokemon", name + ".json"))


LARV = poke("larvesta")
FOE = load_pokemon(os.path.join(ROOT, "tests", "fixtures", "dummy_foe.json"))


def spawn(world, d, pos, team):
    p = world.spawn_pokemon(pos=pos, team=team, dex=d.dex, name=d.name, color=d.color,
                            speed=d.base_speed, is_bot=False, types=d.types,
                            base_stats=d.base_stats, moves=d.moves, evolutions=d.evolutions,
                            role=d.role, passive=d.passive, attack_range=d.attack_range,
                            attack_cooldown=d.attack_cooldown, attack_fx=d.attack_fx,
                            rec_items=d.recommended_items)
    p.radius = d.radius
    p.spawn_pos = Vec2(pos.x, pos.y)
    p.order = "stop"
    p.max_hp = p.hp = 50000.0
    return p


class Base(unittest.TestCase):
    LINE = LARV

    def setUp(self):
        random.seed(5)
        m = load_map(os.path.join(ROOT, "data", "maps", "map_3v3.json"))
        for y in range(30, 60):
            for x in range(10, 60):
                m.grid.tiles[y][x] = 0
        m.grid._shape_on = False      # muri per tile, non per sagoma disegnata
        self.world = World(m.grid)
        self.match = Match(self.world, m)
        self.match._wave_timer = 1e9
        self.match.time = 100.0
        self.match.jungle.update = lambda dt: None
        self.match.jungle.weather = "clear"
        self.match._update_regen = lambda dt: None
        self.match._tower_fire = lambda s: None
        self.n = 0
        self.u = spawn(self.world, self.LINE, Vec2(CX, Y), 0)

    def foe(self, dx, dy=0.0, team=1, d=FOE):
        p = spawn(self.world, d, Vec2(CX + dx, Y + dy), team)
        self.tick(DT)
        return p

    def tick(self, t):
        for _ in range(max(1, round(t / DT))):
            self.u.attack_timer = 1e9          # niente attacchi base nei conti
            self.n += 1
            self.match.update(DT, self.n)

    def level(self, n, p=None):
        p = p or self.u
        self.match._gain_xp(p, CUMULATIVE_XP[n] - p.xp + 1.0)
        self.match._update_evolution(0)
        for _ in range(20):
            for s in ("R", "Q", "W", "E"):
                if skills.can_rank_up(p, s):
                    skills.rank_up(p, s)
        p.max_hp = p.hp = 50000.0

    def choose(self, slot, i, p=None):
        p = p or self.u
        if slot not in p.pending_choices:
            p.pending_choices.append(slot)
        evolution.apply_choice(p, slot, i)
        p.moveset[slot].rank = max(1, p.moveset[slot].rank)

    def cast(self, slot, x=CX + 3, y=Y, p=None):
        p = p or self.u
        ms = p.moveset[slot]
        ms.cooldown_remaining = 0.0
        ms.rank = max(1, ms.rank)
        p.channel_until = -1.0
        self.match._combat_hash.rebuild(self.world.combatants())
        self.match._cast(p, slot, x, y)

    def lost(self, e):
        return e.max_hp - e.hp

    def give(self, p, *items):
        p.items = list(items)
        self.match._recompute_stats(p)

    def sun(self, pos=None):
        self.match.sun_zones.append({"c": pos or Vec2(self.u.pos.x, self.u.pos.y), "radius": 4.0,
                                     "team": 0, "start": self.match.time,
                                     "end": self.match.time + 6.0})

    def field(self, team=0, pos=None):
        self.match.elec_zones.append({"c": pos or Vec2(self.u.pos.x, self.u.pos.y),
                                      "radius": 4.0, "team": team, "tag": paradox.ELECTRIC_TAG,
                                      "start": self.match.time, "end": self.match.time + 6.0})


class TestLine(Base):
    def test_stats_and_evolution(self):
        self.assertEqual((self.u.base_stats.hp, self.u.base_stats.sp_attack), (55, 50))
        self.level(7)
        self.assertEqual(self.u.name, "Larvesta")
        self.level(8)
        self.assertEqual((self.u.name, self.u.passive_id, self.u.types),
                         ("Volcarona", "corpodifuoco", ["Bug", "Fire"]))
        self.assertEqual((self.u.base_stats.sp_attack, self.u.base_stats.speed), (135, 100))

    def test_upgrades_at_standard_levels(self):
        for lvl, slot in ((5, "Q"), (6, "W"), (7, "E"), (8, "R")):
            self.assertNotIn(slot, self.u.pending_choices)
            self.level(lvl)
            self.assertIn(slot, self.u.pending_choices)

    def test_own_ids_and_all_special(self):
        for s, spec in LARV.moves.items():
            for mv in ([spec["base"]] if spec.get("base") else []) + spec["upgrades"]:
                self.assertTrue(mv["id"].startswith("volcarona_"))
                self.assertIn(mv["category"], ("special", "none"))
        self.assertTrue(self.match._aa_power(self.u)[1])   # attacchi base speciali

    def test_wild_bonus_and_nest(self):
        w = self.world.spawn_wild(Vec2(CX + 2, Y), "camp", 5000.0, 1.0, 1.0, 1.0, 1.0, 1.0)
        self.assertAlmostEqual(self.match._volc_wild_mult(self.u, w), 1.25)
        self.assertEqual(self.match._volc_wild_mult(self.u, self.foe(3)), 1.0)
        nest = Move("Q", 4, LARV.moves["Q"]["upgrades"][1])
        self.assertAlmostEqual(self.match._volc_move_mult(self.u, w, nest), 1.5)


class TestBraci(Base):
    def test_gain_cap_bonus_decay_death(self):
        m = self.match
        base, spd = m._volc_aa_power(self.u), m._volc_speed_mult(self.u)
        for _ in range(7):
            m._volc_gain(self.u)
        self.assertEqual(self.u.volc_braci, 5)
        self.assertAlmostEqual(m._volc_aa_power(self.u) / base, 1.20)
        self.assertAlmostEqual(m._volc_speed_mult(self.u) / spd, 1.10)
        self.u.volc_braci_until = m.time + 1.0
        self.tick(1.1)
        self.assertEqual(self.u.volc_braci, 4)
        self.assertGreater(self.u.volc_braci_until, m.time + BRACI_DECAY - 1.0)
        m._on_death(self.u, None)
        self.assertEqual(self.u.volc_braci, 2)

    def test_kill_assist_and_camp(self):
        e = self.foe(3)
        self.match._on_death(e, self.u)
        self.assertEqual(self.u.volc_braci, 1)
        ally = self.foe(-3, team=0)
        e2 = self.foe(4)
        e2._damagers = {self.u.id: self.match.time}
        self.match._on_death(e2, ally)
        self.assertEqual(self.u.volc_braci, 2)
        camp = mock.Mock(kind="camp")
        self.match.jungle.camp_cleared_by = lambda v: False
        self.match._volc_on_wild_death(camp, self.u)
        self.assertEqual(self.u.volc_braci, 2)      # il campo non è finito
        self.match.jungle.camp_cleared_by = lambda v: True
        self.match._volc_on_wild_death(camp, self.u)
        self.assertEqual(self.u.volc_braci, 3)


class TestBody(Base):
    def test_melee_burn_with_cooldown(self):
        self.level(8)
        e = self.foe(1.2)
        with mock.patch("engine.volcarona.random.random", return_value=0.0):
            self.match._volc_on_contact(e, self.u)
            self.assertGreater(e.burn_until, self.match.time)
            e.burn_until = -1.0
            self.match._volc_on_contact(e, self.u)
            self.assertLess(e.burn_until, self.match.time)      # 6 s di attesa
            self.tick(6.1)
            self.match._volc_on_contact(e, self.u)
            self.assertGreater(e.burn_until, self.match.time)
        e.burn_until = -1.0
        self.u.volc_burn_cd.clear()
        with mock.patch("engine.volcarona.random.random", return_value=0.31):
            self.match._volc_on_contact(e, self.u)
        self.assertLess(e.burn_until, self.match.time)

    def test_not_from_afar_nor_larvesta(self):
        e = self.foe(1.2)
        with mock.patch("engine.volcarona.random.random", return_value=0.0):
            self.match._volc_on_contact(e, self.u)              # ancora Larvesta
            self.assertLess(e.burn_until, self.match.time)
            self.level(8)
            phys = Move("Q", 4, {"id": "x", "name": "x", "type": "Normal",
                                 "category": "physical", "shape": "cone", "power": [10]})
            e.pos = Vec2(CX + 5, Y)
            self.match._hit(e, phys, 1, self.u)
            self.assertLess(e.burn_until, self.match.time)
            e.pos = Vec2(CX + 1.2, Y)
            self.match._hit(e, phys, 1, self.u)
            self.assertGreater(e.burn_until, self.match.time)


class TestMoves(Base):
    def test_fan_zone_durations(self):
        for idx, rng, dur in ((None, 5.0, 3.0), (0, 7.0, 2.0), (1, 5.0, 5.0)):
            if idx is not None:
                self.choose("Q", idx)
            self.match.volc_zones.clear()
            self.cast("Q")
            z = self.match.volc_zones[0]
            self.assertAlmostEqual(z["range"], rng)
            self.tick(dur - 0.1)
            self.assertEqual(len(self.match.volc_zones), 1)
            self.tick(0.2)
            self.assertEqual(self.match.volc_zones, [])

    def test_zone_ticks_without_burning(self):
        e = self.foe(3)
        self.cast("Q")
        first = self.lost(e)
        self.assertGreater(first, 0)
        self.tick(3.1)
        ticks = self.lost(e) - first
        self.assertGreater(ticks, 0)
        self.assertLess(e.burn_until, self.match.time)
        self.tick(1.0)
        self.assertAlmostEqual(self.lost(e) - first, ticks)

    def test_zone_does_not_feed_metronome(self):
        self.give(self.u, "metronome")
        e = self.foe(3)
        self.cast("Q")
        self.tick(2.0)
        self.assertEqual(self.u.metro[e.id][1], 0)

    def test_buzz_doubles_on_burned_or_in_fire(self):
        e = self.foe(3)
        self.cast("W")
        base = self.lost(e)
        e.hp = e.max_hp
        e.burn_until = self.match.time + 3.0
        self.cast("W")
        self.assertAlmostEqual(self.lost(e) / base, 2.0, places=3)
        e.hp, e.burn_until = e.max_hp, -1.0
        self.cast("Q")
        e.hp = e.max_hp
        self.cast("W")
        self.assertAlmostEqual(self.lost(e) / base, 2.0, places=3)

    def test_buzz_upgrades(self):
        e = self.foe(3)
        self.choose("W", 0)
        self.cast("W")
        self.tick(DT)
        self.assertTrue(e.spdef_debuff_active)
        self.assertAlmostEqual(e.spdef_debuff_mult, 0.8)
        self.tick(4.1)
        self.assertFalse(e.spdef_debuff_active)
        self.u.hp = 1000.0
        e.hp = e.max_hp
        self.choose("W", 1)
        self.cast("W")
        self.assertAlmostEqual(self.u.hp - 1000.0, 0.3 * self.lost(e), delta=0.5)

    def test_buzz_is_sound(self):
        """Il suono passa le cupole di Toxapex."""
        from engine.toxapex import INSTANT_SHOTS
        self.assertNotIn("volcbuzz", INSTANT_SHOTS)

    def _wall(self, thick):
        for x in range(31, 31 + thick):
            for y in range(40, 56):
                self.world.grid.tiles[y][x] = TILE_WALL

    def test_dash_over_two_tiles_not_three(self):
        self._wall(2)
        self.cast("E", CX + 4)
        self.assertGreater(self.u.pos.x, 33.0)
        self.u.pos = Vec2(CX, Y)
        self._wall(3)
        self.cast("E", CX + 4)
        self.assertLess(self.u.pos.x, 31.0)

    def test_quiver_dance(self):
        self.choose("E", 0)
        spa, spd = self.match._volc_spa_mult(self.u), self.u.eff_sp_defense()
        self.cast("E", CX + 2)
        self.tick(DT)
        self.assertAlmostEqual(self.match._volc_spa_mult(self.u) / spa, 1.2)
        self.assertAlmostEqual(self.u.eff_sp_defense() / spd, 1.2)
        self.assertAlmostEqual(self.match._volc_speed_mult(self.u), 1.2)
        self.tick(4.1)
        self.assertAlmostEqual(self.match._volc_spa_mult(self.u), spa)
        self.assertAlmostEqual(self.u.eff_sp_defense(), spd)

    def test_ash_slows(self):
        self.choose("E", 1)
        self.cast("E", CX + 4)
        e = self.foe(2)
        self.tick(DT * 2)
        self.assertGreater(e.slow_until, self.match.time)
        self.tick(3.6)
        self.assertLess(e.slow_until, self.match.time)


class TestForms(Base):
    def setUp(self):
        super().setUp()
        self.level(8)

    def become(self, i, **kw):
        self.choose("R", i)
        self.cast("R")
        return self.u

    def test_slither_stats_and_return(self):
        self.u.volc_braci = 3
        self.u.volc_braci_until = self.match.time + 40
        for s in "QWE":
            self.u.moveset[s].rank = 3
        self.choose("Q", 1)
        self.u.hp = self.u.max_hp * 0.5
        before = (self.u.name, self.u.dex, self.u.attack_range, self.u.ranged, self.u.radius,
                  list(self.u.types), self.u.passive_id, self.u.attack_fx)
        self.become(0)
        self.assertEqual((self.u.name, self.u.dex, self.u.types),
                         ("Slither Wing", 988, ["Bug", "Fighting"]))
        self.assertEqual(self.u.base_stats.attack, 135)
        self.assertAlmostEqual(self.u.hp / self.u.max_hp, 0.5, places=3)
        self.assertEqual(self.u.moveset["Q"].rank, 3)
        self.assertEqual(self.u.volc_braci, 3)
        self.assertFalse(self.match._aa_power(self.u)[1])       # danno fisico
        self.assertLessEqual(self.u.attack_range, 2.0)
        self.tick(7.8)
        self.assertEqual(self.u.name, "Slither Wing")
        self.tick(0.4)
        self.assertEqual((self.u.name, self.u.dex, self.u.attack_range, self.u.ranged,
                          self.u.radius, list(self.u.types), self.u.passive_id,
                          self.u.attack_fx), before)
        self.assertAlmostEqual(self.u.hp / self.u.max_hp, 0.5, places=2)
        self.assertEqual(self.u.moveset["Q"].chosen.id, "volcarona_nidodifuoco")

    def test_slither_converts_items(self):
        self.become(0)
        a = self.u.eff_attack()
        self.give(self.u, "wise_glasses")
        self.assertAlmostEqual(self.u.eff_attack() - a, 45.0, delta=0.01)
        self.assertEqual(self.u.eff_sp_attack(), 0.0)

    def test_wings_third_hit_lifts(self):
        self.become(0)
        e = self.foe(1.6)
        self.cast("Q")
        one = self.lost(e)
        self.assertGreater(one, 0)
        self.assertLess(e.airborne_until, self.match.time)
        self.tick(0.42)
        self.assertAlmostEqual(self.lost(e) / one, 3.0, delta=0.05)
        self.assertAlmostEqual(e.airborne_until - e.airborne_start, 0.5, places=3)

    def test_leech_heals_forty_percent(self):
        self.become(0)
        e = self.foe(1.6)
        self.u.hp = 500.0
        self.cast("W", e.pos.x)
        self.assertAlmostEqual(self.u.hp - 500.0, 0.4 * self.lost(e), delta=0.5)

    def test_leap_needs_a_target(self):
        self.become(0)
        self.cast("E", CX + 4)
        self.assertEqual(self.u.moveset["E"].cooldown_remaining, 0.0)
        e = self.foe(5)
        self.cast("E", e.pos.x)
        self.tick(0.35)
        self.assertLess(self.u.pos.dist(e.pos), 1.6)
        self.assertGreater(self.lost(e), 0)
        self.assertEqual(self.u.air_z, 0.0)

    def test_moth_kit(self):
        self.become(1)
        self.assertEqual((self.u.name, self.u.dex, self.u.attack_range),
                         ("Iron Moth", 994, 6.0))
        self.assertTrue(self.match._aa_power(self.u)[1])
        a, b = self.foe(4), self.foe(8.5)
        self.cast("Q")
        self.assertGreater(self.lost(a), 0)
        self.assertGreater(self.lost(b), 0)                     # attraversa
        a.pos = Vec2(CX + 1.5, Y)
        self.tick(DT)
        self.cast("W")
        self.tick(DT)
        self.assertAlmostEqual(a.spdef_debuff_mult, 0.7)
        self.assertFalse(b.spdef_debuff_active)
        self.assertEqual(self.u.moveset["E"].chosen.charges, 2)
        self.cast("E", CX - 6)
        self.cast("E", CX - 9)
        self.assertAlmostEqual(self.u.pos.x, CX - 6, places=2)
        self.cast("E", CX - 12)                                 # finite le cariche
        self.assertAlmostEqual(self.u.pos.x, CX - 6, places=2)

    def test_moth_trail_poisons(self):
        self.become(1)
        self.assertEqual(self.match.volc_trails, [])
        self.tick(0.5)
        self.assertEqual(self.match.volc_trails, [])            # ferma: niente scia
        for _ in range(20):
            self.u.pos = self.u.pos + Vec2(0.1, 0)
            self.tick(DT)
        self.assertTrue(self.match.volc_trails)
        e = self.foe(0.5)
        self.tick(0.2)
        self.assertGreater(e.poison_until, self.match.time)
        self.assertGreater(self.lost(e), 0)

    def test_death_ends_the_form(self):
        self.become(0)
        self.match._on_death(self.u, None)
        self.assertEqual((self.u.name, self.u.volc_form_until), ("Volcarona", -1.0))


class TestParadox(Base):
    def setUp(self):
        super().setUp()
        self.level(8)

    def go(self, i):
        self.choose("R", i)
        self.cast("R")

    def test_slither_with_heat_rock_at_once(self):
        self.give(self.u, "heat_rock")
        self.go(0)
        self.assertTrue(self.u.quark_active)
        self.assertEqual(self.u.quark_stat, "attack")
        self.assertAlmostEqual(self.u.volc_form_until - self.match.time, 12.0, places=3)
        on = self.u.eff_attack()
        self.u.quark_active = False
        self.assertAlmostEqual(on / self.u.eff_attack(), 1.3)

    def test_slither_with_global_sun(self):
        self.match.jungle.weather = "sun"
        self.go(0)
        self.assertTrue(self.u.quark_active)

    def test_moth_with_electric_seed_at_once(self):
        self.give(self.u, "electric_seed")
        self.go(1)
        self.assertEqual((self.u.quark_active, self.u.quark_stat), (True, "sp_attack"))
        self.assertAlmostEqual(self.match._volc_spa_mult(self.u), 1.3)

    def test_each_form_needs_its_own_field(self):
        self.field()
        self.go(0)
        self.tick(0.2)
        self.assertFalse(self.u.quark_active)
        self.match._volc_leave(self.u)
        self.match.elec_zones.clear()
        self.sun()
        self.go(1)
        self.tick(0.2)
        self.assertFalse(self.u.quark_active)

    def test_once_per_form_and_stays_outside(self):
        self.go(1)
        self.tick(4.0)
        self.assertFalse(self.u.quark_active)
        self.field(team=1)                      # vale anche un campo nemico
        self.tick(DT * 2)
        end = self.u.volc_form_until
        self.assertAlmostEqual(end - self.match.time, 12.0, delta=0.1)
        self.match.elec_zones.clear()
        self.tick(3.0)
        self.assertTrue(self.u.quark_active)
        self.field()
        self.tick(1.0)
        self.assertEqual(self.u.volc_form_until, end)
        self.tick(8.2)
        self.assertEqual(self.u.name, "Volcarona")
        self.assertFalse(self.u.quark_active)

    def test_magnezone_field_has_the_tag(self):
        mag = self.foe(6, d=poke("magnemite"), team=1)
        self.match._cast_magterrain(mag, Move("R", 3, {
            "id": "t", "range": 9, "radius": 4.0, "effects": {}}), 1, mag.pos, self.u.pos,
            Vec2(-1.0, 0.0))
        self.assertEqual(self.match.mag_fields[0]["tag"], "campo_elettrico")
        self.go(1)
        self.assertTrue(self.u.quark_active)


class TestSeed(Base):
    LINE = poke("delibird")

    def test_ferrosacco_lights_at_once(self):
        self.level(8)
        self.give(self.u, "electric_seed")
        self.choose("R", 0)
        self.cast("R")
        self.assertEqual(self.u.name, "Ferrosacco")
        self.assertTrue(self.u.quark_active)
        self.assertAlmostEqual(self.u.ferro_until - self.match.time, 12.0, places=3)

    def test_item_data(self):
        with open(os.path.join(ROOT, "data", "items.json"), encoding="utf8") as f:
            cat = json.load(f)
        it = next(i for i in cat["completed"] if i["id"] == "electric_seed")
        twin = next(i for i in cat["completed"] if i["id"] == "heat_rock")
        self.assertEqual((it["price"], it["category"], it["icon"]),
                         (2700, twin["category"], "electric-seed"))
        self.assertEqual(it["build_from"], ["sharp_beak", "miracle_seed", "calcium"])
        self.assertEqual(it["stats"], {"sp_attack": 45, "hp": 150, "attack_speed": 0.15})
        self.assertTrue(os.path.exists(os.path.join(ROOT, "assets", "items", "electric-seed.png")))
        for n in ("larvesta", "delibird", "magnemite", "pichu"):
            self.assertIn("electric_seed", poke(n).recommended_items)

    def test_zone_bonus_and_expiry(self):
        m = self.match
        self.give(self.u, "electric_seed")
        m._item_on_ult(self.u)
        z = m.elec_zones[0]
        self.assertEqual((z["radius"], z["tag"]), (4.0, "campo_elettrico"))
        elec, fire = mock.Mock(type="Electric"), mock.Mock(type="Fire")
        self.assertAlmostEqual(m._elec_mult(self.u, elec), 1.3)
        self.assertEqual(m._elec_mult(self.u, fire), 1.0)
        self.u.pos = Vec2(CX + 5, Y)
        self.assertEqual(m._elec_mult(self.u, elec), 1.0)
        mv = Move("Q", 4, {"id": "z", "type": "Electric", "shape": "cone"})
        self.assertAlmostEqual(m._item_move_mult(self.u, mv, self.u, 1.0), 1.1)
        self.tick(6.1)
        self.assertEqual(m.elec_zones, [])

    def test_sleep_immunity_for_allies_only(self):
        m = self.match
        ally, foe = self.foe(1, team=0), self.foe(2)
        self.field(team=0)
        m._apply_sleep(ally, 2.0)
        m._apply_sleep(foe, 2.0)
        self.assertLess(ally.sleep_until, m.time)
        self.assertGreater(foe.sleep_until, m.time)
        m.elec_zones.clear()
        m._apply_sleep(ally, 2.0, delay=0.5)      # sonno ritardato: entra nel campo prima
        self.field(team=0)
        self.tick(0.7)
        self.assertLess(ally.sleep_until, m.time)

    def test_no_magnetic_charges(self):
        foe = self.foe(1, d=poke("magnemite"))
        self.field(team=0)
        self.tick(2.0)
        self.assertEqual(self.match.mag_fields, [])
        for f in ("mag_charge", "mag_sign"):
            self.assertFalse(getattr(foe, f, 0))


class TestOnline(Base):
    def test_state_reaches_the_client(self):
        self.level(8)
        self.foe(3)
        self.u.volc_braci = 2
        self.u.volc_braci_until = self.match.time + 40
        self.cast("Q")
        self.field()
        vis = capture_team_visual(self.match, 1)
        self.assertEqual(len(vis["volc_zones"]), 1)
        self.assertNotIn("mv", vis["volc_zones"][0])
        self.assertEqual(len(capture_team_visual(self.match, 0)["elec_zones"]), 1)
        self.assertEqual(capture_own_visual(self.match, self.u)["me"]["volc_braci"], 2)

    def test_buys_skip_the_other_rock(self):
        self.level(8)
        self.assertFalse(self.match._volc_skip_item(self.u, "heat_rock"))
        self.choose("R", 0)
        self.assertTrue(self.match._volc_skip_item(self.u, "electric_seed"))
        self.assertFalse(self.match._volc_skip_item(self.u, "heat_rock"))


if __name__ == "__main__":
    unittest.main()
