"""Ruoli della lobby online: posti, bot che riempiono i buchi, draft e partita."""
import os
import random
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from net import protocol as P
from net import replay
from net import roles as R
from net.draft import Draft


class TestSeats(unittest.TestCase):
    def test_pick_seat(self):
        self.assertEqual(R.pick_seat(3, [], 0, "mid"), (0, "mid"))
        self.assertIsNone(R.pick_seat(3, [(0, "mid")], 0, "mid"))       # preso
        self.assertEqual(R.pick_seat(3, [(1, "mid")], 0, "mid"), (0, "mid"))
        self.assertIsNone(R.pick_seat(3, [], 0, "support"))             # non c'e' nel 3v3
        self.assertIsNone(R.pick_seat(3, [(0, r) for r in ("top", "mid", "bottom")], 0))

    def test_bots_fill_the_holes(self):
        for n in (3, 5):
            for k in range(n + 1):
                for _ in range(20):
                    mine = random.sample(R.seats(n), k)
                    bots = R.fill_team(n, mine)
                    self.assertEqual(len(set(mine) | set(bots)), n)
                    self.assertEqual(len(bots), n - k)
        self.assertEqual(R.fill_team(5, ["mid", "support"]), ["giungla", "top", "bottom"])

    def test_3v3_bots_face_the_humans(self):
        self.assertEqual(R.fill_team(3, [], ["mid"]), ["giungla", "mid", "top"])


class TestDraftRoles(unittest.TestCase):
    def test_roles_and_suited_picks(self):
        suited = {r: set(range(i * 4, i * 4 + 4)) for i, r in enumerate(R.ROLES)}
        for seed in range(20):
            d = Draft(5, {0: [0], 1: [1]}, 20, now=0.0, rng=random.Random(seed),
                      roles={0: "bottom", 1: "giungla"}, suited=suited)
            d.lock(0, 0, 0.0)
            d.lock(1, 1, 0.0)
            self.assertTrue(d.done)
            for t in (0, 1):
                self.assertEqual({e["role"] for e in d.entries if e["team"] == t}, set(R.ROLES))
            for e in d.entries:
                if e["slot"] is None:
                    self.assertIn(e["poke"], suited[e["role"]])
            self.assertEqual(len(d.taken()), 10)


class TestMatchRoles(unittest.TestCase):
    def test_lanes_and_smite(self):
        units = [{"team": t, "pos": i, "poke": t * 5 + i, "human": i == 1, "color": 0, "role": r}
                 for t in (0, 1) for i, r in enumerate(R.ROLES)]
        world, _m, _s, ids = replay.build_match({"map": 1, "units": units}, random.Random(1))
        for u, eid in zip(units, ids):
            p = world.get(eid)
            self.assertEqual(p.assigned_lane, R.LANE_OF[u["role"]])
            self.assertEqual(p.is_jungler, u["role"] == "giungla")
            self.assertEqual(p.bot_support, u["role"] == "support")


class TestHostSeats(unittest.TestCase):
    def test_lobby_flow(self):
        from net import HostSession, LoopbackTransport
        h = HostSession(map_index=1, host_name="Host")
        h.start()
        try:
            a, b = LoopbackTransport.pair()
            h.attach_transport(1, a)
            from net import ClientSession
            c, me = ClientSession(b, "Amico"), h.local

            def until(cond):
                end = time.monotonic() + 5
                while not cond() and time.monotonic() < end:
                    me.poll(); c.poll(); time.sleep(0.005)
                self.assertTrue(cond())

            def seat(s):
                p = s.my_seat()
                return p and (p["team"], p["role"], p["ready"])

            until(lambda: seat(me) and seat(c) and len(me.lobby["players"]) == 2)
            self.assertNotEqual(seat(me)[0], seat(c)[0])
            me.send_choice(0, 0, False, "support")
            until(lambda: seat(me) == (0, "support", False))
            c.send_choice(0, 0, True, "support")             # preso: resta dov'era, ma pronto
            until(lambda: seat(c)[2])
            self.assertEqual(seat(c)[0], 1)
            c.send_choice(0, 0, True, "giungla")
            until(lambda: seat(c) == (0, "giungla", True))
            h.set_map(0)                                     # 3v3: niente support
            until(lambda: me.lobby["map_index"] == 0)
            self.assertIn(seat(me)[1], R.seats(3))
            self.assertEqual(seat(c), (0, "giungla", True))
            me.send_choice(0, 0, True)
            until(lambda: seat(me)[2])
            h.request_start()
            until(lambda: c.phase == "draft")
            roles = {e["slot"]: e["role"] for e in c.draft["entries"] if e["slot"] is not None}
            self.assertEqual(roles, {0: seat(me)[1], 1: "giungla"})
        finally:
            h.shutdown()

    def test_roster_covers_every_role(self):
        from net.host import HostSession
        for r, idx in HostSession._suited().items():
            self.assertGreaterEqual(len(idx), 2, r)
            self.assertTrue(all(i < len(config.ROSTER) for i in idx))

    def test_unknown_role_is_any(self):
        self.assertIsNone(P.dec_choice(P.enc_choice(0, 0, True)[:-1] + b"\x63")["role"])


if __name__ == "__main__":
    unittest.main()
