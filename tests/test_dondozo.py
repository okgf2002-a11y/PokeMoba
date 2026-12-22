"""Dondozo con Tatsugiri: compagno, passive e mosse (engine/dondozo.py)."""
import os
import random
import unittest

from engine import evolution, skills
from engine.content import load_map, load_pokemon_def as load_pokemon
from engine.dondozo import AWAY, IN_MOUTH, OUT, is_tatsu
from engine.entities import Minion, Wild
from engine.grid import TILE_BUSH, TILE_RIVER
from engine.match import Match
from engine.stats import CUMULATIVE_XP
from engine.vec import Vec2
from engine.world import World
from net.visual import capture_team_visual

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DT = 1.0 / 30.0


def _load(*parts):
    return load_pokemon(os.path.join(ROOT, *parts))


DOZO = _load("data", "pokemon", "dondozo.json")
FOE = _load("tests", "fixtures", "dummy_foe.json")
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
    """Partita vera (Match.update) su un campo spianato; niente ondate."""

    def setUp(self):
        random.seed(5)
        m = load_map(os.path.join(ROOT, "data", "maps", "map_3v3.json"))
        for y in range(30, 60):
            for x in range(10, 60):
                m.grid.tiles[y][x] = 0
        self.world = World(m.grid)
        self.match = Match(self.world, m)
        self.match._wave_timer = 1e9
        for e in list(self.world.entities.values()):
            if isinstance(e, (Minion, Wild)):
                self.world.remove(e.id)
        self.match.jungle.update = lambda dt: None
        self.match.time = 100.0
        self.u = spawn(self.world, DOZO, Vec2(20.5, Y), 0)
        self.match._recompute_stats(self.u)
        self.u.hp = self.u.max_hp
        self.u.order = "stop"
        self.u.attack_timer = 1e9    # niente attacchi base: solo mosse e Tatsugiri
        self.match._update_regen = lambda dt: None
        self.rank_all(self.u)
        self.tick(DT)

    def foe(self, x, y=Y):
        e = spawn(self.world, FOE, Vec2(x, y), 1)
        self.match._recompute_stats(e)
        e.max_hp = e.hp = 50000.0
        e.order = "stop"             # tiene la posizione
        e.attack_timer = 1e9
        return e

    def wild(self, kind, x, y=Y, hp=50000.0, xp=0.0, **kw):
        w = Wild(pos=Vec2(x, y), team=2, kind=kind, hp=hp, max_hp=hp, radius=0.5, speed=0.0,
                 reward_gold=80, reward_xp=xp, home=Vec2(x, y), **kw)
        self.world.add(w)
        return w

    def rank_all(self, p):
        for _ in range(20):
            for s in ("R", "Q", "W", "E"):
                if skills.can_rank_up(p, s):
                    skills.rank_up(p, s)

    def level(self, lv):
        self.match._gain_xp(self.u, CUMULATIVE_XP[lv] - self.u.xp + 1.0)
        self.match._update_evolution(0)
        self.rank_all(self.u)
        self.u.hp = self.u.max_hp

    def choose(self, slot, idx):
        self.assertIn(slot, self.u.pending_choices)
        evolution.apply_choice(self.u, slot, idx)
        self.rank_all(self.u)
        self.tick(DT)

    def cast(self, slot, x, y=Y, who=None):
        who = who or self.u
        ms = who.moveset[slot]
        if slot != "E":
            ms.cooldown_remaining = 0.0
        ms.rank = max(1, ms.rank)
        self.match._combat_hash.rebuild(self.world.combatants())
        self.match._cast(who, slot, x, y)

    def tick(self, sec):
        for _ in range(max(1, int(round(sec / DT)))):
            self.n = getattr(self, "n", 0) + 1
            self.match.update(DT, self.n)

    def spit(self, x, y=Y):
        """Comanda + atterraggio: ritorna Tatsugiri."""
        self.u.moveset["E"].cooldown_remaining = 0.0
        self.cast("E", x, y)
        self.tick(0.6)
        t = self.tatsu()
        self.assertIsNotNone(t)
        return t

    def tatsu(self):
        return next((m for m in self.world.minions() if is_tatsu(m) and m.alive), None)


