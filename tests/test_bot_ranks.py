"""Punti mossa dei bot: prima un grado a ogni mossa Q/W/E, poi la priorità."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config
from engine import evolution, skills
from engine.content import load_map, load_pokemon_def
from engine.match import Match
from engine.vec import Vec2
from engine.world import World

DEFS = [load_pokemon_def(os.path.join(ROOT, rel)) for rel in config.ROSTER]


class TestBotRanks(unittest.TestCase):
    def setUp(self):
        m = load_map(os.path.join(ROOT, config.DEFAULT_MAP))
        self.world = World(m.grid)
        self.match = Match(self.world, m)

    def bot(self, d):
        return self.world.spawn_pokemon(
            pos=Vec2(5.5, 5.5), team=0, dex=d.dex, name=d.name, color=d.color,
            speed=d.base_speed, is_bot=True, types=d.types, base_stats=d.base_stats,
            growth=d.growth, moves=d.moves, evolutions=d.evolutions, role=d.role,
            passive=d.passive)

    def check(self, p, level):
        self.assertEqual(skills.available_points(p), 0)
        for slot in "QWE":
            self.assertGreaterEqual(p.moveset[slot].rank, 1, (p.name, level, slot))

    def test_whole_roster_has_every_move(self):
        """Sia salendo un livello alla volta, sia con tutti i punti insieme."""
        for d in DEFS:
            for step in (True, False):
                for level in (3, 7):
                    with self.subTest(linea=d.name, livello=level, uno_alla_volta=step):
                        p = self.bot(d)
                        for lv in range(1, level + 1) if step else (level,):
                            p.level = lv
                            self.match._bot_spend_points(p)
                        self.check(p, level)

    def test_priority_after_first_ranks(self):
        """Coperte tutte le mosse resta l'ordine di prima: R, Q, E, W."""
        p = self.bot(DEFS[0])
        seen = []
        for lv in range(1, 10):
            p.level = lv
            if lv == 8:
                p.pending_choices.append("R")
                evolution.apply_choice(p, "R", 0)
            before = {s: m.rank for s, m in p.moveset.items()}
            self.match._bot_spend_points(p)
            seen += [s for s, m in p.moveset.items() if m.rank > before.get(s, 0)]
        self.assertEqual("".join(seen), "QEWQQEQE")   # al liv.8 il punto è della R

    def test_missing_slot_is_skipped(self):
        """Una casella assente non ferma il bot: gli altri gradi si danno lo stesso."""
        p = self.bot(DEFS[0])
        del p.moveset["Q"]
        p.level = 2
        self.match._bot_spend_points(p)
        self.assertEqual([p.moveset[s].rank for s in "EW"], [1, 1])


if __name__ == "__main__":
    unittest.main()
