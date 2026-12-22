"""Linea Minccino > Cinccino e regola on-hit (engine/cinccino.py, item_effects)."""
import os
import random
import unittest

from engine import evolution, skills
from engine.basic_attack import is_melee
from engine.content import load_map, load_pokemon_def as load_pokemon
from engine.entities import Wild
from engine.items import ItemCatalog
from engine.match import Match
from engine.stats import CUMULATIVE_XP
from engine.vec import Vec2
from engine.world import World

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DT = 1.0 / 30.0
MIN = load_pokemon(os.path.join(ROOT, "data", "pokemon", "minccino.json"))
FOE = load_pokemon(os.path.join(ROOT, "tests", "fixtures", "dummy_foe.json"))
GHOST = load_pokemon(os.path.join(ROOT, "data", "pokemon", "gastly.json"))
LITTEN = load_pokemon(os.path.join(ROOT, "data", "pokemon", "litten.json"))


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
        self.u = spawn(self.world, MIN, Vec2(20.5, 47.5), 0)
        self.e = self.foe(FOE, 22.5)
        self.match._update_regen = lambda dt: None
        self.rank_all(self.u)

    def foe(self, d, x, y=47.5):
        e = spawn(self.world, d, Vec2(x, y), 1)
        e.max_hp = e.hp = 50000.0
        return e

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
        for e in self.world.pokemons():
            if e.team == 1:
                e.max_hp = e.hp = 50000.0

    def choose(self, slot, idx, p=None):
        p = p or self.u
        if slot not in p.pending_choices:
            p.pending_choices.append(slot)
        evolution.apply_choice(p, slot, idx)
        self.rank_all(p)

    def cast(self, slot, x, y=47.5, who=None):
        who = who or self.u
        ms = who.moveset[slot]
        ms.cooldown_remaining = 0.0
        ms.rank = max(1, ms.rank)
        who.channel_until = -1.0
        self.match._combat_hash.rebuild(self.world.combatants())
        self.match._cast(who, slot, x, y)

    def tick(self, sec):
        for _ in range(int(round(sec / DT))):
            self.match.time += DT
            self.match._combat_hash.rebuild(self.world.combatants())
            self.match._update_cinc(DT)
            self.match._update_incin(DT)
            self.match._update_status(DT)

    def aa(self, a, b):
        self.match._aa_land(a, b, self.match._aa_snapshot(a, b))

    def spy_onhit(self):
        """Registra la potenza grezza (prima delle difese) dei danni on-hit."""
        raw, orig = [], self.match._basic_damage

        def spy(attacker, target, power=None, magic=None):
            if self.match._onhit_busy and power is not None:
                raw.append((target.id, power, target.hp))
            return orig(attacker, target, power=power, magic=magic)
        self.match._basic_damage = spy
        return raw