class TestTatsugiri(Base):
    def test_never_attacks_epics(self):
        for kind, kw in (("meteo", {"weather": "sun"}), ("unown", {"form": "a"}),
                         ("regigigas", {}), ("arceus", {})):
            with self.subTest(kind):
                self.setUp()
                w = self.wild(kind, 27.0, **kw)
                w.attack_damage = 0.0
                w.attack_cooldown = 1e9
                t = self.spit(25.5)
                hp = w.hp
                self.tick(5.0)
                self.assertTrue(t.alive)
                self.assertIsNone(t.target_id)
                self.assertEqual(w.hp, hp)

    def test_prefers_camp_even_next_to_an_epic(self):
        epic = self.wild("meteo", 26.0, weather="sun")
        epic.attack_damage = 0.0
        camp = self.wild("camp", 28.5)
        camp.attack_damage = 0.0
        t = self.spit(25.5)
        hp = epic.hp
        self.tick(3.0)
        self.assertEqual(t.target_id, camp.id)
        self.assertLess(camp.hp, camp.max_hp)
        self.assertEqual(epic.hp, hp)

    def test_camp_damage_is_half_of_dondozo(self):
        camp = self.wild("camp", 27.0)
        t = self.spit(25.5)
        want = self.match._aa_power(self.u)[0] * 0.5
        self.assertAlmostEqual(self.match._basic_damage(t, camp), want, places=6)
        self.level(4)
        self.choose("T", 0)
        self.match._dozo_drop(self.u)
        t = self.spit(25.5)
        want = self.match._aa_power(self.u)[0] * 0.5 * 1.3   # Arricciato
        self.assertAlmostEqual(self.match._basic_damage(t, camp), want, places=6)

    def test_camp_clear_rewards_dondozo_from_afar(self):
        self.spit(25.5)
        camp = self.wild("camp", 27.0, hp=5.0, xp=100.0)
        self.u.pos = Vec2(50.5, 40.5)      # ben oltre i 10 tile
        gold, xp = self.u.gold, self.u.xp
        self.tick(2.0)
        self.assertFalse(camp.alive)
        self.assertGreater(self.u.gold, gold + 50)
        self.assertGreater(self.u.xp, xp)

    def test_stays_within_four_tiles_of_where_it_landed(self):
        t = self.spit(25.5)
        e = self.foe(33.0)
        for _ in range(150):
            e.hp = e.max_hp
            self.tick(DT)
            self.assertLessEqual(t.pos.dist(Vec2(25.5, Y)), 4.3)
        e.pos = Vec2(45.0, Y)
        self.tick(4.0)
        self.assertLess(t.pos.dist(Vec2(25.5, Y)), 0.5)   # torna al suo posto

    def test_vision_and_bush(self):
        for y in range(44, 52):
            for x in range(20, 30):
                self.world.grid.tiles[y][x] = TILE_BUSH
        t = self.spit(25.5)
        e = self.foe(39.0)
        self.assertEqual(t.vision, 6.0)
        seen = self.match.vision.is_enemy_visible
        e.pos = Vec2(33.2, Y)                   # 7,7 tile: lui lo vedrebbe, se non fosse nel cespuglio
        self.match._tatsu_ok = lambda *a: False    # non attacca
        self.tick(2.0)
        self.assertFalse(t.agitated)
        self.assertFalse(seen(1, t.id))
        del self.match._tatsu_ok
        e.pos = Vec2(30.6, Y)
        self.tick(2.0)
        self.assertTrue(t.agitated)             # attacca: si vede
        self.assertTrue(seen(1, t.id))

    def test_defeat_gives_50_gold_and_returns_after_30(self):
        e = self.foe(40.0)
        t = self.spit(25.5)
        gold = e.gold
        self.match._deal_damage(e, t, 1e6)
        self.assertAlmostEqual(e.gold - gold, 50.0)
        self.tick(DT)
        self.assertEqual(self.u.dozo_tatsu, AWAY)
        self.assertIsNone(self.tatsu())
        self.assertFalse(self.u.moveset["E"].ready)
        self.tick(29.5)
        self.assertEqual(self.u.dozo_tatsu, AWAY)
        self.tick(0.7)
        self.assertEqual(self.u.dozo_tatsu, IN_MOUTH)

    def test_stretchy_returns_after_20(self):
        self.level(4)
        self.choose("T", 2)
        e = self.foe(40.0)
        self.match._deal_damage(e, self.spit(25.5), 1e6)
        self.tick(19.5)
        self.assertEqual(self.u.dozo_tatsu, AWAY)
        self.tick(0.7)
        self.assertEqual(self.u.dozo_tatsu, IN_MOUTH)

    def test_dondozo_death_removes_it(self):
        e = self.foe(40.0)
        t = self.spit(25.5)
        gold = e.gold
        self.match._deal_damage(e, self.u, 1e6)
        got = e.gold - gold
        self.tick(DT)
        self.assertIsNone(self.world.get(t.id))
        self.assertEqual(self.u.dozo_tatsu, IN_MOUTH)
        self.assertEqual(self.match.dozo_out, {})
        self.assertGreater(got, 0)    # solo la taglia di Dondozo, non i 50 di Tatsugiri

    def test_death_while_it_is_flying(self):
        e = self.foe(40.0)
        self.cast("E", 27.0)
        self.assertEqual(len(self.match.dozo_spits), 1)
        self.match._deal_damage(e, self.u, 1e6)
        self.tick(1.0)
        self.assertIsNone(self.tatsu())
        self.assertEqual(self.match.dozo_spits, [])

    def test_disconnection_removes_it(self):
        from net.replay import halt
        t = self.spit(25.5)
        halt(self.u)                  # l'azione che l'host registra alla disconnessione
        self.tick(DT)
        self.assertIsNone(self.world.get(t.id))
        self.assertEqual(self.u.dozo_tatsu, IN_MOUTH)

    def test_removing_dondozo_from_the_world_removes_it(self):
        t = self.spit(25.5)
        self.world.remove(self.u.id)
        self.tick(DT)
        self.assertIsNone(self.world.get(t.id))

    def test_epic_is_not_provoked_and_towers_can_hit_it(self):
        t = self.spit(25.5)
        self.assertIsInstance(t, Minion)
        self.assertGreater(t.dozo_def, 0.0)

    def test_kill_counts_for_dondozo(self):
        t = self.spit(25.5)
        e = self.foe(28.0)
        e.hp = 1.0
        self.tick(2.0)
        self.assertFalse(e.alive)
        self.assertEqual(self.u.stat_kills, 1)
        self.assertTrue(t.alive)


