"""Predizione visiva del lancio delle mosse online (game/cast_predict)."""
import inspect
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine.lines import hook_names  # noqa: E402
from engine.match import CAST_ANIMS, Match  # noqa: E402
from game.cast_predict import (CONFIRM_SLACK, LEAD_EXTRA, NEEDS_TARGET, CastPredict,  # noqa: E402
                               can_cast)
from net import protocol as P  # noqa: E402
from net.prediction import KEEP, Predictor  # noqa: E402

SOUND = {"projectile": "shoot", "area": "boom"}


def sound_of(e):
    return SOUND.get(e.get("kind"))


def cast_events(move="ember", me=5, kind="projectile"):
    return [{"eid": me, "anim": "Shoot", "move": move},
            {"kind": kind, "src": me, "move": move}]


class TestCastPredict(unittest.TestCase):
    def test_host_confirms_pose_and_sound_once(self):
        p = CastPredict()
        self.assertEqual(p.try_start("ember", "projectile", 0.1), (True, None))   # suono ignoto
        ev = cast_events()
        p.on_events(ev, 5, sound_of)
        self.assertTrue(ev[0].get("pred"))
        self.assertNotIn("snd_pred", ev[1])            # la prima volta suona alla conferma
        p.update(1.0)
        self.assertEqual(p.try_start("ember", "projectile", 0.1), (True, "shoot"))
        ev = cast_events() + cast_events()[1:]
        p.on_events(ev, 5, sound_of)
        self.assertTrue(ev[1].get("snd_pred"))
        self.assertNotIn("snd_pred", ev[2])            # un secondo colpo suona
        self.assertEqual(p.update(1.0), [])

    def test_impacts_are_never_anticipated(self):
        p = CastPredict()
        p.on_events(cast_events("quake", kind="area"), 5, sound_of)
        self.assertEqual(p.try_start("quake", "area", 0.1), (True, None))

    def test_unconfirmed_cast_is_cancelled(self):
        p = CastPredict()
        p.try_start("ember", "projectile", 0.1)
        self.assertEqual(p.update(0.1 + LEAD_EXTRA), [])
        self.assertEqual(p.update(CONFIRM_SLACK + 0.01), ["ember"])
        ev = cast_events()
        p.on_events(ev, 5, sound_of)                   # arriva tardi: si gioca normale
        self.assertNotIn("pred", ev[0])

    def test_key_mashing_and_other_units(self):
        p = CastPredict()
        self.assertIsNotNone(p.try_start("ember", "projectile", 0.1))
        self.assertIsNone(p.try_start("ember", "projectile", 0.1))
        self.assertIsNotNone(p.try_start("dash", "dash", 0.1))   # due mosse di fila: sì
        ev = cast_events(me=7)
        p.on_events(ev, 5, sound_of)
        self.assertNotIn("pred", ev[0])

    def test_every_precheck_shape_is_excluded(self):
        """Una mossa che il motore può rifiutare senza bersaglio non si prevede."""
        for name in hook_names("precheck"):
            src = inspect.getsource(getattr(Match, name))
            shapes = {s for s in re.findall(r'"(\w+)"', src)
                      if s in CAST_ANIMS or f'shape == "{s}"' in src or f'shape != "{s}"' in src}
            self.assertTrue(shapes, name)
            self.assertLessEqual(shapes, NEEDS_TARGET, name)

    def test_blocked_by_crowd_control(self):
        class U:
            alive, submerged, stun_until = True, False, 12.0
        self.assertFalse(can_cast(U(), 11.0))
        self.assertTrue(can_cast(U(), 12.5))


class _Line:
    def plan(self, pos, kind, target):
        return KEEP if kind == P.CMD_CAST else (target,)

    def advance(self, pos, path, speed, dt):
        x = min(path[0][0], pos[0] + speed * dt)
        return (x, pos[1]), (path if x < path[0][0] else ()), 2


class TestCastKeepsRunning(unittest.TestCase):
    """Host simulato con 4 tick di ritardo: lanciare in corsa non tira indietro."""

    def _run(self, host_stops):
        pr, lag, spd = Predictor(_Line(), 1 / 30), 4, 3.0
        pr.reconcile((0.0, 0.0), spd, True, False, None, 0, 0)
        pr.command(1, P.CMD_MOVE, (30.0, 0.0))
        hx, shown = 0.0, []
        for t in range(60):
            if t == 20:
                pr.command(2, P.CMD_CAST, (5.0, 5.0))
                pr.face(2, 6)
            pr.step()
            ht = t - lag                       # l'host applica i comandi `lag` tick dopo
            if ht >= 0:
                moving = not (host_stops and ht >= 20)
                hx += spd / 30 if moving else 0.0
                seq, at = (2, 21 + lag) if ht >= 20 else (1, 1 + lag)
                pr.reconcile((hx, 0.0), spd, True, moving, seq, at, t + 1)
            shown.append(pr.display(1 / 30)[0])
        return pr, hx, shown

    def test_no_rubber_band(self):
        _pr, _hx, shown = self._run(False)
        steps = [b - a for a, b in zip(shown[6:], shown[7:])]
        self.assertGreater(min(steps), 0.09)           # 0,1 tile a tick, mai indietro
        self.assertLess(max(steps), 0.11)

    def test_move_that_stops_is_corrected(self):
        pr, hx, shown = self._run(True)
        self.assertAlmostEqual(shown[-1], hx, places=2)
        self.assertEqual(pr.path, ())

    def test_faces_the_aim_until_the_host_answers(self):
        pr = Predictor(_Line(), 1 / 30)
        pr.reconcile((0.0, 0.0), 3.0, True, False, None, 0, 0, 1)
        pr.command(1, P.CMD_CAST, (0.0, 5.0))
        pr.face(1, 6)
        pr.step()
        pr.reconcile((0.0, 0.0), 3.0, False, False, None, 0, 1, 1)
        self.assertEqual(pr.facing, 6)                 # l'host non sa ancora del lancio
        pr.reconcile((0.0, 0.0), 3.0, True, False, 1, 3, 3, 7)
        self.assertEqual(pr.facing, 7)


if __name__ == "__main__":
    unittest.main()
