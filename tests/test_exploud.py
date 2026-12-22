"""Linea Whismur: Volume, Senza Voce, Acuto, Urlo, Tubi Aperti, Gran Concerto e
Ondaboato (engine/exploud.py)."""
import os
import random
import unittest

from engine import evolution, skills
from engine.content import load_map, load_pokemon_def as load_pokemon
from engine.exploud import MUTE_TIME, VOL_HIT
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


EXPL = poke("whismur")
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
        self.u = spawn(self.world, EXPL, Vec2(CX, Y), 0)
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


class Expl(Base):
    def setUp(self):
        super().setUp()
        self.u.attack_timer = 1e9                # attacchi base solo quando li chiede il test

    def vol(self, v):
        self.u.expl_volume = float(v)
        self.u.expl_aa_at = self.match.time

    def land(self, t):
        """Un attacco base che parte e arriva subito."""
        m = self.match
        m._combat_hash.rebuild(self.world.combatants())
        m._aa_land(self.u, t, self.snap(t))

    def snap(self, t):
        self.u.aa_stealth = False
        s = self.match._aa_snapshot(self.u, t)
        self.match._expl_snap(self.u, s)
        return s

    def lost(self, t):
        return 50000.0 - t.hp

    def fired(self, slot):
        """La mossa parte? (la ricarica si spende solo se parte)"""
        self.cast(slot, CX + 3)
        return self.cd(slot) > 0.0


class TestLine(Expl):
    def test_line(self):
        self.assertEqual([(e["level"], e["dex"], e["attack_range"]) for e in EXPL.evolutions],
                         [(1, 293, 6.0), (4, 294, 6.0), (8, 295, 7.0)])
        self.assertEqual((self.u.dex, self.u.attack_range, self.u.types), (295, 7.0, ["Normal"]))
        self.assertEqual(EXPL.recommended_items, ["choice_band", "quick_claw", "zoom_lens", "iron_plate"])
        moves = [m for s in EXPL.moves.values()
                 for m in ([s["base"]] if s.get("base") else []) + s["upgrades"]]
        self.assertEqual(len(moves), 11)
        self.assertTrue(all(m["id"].startswith("exploud_") for m in moves))
        self.assertEqual({m["shape"] for m in moves if m.get("sound")}, {"explq", "explw", "explboom"})

    def test_whismur_speed_floor(self):
        """Stesso pavimento di Trapinch: la Velocità 28 non lo rende più lento di così."""
        from engine.stats import Stats, derive
        t = derive(Stats.from_dict(poke("trapinch").base_stats), 1).move_speed_tiles
        w = derive(Stats.from_dict(EXPL.base_stats), 1).move_speed_tiles
        self.assertGreaterEqual(w, t)
        self.assertAlmostEqual(w, t, delta=0.05)

    def test_basic_attack_untyped_and_domed(self):
        f = self.foe(CX + 4)
        seen = []
        real = self.match._deal_damage
        self.match._deal_damage = lambda a, t, n, dmg_type=None, **k: (
            seen.append(dmg_type), real(a, t, n, dmg_type=dmg_type, **k))
        self.land(f)
        self.assertEqual(seen, [None])