class TestPassives(Base):
    def test_commander_only_with_tatsugiri_in_mouth(self):
        inside = (self.u.eff_attack(), self.u.eff_defense(), self.u.eff_sp_defense())
        self.spit(25.5)
        out = (self.u.eff_attack(), self.u.eff_defense(), self.u.eff_sp_defense())
        for a, b in zip(inside, out):
            self.assertAlmostEqual(a / b, 1.15, places=6)

    def test_river_and_rain_speed(self):
        base = self.u.speed
        self.world.grid.tiles[int(Y)][20] = TILE_RIVER
        self.tick(2 * DT)
        self.assertAlmostEqual(self.u.speed / base, 1.3, delta=0.01)

    def epic_down(self, w, killer=None):
        killer = killer or self.u
        w.hp = 1.0
        self.match._deal_damage(killer, w, 100.0)
        self.tick(DT)

    def test_big_bite_stops_at_five(self):
        base = self.u.max_hp
        for i in range(7):
            self.epic_down(self.wild("meteo", 23.0, weather="sun"))
            self.assertEqual(self.u.dozo_bites, min(5, i + 1))
        self.assertAlmostEqual(self.u.max_hp / base, 1.15, places=3)

    def test_big_bite_needs_participation_and_the_kill(self):
        ally = spawn(self.world, FOE, Vec2(22.0, Y), 0)
        self.epic_down(self.wild("meteo", 23.0, weather="sun"), ally)
        self.assertEqual(self.u.dozo_bites, 0)       # non ha partecipato
        w = self.wild("meteo", 23.0, weather="sun")
        self.match._deal_damage(self.u, w, 10.0)
        self.epic_down(w, ally)
        self.assertEqual(self.u.dozo_bites, 1)       # assist
        w = self.wild("meteo", 23.0, weather="sun")
        self.match._deal_damage(self.u, w, 10.0)
        self.epic_down(w, self.foe(24.0))
        self.assertEqual(self.u.dozo_bites, 1)       # l'ha preso il nemico
        self.epic_down(self.wild("camp", 23.0))
        self.assertEqual(self.u.dozo_bites, 1)       # un campo non è un epico

    def test_unown_wave_counts_once(self):
        ws = [self.wild("unown", 22.0 + i, form="abcd"[i]) for i in range(4)]
        for w in ws[:3]:
            self.epic_down(w)
            self.assertEqual(self.u.dozo_bites, 0)
        self.epic_down(ws[3])
        self.assertEqual(self.u.dozo_bites, 1)