class TestOnHit(Base):
    def test_iron_plate_full_q_is_about_ten_percent(self):
        """Lastraferro: la Q completa (5 colpi di Cinccino) infligge come on-hit circa
        il 10% degli HP attuali prima delle difese (0,35 x 6% x 5), non il 30%."""
        self.level(8)
        self.u.items = ["iron_plate"]
        raw = self.spy_onhit()
        hp0 = self.e.hp
        self.cast("Q", self.e.pos.x)
        self.tick(0.8)
        self.assertEqual(len(raw), 5)
        frac = sum(r[1] for r in raw) / hp0
        self.assertGreater(frac, 0.09)
        self.assertLess(frac, 0.11)
        for _, power, hp in raw:
            self.assertAlmostEqual(power / hp, 0.06 * 0.35, places=6)

    def test_plate_same_for_every_q(self):
        for idx in (0, 1):
            with self.subTest(upgrade=idx):
                self.setUp()
                self.level(8)
                self.choose("Q", idx)
                self.u.items = ["iron_plate"]
                raw = self.spy_onhit()
                hp0 = self.e.hp
                self.cast("Q", self.e.pos.x)
                self.tick(1.2)
                self.assertAlmostEqual(sum(r[1] for r in raw) / hp0, 0.105, delta=0.012)

    def test_basic_attack_is_full(self):
        self.u.items = ["iron_plate"]
        raw = self.spy_onhit()
        hp0 = self.e.hp
        self.aa(self.u, self.e)
        self.assertEqual(len(raw), 1)
        self.assertAlmostEqual(raw[0][1] / raw[0][2], 0.06, places=6)
        self.assertLess(raw[0][2], hp0)   # dopo il danno dell'attacco

    def test_plate_neutral_cap_scales(self):
        self.level(8)
        self.u.items = ["iron_plate"]
        w = Wild(id=99001, pos=Vec2(21.5, 47.5), team=2, max_hp=9e5, hp=9e5)
        raw = self.spy_onhit()
        self.match._item_on_hit(self.u, w, 0.35)
        self.assertAlmostEqual(raw[0][1], 60 * 0.35)

    def test_items_marked(self):
        cat = ItemCatalog.load(os.path.join(ROOT, "data", "items.json"))
        ids = {i.id for i in cat.items.values() if i.on_hit}
        self.assertEqual(ids, {"iron_plate", "poison_barb", "black_sludge", "silver_powder",
                               "rusted_sword", "soft_sand"})
        self.assertTrue(all(cat.get(i).note.startswith(("On-hit", "Rigenera")) for i in ids))

    def test_default_coefficient_is_zero(self):
        """Una mossa senza "onhit" non attiva gli effetti on-hit."""
        c = spawn(self.world, FOE, Vec2(20.5, 46.5), 0)
        c.items = ["iron_plate", "black_sludge", "rusted_sword"]
        mv = c.moveset["Q"].chosen
        self.assertEqual(mv.onhit, 0.0)
        raw = self.spy_onhit()
        self.match._hit(c, mv, 1, self.e)
        self.assertEqual(raw, [])
        self.assertEqual((c.rust_stacks, self.e.poison_until), (0, -1.0))

    def test_non_numeric_once_per_cast_and_target(self):
        self.level(8)
        self.u.items = ["poison_barb", "black_sludge", "soft_sand"]
        n = {"heal": 0, "poison": 0, "slow": 0}
        for key, name in (("heal", "_apply_healcut"), ("poison", "_apply_poison"),
                          ("slow", "_apply_slow")):
            orig = getattr(self.match, name)

            def spy(*a, _o=orig, _k=key, **k):
                n[_k] += 1
                return _o(*a, **k)
            setattr(self.match, name, spy)
        self.cast("Q", self.e.pos.x)
        self.tick(0.8)
        self.assertEqual(n, {"heal": 1, "poison": 1, "slow": 1})
        self.cast("Q", self.e.pos.x)     # un altro lancio: di nuovo una volta
        self.tick(0.8)
        self.assertEqual(n, {"heal": 2, "poison": 2, "slow": 2})

    def test_soft_sand_weaker_on_area_moves(self):
        self.level(8)
        self.u.items = ["soft_sand"]
        self.cast("Q", self.e.pos.x)              # bersaglio singolo: -20%
        self.assertAlmostEqual(self.e.slow_mult, 0.8)
        self.tick(4.0)
        self.choose("R", 1)
        self.cast("R", 20.5)
        self.tick(DT * 2)
        self.assertAlmostEqual(self.e.slow_mult, 0.9)   # ad area: -10%

    def test_stacks_max_two_per_cast(self):
        self.level(8)
        self.u.items = ["rusted_sword"]
        self.cast("Q", self.e.pos.x)
        self.tick(0.8)
        self.assertEqual(self.u.rust_stacks, 2)
        self.aa(self.u, self.e)          # un attacco base: una carica
        self.assertEqual(self.u.rust_stacks, 3)

    def test_on_hit_does_not_chain(self):
        self.u.items = ["iron_plate", "silver_powder", "black_sludge"]
        calls, orig = [], self.match._deal_damage

        def deal(a, t, amount, **k):
            calls.append(amount)
            self.match._item_on_hit(self.u, self.e, 1.0)   # tentativo di innesco a catena
            return orig(a, t, amount, **k)
        self.match._deal_damage = deal
        self.match._item_on_hit(self.u, self.e, 1.0)
        self.assertEqual(len(calls), 2)   # Lastraferro e Polvere Argento, una volta

    def test_lariat_uses_the_rule(self):
        """Darkest Lariat (Incineroar): coefficiente 0,25, max 2 cariche per lancio."""
        inc = spawn(self.world, LITTEN, Vec2(21.5, 47.5), 0)
        self.level(8, inc)
        self.choose("R", 0, inc)
        inc.items = ["rusted_sword", "iron_plate"]
        raw = self.spy_onhit()
        self.cast("R", 22.5, who=inc)
        self.tick(1.0)
        self.assertEqual(inc.rust_stacks, 2)
        self.assertGreater(len(raw), 3)
        for _, power, hp in raw:
            self.assertAlmostEqual(power / hp, 0.06 * 0.25, places=6)