class TestVolume(Expl):
    def test_gain_and_bonus(self):
        f = self.foe(CX + 4)
        a0, d0 = self.match._expl_as_bonus(self.u), self.match._expl_aa_mult(self.u)
        self.assertEqual((a0, d0), (0.0, 1.0))
        self.land(f)
        self.assertEqual(self.u.expl_volume, VOL_HIT)
        self.vol(50)
        self.assertAlmostEqual(self.match._expl_as_bonus(self.u), 0.30)
        self.assertAlmostEqual(self.match._expl_aa_mult(self.u), 1.125)

    def test_decay(self):
        self.vol(60)
        self.tick(1.9)
        self.assertEqual(self.u.expl_volume, 60.0)
        self.tick(1.1)
        self.assertAlmostEqual(self.u.expl_volume, 45.0, delta=1.1)
        self.tick(5)
        self.assertEqual(self.u.expl_volume, 0.0)

    def test_pierce_from_70(self):
        near, back, side, far = (self.foe(CX + 4), self.foe(CX + 6), self.foe(CX + 6, Y + 2.5),
                                 self.foe(CX + 9))
        self.vol(69)
        self.land(near)
        self.assertEqual(self.lost(back), 0.0)
        self.vol(70)
        near.hp = 50000.0
        self.u.crit = 0.0
        self.u.items = ["iron_plate"]            # Lastraferro: solo sul bersaglio
        self.match._item_on_hit = lambda a, t, *x, **k: self.assertIs(t, near)
        self.land(near)
        self.assertAlmostEqual(self.lost(back), self.lost(near) * 0.4, delta=2.0)
        self.assertEqual((self.lost(side), self.lost(far)), (0.0, 0.0))

    def test_pierce_stops_at_wall_and_dodge(self):
        near, back = self.foe(CX + 3), self.foe(CX + 5)
        self.vol(80)
        self.wall(int(CX + 4))
        self.land(near)
        self.assertEqual(self.lost(back), 0.0)

    def test_voiceless_at_100(self):
        f = self.foe(CX + 4)
        self.vol(95)
        self.land(f)
        self.assertEqual(self.u.expl_volume, 100.0)
        self.assertGreater(self.u.expl_mute_until, self.match.time)
        self.u.order, self.u.order_target_id, self.u.attack_timer = "attack", f.id, 0.0
        hp = f.hp
        self.tick(MUTE_TIME - 0.1)
        self.assertEqual((f.hp, self.u.expl_volume), (hp, 100.0))
        self.tick(0.2)
        self.assertEqual(self.u.expl_volume, 0.0)
        self.tick(2.0)
        self.assertLess(f.hp, hp)                # la voce è tornata

    def test_voiceless_blocks_sound_only(self):
        self.level(8)
        self.choose("R", 1)
        self.u.expl_mute_until = self.match.time + 2.0
        for slot in ("Q", "W", "R"):
            self.assertFalse(self.fired(slot), slot)
        self.cast("E", CX)
        self.assertGreater(self.u.expl_plant_until, self.match.time)
        self.u.expl_mute_until = -1.0
        for slot in ("W", "Q", "R"):
            self.assertTrue(self.fired(slot), slot)

    def test_warning_from_85(self):
        f = self.foe(CX + 4)
        for v, want in ((70, 0), (78, 1), (90, 1), (94, 0)):   # 94+7 = Senza Voce
            self.vol(v)
            self.match.fx_events.clear()
            self.land(f)
            n = sum(e.get("fx") == "explwarn" for e in self.match.fx_events)
            self.assertEqual(n, want, v)
            self.u.expl_mute_until = -1.0

    def test_death_resets(self):
        self.vol(80)
        self.cast("E", CX)
        self.match._deal_damage(self.foe(CX + 2), self.u, 1e9)
        self.tick(DT)
        self.assertFalse(self.u.alive)
        self.assertEqual((self.u.expl_volume, self.u.expl_plant_until), (0.0, -1.0))
        self.assertGreater(self.cd("E"), 5.0)    # la E riprende la sua ricarica