class TestForms(Base):
    def test_offered_at_four_and_permanent(self):
        self.level(3)
        self.assertNotIn("T", self.u.pending_choices)
        self.level(4)
        self.assertIn("T", self.u.pending_choices)
        self.choose("T", 1)
        self.assertEqual(self.u.dozo_form, 2)
        self.assertFalse(evolution.apply_choice(self.u, "T", 0))
        self.assertEqual(self.u.dozo_form, 2)
        self.level(8)
        self.assertNotIn("T", self.u.pending_choices)

    def test_stat_bonuses(self):
        def stats(form):
            self.setUp()
            self.level(4)
            if form is not None:
                self.choose("T", form)
            self.tick(2 * DT)
            return (self.u.eff_attack(), self.u.eff_defense(), self.u.eff_sp_defense(),
                    self.u.speed)
        base = stats(None)
        for form, want in ((0, (1.1, 1, 1, 1)), (1, (1, 1.1, 1.1, 1)), (2, (1, 1, 1, 1.1))):
            for a, b, k in zip(stats(form), base, want):
                self.assertAlmostEqual(a / b, k, delta=0.005, msg=str(form))

    def test_droopy_has_more_hp(self):
        self.level(4)
        hp = self.spit(25.5).max_hp
        self.match._dozo_drop(self.u)
        self.choose("T", 1)
        t = self.spit(25.5)
        self.assertAlmostEqual(t.max_hp / hp, 1.5, places=5)
        self.assertEqual(t.minion_type, "tatsugiri_afflosciato")

    def test_bots_choose_a_form(self):
        self.u.is_bot = True
        self.level(4)
        self.assertIn(self.u.dozo_form, (1, 2, 3))


