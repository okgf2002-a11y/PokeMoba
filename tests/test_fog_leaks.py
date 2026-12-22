"""Nebbia: nessun punto nascosto deve arrivare alla squadra avversaria."""
import unittest
from types import SimpleNamespace

import os
import random

import config
from engine.content import load_map, load_pokemon_def
from engine.match import Match
from engine.vec import Vec2
from engine.world import World
from net import protocol as P
from net.snapshot import FX_POINT_KEYS, fx_redact, fx_visible
from net.visual import _hide_origin
from sim.simulation import Simulation


class _Vis:
    """Si vede solo la colonna x >= 10."""

    def is_tile_visible(self, team, x, y):
        return x >= 10

    def is_enemy_visible(self, team, eid):
        return False


ENTS = {1: SimpleNamespace(team=0), 2: SimpleNamespace(team=1)}
MATCH = SimpleNamespace(world=SimpleNamespace(get=ENTS.get), vision=_Vis())


def _points(ev):
    pts = [ev[k] for k in ("a", "b", "c", "o") if k in ev]
    return pts + list(ev.get("pts", ()))


class TestFxRedact(unittest.TestCase):
    def check(self, ev):
        out = fx_redact(MATCH, 0, ev)
        for p in _points(out):
            self.assertGreaterEqual(p[0], 10, out)
        return out

    def test_shot_from_fog_hides_the_shooter(self):
        ev = {"kind": "projectile", "a": (2.5, 5.5), "b": (14.5, 5.5), "src": 2}
        out = self.check(ev)
        self.assertLess(out["a"][0], 10.3)   # parte dal bordo della nebbia
        self.assertEqual(out["b"], (14.5, 5.5))
        self.assertEqual(ev["a"], (2.5, 5.5))   # l'altra squadra lo riceve intero

    def test_dash_into_fog_hides_the_arrival(self):
        out = self.check({"kind": "dash", "a": (12.5, 5.5), "b": (3.5, 5.5), "src": 2})
        self.assertEqual(out["a"], (12.5, 5.5))

    def test_middle_point_and_list(self):
        self.check({"kind": "beam", "a": (2.5, 5.5), "b": (8.5, 5.5), "c": (11.5, 5.5)})
        out = self.check({"kind": "painsplit", "pts": [(1.5, 1.5), (20.5, 2.5)]})
        self.assertEqual(out["pts"], [(20.5, 2.5)])

    def test_own_moves_stay_whole(self):
        for own in ({"src": 1}, {"side": 0}):
            ev = {"kind": "projectile", "a": (14.5, 5.5), "b": (2.5, 5.5), **own}
            self.assertIs(fx_redact(MATCH, 0, ev), ev)


class TestOrigin(unittest.TestCase):
    def test_enemy_origin_is_clipped(self):
        d = {"pos": Vec2(14.5, 5.5), "origin": Vec2(2.5, 5.5), "team": 1}
        out = _hide_origin(_Vis(), 0, d, "pos", 1)
        self.assertGreaterEqual(out["origin"].x, 10)
        self.assertEqual(d["origin"].x, 2.5)
        self.assertIs(_hide_origin(_Vis(), 1, d, "pos", 1), d)

class TestBotMatch(unittest.TestCase):
    """Partita di soli bot: su ogni effetto vero, niente punti nella nebbia."""

    def test_no_hidden_point_reaches_the_enemy(self):
        from tests.test_smoke import _spawn
        random.seed(7)
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        m = load_map(os.path.join(root, config.MAPS[0][1]))
        world = World(m.grid)
        match = Match(world, m)
        c = Vec2(m.grid.width / 2, m.grid.height / 2)
        for i, rel in enumerate(config.ROSTER[:10]):
            d = load_pokemon_def(os.path.join(root, rel))
            _spawn(world, d, Vec2(c.x + (i % 5) - 2, c.y + (i // 5) * 3 - 1), i // 5, bot=True)
        sim = Simulation(world, config.TICK_DT, match=match)
        checked = 0
        for tick in range(2400):
            sim.step()
            events, match.fx_events = match.fx_events, []
            for team in (0, 1):
                for ev in events:
                    if not fx_visible(match, team, ev):
                        continue
                    out = fx_redact(match, team, ev)
                    if out is ev:
                        continue
                    checked += 1
                    pts = [out[k] for k in FX_POINT_KEYS
                           if isinstance(out.get(k), (tuple, list))] + list(out.get("pts") or ())
                    for p in pts:
                        self.assertTrue(match.vision.is_tile_visible(team, int(p[0]), int(p[1])),
                                        (tick, ev, out))
                    self.assertTrue(P.enc_fx(tick, [out]))
        self.assertGreater(checked, 0)


if __name__ == "__main__":
    unittest.main()
