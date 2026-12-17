"""Rework dei minion: crescita separata contro i campioni, oro/XP nel tempo,
cannone d'assedio e aggro (niente ritorsione su chi farma, bersagli di ripiego,
guinzaglio misurato dalla lane). L'IA si prova sia in Python sia in Rust."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config
from engine.match import MINION_STATS, _MINION_LEASH, _MINION_RETURN_DONE
from engine.vec import Vec2
from tests.test_match_rules import DT, Base, spawn


class TestMinionScaling(Base):
    def test_champion_damage_grows_slower(self):
        self.match.time = 600.0
        m = self.minion(1)
        k = 1.0 + config.MINION_SCALE_PER_MIN * 10.0
        kc = 1.0 + config.MINION_CHAMP_SCALE_PER_MIN * 10.0
        self.assertAlmostEqual(m.attack_damage, MINION_STATS["melee"]["attack_damage"] * k)
        self.assertAlmostEqual(m.attack_damage * m.champ_dmg_mult,
                               MINION_STATS["melee"]["attack_damage"] * kc)
        hero = spawn(self.world, Vec2(50, 50), 0)
        other = self.minion(0)
        vs_hero = self.match._basic_damage(m, hero)
        vs_minion = self.match._basic_damage(m, other)
        self.assertAlmostEqual(vs_minion, m.attack_damage)
        self.assertLess(vs_hero, vs_minion * kc / k * 1.01)

    def test_gold_and_xp_grow_with_cap(self):
        base = self.minion(1)
        self.assertEqual(base.gold, MINION_STATS["melee"]["gold"])
        self.match.time = 600.0
        mid = self.minion(1, "caster")
        self.assertEqual(mid.gold, MINION_STATS["caster"]["gold"] + 5)
        self.assertAlmostEqual(mid.xp, MINION_STATS["caster"]["xp"] * 1.15)
        self.match.time = 3600.0
        late = self.minion(1)
        self.assertEqual(late.gold, MINION_STATS["melee"]["gold"] + config.MINION_GOLD_MAX_BONUS)
        self.assertAlmostEqual(late.xp, MINION_STATS["melee"]["xp"]
                               * (1 + config.MINION_XP_MAX_BONUS))

    def test_cannon_every_two_waves_late(self):
        self.match.time = config.CANNON_LATE_TIME
        got = []
        for _ in range(4):
            self.match._spawn_queue.clear()
            self.match._wave_timer = 0.0
            self.match._update_waves(0.0)
            got.append(any(q[3] == "cannon" for q in self.match._spawn_queue
                           if q[1] == 0 and q[2] == "mid"))
        self.assertEqual(got.count(True), 2)
        self.assertNotEqual(got[0], got[1])

    def test_cannon_sieges_harder(self):
        tower = self.towers(1)[0]
        cannon, melee = self.minion(0, "cannon"), self.minion(0)
        rc = self.match._basic_damage(cannon, tower) / cannon.attack_damage
        rm = self.match._basic_damage(melee, tower) / melee.attack_damage
        self.assertAlmostEqual(rc, config.CANNON_STRUCT_DMG_MULT)
        self.assertAlmostEqual(rm, config.STRUCT_MINION_DMG_MULT)
        self.assertGreater(rc, rm)


class TestMinionAggro(Base):
    """Ogni test gira due volte: IA in Rust (se c'e') e in Python."""

    def engines(self):
        out = [("python", None)]
        if self.match._minion_ai is not None:
            out.append(("rust", self.match._minion_ai))
        return out

    def tick(self):
        self.match._combat_hash.rebuild(self.world.combatants())
        self.match._update_ai(DT)

    def lane_spot(self, m, i=0):
        a, b = m.lane_points[i], m.lane_points[i + 1]
        return Vec2((a.x + b.x) / 2, (a.y + b.y) / 2), (b - a).normalized()

    def fresh(self, name, ai):
        self.setUp()
        self.match._minion_ai = ai if ai is None else self.match._minion_ai

    def test_farming_does_not_pull_aggro(self):
        for name, ai in self.engines():
            with self.subTest(engine=name):
                self.fresh(name, ai)
                m = self.minion(0)
                p, _d = self.lane_spot(m)
                m.pos = p
                foe = self.minion(1)
                foe.pos = Vec2(p.x + 0.9, p.y)
                foe.hp = foe.max_hp = 1e6
                hero = spawn(self.world, Vec2(p.x - 1.5, p.y), 1)
                for _ in range(20):
                    self.match._deal_damage(hero, m, 0.01)   # il campione farma m
                    self.tick()
                    self.assertEqual(m.target_id, foe.id)

    def test_fallback_target_yields_to_minion(self):
        for name, ai in self.engines():
            with self.subTest(engine=name):
                self.fresh(name, ai)
                m = self.minion(0)
                p, _d = self.lane_spot(m)
                m.pos = p
                hero = spawn(self.world, Vec2(p.x + 1.0, p.y), 1)
                self.tick()
                self.assertEqual(m.target_id, hero.id)
                foe = self.minion(1)
                foe.pos = Vec2(p.x - 2.0, p.y)
                self.tick()
                self.assertEqual(m.target_id, foe.id)

    def test_defends_ally_champion(self):
        for name, ai in self.engines():
            with self.subTest(engine=name):
                self.fresh(name, ai)
                m = self.minion(0)
                p, _d = self.lane_spot(m)
                m.pos = p
                foe = self.minion(1)
                foe.pos = Vec2(p.x + 0.9, p.y)
                foe.hp = foe.max_hp = 1e6
                self.tick()
                self.assertEqual(m.target_id, foe.id)
                ally = spawn(self.world, Vec2(p.x - 1.0, p.y + 1.0), 0)
                hero = spawn(self.world, Vec2(p.x - 2.0, p.y), 1)
                self.match._combat_hash.rebuild(self.world.combatants())
                self.match._deal_damage(hero, ally, 5.0)   # chiamata d'aiuto
                self.tick()
                self.assertEqual(m.target_id, hero.id)

    def test_leash_from_lane_and_return(self):
        for name, ai in self.engines():
            with self.subTest(engine=name):
                self.fresh(name, ai)
                m = self.minion(0)
                p, d = self.lane_spot(m)
                perp = Vec2(-d.y, d.x)
                m.pos = p + perp * (_MINION_LEASH + 0.5)
                hero = spawn(self.world, m.pos + perp * 2.5, 1)
                self.tick()
                st = self.match._ai[m.id]
                self.assertIsNone(m.target_id)
                self.assertIn("ret", st)
                self.assertLess(st["ret"].dist(p), 0.01)   # punto della lane piu' vicino
                hero.pos = m.pos + perp * 0.5                # gli si mette addosso
                self.tick()
                self.assertIsNone(m.target_id)               # rientra senza voltarsi
                m.pos = st["ret"] + perp * (_MINION_RETURN_DONE * 0.5)
                hero.pos = m.pos + perp * 1.0
                self.tick()
                self.assertNotIn("ret", st)
                self.assertEqual(m.target_id, hero.id)       # arrivato: torna a combattere

    def test_champion_dropped_sooner_than_minion(self):
        for name, ai in self.engines():
            with self.subTest(engine=name):
                self.fresh(name, ai)
                m = self.minion(0)
                p, d = self.lane_spot(m)
                m.pos = p
                hero = spawn(self.world, p + d * 2.0, 1)
                self.tick()
                self.assertEqual(m.target_id, hero.id)
                hero.pos = p + d * (m.aggro * 1.4)   # oltre 1,25 x aggro: mollato
                self.tick()
                self.assertNotEqual(m.target_id, hero.id)


if __name__ == "__main__":
    unittest.main()