class TestMoves(Base):
    def test_surf_pushes_to_the_nearest_side(self):
        a, b = self.foe(24.0, Y + 0.6), self.foe(24.0, Y - 0.6)
        start = Vec2(self.u.pos.x, self.u.pos.y)
        self.cast("Q", 30.0)
        self.tick(1.5)
        self.assertAlmostEqual(a.pos.y, Y + 3.6, delta=0.3)
        self.assertAlmostEqual(b.pos.y, Y - 3.6, delta=0.3)
        self.assertLess(a.hp, a.max_hp)
        self.assertLess(self.u.pos.dist(start), 1e-6)

    def test_surf_reach_and_width(self):
        near, far, side = self.foe(26.0), self.foe(28.5), self.foe(24.0, Y + 3.2)
        self.cast("Q", 30.0)
        self.tick(1.5)
        self.assertLess(near.hp, near.max_hp)
        self.assertEqual(far.hp, far.max_hp)
        self.assertEqual(side.hp, side.max_hp)

    def test_surf_helps_allies_and_leaves_epics_in_place(self):
        ally = spawn(self.world, FOE, Vec2(23.0, Y), 0)
        epic = self.wild("meteo", 25.0, weather="sun")
        self.cast("Q", 30.0)
        self.tick(0.6)
        self.assertAlmostEqual(ally.speed_mult, 1.2)
        self.assertEqual(ally.hp, ally.max_hp)
        self.tick(0.6)
        self.assertLess(epic.hp, epic.max_hp)
        self.assertLess(epic.pos.dist(Vec2(25.0, Y)), 0.05)

    def test_soak_changes_type_and_restores(self):
        self.level(5)
        self.choose("Q", 0)
        e = self.foe(23.0)
        was = list(e.types)
        self.cast("Q", 30.0)
        self.tick(0.6)
        self.assertEqual(e.types, ["Water"])
        self.match._hatt_powder(e, 1.0)            # vince l'ultima, poi i tipi veri
        self.assertEqual(e.types, ["Psychic"])
        self.tick(1.2)
        self.assertEqual(e.types, was)
        self.cast("Q", 30.0)
        self.tick(5.5)
        self.assertEqual(e.types, was)

    def test_undertow_drags_back(self):
        self.level(5)
        self.choose("Q", 1)
        e = self.foe(25.0, Y + 0.4)
        self.cast("Q", 30.0)
        self.tick(1.3)
        hp, d = e.hp, e.pos.dist(self.u.pos)
        self.tick(2.0)
        self.assertLess(e.pos.dist(self.u.pos), d - 2.0)
        self.assertEqual(e.hp, hp)                 # il ritorno trascina e basta

    def order_hit(self, hp_frac, maxhp=100000.0, kind="meteo"):
        w = self.wild(kind, 22.2, hp=maxhp, weather="sun" if kind == "meteo" else "")
        w.hp = maxhp * hp_frac
        before = w.hp
        self.cast("W", 25.0)
        got = before - w.hp
        self.world.remove(w.id)
        self.tick(5.0)     # scade il bonus
        return got

    def test_order_up_bonus_on_epics(self):
        normal = self.order_hit(1.0, kind="camp")
        self.assertGreater(normal, 10.0)
        self.assertAlmostEqual(self.order_hit(1.0) / normal, 1.4, places=5)

    def test_order_up_below_15_percent_is_normal(self):
        normal = self.order_hit(1.0, kind="camp")
        self.assertAlmostEqual(self.order_hit(0.149), normal, places=5)
        self.assertAlmostEqual(self.order_hit(0.05), normal, places=5)

    def test_order_up_bonus_cannot_cross_15_percent(self):
        normal = self.order_hit(1.0, kind="camp")
        maxhp = 10000.0
        frac = 0.15 + 1.2 * normal / maxhp         # bonus intero: 0,2 colpi sotto la soglia
        self.assertAlmostEqual(self.order_hit(frac, maxhp), 1.2 * normal, places=4)
        frac = 0.15 + 0.5 * normal / maxhp         # il colpo normale passa comunque
        self.assertAlmostEqual(self.order_hit(frac, maxhp), normal, places=4)

    def test_order_up_buff_follows_form_and_needs_tatsugiri(self):
        atk = self.u.eff_attack()
        self.cast("W", 25.0)
        self.assertAlmostEqual(self.u.eff_attack() / atk, 1.15, places=6)
        self.tick(4.2)
        self.assertAlmostEqual(self.u.eff_attack(), atk, places=6)
        self.level(4)
        self.choose("T", 1)
        d = self.u.eff_defense()
        self.cast("W", 25.0)
        self.assertAlmostEqual(self.u.eff_defense() / d, 1.15, places=6)
        self.tick(4.2)
        self.spit(25.5)
        self.cast("W", 25.0)
        self.assertEqual(self.u.dozo_order_stat, "")

    def test_double_portion_hits_all_in_arc(self):
        self.level(6)
        a, b = self.foe(22.0, Y + 0.7), self.foe(22.0, Y - 0.7)
        self.cast("W", 25.0)
        self.assertEqual(sum(e.hp < e.max_hp for e in (a, b)), 1)
        self.choose("W", 0)
        a.hp = b.hp = 50000.0
        self.cast("W", 25.0)
        self.assertEqual(sum(e.hp < e.max_hp for e in (a, b)), 2)

    def test_slow_service_heals_and_lasts(self):
        self.level(6)
        self.choose("W", 1)
        self.u.hp = 100.0
        self.cast("W", 25.0)
        self.assertAlmostEqual(self.u.hp, 100.0 + 0.06 * self.u.max_hp, delta=1.0)
        self.assertAlmostEqual(self.u.dozo_order_until - self.match.time, 7.0, places=4)

    def test_command_lands_with_damage_and_slow(self):
        e = self.foe(26.0)
        self.spit(26.0)
        self.assertLess(e.hp, e.max_hp)
        self.assertAlmostEqual(e.slow_mult, 0.75, places=5)

    def test_recall_from_any_distance(self):
        self.spit(27.0)
        cd = self.u.dozo_e_ready
        self.u.pos = Vec2(55.0, 35.0)
        self.assertTrue(self.u.moveset["E"].ready)
        self.cast("E", 0.0)
        self.tick(1.3)
        self.assertEqual(self.u.dozo_tatsu, OUT)
        self.tick(0.4)
        self.assertEqual(self.u.dozo_tatsu, IN_MOUTH)
        self.assertIsNone(self.tatsu())
        left = self.u.moveset["E"].cooldown_remaining   # la ricarica vera non si perde
        self.assertAlmostEqual(left, cd - self.match.time, delta=0.1)

    def test_recall_takes_three_seconds_under_fire(self):
        t = self.spit(27.0)
        e = self.foe(55.0)
        self.cast("E", 0.0)
        self.tick(0.5)
        self.match._deal_damage(e, t, 5.0)
        self.tick(2.2)
        self.assertEqual(self.u.dozo_tatsu, OUT)
        self.tick(0.5)
        self.assertEqual(self.u.dozo_tatsu, IN_MOUTH)

    def test_shell_and_tasty_return(self):
        self.level(7)
        self.choose("E", 0)
        t = self.spit(27.0)
        e = self.foe(55.0)
        self.assertAlmostEqual(t.dozo_shell, 0.4 * t.max_hp, places=4)
        self.match._deal_damage(e, t, 0.3 * t.max_hp)
        self.assertEqual(t.hp, t.max_hp)
        self.match._deal_damage(e, t, 0.3 * t.max_hp)
        self.assertAlmostEqual(t.hp, 0.8 * t.max_hp, delta=1.0)

    def test_tasty_return_heals(self):
        self.level(7)
        self.choose("E", 1)
        self.spit(27.0)
        self.u.hp = 100.0
        self.cast("E", 0.0)
        self.tick(1.7)
        self.assertAlmostEqual(self.u.hp, 100.0 + 0.08 * self.u.max_hp, delta=1.0)

    def test_tide_counts_as_river(self):
        self.level(8)
        self.choose("R", 0)
        e = self.foe(25.0)
        base = self.u.speed
        self.assertFalse(self.match._river_at(e.pos))
        self.cast("R", 25.0)
        self.tick(3 * DT)
        self.assertTrue(self.match._river_at(e.pos))
        self.assertAlmostEqual(self.u.speed / base, 1.3, delta=0.01)
        self.assertAlmostEqual(e.slow_mult, 0.75)
        self.assertGreater(e.slow_until, self.match.time)
        self.assertAlmostEqual(self.match._water_boost(self.u.pos, 0), 1.2)
        self.assertAlmostEqual(self.match._water_boost(self.u.pos, 1), 1.0)
        self.u.pos = Vec2(45.0, 40.0)          # segue Dondozo
        self.tick(2 * DT)
        self.assertFalse(self.match._river_at(e.pos))
        self.tick(6.0)
        self.assertEqual(self.match.dozo_tides, [])

    def test_curse(self):
        self.level(8)
        self.choose("R", 1)
        atk, de, sp = self.u.eff_attack(), self.u.eff_defense(), self.u.speed
        self.cast("R", 25.0)
        self.tick(2 * DT)
        self.assertAlmostEqual(self.u.eff_attack() / atk, 1.4, places=5)
        self.assertAlmostEqual(self.u.eff_defense() / de, 1.4, places=5)
        self.assertAlmostEqual(self.u.speed / sp, 0.6, delta=0.01)
        pos = Vec2(self.u.pos.x, self.u.pos.y)
        self.match._item_push(self.u, Vec2(1, 0), 3.0)
        self.match._glim_shove(self.u, Vec2(0, Y), 3.0)
        self.match._apply_airborne(self.u, 1.0)
        self.tick(0.5)
        self.assertLess(self.u.pos.dist(pos), 1e-6)
        self.assertLessEqual(self.u.airborne_until, self.match.time)
        self.u.stun_until = -1.0
        self.match._apply_stun(self.u, 2.0)
        self.assertLessEqual(self.u.stun_until - self.match.time, 1.0 + 1e-6)
        self.tick(8.0)
        self.assertAlmostEqual(self.u.eff_attack(), atk, places=5)


