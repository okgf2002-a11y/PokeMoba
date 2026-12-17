"""Comportamento di ogni campo (engine/jungle.py, CAMP_SPECIES): Carnivine attira
chi lo colpisce da lontano, Tangela e ragni sono unita' vere, le ragnatele
rallentano, gli Hoppip scappano; il gruppo combatte e si resetta insieme."""
import math
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config
from engine.content import load_map, load_pokemon_def
from engine.entities import Wild
from engine.match import Match
from engine.vec import Vec2
from engine.world import World

FOE = load_pokemon_def(os.path.join(ROOT, "tests", "fixtures", "dummy_foe.json"))
DT = config.TICK_DT


def spawn(world, d, pos, team):
    return world.spawn_pokemon(pos=pos, team=team, dex=d.dex, name=d.name, color=d.color,
                               speed=d.base_speed, is_bot=False, types=d.types,
                               base_stats=d.base_stats, moves=d.moves,
                               evolutions=d.evolutions, role=d.role, passive=d.passive,
                               attack_range=d.attack_range,
                               attack_cooldown=d.attack_cooldown, attack_fx=d.attack_fx)


class CampCase(unittest.TestCase):
    SPECIES = "tangela"
    FLIP = False

    def setUp(self):
        m = load_map(os.path.join(ROOT, "data", "maps", "map_3v3.json"))
        self.world = World(m.grid)
        self.match = Match(self.world, m)
        self.match.time = 100.0
        self.jg = self.match.jungle
        self.slot = next(i for i, c in enumerate(self.jg._camps)
                         if c["species"] == self.SPECIES and c["flip"] == self.FLIP)
        self.camp = self.jg._camps[self.slot]
        self.jg._spawn_camp(self.slot, self.camp)
        self.members = [self.world.get(i) for i in self.camp["ids"]]
        self.center = self.camp["pos"]

    def free_spot(self, dist, frm=None):
        g = self.world.grid
        c = frm or self.center
        for k in range(32):
            a = k * math.pi / 16
            x, y = c.x + dist * math.cos(a), c.y + dist * math.sin(a)
            if g.is_walkable(int(x), int(y)) and g.line_of_sight(c.x, c.y, x, y):
                return Vec2(x, y)
        self.fail("nessun tile libero attorno al campo")

    def tick(self, secs):
        for _ in range(int(round(secs / DT))):
            self.jg._update_pulls(DT)
            for w in self.members:
                if w.alive:
                    self.jg.camp_ai(w, DT)
            self.world.tick(DT)
            self.match._update_combat(DT)
            self.match.time += DT


class TestTangela(CampCase):
    def test_three_real_units(self):
        self.assertEqual(len(self.members), 3)
        self.assertTrue(all(w.species == "tangela" for w in self.members))
        self.assertAlmostEqual(sum(w.max_hp for w in self.members), config.CAMP_HP * 1.2)
        self.assertAlmostEqual(sum(w.reward_gold for w in self.members), config.CAMP_GOLD_SMALL)
        for w in self.members:
            self.assertTrue(self.world.grid.is_walkable_point(w.home.x, w.home.y))
        homes = [w.home for w in self.members]
        for i in range(3):
            for j in range(i + 1, 3):
                self.assertGreaterEqual(homes[i].dist(homes[j]),
                                        self.members[i].radius + self.members[j].radius - 1e-6)

    def test_hit_one_provokes_all(self):
        p = spawn(self.world, FOE, self.free_spot(3.5), 0)
        self.match._deal_damage(p, self.members[0], 10.0)
        self.tick(0.2)
        self.assertTrue(all(w.provoked for w in self.members))

    def test_group_resets_together(self):
        p = spawn(self.world, FOE, self.free_spot(3.5), 0)
        self.match._deal_damage(p, self.members[1], 10.0)
        self.tick(0.5)
        p.pos = Vec2(self.center.x + 30.0, self.center.y)
        self.tick(0.2)
        for w in self.members:   # chi era gia' alla tana finisce il reset subito
            self.assertFalse(w.provoked)
            self.assertTrue(w.resetting or w.pos.dist(w.home) < 0.2)
        self.tick(6.0)
        for w in self.members:
            self.assertFalse(w.resetting)
            self.assertLess(w.pos.dist(w.home), 0.2)

    def test_respawn_after_all_dead_and_honey_once(self):
        p = spawn(self.world, FOE, self.free_spot(2.0), 0)
        for i, w in enumerate(self.members):
            last = i == len(self.members) - 1
            w.hp = 0.0
            w.alive = False
            self.assertEqual(self.jg.camp_cleared_by(w), last)
            self.jg.on_wild_death(w, p)
            self.assertEqual(bool(self.camp["ids"]), not last)
        self.assertAlmostEqual(self.camp["next"], self.match.time + config.CAMP_RESPAWN)