class TestQ(Expl):
    def shot(self, vol, foes, up=None, t=1.2):
        if up is not None:
            self.choose("Q", up)
        self.vol(vol)
        for f in foes:
            f.hp = 50000.0
        self.cast("Q", CX + 5)
        self.tick(t)
        return [self.lost(f) for f in foes]

    def test_wave(self):
        fs = [self.foe(CX + 3), self.foe(CX + 8.5)]
        side = self.foe(CX + 5, Y + 2.0)
        self.wall(int(CX + 6))                   # attraversa anche i muri
        self.cast("Q", CX + 5)
        self.tick(0.4)
        self.assertEqual(self.lost(fs[0]), 0.0)  # sta caricando
        self.tick(0.8)
        self.assertTrue(all(self.lost(f) > 0 for f in fs))
        self.assertEqual(self.lost(side), 0.0)

    def test_volume_spent(self):
        f = [self.foe(CX + 3)]
        d0, = self.shot(0, f)
        d1, = self.shot(80, f)
        self.assertAlmostEqual(d1 / d0, 1.8, delta=0.03)
        self.assertEqual(self.u.expl_volume, 0.0)

    def test_echo(self):
        f = [self.foe(CX + 3)]
        d0, = self.shot(0, f)
        d1, = self.shot(0, f, up=0, t=1.8)
        self.assertAlmostEqual(d1 / d0, 1.5, delta=0.03)
        self.assertEqual(self.match.expl_waves, [])

    def test_half_voice(self):
        f = [self.foe(CX + 3)]
        d0, = self.shot(80, f)
        d1, = self.shot(80, f, up=1)
        self.assertAlmostEqual(d1 / d0, 0.75, delta=0.03)
        self.assertAlmostEqual(self.u.expl_volume, 40.0)

    def test_no_voiceless_while_charging(self):
        f = self.foe(CX + 3)
        self.vol(97)
        self.cast("Q", CX + 5)
        self.land(f)                             # colpo già in volo
        self.assertEqual(self.u.expl_volume, 99.0)
        self.tick(1.0)
        self.assertEqual((self.u.expl_volume, self.u.expl_mute_until), (0.0, -1.0))

    def test_passes_domes(self):
        f = self.foe(CX + 5)
        c = f.pos
        self.match.tox_domes.append({"id": 9, "kind": "bunker", "c": Vec2(c.x, c.y), "r": 1.5,
                                     "team": 1, "caster_id": f.id, "start": 0.0, "end": 1e9,
                                     "blocked": 0, "cut": 1.0, "touched": set(), "hit": set()})
        self.match._update_tox = lambda dt: None
        self.cast("Q", CX + 5)
        self.tick(1.0)
        self.assertGreater(self.lost(f), 0.0)
        self.assertTrue(self.match._expl_domed(0, self.u.pos, f.pos))


class TestW(Expl):
    def test_push_and_slow(self):
        f, back = self.foe(CX + 2), self.foe(CX - 2)
        self.cast("W", CX + 3)
        self.assertGreater(self.lost(f), 0.0)
        self.assertAlmostEqual(f.slow_mult, 0.7)
        self.assertEqual(f.dashlock_until, -1.0)
        self.tick(0.5)
        self.assertAlmostEqual(f.pos.x, CX + 4, delta=0.25)
        self.assertEqual(self.lost(back), 0.0)

    def test_deafening(self):
        f = self.foe(CX + 2)
        self.choose("W", 0)
        self.cast("W", CX + 3)
        self.assertAlmostEqual(f.dashlock_until, self.match.time + 2.0)

    def test_whistle_once_per_cast(self):
        self.choose("W", 1)
        self.vol(10)
        self.cast("W", CX + 3)
        self.assertEqual(self.u.expl_volume, 10.0)      # a vuoto: niente
        self.foe(CX + 2), self.foe(CX + 2.5, Y + 0.5)
        self.cast("W", CX + 3)
        self.assertEqual(self.u.expl_volume, 30.0)


