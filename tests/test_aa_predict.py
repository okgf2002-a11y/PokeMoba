"""Predizione visiva del caricamento dell'attacco base online (game/aa_predict)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from game.aa_predict import CONFIRM_SLACK, LEAD_EXTRA, AAPredict  # noqa: E402

WINDUP = {"eid": 5, "anim": "Attack", "aa": True, "wu": 0.4, "cy": 1.5, "melee": True}


class TestAAPredict(unittest.TestCase):
    def _learned(self):
        p = AAPredict()
        p.on_events([dict(WINDUP)], 5)
        return p

    def test_no_prediction_before_first_confirmed_windup(self):
        self.assertIsNone(AAPredict().try_start(9, 1.0, 2.0, True, 0.1))

    def test_starts_with_lead_and_host_event_confirms(self):
        p = self._learned()
        wu, cy, melee = p.try_start(9, 1.0, 2.0, True, 0.1)
        self.assertAlmostEqual(wu, 0.4 + 0.1 + LEAD_EXTRA)
        self.assertAlmostEqual(cy, 1.5 + 0.1 + LEAD_EXTRA)
        self.assertTrue(melee)
        ev = dict(WINDUP)
        p.update(0.12)
        p.on_events([ev], 5)
        self.assertTrue(ev.get("pred"))            # niente seconda animazione/suono
        self.assertIsNone(p.pending)
        self.assertFalse(p.update(1.0))            # confermata: niente annullo

    def test_out_of_range_or_cycle_running_is_not_predicted(self):
        p = self._learned()
        self.assertIsNone(p.try_start(9, 1.95, 2.0, True, 0.1))   # sul bordo
        self.assertIsNone(p.try_start(9, 1.0, 2.0, False, 0.1))   # ciclo in corso

    def test_unconfirmed_prediction_expires(self):
        p = self._learned()
        p.try_start(9, 1.0, 2.0, True, 0.1)
        self.assertFalse(p.update(0.1 + LEAD_EXTRA))
        self.assertTrue(p.update(CONFIRM_SLACK + 0.01))
        ev = dict(WINDUP)
        p.on_events([ev], 5)                       # arriva tardi: si gioca normale
        self.assertNotIn("pred", ev)

    def test_other_order_cancels_repeat_click_does_not(self):
        p = self._learned()
        p.try_start(9, 1.0, 2.0, True, 0.1)
        self.assertFalse(p.on_command(True, 9))    # clic ripetuto sullo stesso
        self.assertIsNotNone(p.pending)
        self.assertTrue(p.on_command(False))       # movimento
        self.assertIsNone(p.pending)

    def test_other_units_windup_is_ignored(self):
        p = self._learned()
        p.try_start(9, 1.0, 2.0, True, 0.1)
        ev = dict(WINDUP, eid=7)
        p.on_events([ev], 5)
        self.assertNotIn("pred", ev)
        self.assertIsNotNone(p.pending)


if __name__ == "__main__":
    unittest.main()
