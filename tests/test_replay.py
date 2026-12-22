"""Replay e verifica dell'host (net/replay.py)."""
import json
import os
import random
import sys
import time
import unittest
import zlib
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from engine import rng as engine_rng
from net import protocol as P
from net import replay
from sim.commands import CastMoveCommand, MoveCommand, RankMoveCommand

SECRET = bytes(range(32))
NONCE = bytes(16)


def play(ticks=1500):
    """Una partita registrata come la fa l'host, con le prove di un client (slot 1)."""
    units = [{"team": t, "pos": i, "poke": t * 3 + i, "human": i == 0, "color": 0,
              "role": ("top", "giungla", "bottom")[i]}
             for t in (0, 1) for i in range(3)]
    setup = {"map": 0, "units": units}
    nonces = {1: NONCE}
    gen = random.Random(replay.match_seed(SECRET, nonces))
    world, match, sim, ids = replay.build_match(setup, gen)
    me, other = ids[0], ids[3]
    seats = {me: 1, other: 2}
    rec = replay.Recorder(setup, SECRET, nonces, seats)
    sim.record = rec.commands
    ev = replay.Evidence()
    ev.commit, ev.nonce, ev.slot = replay.commitment(SECRET), NONCE, 1
    ev.map_path = config.MAPS[0][1]
    ev.players = [{"slot": s, "entity_id": e, "team": units[ids.index(e)]["team"],
                   "pokemon": units[ids.index(e)]["poke"]} for e, s in seats.items()]
    for tick in range(ticks):
        if tick % 90 == 0:
            n = tick // 90 + 1
            x, y = 10.0 + n % 7, 12.0 + n % 5
            sim.queue_command(MoveCommand(seq=n, entity_id=me, x=x, y=y))
            ev.sent[("c", n)] = [(P.CMD_MOVE, {"x": x, "y": y})]
        if tick == 30:
            sim.queue_command(RankMoveCommand(seq=1, entity_id=me, slot="Q"))
            ev.sent[("a", 1)] = [(P.ACT_RANK, {"slot": 0})]
        if tick % 200 == 100:
            sim.queue_command(CastMoveCommand(seq=tick, entity_id=other, slot="Q",
                                              x=15.0, y=15.0))
        for when, code in ((400, "h"), (500, "s"), (900, "r")):
            if tick == when:
                replay.HOST_ACTIONS[code](world.get(other))
                rec.action(sim.tick_count, code, other)
        sim.step()
        match.fx_events.clear()
        if sim.tick_count % replay.CHECK_EVERY == 0:
            ev.checks[sim.tick_count] = replay.state_digest(sim)
        if sim.tick_count % 60 == 0:
            ev.samples[sim.tick_count] = {e.id: replay.sample_hp(e.hp)
                                          for e in world.entities.values()}
    ev.winner = match.winner
    return rec.pack(sim.tick_count), ev, ids


def edit(packed, fn):
    d = json.loads(zlib.decompress(packed))
    fn(d)
    return zlib.compress(json.dumps(d).encode())


class TestReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.packed, cls.ev, cls.ids = play()

    def verify(self, packed=None):
        ev = replay.Evidence()
        ev.__dict__.update(self.ev.__dict__)
        ev.sent = {k: list(v) for k, v in self.ev.sent.items()}
        return replay.verify(packed or self.packed, ev)

    def test_honest_match(self):
        random.seed(12345)          # il caso globale non c'entra piu'
        state, why = self.verify()
        self.assertEqual(state, replay.OK, why)

    def test_render_thread_does_not_touch_match_rng(self):
        gen = random.Random(1)
        want = random.Random(1).random()
        with engine_rng.use(gen):
            random.random()         # la grafica usa il globale
            self.assertEqual(engine_rng.random(), want)

    def assertCaught(self, fn, text):
        state, why = self.verify(edit(self.packed, fn))
        self.assertEqual(state, replay.MISMATCH, why)
        self.assertIn(text, why)

    def test_other_seed(self):
        self.assertCaught(lambda d: d.update(secret="11" * 32), "seme")

    def test_my_nonce_ignored(self):
        self.assertCaught(lambda d: d["nonces"].clear(), "contributo")

    def test_invented_command(self):
        def fn(d):
            d["log"].append([d["log"][-1][0], "c", "MoveCommand",
                             {"seq": 999, "entity_id": self.ids[0], "x": 3.0, "y": 3.0}])
        self.assertCaught(fn, "mai mandato")

    def test_command_to_bot(self):
        def fn(d):
            d["log"].insert(0, [0, "c", "StopCommand", {"seq": 1, "entity_id": self.ids[1]}])
        self.assertCaught(fn, "bot")

    def test_takeover(self):
        self.assertCaught(lambda d: d["log"].append([d["log"][-1][0], "s", self.ids[0]]),
                          "controllo")

    def test_boosted_hp(self):
        tick = max(self.ev.samples)
        eid = self.ids[3]
        old = self.ev.samples[tick][eid]
        self.ev.samples[tick][eid] = old + 50      # l'host ha mostrato piu' vita
        try:
            state, why = self.verify()
        finally:
            self.ev.samples[tick][eid] = old
        self.assertEqual(state, replay.MISMATCH, why)
        self.assertIn("vita", why)

    def test_garbage(self):
        for data in (b"", b"abc", zlib.compress(b"{}"), zlib.compress(b"[1]")):
            self.assertEqual(replay.verify(data, self.ev)[0], replay.MISMATCH)

    def test_bomb(self):
        with mock.patch.object(replay, "MAX_PLAIN", 1000):
            with self.assertRaises(replay.ReplayError):
                replay.unpack(zlib.compress(b" " * 100000))


class TestReplayOnline(unittest.TestCase):
    """Host e client veri su un tubo in memoria, fino alla resa e alla verifica."""

    def _pump(self, sessions, cond, timeout):
        end = time.monotonic() + timeout
        while not cond() and time.monotonic() < end:
            for s in sessions:
                s.poll()
                if s.phase == "draft" and s.draft_my_turn() and not getattr(s, "_picked", 0):
                    s.send_pick([i for i in range(10) if i not in s.draft_taken()][0], lock=True)
                    s._picked = True
                if s.phase == "loading":
                    s.send_loaded()
            time.sleep(0.005)
        self.assertTrue(cond())

    def test_surrender_then_verified(self):
        from engine import surrender
        from net import ClientSession, HostSession, LoopbackTransport
        with mock.patch.object(surrender, "SURRENDER_MIN_TIME", 0.0):
            h = HostSession(map_index=0, host_name="Host")
            h.start()
            try:
                a, b = LoopbackTransport.pair(latency=0.02, loss=0.05, seed=3)
                h.attach_transport(1, a)
                c = ClientSession(b, "Amico")
                me = h.local
                both = [me, c]
                self._pump(both, lambda: c.phase == "lobby" and me.phase == "lobby", 5)
                me.send_choice(0, 0, True)
                c.send_choice(1, 1, True)
                self._pump(both, lambda: c.evidence.commit is not None, 5)
                time.sleep(0.2)
                h.request_start()
                self._pump(both, lambda: c.phase == "match" and c.latest is not None, 60)
                for i in range(12):
                    c.send_move(10.0 + i % 3, 10.0)
                    self._pump(both, lambda t=time.monotonic(): time.monotonic() - t > 1.0, 5)
                c.send_surrender(True)
                self._pump(both, lambda: c.verifier is not None, 30)
                c.verifier.join(120)
                self.assertTrue(c.evidence.checks)
                self.assertEqual(c.verifier.result[0], replay.OK, c.verifier.result)
            finally:
                h.shutdown()


if __name__ == "__main__":
    unittest.main()