class TestE(Expl):
    def test_reach(self):
        m = self.match
        f = self.foe(CX + 7.6 + self.u.radius + 0.4)
        self.assertFalse(m._within_attack(self.u, f))
        self.cast("E", CX)
        self.assertAlmostEqual(m._auto_reach(self.u), 8.5)
        self.assertTrue(m._within_attack(self.u, f))    # la portata vale davvero
        self.u.items = ["zoom_lens"]
        self.assertAlmostEqual(m._auto_reach(self.u), 7 * 1.15 + 1.5)

    def test_shoots_while_planted_and_ignores_moves(self):
        f = self.foe(CX + 8.5)
        self.cast("E", CX)
        self.u.attack_timer = 0.0
        self.u.order, self.u.move_dest = "move", Vec2(CX - 5, Y)
        self.u.set_path([Vec2(CX - 5, Y)])
        self.tick(3.0)
        self.assertAlmostEqual(self.u.pos.x, CX, places=3)
        self.assertGreater(self.lost(f), 0.0)

    def test_damage(self):
        f = self.foe(CX + 3)
        self.cast("W", CX + 3)
        d0 = self.lost(f)
        self.cast("E", CX)
        self.assertAlmostEqual(self.match._expl_aa_mult(self.u), 1.15)
        f.pos, f.hp = Vec2(CX + 3, Y), 50000.0
        self.cast("W", CX + 3)
        self.assertAlmostEqual(self.lost(f) / d0, 1.15, delta=0.02)

    def test_exit_early(self):
        self.cast("E", CX)
        self.assertEqual(self.cd("E"), 0.0)             # di nuovo pronta per uscire
        self.tick(1.0)
        self.cast("E", CX, keep_cd=True)
        self.assertAlmostEqual(self.u.expl_plant_until, self.match.time + 0.4)
        self.assertGreater(self.cd("E"), 5.0)
        self.tick(0.3)
        self.assertEqual(self.match._expl_speed_mult(self.u), 0.0)
        self.tick(0.2)
        self.assertEqual(self.match._expl_speed_mult(self.u), 1.0)
        self.assertGreater(self.cd("E"), 5.0)

    def test_ends_after_5s(self):
        self.cast("E", CX)
        self.tick(4.9)
        self.assertGreater(self.u.expl_plant_until, self.match.time)
        self.tick(0.2)
        self.assertEqual(self.u.expl_plant_until, -1.0)
        self.assertGreater(self.cd("E"), 4.0)

    def test_upgrades(self):
        d0, s0 = self.u.eff_defense(), self.u.eff_sp_defense()
        self.choose("E", 0)
        self.cast("E", CX)
        self.tick(DT)
        self.assertAlmostEqual(self.u.eff_defense() / d0, 1.25, places=3)
        self.assertAlmostEqual(self.u.eff_sp_defense() / s0, 1.25, places=3)
        self.choose("E", 1)
        self.u.expl_plant_until = -1.0
        self.cast("E", CX)
        f = self.foe(CX + 4)
        self.vol(0)
        self.land(f)
        self.assertEqual(self.u.expl_volume, 4.0)
        self.u.expl_plant_until = -1.0
        self.land(f)
        self.assertEqual(self.u.expl_volume, 11.0)


class TestR(Expl):
    def test_concert(self):
        f = self.foe(CX + 4)
        self.choose("R", 0)
        self.vol(10)
        self.cast("R", CX)
        self.assertEqual(self.u.expl_volume, 70.0)
        for _ in range(8):
            self.land(f)
        self.assertEqual((self.u.expl_volume, self.u.expl_mute_until), (99.0, -1.0))
        self.cast("Q", CX + 5)
        self.tick(0.6)
        self.assertEqual(self.u.expl_volume, 70.0)      # non scende sotto il minimo
        self.tick(5.35)
        self.assertEqual(self.u.expl_mute_until, -1.0)
        self.tick(0.2)
        self.assertGreater(self.u.expl_mute_until, self.match.time)
        self.assertLessEqual(self.u.expl_mute_until, self.match.time + 1.0)
        self.tick(1.0)
        self.assertLess(self.u.expl_volume, 20.0)

    def test_boom(self):
        self.choose("R", 1)
        near, far, out = self.foe(CX + 3), self.foe(CX - 6), self.foe(CX, Y + 9)
        self.vol(0)
        self.cast("R", CX)
        self.tick(0.9)
        self.assertEqual(self.lost(near), 0.0)
        self.tick(0.2)
        d0 = self.lost(near)
        self.assertGreater(d0, 0.0)
        self.assertAlmostEqual(self.lost(far) / d0, 0.5, delta=0.02)
        self.assertEqual(self.lost(out), 0.0)
        near.hp = 50000.0
        self.vol(90)
        self.cast("R", CX)
        self.tick(1.1)
        self.assertAlmostEqual(self.lost(near) / d0, 1.9, delta=0.03)
        self.assertEqual(self.u.expl_volume, 0.0)

    def test_boom_interrupted(self):
        self.choose("R", 1)
        f = self.foe(CX + 3)
        for hit in (lambda: self.match._apply_stun(self.u, 0.5),
                    lambda: self.match._apply_fear(self.u, f.pos, 0.5),
                    lambda: setattr(self.u, "silence_until", self.match.time + 0.5),
                    lambda: setattr(self.u, "pos", Vec2(CX, Y + 1.0))):
            self.u.pos = Vec2(CX, Y)
            self.vol(50)
            self.cast("R", CX)
            self.tick(0.3)
            hit()
            self.tick(1.0)
            self.assertEqual(self.lost(f), 0.0)
            self.assertEqual(self.match.expl_charges, [])
            self.assertEqual(self.u.expl_volume, 50.0)  # il Volume non si consuma
            self.u.silence_until = self.u.fear_until = self.u.stun_until = -1.0