class TestNet(Base):
    def test_visual_state_and_wire(self):
        from net import protocol as P, snapshot
        self.level(4)
        self.assertEqual(snapshot.capture_hud(self.u)[3], 1 << 4)
        self.choose("T", 2)
        t = self.spit(25.5)
        self.cast("Q", 30.0)
        vis = capture_team_visual(self.match, 0)
        self.assertTrue(vis)
        self.assertIn("tatsugiri_teso", P.MINION_TYPES)
        self.assertEqual(t.minion_type, "tatsugiri_teso")

    def test_lists_and_unit_state_survive_the_wire(self):
        """Onda, Tatsugiri in volo, Marea e stato delle unità arrivano al client;
        il punto di lancio dalla nebbia no."""
        self.level(8)
        self.choose("T", 1)
        self.choose("E", 0)
        self.choose("R", 0)
        self.cast("R", 25.0)
        self.cast("Q", 30.0)
        self.u.moveset["E"].cooldown_remaining = 0.0
        self.cast("E", 26.0)
        self.tick(DT)
        vis = capture_team_visual(self.match, 0)
        for name in ("dozo_waves", "dozo_spits", "dozo_tides"):
            self.assertEqual(len(vis[name]), 1, name)
        self.assertEqual(vis["u"][self.u.id]["dozo_form"], 2)
        self.tick(0.6)
        t = self.tatsu()
        vis = capture_team_visual(self.match, 0)
        self.assertEqual(vis["u"][t.id]["dozo_shell_pct"], 40)
        self.assertEqual(vis["u"][self.u.id]["dozo_tatsu"], 1)
        from net import snapshot
        from net.protocol import MINION_TYPES
        self.assertIn(MINION_TYPES.index("tatsugiri_afflosciato"), snapshot._entity(t))

    def test_choice_validation(self):
        from net import validation as V
        self.assertTrue(V.valid_choice(4, 2))
        self.assertFalse(V.valid_choice(4, 3))
        self.assertFalse(V.valid_choice(3, 2))
        self.assertFalse(V.valid_choice(5, 0))


if __name__ == "__main__":
    unittest.main()