class TestTangelaRed(CampCase):
    FLIP = True

    def test_layout_rotated(self):
        # Il blu mette i compagni sotto il centro (dy > 0); il rosso, ruotato di 180
        # gradi, sopra (le tane si adattano ai muri, quindi solo il verso).
        dys = [w.home.y - self.center.y for w in self.members[1:]]
        self.assertTrue(all(dy < 0 for dy in dys), dys)


class TestCarnivine(CampCase):
    SPECIES = "carnivine"

    def test_pulls_far_attacker(self):
        w = self.members[0]
        p = spawn(self.world, FOE, self.free_spot(4.5), 0)
        self.match._deal_damage(p, w, 10.0)
        self.tick(0.1)
        self.assertGreater(p.stun_until, self.match.time)
        self.tick(0.6)
        self.assertLess(p.pos.dist(w.pos), w.radius + p.radius + 0.6)
        # Una sola liana per ricarica.
        p.pos = self.free_spot(4.5)
        w.pos = Vec2(w.home.x, w.home.y)
        self.match._deal_damage(p, w, 10.0)
        self.tick(0.1)
        self.assertLess(p.stun_until, self.match.time)

    def test_no_pull_when_close(self):
        w = self.members[0]
        p = spawn(self.world, FOE, self.free_spot(2.0), 0)
        self.match._deal_damage(p, w, 10.0)
        self.tick(0.1)
        self.assertLess(p.stun_until, self.match.time)
        self.assertFalse(self.jg._pulls)


class TestSpiders(CampCase):
    SPECIES = "ariados"

    def test_one_big_three_small(self):
        sp = sorted(w.species for w in self.members)
        self.assertEqual(sp, ["ariados", "spinarak", "spinarak", "spinarak"])
        big = next(w for w in self.members if w.species == "ariados")
        self.assertTrue(all(big.max_hp > w.max_hp for w in self.members if w is not big))
        self.assertAlmostEqual(sum(w.reward_gold for w in self.members), config.CAMP_GOLD_SMALL)

    def test_no_web_on_passerby(self):
        big = next(w for w in self.members if w.species == "ariados")
        p = spawn(self.world, FOE, self.free_spot(3.0, big.home), 0)
        hp0 = p.hp
        self.tick(2.0)
        self.assertEqual(p.hp, hp0)
        self.assertFalse(big.provoked)

    def test_webs_slow(self):
        big = next(w for w in self.members if w.species == "ariados")
        p = spawn(self.world, FOE, self.free_spot(3.0, big.home), 0)
        hp0 = p.hp
        self.match._deal_damage(p, big, 10.0)
        for _ in range(40):
            self.tick(0.05)
            if p.hp < hp0:
                break
        self.assertLess(p.hp, hp0)
        self.assertGreater(p.slow_until, self.match.time)
        self.assertLess(p.slow_mult, 1.0)


class TestHoppip(CampCase):
    SPECIES = "hoppip"

    def test_flees_when_hit_then_fights(self):
        self.assertEqual(len(self.members), 2)
        w = self.members[0]
        self.assertEqual(w.speed, config.HOPPIP_SPEED)
        p = spawn(self.world, FOE, self.free_spot(1.6, w.home), 0)
        d0 = p.pos.dist(w.pos)
        self.match._deal_damage(p, w, 10.0)
        self.tick(0.8)
        self.assertGreater(p.pos.dist(w.pos), d0 + 1.0)       # e' scappato
        self.assertIsNone(w.target_id)                         # e non attacca
        self.assertLessEqual(w.pos.dist(w.home), config.CAMP_LEASH)
        self.assertFalse(w.resetting)
        self.tick(config.HOPPIP_FLEE)
        self.assertEqual(w.target_id, p.id)                    # poi torna a combattere


class TestNetSpecies(CampCase):
    def test_snapshot_carries_species(self):
        from net import protocol as P
        from net.snapshot import _entity
        w = self.members[0]
        extra = _entity(w)[-1]
        self.assertEqual(P.WILD_KINDS[extra & 15], "camp")
        self.assertEqual(P.CAMP_SPECIES[extra >> 4], "tangela")
        self.assertIsInstance(w, Wild)