class TestBot(Expl):
    def bot(self, t):
        self.u.pending_cast = None
        self.assertTrue(self.match._bot_expl_cast(self.u, t))
        return self.u.pending_cast and self.u.pending_cast[0]

    def test_bot(self):
        f = self.foe(CX + 6)
        for ms in self.u.moveset.values():
            ms.cooldown_remaining = 0.0
        self.assertEqual(self.bot(f), "E")               # lontano: si pianta
        self.u.moveset["E"].cooldown_remaining = self.u.moveset["R"].cooldown_remaining = 9.0
        self.vol(90)
        self.assertEqual(self.bot(f), "Q")               # scarica il Volume
        f.pos = Vec2(CX + 2, Y)
        self.assertEqual(self.bot(f), "W")
        self.u.expl_mute_until = self.match.time + 1.0
        self.assertIsNone(self.bot(f))                   # senza voce non ci prova


class TestSound(unittest.TestCase):
    def test_sound_flag_matches_the_blocked_shapes(self):
        """"sound" (HUD, bot) e le forme fermate da _expl_precheck sono le stesse."""
        import json
        shapes = {True: set(), False: set()}

        def walk(o):
            if isinstance(o, dict):
                if str(o.get("shape", "")).startswith("expl"):
                    shapes[bool(o.get("sound"))].add(o["shape"])
                o = list(o.values())
            for x in o if isinstance(o, list) else ():
                walk(x)
        with open("data/pokemon/whismur.json", encoding="utf8") as f:
            walk(json.load(f))
        self.assertEqual(shapes[True], {"explq", "explw", "explboom"})
        self.assertEqual(shapes[False], {"explplant", "explshow"})

    def test_sounds(self):
        from game import sfx
        for name in ("shout", "voice_warn", "voice_out"):
            self.assertIn(name, sfx.NAMES)
            self.assertGreater(len(sfx.samples(name)), 100)
        self.assertEqual(sfx.sound_of({"kind": "area", "fx": "explwarn"}), "voice_warn")
        self.assertIsNone(sfx.sound_of({"kind": "beam", "fx": "explpierce"}))
        self.assertEqual(sfx.sound_of({"kind": "area", "fx": "altro"}), "boom")


class TestNet(Expl):
    def test_visual(self):
        f = self.foe(CX + 3)
        self.vol(60)
        self.cast("Q", CX + 5)
        self.tick(DT)
        for team in (0, 1):
            v = capture_team_visual(self.match, team)
            self.assertEqual(len(v["expl_charges"]), 1)
            self.assertEqual(v["u"][self.u.id]["expl_volume"], 60.0)   # lo vedono tutti
        self.tick(0.55)
        self.assertEqual(len(self.match.expl_waves), 1)
        self.assertTrue(f.alive)


if __name__ == "__main__":
    unittest.main()