class TestCinccino(Base):
    def test_evolution_and_stats(self):
        self.assertEqual((self.u.name, self.u.types, self.u.passive_id),
                         ("Minccino", ["Normal"], "puliziamaniacale"))
        self.level(7)
        self.assertEqual(self.u.name, "Minccino")
        self.level(8)
        self.assertEqual((self.u.name, self.u.passive_id, self.u.attack_range),
                         ("Cinccino", "abillegame", 2.5))

    def test_tail_whip_is_melee_and_hits_ghosts(self):
        self.assertTrue(is_melee(self.u))
        g = self.foe(GHOST, 21.5)
        n = self.foe(FOE, 21.5, 48.5)
        g.stats = n.stats
        for q in (g, n):
            self.aa(self.u, q)
        self.assertAlmostEqual(50000 - g.hp, 50000 - n.hp, delta=1.0)

    def test_slap_hits_three_then_five(self):
        hits, orig = [], self.match._hit
        self.match._hit = lambda *a, **k: (hits.append(self.match.time), orig(*a, **k))[1]
        t0 = self.match.time
        self.cast("Q", self.e.pos.x)
        self.tick(0.8)
        self.assertEqual(len(hits), 3)
        self.assertAlmostEqual(hits[-1] - t0, 0.6, delta=DT * 1.5)
        hits.clear()
        self.level(8)
        self.cast("Q", self.e.pos.x)
        self.tick(0.8)
        self.assertEqual(len(hits), 5)

    def test_slap_rank_one_is_thirty_percent_attack(self):
        raw = []
        orig = self.match._mitigate_hit
        self.match._mitigate_hit = lambda c, t, r, **k: (raw.append(r), orig(c, t, r, **k))[1]
        self.match._hit(self.u, self.u.moveset["Q"].chosen, 1, self.e)
        self.assertAlmostEqual(raw[0], 0.3 * self.u.eff_attack() * 1.15, places=4)   # STAB

    def test_slap_while_moving_and_interrupted_by_stun(self):
        self.cast("Q", self.e.pos.x)
        self.assertLessEqual(self.u.channel_until, self.match.time)   # può muoversi
        hp = self.e.hp
        self.match._apply_stun(self.u, 1.0)
        self.tick(0.8)
        self.assertEqual(self.e.hp, hp)

    def test_slap_out_of_range_keeps_cooldown(self):
        self.e.pos = Vec2(30.5, 47.5)
        self.cast("Q", 30.5)
        self.assertEqual(self.u.moveset["Q"].cooldown_remaining, 0.0)

    def test_seed_projectiles(self):
        self.choose("Q", 0)
        self.assertEqual(self.u.moveset["Q"].chosen.type, "Grass")
        self.e.pos = Vec2(25.4, 47.5)
        self.cast("Q", 25.4)
        self.assertEqual(len(self.match.cinc_shots), 1)
        self.assertEqual(self.e.hp, 50000.0)      # non ancora arrivato
        self.tick(1.2)
        self.assertLess(self.e.hp, 50000.0)
        self.assertEqual(self.match.cinc_shots, [])

    def test_rock_splash_without_onhit(self):
        self.level(8)
        self.choose("Q", 1)
        near = self.foe(FOE, 22.5, 48.6)
        far = self.foe(FOE, 22.5, 51.5)
        near.stats = self.e.stats
        self.u.items = ["iron_plate"]
        raw = self.spy_onhit()
        self.cast("Q", 22.5, 47.2)
        self.tick(0.8)
        self.assertEqual({r[0] for r in raw}, {self.e.id})
        self.assertLess(near.hp, 50000.0)
        self.assertEqual(far.hp, 50000.0)

    def test_clean_every_five_hits(self):
        ms = self.u.moveset["E"]
        ms.cooldown_remaining = 8.0
        for _ in range(4):
            self.aa(self.u, self.e)
        self.assertEqual(self.match._cinc_speed_mult(self.u), 1.0)
        self.aa(self.u, self.e)
        self.assertAlmostEqual(self.match._cinc_speed_mult(self.u), 1.15)
        self.assertAlmostEqual(ms.cooldown_remaining, 7.0)
        self.assertEqual(self.u.cinc_hits, 0)
        self.tick(2.1)
        self.assertEqual(self.match._cinc_speed_mult(self.u), 1.0)

    def test_clean_counts_single_move_hits(self):
        self.level(8)
        self.u.moveset["E"].cooldown_remaining = 8.0
        self.u.cinc_hits = 0
        self.cast("Q", self.e.pos.x)
        self.tick(0.8)
        self.assertGreater(self.u.cinc_clean_until, self.match.time)

    def test_tickle(self):
        a0, d0 = self.e.eff_attack(), self.e.eff_defense()
        self.cast("W", self.e.pos.x)
        self.assertAlmostEqual(self.e.eff_attack(), a0 * 0.85)
        self.assertAlmostEqual(self.e.eff_defense(), d0 * 0.85)
        self.assertTrue(self.match._has_status(self.e))
        self.tick(3.1)
        self.assertAlmostEqual(self.e.eff_attack(), a0)
        self.assertAlmostEqual(self.e.eff_defense(), d0)

    def test_weak_spot_three_attacks(self):
        self.choose("W", 0)
        base = self.match._cinc_as_bonus(self.u)
        self.cast("W", self.e.pos.x)
        self.u.target_id = self.e.id
        self.assertAlmostEqual(self.match._cinc_as_bonus(self.u), base + 0.4)
        self.u.target_id = -5               # un altro bersaglio: niente bonus
        self.assertAlmostEqual(self.match._cinc_as_bonus(self.u), base)
        self.u.target_id = self.e.id
        for _ in range(3):
            self.aa(self.u, self.e)
        self.assertAlmostEqual(self.match._cinc_as_bonus(self.u), base)

    def test_broom_cleans_self_and_enemy_zones(self):
        self.choose("W", 1)
        c = Vec2(20.5, 47.5)
        mk = lambda team, x: {"c": Vec2(x, 47.5), "radius": 1.0, "team": team,   # noqa: E731
                              "start": 100.0, "end": 200.0}
        self.match.smogs = [mk(1, 22.0), mk(0, 22.0), mk(1, 30.0)]
        self.match.sand_pits = [{"c": c, "r": 1.0, "team": 1, "caster_id": self.e.id, "big": False}]
        self.match._apply_slow(self.u, 0.5, 5.0)
        self.u.burn_until = 200.0
        self.e.pos = Vec2(40.5, 47.5)       # nessun bersaglio: pulisce lo stesso
        self.cast("W", 21.5)
        self.assertEqual([(z["team"], z["c"].x) for z in self.match.smogs], [(0, 22.0), (1, 30.0)])
        self.assertEqual(self.match.sand_pits, [])
        self.assertFalse(self.match._has_status(self.u))
        self.assertGreater(self.u.moveset["W"].cooldown_remaining, 0.0)

    def test_slick_dodges_basic_attacks_not_moves(self):
        self.cast("E", 16.5)
        self.assertAlmostEqual(self.u.pos.x, 16.5, delta=0.1)
        hp = self.u.hp
        self.aa(self.e, self.u)
        self.assertEqual(self.u.hp, hp)
        self.match._hit(self.e, self.e.moveset["Q"].chosen, 1, self.u)
        self.assertLess(self.u.hp, hp)
        self.tick(0.8)
        hp = self.u.hp = self.u.max_hp
        self.aa(self.e, self.u)
        self.assertLess(self.u.hp, hp)

    def test_double_polish_charges(self):
        self.choose("E", 0)
        ms = self.u.moveset["E"]
        self.tick(DT)
        self.assertEqual(ms.charges_cur, 2.0)
        self.cast("E", 18.5)
        self.tick(DT)
        self.assertLess(ms.charges_cur, 2.0)
        self.assertTrue(ms.charges_cur >= 1.0)
        self.tick(3.0)
        self.cast("E", 20.5)
        self.tick(DT)
        self.assertLess(ms.charges_cur, 1.0)
        t = list(self.u.cinc_charge_t)
        self.assertEqual(len(t), 2)
        self.assertGreater(t[1] - t[0], 2.5)   # ricariche separate
        self.tick(11.5)
        self.assertGreaterEqual(ms.charges_cur, 1.0)

    def test_slide_applies_onhit_once_to_each(self):
        self.choose("E", 1)
        self.e.pos = Vec2(21.8, 47.5)
        b = self.foe(FOE, 23.0)
        self.u.items = ["iron_plate"]
        raw = self.spy_onhit()
        self.cast("E", 24.5)
        self.assertEqual(sorted(r[0] for r in raw), sorted([self.e.id, b.id]))
        for _, power, hp in raw:
            self.assertAlmostEqual(power / hp, 0.03, places=6)

    def test_frenzy_second_hit(self):
        self.level(8)
        self.choose("R", 0)
        base = self.match._cinc_as_bonus(self.u)
        self.cast("R", 20.5)
        self.assertAlmostEqual(self.match._cinc_as_bonus(self.u), base + 0.25)
        self.u.crit = 0.0
        hp = self.e.hp
        self.aa(self.u, self.e)
        first = hp - self.e.hp
        self.tick(0.2)
        self.assertAlmostEqual(hp - first - self.e.hp, first * 0.4, delta=0.5)
        self.assertEqual(self.u.cinc_hits, 2)
        self.u.items = ["iron_plate"]
        raw = self.spy_onhit()
        self.aa(self.u, self.e)
        self.tick(0.2)
        self.assertEqual([round(r[1] / r[2], 4) for r in raw], [0.06, 0.03])
        self.tick(6.0)
        self.assertAlmostEqual(self.match._cinc_as_bonus(self.u), base)

    def test_spin_five_hits_slow_walk(self):
        self.level(8)
        self.choose("R", 1)
        hits, orig = [], self.match._hit
        self.match._hit = lambda *a, **k: (hits.append(a[3].id), orig(*a, **k))[1]
        b = self.foe(FOE, 18.5)
        out = self.foe(FOE, 25.5)
        self.u.cinc_clean_until = -1.0
        self.cast("R", 20.5)
        self.assertAlmostEqual(self.u.cinc_spin_mult, 0.7)
        self.tick(2.2)
        self.assertEqual((hits.count(self.e.id), hits.count(b.id), hits.count(out.id)), (5, 5, 0))
        self.assertLess(self.u.cinc_spin_until, self.match.time)

    def test_spin_interrupted(self):
        self.level(8)
        self.choose("R", 1)
        self.cast("R", 20.5)
        self.match._apply_stun(self.u, 0.5)
        self.tick(DT * 2)
        self.assertLess(self.u.cinc_spin_until, self.match.time)
        self.assertLessEqual(self.u.channel_until, self.match.time)


if __name__ == "__main__":
    unittest.main()