class TestCampBuffs(CampCase):
    """Buff dei campi grandi: a chi da' l'ultimo colpo, rubati uccidendo il portatore."""
    SPECIES = "slowbro"

    def kill(self, w, killer):
        w.hp = 0.0
        self.match._on_death(w, killer)

    def magmortar(self):
        slot = next(i for i, c in enumerate(self.jg._camps)
                    if c["species"] == "magmortar" and not c["flip"])
        self.jg._spawn_camp(slot, self.jg._camps[slot])
        return self.world.get(self.jg._camps[slot]["ids"][0])

    def test_slowbro_buff_shortens_cooldowns(self):
        p = spawn(self.world, FOE, self.free_spot(2.0), 0)
        self.kill(self.members[0], p)
        self.assertAlmostEqual(p.slowbro_buff_until,
                               self.match.time + config.CAMP_BUFF_DURATION)
        ms = p.moveset["Q"]
        ms.rank = max(1, ms.rank)
        base = ms.chosen.cooldown_at(ms.rank)
        self.match._cast(p, "Q", p.pos.x + 3.0, p.pos.y)
        self.assertAlmostEqual(ms.cooldown_remaining,
                               base * 100.0 / (100.0 + config.SLOWBRO_BUFF_HASTE), places=4)
        self.match.time += config.CAMP_BUFF_DURATION + 0.1   # scaduto: ricarica piena
        ms.cooldown_remaining = 0.0
        self.match._cast(p, "Q", p.pos.x + 3.0, p.pos.y)
        self.assertAlmostEqual(ms.cooldown_remaining, base, places=4)

    def test_small_camp_gives_no_buff(self):
        slot = next(i for i, c in enumerate(self.jg._camps) if c["species"] == "carnivine")
        self.jg._spawn_camp(slot, self.jg._camps[slot])
        p = spawn(self.world, FOE, self.free_spot(2.0), 0)
        self.kill(self.world.get(self.jg._camps[slot]["ids"][0]), p)
        self.assertLess(p.slowbro_buff_until, 0.0)
        self.assertLess(p.magmortar_buff_until, 0.0)

    def test_magmortar_attacks_burn(self):
        p = spawn(self.world, FOE, self.free_spot(2.0), 0)
        foe = spawn(self.world, FOE, self.free_spot(3.0), 1)
        ally = spawn(self.world, FOE, self.free_spot(3.0), 0)
        self.kill(self.magmortar(), p)
        self.assertGreater(p.magmortar_buff_until, self.match.time)
        self.match._item_after_aa(p, ally)          # gli alleati non bruciano
        self.assertLess(ally.magma_burn_until, self.match.time)
        self.match._item_after_aa(p, foe)
        self.assertAlmostEqual(foe.magma_burn_until, self.match.time + config.MAGMA_BURN_DUR)
        foe.max_hp = foe.hp = 5000.0
        steps = int(round(config.MAGMA_BURN_DUR / DT)) + 30
        for _ in range(steps):
            self.jg._update_burns(DT)
            self.match.time += DT
        dps = config.MAGMA_BURN_BASE + config.MAGMA_BURN_PER_LEVEL * p.level
        self.assertAlmostEqual(5000.0 - foe.hp, dps * config.MAGMA_BURN_DUR,
                               delta=dps * DT * 2 + 1.0)

    def test_killer_steals_remaining_buffs(self):
        holder = spawn(self.world, FOE, self.free_spot(2.0), 0)
        thief = spawn(self.world, FOE, self.free_spot(3.0), 1)
        self.kill(self.members[0], holder)
        self.kill(self.magmortar(), holder)
        self.match.time += 30.0
        holder.hp = 0.0
        self.match._on_death(holder, thief)
        left = config.CAMP_BUFF_DURATION - 30.0
        self.assertAlmostEqual(thief.slowbro_buff_until, self.match.time + left)
        self.assertAlmostEqual(thief.magmortar_buff_until, self.match.time + left)
        self.assertLess(holder.slowbro_buff_until, 0.0)
        self.assertLess(holder.magmortar_buff_until, 0.0)

    def test_buff_lost_without_champion_killer(self):
        holder = spawn(self.world, FOE, self.free_spot(2.0), 0)
        self.kill(self.members[0], holder)
        holder.hp = 0.0
        self.match._on_death(holder, None)   # torre, minion, campo...
        self.assertLess(holder.slowbro_buff_until, 0.0)

    def test_buff_reaches_online_clients(self):
        from net.visual import _unit_state
        p = spawn(self.world, FOE, self.free_spot(2.0), 0)
        self.kill(self.members[0], p)
        self.assertIn("slowbro_buff_until", _unit_state(p, self.match.time))


if __name__ == "__main__":
    unittest.main()
