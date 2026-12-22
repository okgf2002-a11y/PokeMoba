"""Test del multiplayer online (net/): protocollo, delta, signaling, validazione,
predizione e un flusso host+client completo in memoria (senza WebRTC)."""
import math
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from net import protocol as P
from net.interp import LAG_JUMP, InterpBuffer, RenderClock
from net.prediction import Predictor
from net.signaling import (ANSWER, OFFER, ManualSignaling, SignalingError, SignalMessage,
                           creds_from_seed)
from net.validation import TokenBucket, clamp_point

# SDP reale prodotto da aiortc 1.15 (offerta con 3 candidati: 2 host + 1 srflx).
SDP = (
    "v=0\r\no=- 4002276703 4002276703 IN IP4 0.0.0.0\r\ns=-\r\nt=0 0\r\n"
    "a=group:BUNDLE 0\r\na=msid-semantic:WMS *\r\n"
    "m=application 62542 UDP/DTLS/SCTP webrtc-datachannel\r\nc=IN IP4 10.5.0.2\r\n"
    "a=mid:0\r\na=sctp-port:5000\r\na=max-message-size:65536\r\n"
    "a=candidate:d58210efba2ed9db3c6582c09eb339bc 1 udp 2130706431 10.5.0.2 62542 typ host\r\n"
    "a=candidate:59d8218451c120bd8b767372a27be3f9 1 udp 2130706431 192.168.1.217 62543 typ host\r\n"
    "a=candidate:13401f55c29230261ff41a9b516f8213 1 udp 1694498815 82.84.122.193 62543 typ srflx "
    "raddr 192.168.1.217 rport 62543\r\n"
    "a=end-of-candidates\r\na=ice-ufrag:wr6k\r\na=ice-pwd:Gv4Vmj4XN8MHa0pdQ8aQRL\r\n"
    "a=fingerprint:sha-256 6A:30:93:5E:FE:EA:91:BD:9C:70:24:6F:10:8B:C5:31:19:CF:2B:7F:B9:A9:3E:"
    "31:EE:89:36:3C:64:2D:51:10\r\n"
    "a=fingerprint:sha-384 46:75:95:26:FD:94:CE:23:3F:96:26:E2:F9:77:9C:65:58:AC:1E:FE:B3:E8:10:"
    "1D:46:60:7F:60:F6:0E:E1:88:74:EA:4A:5B:F2:76:12:89:57:F1:24:ED:BC:03:DF:4F\r\n"
    "a=setup:actpass\r\n")


def _ent(x, y, hp=100, kind=P.K_MINION):
    return (kind, 0, P.q_pos(x), P.q_pos(y), 0, P.EF_ALIVE, hp, 100, 30, 0)


class TestSequence(unittest.TestCase):
    def test_wraparound(self):
        self.assertTrue(P.seq_newer(0, 0xFFFF))
        self.assertTrue(P.seq_newer(5, 0xFFF0))
        self.assertFalse(P.seq_newer(0xFFFF, 0))
        self.assertEqual(P.seq_diff(1, 0xFFFF), 2)
        self.assertEqual(P.seq_next(0xFFFF), 0)

    def test_0xffff_is_a_normal_delta(self):
        """0xFFFF non è una sentinella: un delta con base 0xFFFF resta un delta."""
        base = P.Frame(0xFFFF, 10, {1: _ent(1, 1)}, (1, 1, -1, 0, 0), None, None)
        data = P.enc_snapshot(0, 11, {1: _ent(2, 1)}, base.glob, None, None, base=base)
        self.assertFalse(P.peek_snapshot(data)[2])
        fr = P.dec_snapshot(data, {0xFFFF: base}.get)
        self.assertFalse(fr.keyframe)
        self.assertEqual(fr.ents[1][P.E_X], P.q_pos(2))


class TestSnapshotDelta(unittest.TestCase):
    def test_roundtrip_and_size(self):
        glob = (6000, 6000, -1, 0)
        hud = (3, 1234, 1, 0) + (0, 1, 0) * 4 + (500, ("potion",))
        me = (P.q_pos(10), P.q_pos(12), 900, P.ME_ALIVE | P.ME_CAN_MOVE, 7, 300)
        ents = {i: _ent(i, i * 0.5) for i in range(1, 60)}
        key = P.enc_snapshot(1, 100, ents, glob, hud, me)
        f1 = P.dec_snapshot(key, lambda s: None)
        self.assertTrue(f1.keyframe)
        self.assertEqual(f1.ents, ents)
        self.assertEqual(f1.hud, hud)
        self.assertEqual(f1.me, me)
        # Il turno dopo si muovono 10 entità, una muore, una nasce.
        ents2 = dict(ents)
        for i in range(1, 11):
            ents2[i] = _ent(i + 0.3, i * 0.5)
        del ents2[30]
        ents2[99] = _ent(5, 5, kind=P.K_POKEMON)
        delta = P.enc_snapshot(2, 101, ents2, glob, hud, me, base=f1)
        f2 = P.dec_snapshot(delta, {1: f1}.get)
        self.assertEqual(f2.ents, ents2)
        self.assertEqual(f2.hud, hud)            # non cambiato: preso dalla base
        self.assertLess(len(delta), len(key) // 4)
        self.assertLess(len(delta), P.MAX_STATE_PACKET)

    def test_shared_entity_blocks(self):
        """La parte delle entità condivisa tra compagni (stessa base, stesso stato)
        dà gli stessi byte del calcolo separato; basi diverse non si confondono."""
        glob = (6000, 6000, -1, 0)
        ents0 = {i: _ent(i, 1) for i in range(1, 20)}
        ents1 = {**ents0, 3: _ent(3.5, 1)}
        ents2 = {i: _ent(i, 2) for i in range(5, 25)}          # stato condiviso del tick
        f0 = P.Frame(1, 10, ents0, glob, None, None)
        f1 = P.Frame(2, 11, ents1, glob, None, None)
        f1b = P.Frame(7, 11, ents1, glob, None, None)          # compagno: stessa base, altro seq
        blocks = {}
        for seq, base, hud in ((3, f1, None), (8, f1b, (1,) * 4 + (0, 1, 0) * 4 + (5, ())),
                               (4, f0, None), (9, None, None), (5, f1, None)):
            me = (P.q_pos(seq), 0, 900, P.ME_ALIVE, seq, 11)
            shared = P.enc_snapshot(seq, 12, ents2, glob, hud, me, base, blocks)
            alone = P.enc_snapshot(seq, 12, ents2, glob, hud, me, base)
            self.assertEqual(shared, alone)
            fr = P.dec_snapshot(shared, {1: f0, 2: f1, 7: f1b}.get)
            self.assertEqual(fr.ents, ents2)
            self.assertEqual(fr.me, me)
        self.assertEqual(len(blocks), 3)                       # base f1 (=f1b), f0, keyframe

    def test_vis_items_fast_path(self):
        """vis_items scrive direttamente nel buffer: stessi byte di _w_any per voce,
        e i valori non rappresentabili spariscono senza lasciare traccia."""
        from engine.vec import Vec2
        st = {"me": {"hp": 3, "cd": 1.5, "route": ((1.0, 2.0), (3.0, 4.0)), "bad": object()},
              "u": {7: {"pos": Vec2(1, 2), "fx": ["a", None, True, {1: [1, 2, 3]}, {9}]}},
              "big": 2**40, "obj": object(), "nums": (1, 2.5), "txt": "x" * 100}
        items = P.vis_items(st)
        self.assertNotIn(("obj", None), items)
        self.assertNotIn(("me", "bad"), items)
        for (k, sk), b in items.items():
            v = st[k] if sk is None else st[k][sk]
            w = P.Writer()
            self.assertTrue(P._w_any(w, v, 1 if sk is None else 2))
            self.assertEqual(bytes(w.b), b)
            r = P.Reader(b)
            P._r_any(r)
            self.assertEqual(r.i, len(b))
        r = P.Reader(items[("u", 7)])
        u = P._r_any(r)
        self.assertEqual((u["pos"].x, u["pos"].y), (1.0, 2.0))
        self.assertEqual(u["fx"], ["a", None, True, {1: (1.0, 2.0, 3.0)}])
        self.assertEqual(P._r_any(P.Reader(items[("big", None)])), 2**31 - 1)

    def test_missing_base(self):
        base = P.Frame(4, 1, {}, (0, 0, -1, 0, 0), None, None)
        data = P.enc_snapshot(5, 2, {}, base.glob, None, None, base=base)
        with self.assertRaises(P.MissingBase):
            P.dec_snapshot(data, lambda s: None)

    def test_truncated_packets_raise(self):
        data = P.enc_snapshot(1, 1, {1: _ent(1, 1)}, (0, 0, -1, 0, 0), None, None)
        for n in range(1, len(data)):
            with self.assertRaises((P.ProtocolError, P.MissingBase)):
                P.dec_snapshot(data[:n], lambda s: None)


class TestInputAndFx(unittest.TestCase):
    def test_input_roundtrip(self):
        cmds = [{"seq": 65535, "kind": P.CMD_MOVE, "x": 10.5, "y": 20.25},
                {"seq": 0, "kind": P.CMD_CAST, "slot": 2, "x": 1.0, "y": 2.0},
                {"seq": 1, "kind": P.CMD_ATTACK, "target_id": 42},
                {"seq": 2, "kind": P.CMD_STOP}]
        m = P.dec_input(P.enc_input(9, cmds))
        self.assertEqual(m["ack"], 9)
        self.assertEqual([c["seq"] for c in m["cmds"]], [65535, 0, 1, 2])
        self.assertAlmostEqual(m["cmds"][0]["x"], 10.5)
        self.assertEqual(m["cmds"][2]["target_id"], 42)
        self.assertIsNone(P.dec_input(P.enc_input(None, []))["ack"])

    def test_unknown_command_rejected(self):
        bad = bytes([P.C_INPUT, 0, 0, 0, 0, 0, 1, 1, 0, 99])
        with self.assertRaises(P.ProtocolError):
            P.dec_input(bad)

    def test_fx_split_under_mtu(self):
        events = [{"kind": "projectile", "a": (1.0, 2.0), "b": (3.0, 4.0), "mtype": "Fire",
                   "t": 0.4, "eid": i, "melee": False, "obj": object()} for i in range(80)]
        pkts = P.enc_fx(10, events)
        self.assertGreater(len(pkts), 1)
        out = []
        for p in pkts:
            self.assertLessEqual(len(p), P.MAX_STATE_PACKET)
            out += P.dec_fx(p)[1]
        self.assertEqual(len(out), 80)
        self.assertEqual(out[3]["eid"], 3)
        self.assertNotIn("obj", out[0])          # non rappresentabile: saltato

    def test_fx_compact_values(self):
        """Campi e testi a tabella, riferimenti nel pacchetto, numeri corti: tornano uguali
        (i decimali entro 1/128, o esatti quando non stanno in 16 bit)."""
        ev = {"kind": "attack", "a": (74.39, 75.55), "dir": (0.687, -0.726), "mtype": "Bug",
              "melee": True, "crit": False, "none": None, "src": 21, "neg": -5,
              "rid": 1_000_000, "huge": 2**40, "spd": 20.0, "r": 2.6, "tiny": 0.003,
              "far": (300.5, 1.0), "nan": float("nan"), "big": float(1e6),
              "campo_nuovo": "testo_mai_visto", "again": "testo_mai_visto", "e": ""}
        out = P.dec_fx(P.enc_fx(3, [ev])[0])[1][0]
        self.assertEqual(set(out), set(ev))
        for k in ("kind", "mtype", "melee", "crit", "none", "src", "neg", "rid", "spd",
                  "campo_nuovo", "again", "e"):
            self.assertEqual(out[k], ev[k], k)
        self.assertEqual(out["huge"], 2**31 - 1)                  # come prima: 32 bit
        for k in ("a", "dir"):
            for x, y in zip(out[k], ev[k]):
                self.assertLessEqual(abs(x - y), 0.5 / P.FX_Q)
        self.assertAlmostEqual(out["r"], 2.6, delta=0.004)
        self.assertAlmostEqual(out["tiny"], 0.003, places=6)    # troppo piccolo per 1/128
        self.assertAlmostEqual(out["far"][0], 300.5, places=3)  # fuori scala: f32
        self.assertEqual(out["big"], 1e6)
        self.assertTrue(math.isnan(out["nan"]))
        # Un attacco base tipico: meno della metà dei byte di prima (107).
        aa = {"kind": "attack", "a": (74.39, 75.55), "b": (73.78, 76.0), "mtype": "Bug",
              "melee": True, "src": 21, "tgt": 28, "spd": 20.0, "fx": "ninclaw", "rid": 11}
        self.assertLess(len(P.enc_fx(1, [aa])[0]) - 6, 45)

    def test_fx_text_refs_across_packets(self):
        """I riferimenti ai testi valgono solo nel loro pacchetto: un evento che non entra
        si ricodifica nel successivo; troppi testi diversi restano scritti per intero."""
        events = [{"fx": f"effetto_{i % 300}", "move": f"effetto_{i % 300}", "c": (i, i)}
                  for i in range(900)]
        pkts = P.enc_fx(5, events)
        self.assertGreater(len(pkts), 1)
        out = []
        for p in pkts:
            self.assertLessEqual(len(p), P.MAX_STATE_PACKET)
            out += P.dec_fx(p)[1]
        self.assertEqual([e["fx"] for e in out], [e["fx"] for e in events])
        self.assertEqual([e["move"] for e in out], [e["fx"] for e in events])
        with self.assertRaises(P.ProtocolError):           # riferimento senza testo
            P.dec_fx(bytes([P.S_FX, 0, 0, 0, 0, 1, 1, P.FX_KEYS.index("fx"), 7, 0]))


    def test_aa_fx_resent_and_deduplicated(self):
        """Gli eventi dell'attacco base arrivano in più copie (canale che perde):
        il client ne tiene UNA; gli altri effetti passano come prima."""
        from net import client as C
        from net.snapshot import fx_must_arrive
        self.assertTrue(fx_must_arrive({"eid": 3, "anim": "Attack", "aa": True}))
        self.assertTrue(fx_must_arrive({"kind": "aa_hit", "hit": 4, "src": 3}))
        self.assertTrue(fx_must_arrive({"kind": "miss", "src": 3, "c": (1, 1)}))
        self.assertFalse(fx_must_arrive({"kind": "miss", "c": (1, 1)}))   # Turbosabbia ecc.
        self.assertTrue(fx_must_arrive({"eid": 3, "anim": "Shoot", "move": "ember"}))   # lancio
        self.assertFalse(fx_must_arrive({"eid": 3, "anim": "Hurt"}))
        from net.transport import LoopbackTransport
        _a, b = LoopbackTransport.pair()
        c = C.ClientSession(b, "x")
        c.phase = C.MATCH
        hit = {"kind": "aa_hit", "hit": 4, "src": 3, "rid": 77}
        other = {"kind": "projectile", "a": (1.0, 1.0)}
        for _ in range(3):                         # originale + 2 copie
            for pkt in P.enc_fx(1, [hit, other]):
                c._handle(P.CH_STATE, pkt, 0.0)
        self.assertEqual([e.get("kind") for e in c.fx_queue].count("aa_hit"), 1)
        self.assertEqual([e.get("kind") for e in c.fx_queue].count("projectile"), 3)
        self.assertEqual(c.fx_dups, 2)

class TestSignaling(unittest.TestCase):
    def test_compact_code_under_1kb(self):
        code = ManualSignaling.encode(SignalMessage(OFFER, 3, 0xDEADBEEF, SDP))
        self.assertTrue(code.startswith("PKO3-"))
        self.assertLess(len(code), 1024)
        self.assertLess(len(code), 300)          # forma compatta, non l'SDP intero
        msg = ManualSignaling.decode(f"  ```{code[:40]}\n{code[40:]}```  ")
        self.assertEqual((msg.kind, msg.slot, msg.session), (OFFER, 3, 0xDEADBEEF))
        for field in ("a=ice-ufrag:wr6k", "a=ice-pwd:Gv4Vmj4XN8MHa0pdQ8aQRL",
                      "6A:30:93:5E:FE:EA:91:BD", "82.84.122.193 62543 typ srflx raddr "
                      "0.0.0.0 rport 0", "a=setup:actpass", "a=sctp-port:5000"):
            self.assertIn(field, msg.sdp)

    def test_seeded_code_is_short(self):
        # credenziali da seme (rtc.py le fa generare cosi'): codice ~75 caratteri
        ufrag, pwd = creds_from_seed(bytes(range(9)))
        sdp = SDP.replace("wr6k", ufrag).replace("Gv4Vmj4XN8MHa0pdQ8aQRL", pwd)
        code = ManualSignaling.encode(SignalMessage(OFFER, 1, 5, sdp))
        self.assertLess(len(code), 100)
        out = ManualSignaling.decode(code).sdp
        self.assertIn(f"a=ice-ufrag:{ufrag}", out)
        self.assertIn(f"a=ice-pwd:{pwd}", out)

    def test_unsupported_candidates_skipped(self):
        # TCP e mDNS non servono ad aiortc: si scartano, il codice resta compatto
        nl = "\r\n"
        extra = SDP.replace("a=end-of-candidates",
                            "a=candidate:9 1 tcp 1 10.0.0.9 9 typ host tcptype passive" + nl
                            + "a=candidate:8 1 udp 1 abc.local 7 typ host" + nl
                            + "a=end-of-candidates")
        code = ManualSignaling.encode(SignalMessage(OFFER, 1, 5, extra))
        self.assertLess(len(code), 300)
        self.assertNotIn("tcp", ManualSignaling.decode(code).sdp)

    def test_fallback_full_sdp(self):
        weird = SDP + "m=audio 9 UDP/TLS/RTP/SAVPF 111\r\n"     # media: SDP intero
        code = ManualSignaling.encode(SignalMessage(ANSWER, 1, 7, weird))
        self.assertEqual(ManualSignaling.decode(code).sdp, weird)

    def test_garbage_rejected(self):
        for txt in ("", "ciao", "PKO1-!!!!", "PKO1-AAAA"):
            with self.assertRaises(SignalingError):
                ManualSignaling.decode(txt)
        code = ManualSignaling.encode(SignalMessage(OFFER, 2, 1, SDP))
        with self.assertRaises(SignalingError):
            ManualSignaling.decode(code[:-6])                      # troncato
        # (slot sbagliato: lo rifiuta l'host, l'ID di sessione non torna)


class TestValidation(unittest.TestCase):
    def test_bucket(self):
        b = TokenBucket(10, 5)
        t = b.t
        self.assertEqual(sum(b.take(now=t) for _ in range(20)), 5)
        self.assertTrue(b.take(now=t + 0.15))

    def test_clamp(self):
        self.assertEqual(clamp_point(-5, 500, 100, 100), (0.0, 99.99))
        self.assertIsNone(clamp_point(float("nan"), 1, 100, 100))


class _LineModel:
    """Movimento in linea retta senza muri, per testare la predizione."""
    def __init__(self):
        self.plans = 0

    def plan(self, pos, kind, target):
        if kind == P.CMD_STOP:
            return ()
        if kind != P.CMD_MOVE:
            return None
        self.plans += 1
        return (target,)

    def advance(self, pos, path, speed, dt):
        (tx, ty), = path[:1]
        dx, dy = tx - pos[0], ty - pos[1]
        d = (dx * dx + dy * dy) ** 0.5
        step = speed * dt
        if d <= step:
            return (tx, ty), path[1:], 2
        return (pos[0] + dx / d * step, pos[1] + dy / d * step), path, 2


class TestPrediction(unittest.TestCase):
    def test_reconcile_and_replay_without_astar(self):
        m = _LineModel()
        pr = Predictor(m, 1 / 30)
        pr.reconcile((0.0, 0.0), 3.0, True, False, None, 0, 0)       # primo snapshot
        pr.command(1, P.CMD_MOVE, (30.0, 0.0))
        for _ in range(10):
            pr.step()
        self.assertAlmostEqual(pr.pos[0], 1.0, places=5)              # 10 tick × 0.1
        # L'host ha applicato il comando 1 al suo tick 101 e al tick 105 dice x=0.5
        # (era previsto 0.5 al nostro tick locale 4): previsione giusta, niente replay.
        pr.reconcile((0.5, 0.0), 3.0, True, True, 1, 101, 105)
        self.assertEqual(pr.replays, 0)
        # Ora l'host dice che al tick 107 eravamo più indietro (spinti): replay.
        pr.reconcile((0.4, 0.0), 3.0, True, True, 1, 101, 107)
        self.assertEqual(pr.replays, 1)
        self.assertAlmostEqual(pr.pos[0], 0.4 + 3 * 0.1, places=5)  # 3 tick rigiocati
        self.assertEqual(m.plans, 1)                                   # A* solo al click
        self.assertGreater(abs(pr.smooth[0]), 0.0)                     # correzione smussata

    def test_cc_freezes_prediction(self):
        pr = Predictor(_LineModel(), 1 / 30)
        pr.reconcile((0.0, 0.0), 3.0, True, False, None, 0, 0)
        pr.command(1, P.CMD_MOVE, (30.0, 0.0))
        pr.reconcile((0.0, 0.0), 3.0, False, False, 1, 1, 1)          # stordito
        for _ in range(10):
            pr.step()
        self.assertEqual(pr.pos, (0.0, 0.0))


class TestInterp(unittest.TestCase):
    def test_midpoint_and_teleport(self):
        b = InterpBuffer()
        b.push(1, 0.0, 0.0, 0.0)
        b.push(1, 0.05, 1.0, 0.0)
        self.assertAlmostEqual(b.sample(1, 0.025)[0], 0.5)
        b.push(1, 0.10, 20.0, 0.0)                                     # teletrasporto
        self.assertEqual(b.sample(1, 0.075), (1.0, 0.0))


class TestRenderClock(unittest.TestCase):
    """Il ritardo con cui si vedono gli altri segue la rete, non è fisso."""
    DT = 1 / 30

    def _run(self, travel, seconds=12.0, clock=None, start=0.0, loss=0.0, host0=0.0):
        """Frame a 60 Hz, snapshot a 30 Hz. (clock, ritardi visti, frame estrapolati)"""
        import random
        rng = random.Random(4)
        c = clock or RenderClock(self.DT)
        n = int(seconds * 30)
        arr = sorted((start + i * self.DT + travel(rng), host0 + i * self.DT)
                     for i in range(n) if rng.random() >= loss)
        seen, late, newest, k, last = [], 0, None, 0, None
        for f in range(int((seconds - 0.3) * 60)):
            now = start + f / 60
            while k < len(arr) and arr[k][0] <= now:
                if newest is None or arr[k][1] > newest:
                    newest = arr[k][1]
                    c.on_snapshot(newest, now)
                k += 1
            rt = c.render_time(now)
            if rt is None:
                continue
            if last is not None and clock is None:
                self.assertGreaterEqual(rt, last)          # il mondo non torna indietro
            last = rt
            if f > 60 * 8:
                seen.append(host0 + now - start - rt)
                late += rt > newest
        return c, seen, late

    def test_low_ping_is_much_faster_than_100ms(self):
        _c, seen, late = self._run(lambda r: 0.004 * r.random())
        self.assertLess(max(seen), 0.055)
        self.assertEqual(late, 0)                           # mai oltre l'ultimo snapshot

    def test_follows_bad_network(self):
        _c, seen, late = self._run(lambda r: 0.08 + 0.03 * r.random(), loss=0.03)
        self.assertGreater(min(seen), 0.10)                 # 100 ms fissi non basterebbero
        self.assertLess(late / len(seen), 0.06)

    def test_host_stall_realigns(self):
        """Host fermo 3 s: il suo tempo resta indietro; ci si riallinea subito."""
        c, _s, _l = self._run(lambda r: 0.01, seconds=9.0)
        _c, seen, _l = self._run(lambda r: 0.01, seconds=9.0, clock=c, start=9.0 + 3.0, host0=9.0)
        self.assertLess(max(seen), 0.07)
        self.assertGreater(LAG_JUMP, 0.2)


class TestVisualDelta(unittest.TestCase):
    """Lo stato visivo viaggia a differenze: il client deve ricostruirlo IDENTICO."""

    def _send(self, new, base, prev):
        """Come l'host: solo le voci cambiate. (stato ricevuto, voci, byte)"""
        items = P.vis_items(new)
        data = P.pack_vis(*P.vis_delta(items, base), full=base is None)
        return P.dec_vis(data, prev), items, len(data)

    def test_random_history_matches_full_state(self):
        import random
        rng = random.Random(8)
        state, got, base = {"u": {}, "score": []}, {}, None
        for step in range(400):
            s = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                 for k, v in state.items()}
            for _ in range(rng.randint(0, 3)):
                op = rng.randrange(7)
                if op == 0:
                    s["u"][rng.randrange(6)] = {"stun_until": float(rng.randrange(50))}
                elif op == 1:
                    s["u"].pop(rng.randrange(6), None)
                elif op == 2:
                    s["score"] = [[i, "N%d" % i, rng.randrange(3)] for i in range(rng.randrange(5))]
                elif op == 3:
                    s["pillars"] = [{"tx": rng.randrange(9), "until": 2.5}]
                elif op == 4:
                    s.pop("pillars", None)
                elif op == 5:
                    s["me"] = {"aa_range": float(rng.randrange(4)), "items": [1, "x", None]}
                else:
                    s.pop("me", None)
            state = s
            before = repr(got)
            new, base, _n = self._send(state, base, got)
            self.assertEqual(repr(got), before)              # lo stato vecchio non si tocca
            got = new
            want = P.dec_vis(P.enc_vis(state))
            self.assertEqual(got.get("score", []), want.get("score", []), step)
            for k in (set(got) | set(want)) - {"score"}:
                self.assertEqual(got.get(k), want.get(k), (step, k))

    def test_one_change_costs_a_few_bytes(self):
        st = {"u": {i: {"aa_until": 5.0} for i in range(40)},
              "score": [[i, "Giocatore", 0, 25, 0, 0, 0, 12, 3, 100, ["potion"]] for i in range(10)]}
        got, base, full = self._send(st, None, {})
        st2 = dict(st, u=dict(st["u"], **{}))
        st2["u"][3] = {"stun_until": 9.0}
        got, base, n = self._send(st2, base, got)
        self.assertLess(n, full // 10)
        self.assertEqual(got["u"][3], {"stun_until": 9.0})
        self.assertEqual(len(got["score"]), 10)

    def test_bad_packets(self):
        data = P.enc_vis({"u": {3: {"stun_until": 1.0}}, "me": {"a": 1}})
        for n in range(1, len(data)):
            with self.assertRaises(P.ProtocolError):
                P.dec_vis(data[:n], {})


class TestVisualOverStateChannel(unittest.TestCase):
    """S_VIS sul canale che perde e riordina: base confermata, ripetizioni, e alla
    fine il client ha lo stato IDENTICO a quello dell'host."""

    def test_lossy_reordered_converges(self):
        import random
        from unittest import mock
        from net import host as H
        from net.client import MATCH, ClientSession
        from net.transport import LoopbackTransport

        rng = random.Random(11)
        sent = []                                     # (reliable, dati)

        class Tr:
            def send_reliable(self, d): sent.append((True, d))
            def send_state(self, d): sent.append((False, d))

        h = H.HostSession.__new__(H.HostSession)
        h.match = object()
        s = H.Slot(1)
        s.transport, s.team = Tr(), 0
        s.guard.packets = mock.Mock(take=lambda: True)
        h.phase = "lobby"                             # _on_input legge solo le conferme
        _a, b = LoopbackTransport.pair()
        c = ClientSession(b, "x")
        c.phase = MATCH
        state = {"u": {}, "me": {"hp": 1}}
        own = {"cd": 0}
        in_flight = []                                # (istante di consegna, reliable, dati)
        now = 0.0
        with mock.patch("net.visual.capture_own_visual", lambda m, p: own):
            for step in range(600):
                now += 1 / 30
                if step < 500 and rng.random() < 0.3:
                    if rng.random() < 0.5:
                        state["u"][rng.randrange(8)] = {"stun_until": float(step)}
                    else:
                        state["u"].pop(rng.randrange(8), None)
                    own["cd"] = step
                h._send_vis(s, None, P.vis_items(state), {}, now)
                for rel, d in sent:
                    if rel or rng.random() > 0.2:     # 20% di perdita sul canale state
                        in_flight.append((now + 0.05 + (0 if rel else rng.random() * 0.1), rel, d))
                sent.clear()
                due = sorted([x for x in in_flight if x[0] <= now], key=lambda x: x[0])
                in_flight = [x for x in in_flight if x[0] > now]
                for _t, _rel, d in due:
                    c._on_vis(d)
                if rng.random() > 0.2:                # anche le conferme si perdono
                    h._on_input(s, P.enc_input(None, [], c.vis_seq))
        want = P.dec_vis(P.enc_vis({**state, **own}))
        self.assertEqual(c.visual, want)
        self.assertEqual(s.vis_ack, s.vis_seq)
        self.assertEqual(len(s.vis_hist), 1)          # le basi superate sono sparite


class TestDraft(unittest.TestCase):
    def test_orders(self):
        from net.draft import pick_order
        self.assertEqual([t for t, _ in pick_order(3)], [0, 1, 0, 1, 0, 1])
        self.assertEqual([t for t, _ in pick_order(5)], [0, 1, 1, 0, 0, 1, 1, 0, 0, 1])
        self.assertEqual(pick_order(5)[:3], [(0, 0), (1, 0), (1, 1)])

    def test_humans_then_bots_all_together(self):
        import random
        from net.draft import Draft
        # 5v5 con 2 blu (slot 0, 2) e 1 rosso (slot 1): B1 R1 B2, poi i bot.
        d = Draft(5, {0: [0, 2], 1: [1]}, 10, now=0.0, rng=random.Random(1))
        self.assertEqual(d.current_slot(), 0)
        self.assertFalse(d.lock(1, 3, 0.0))            # non è il suo turno
        self.assertTrue(d.lock(0, 3, 0.0))
        self.assertEqual(d.current_slot(), 1)
        self.assertFalse(d.lock(1, 3, 0.0))            # già preso
        self.assertTrue(d.lock(1, 4, 0.0))
        self.assertEqual(d.current_slot(), 2)
        self.assertFalse(d.done)
        self.assertTrue(d.lock(2, 5, 0.0))
        self.assertTrue(d.done)
        pokes = [e["poke"] for e in d.entries]
        self.assertEqual(sorted(pokes), list(range(10)))   # tutti diversi
        self.assertEqual(sum(1 for e in d.entries if e["slot"] is None), 7)

    def test_timeout_and_drop(self):
        from net.draft import PICK_TIME, Draft
        d = Draft(3, {0: [0], 1: [1]}, 10, now=0.0)
        d.hover_pick(0, 7)
        self.assertTrue(d.tick(PICK_TIME + 0.1))       # scaduto: prende l'anteprima
        self.assertEqual(d.entries[0]["poke"], 7)
        self.assertTrue(d.drop_slot(1, 31.0))          # il rosso esce: diventa bot
        self.assertTrue(d.done)
        self.assertEqual(len({e["poke"] for e in d.entries}), 6)

    def test_visual_packet_nested(self):
        from engine.vec import Vec2
        st = {"u": {7: {"frozen_until": 12.5, "invisible": True}},
              "avalanches": [{"pos": Vec2(3, 4), "dir": Vec2(1, 0), "speed": 2.0, "hit": {1, 2}}],
              "me": {"item_cd": {"smoke_ball": 9.0}, "charges": {"Q": 1.5}}}
        d = P.dec_vis(P.enc_vis(st))
        self.assertEqual(d["u"][7], {"frozen_until": 12.5, "invisible": True})
        av = d["avalanches"][0]
        self.assertEqual((av["pos"].x, av["dir"].x, av["speed"]), (3.0, 1.0, 2.0))
        self.assertNotIn("hit", av)                       # i set non viaggiano: solo logica
        self.assertEqual(d["me"]["item_cd"], {"smoke_ball": 9.0})

    def test_draft_packets(self):
        e = [{"team": 0, "pos": 0, "slot": 0, "poke": 3, "name": "Ana", "avatar": 150, "role": "mid"},
             {"team": 1, "pos": 0, "slot": None, "poke": None, "name": "", "avatar": 0, "role": None}]
        d = P.dec_draft(P.enc_draft(1, e, 1, None, 12.5, False))
        self.assertEqual((d["map_index"], d["turn"], d["hover"], d["done"]), (1, 1, None, False))
        self.assertAlmostEqual(d["time_left"], 12.5)
        self.assertEqual(d["entries"], e)
        self.assertEqual(P.dec_pick(P.enc_pick(4, True)), {"pokemon": 4, "lock": True, "color": 0})
        self.assertEqual(P.dec_pick(P.enc_pick(9, True, 4)), {"pokemon": 9, "lock": True, "color": 4})
        self.assertEqual(P.dec_pick(P.enc_pick(9, False, 3))["lock"], False)


class TestHostClientLoopback(unittest.TestCase):
    """Flusso completo con la simulazione VERA, su un tubo in memoria con
    latenza e perdita: lobby, avvio, movimento, validazione, disconnessione,
    rientro con lo stesso Pokémon, chiusura pulita dell'host."""

    def _pump(self, sessions, sec):
        end = time.monotonic() + sec
        while time.monotonic() < end:
            for s in sessions:
                s.poll()
                if s.phase == "draft" and s.draft_my_turn() and not getattr(s, "_picked", 0):
                    free = [i for i in range(10) if i not in s.draft_taken()]
                    s.send_pick(free[0], lock=True)
                    s._picked = True
                if s.phase == "loading":
                    s.send_loaded()
            time.sleep(0.005)

    def _pump_until(self, sessions, cond, timeout=15.0):
        """Aspetta la CONDIZIONE, non il cronometro: con la macchina carica l'host
        resta indietro di qualche tick e un'attesa fissa fallirebbe a caso."""
        end = time.monotonic() + timeout
        while not cond() and time.monotonic() < end:
            self._pump(sessions, 0.05)

    def test_full_flow(self):
        from net import ClientSession, HostSession, LoopbackTransport
        from net.draft import DONE_TIME
        h = HostSession(map_index=0, host_name="Host")
        h.start()
        try:
            a, b = LoopbackTransport.pair(latency=0.03, loss=0.05, seed=3)
            h.attach_transport(1, a)
            c = ClientSession(b, "Amico")
            me = h.local
            self._pump([me, c], 0.4)
            self.assertEqual((me.phase, c.phase, c.slot), ("lobby", "lobby", 1))
            me.send_choice(0, 0, True)
            c.send_choice(1, 1, True)
            self._pump([me, c], 0.3)
            h.request_start()
            self._pump([me, c], 1.0)
            self.assertEqual(h.phase, "draft")
            self.assertEqual(me.phase, "draft")
            self._pump([me, c], DONE_TIME + 1.5)       # draft completo + caricamento
            self._pump_until([me, c], lambda: h.phase == "match" and c.latest is not None)
            self.assertEqual(h.phase, "match")
            # Ognuno ha il SUO Pokémon e nessun doppione fra umani e bot.
            pokes = [e["poke"] for e in h.draft.entries]
            self.assertEqual(len(set(pokes)), len(pokes))
            self.assertIsNotNone(c.latest)
            eid = c.start_info["your_entity_id"]
            x0 = P.dq_pos(c.latest.me[0])
            c.send_move(x0 - 4, P.dq_pos(c.latest.me[1]))
            # Comandi illegali: fuori mappa (clamp), bersaglio inesistente, oggetto falso.
            c.send_attack(60000)
            c.send_buy("spada_di_dio")
            self._pump([me, c], 2.0)
            self.assertLess(P.dq_pos(c.latest.me[0]), x0 - 2)          # si è mosso
            self.assertEqual(len(c.unacked), 0)                         # tutto confermato
            self.assertGreaterEqual(h.view[1]["rejected"], 2)
            # Stato visivo: stati sulle unità, nube della Palla Fumo, ricarica oggetto.
            from engine.vec import Vec2
            hp = h.world.get(eid)
            t = h.match.time
            hp.sleep_until = t + 30
            hp.item_cd["smoke_ball"] = t + 30
            h.match.item_clouds.append({"center": Vec2(hp.pos.x, hp.pos.y), "radius": 1.5,
                                        "end": t + 30, "owner_id": eid, "team": hp.team})
            self._pump([me, c], 0.5)
            self._pump_until([me, c], lambda: "sleep_until" in c.visual["u"].get(eid, {}))
            self.assertAlmostEqual(c.visual["u"][eid]["sleep_until"], t + 30, places=2)
            self.assertIn("smoke_ball", c.visual["me"]["item_cd"])
            self.assertEqual(len(c.visual["item_clouds"]), 1)
            self.assertNotIn("mv", c.visual["item_clouds"][0])
            self.assertIsNotNone(c.clock.rtt)
            # Il client cade: il Pokémon resta lì, fermo e bersagliabile.
            pos = h.world.get(eid).pos
            b.close()
            self._pump([me], 3.6)
            self.assertEqual(h.view[1]["status"], "disconnected")
            p = h.world.get(eid)
            self.assertTrue(p.alive)
            self.assertLess(p.pos.dist(pos), 0.5)
            # Dopo STANDIN_DELAY lo guida un bot (che non compra e non sceglie).
            from net.host import STANDIN_DELAY
            h._standins(time.monotonic() + STANDIN_DELAY + 1.0)
            self.assertTrue(p.is_bot and p.bot_standin)
            # Rientro sullo stesso slot: stesso Pokémon.
            a2, b2 = LoopbackTransport.pair(latency=0.03)
            h.attach_transport(1, a2)
            c2 = ClientSession(b2, "Amico")
            self._pump([me, c2], 1.0)
            self._pump_until([me, c2], lambda: c2.latest is not None)
            self.assertEqual(c2.start_info["your_entity_id"], eid)
            self.assertIsNotNone(c2.latest)
            self.assertNotIn(eid, h.disconnected)
            self.assertFalse(p.is_bot or p.bot_standin)        # torna al giocatore
            # Chiusura pulita dell'host.
            h.shutdown()
            self._pump([me, c2], 0.3)
            self.assertEqual(c2.phase, "ended")
            self.assertEqual(c2.end_info["reason"], P.END_HOST_QUIT)
        finally:
            h.shutdown()

    def test_network_outage(self):
        """Buco di rete di 4 s a partita in corso: nessuno cade, il client vede
        l'avviso, l'host smette di mandargli snapshot e dopo STALL_STOP ferma il
        suo Pokémon; al ritorno la partita riprende da sola."""
        from net import ClientSession, HostSession, LoopbackTransport
        from net.draft import DONE_TIME
        from net.host import STALL_STOP
        h = HostSession(map_index=0, host_name="Host")
        h.start()
        try:
            a, b = LoopbackTransport.pair(latency=0.03)
            h.attach_transport(1, a)
            c, me = ClientSession(b, "Amico"), h.local
            both = [me, c]
            self._pump(both, 0.4)
            me.send_choice(0, 0, True)
            c.send_choice(1, 1, True)
            self._pump(both, 0.3)
            h.request_start()
            self._pump(both, 1.0 + DONE_TIME + 1.5)
            self._pump_until(both, lambda: h.phase == "match" and c.latest is not None)
            p = h.world.get(c.start_info["your_entity_id"])
            c.send_move(p.pos.x + 25, p.pos.y)           # ordine lungo in corso
            self._pump(both, 0.3)
            seq0 = h.slots[1].snap_seq
            b.outage(4.0)
            self._pump(both, 2.0)
            self.assertGreater(c.stall(), 1.0)          # avviso a schermo
            sent = h.slots[1].snap_seq
            self.assertLess(P.seq_diff(sent, seq0), 45)  # niente snapshot nel buco
            self._pump(both, STALL_STOP - 2.0 + 0.4)
            self.assertTrue(h.slots[1].halted)
            pos = (p.pos.x, p.pos.y)
            self._pump(both, 0.5)
            self.assertLess(abs(p.pos.x - pos[0]) + abs(p.pos.y - pos[1]), 0.05)
            self.assertEqual((c.phase, h.view[1]["status"]), ("match", "connected"))
            tick = h.sim.tick_count
            self._pump_until(both, lambda: c.latest.tick >= tick and not c.stall(), 3.0)
            self.assertGreaterEqual(c.latest.tick, tick)
            self.assertEqual(c.stall(), 0.0)
            self.assertNotIn(p.id, h.disconnected)
            self.assertFalse(h.slots[1].halted)
        finally:
            h.shutdown()

    def test_wards_and_jungle_objectives(self):
        """Lumi, Spettrosonda, Lume Rivelatore, Sigilli, Unown e Chiave Regi in una
        partita online vera: comandi dal client, effetti sull'host, stato e nebbia
        di ritorno a tutti e due i giocatori (squadre opposte)."""
        from engine.vec import Vec2
        from net import ClientSession, HostSession, LoopbackTransport
        from net.draft import DONE_TIME
        h = HostSession(map_index=0, host_name="Host")
        h.start()
        try:
            a, b = LoopbackTransport.pair(latency=0.03, loss=0.05, seed=3)
            h.attach_transport(1, a)
            c, me = ClientSession(b, "Amico"), h.local
            both = [me, c]
            self._pump(both, 0.4)
            me.send_choice(0, 0, True)
            c.send_choice(1, 1, True)
            self._pump(both, 0.3)
            h.request_start()
            self._pump(both, 1.0 + DONE_TIME + 1.5)
            self._pump_until(both, lambda: h.phase == "match" and c.latest is not None)
            self.assertEqual(h.phase, "match")
            m = h.match
            pc = h.world.get(c.start_info["your_entity_id"])
            ph = h.world.get(me.start_info["your_entity_id"])
            self.assertNotEqual(pc.team, ph.team)
            for p in h.world.pokemons():      # fuori gioco i bot: contano i due giocatori
                if p.is_bot:
                    p.respawn_timer, p.alive = 1e9, False

            def ward_of(p, kind="ward"):
                return [w for w in h.world.wards() if w.owner_id == p.id and w.kind == kind]

            # Lume del client: lo vede lui con la scadenza, invisibile per l'host.
            charges = pc.ward_charges
            c.send_vision(pc.pos.x + 1.0, pc.pos.y)
            self._pump(both, 1.8)
            self._pump_until(both, lambda: ward_of(pc) and c.latest.ents.get(
                ward_of(pc)[0].id, (0,) * 10)[P.E_EXTRA] & P.WARD_HIDDEN)
            w = ward_of(pc)[0]
            self.assertEqual(c.latest.ents[w.id][P.E_KIND], P.K_WARD)
            self.assertTrue(c.latest.ents[w.id][P.E_EXTRA] & P.WARD_HIDDEN)
            self.assertNotIn(w.id, me.latest.ents)
            self.assertEqual(c.visual["me"]["ward_charges"], charges - 1)
            self.assertAlmostEqual(c.visual["u"][w.id]["expires_until"], w.expires_until, places=2)

            # Spettrosonda dell'host vicino al lume: lo scopre e lo acceca.
            me.send_trinket("sweeper")
            self._pump(both, 0.4)
            self.assertEqual(ph.trinket, "sweeper")
            ph.pos = Vec2(pc.pos.x, pc.pos.y)
            me.send_vision(ph.pos.x, ph.pos.y)
            self._pump(both, 0.6)
            self.assertTrue(me.latest.ents[w.id][P.E_EXTRA] & P.WARD_REVEALED)
            self.assertTrue(c.latest.ents[w.id][P.E_EXTRA] & P.WARD_DISABLED)

            # L'host lo rompe attaccandolo: sparisce per tutti e due.
            w.hp = 1
            me.send_attack(w.id)
            self._pump(both, 2.0)
            self.assertFalse(w.alive)
            self.assertNotIn(w.id, c.latest.ents)
            ph.pos = Vec2(ph.spawn_pos.x, ph.spawn_pos.y)

            # Lume Rivelatore: comprato e piazzato dal client.
            pc.pos, pc.gold, pc.items = Vec2(pc.spawn_pos.x, pc.spawn_pos.y), 1000.0, []
            c.send_buy("control_ward")
            self._pump(both, 0.4)
            self.assertIn("control_ward", pc.items)
            c.send_use_item(pc.items.index("control_ward"), pc.pos.x + 1.0, pc.pos.y)
            self._pump(both, 0.5)
            cw = ward_of(pc, "control")[0]
            self.assertTrue(c.latest.ents[cw.id][P.E_EXTRA] & P.WARD_CONTROL)

            # Sigilli (leggendario abbattuto davvero) e avvisi: li vedono entrambi.
            m.jungle._spawn_meteo()
            leg = next(x for x in h.world.wilds() if x.kind == "meteo")
            weather = leg.weather
            leg.hp = 0.0
            leg.alive = False
            m._on_death(leg, pc)
            # Unown: compaiono, si abbattono e danno la Lettera.
            m._spawn_unown_wave()
            un = next(x for x in h.world.wilds() if x.kind == "unown")
            pc.pos = Vec2(un.pos.x + 3.0, un.pos.y)
            self._pump(both, 0.4)
            self._pump_until(both, lambda: un.id in c.latest.ents)
            self.assertEqual(c.latest.ents[un.id][P.E_KIND], P.K_WILD)
            self.assertNotIn(un.id, me.latest.ents)          # l'host e' in base: nebbia
            form = un.form
            un.hp = 0.0
            un.alive = False
            m._on_death(un, pc)
            self._pump(both, 0.5)
            for s in both:
                self.assertEqual(list(s.visual["seals"][pc.team]), [weather])
                self.assertEqual(list(s.visual["letters"][pc.team]), [form])
                self.assertTrue(s.visual["notices"])

            # Chiave Regi: raccolta a terra e usata dal client col tasto V.
            pc.pos, pc.hp = Vec2(pc.spawn_pos.x, pc.spawn_pos.y), pc.max_hp
            m.regi_keys.append({"pos": Vec2(pc.pos.x, pc.pos.y), "team": pc.team,
                                "start": m.time, "end": m.time + 30.0})
            self._pump(both, 0.5)
            self._pump_until(both, lambda: c.visual["me"]["regi_key_until"] > m.time)
            self.assertGreater(c.visual["me"]["regi_key_until"], m.time)
            c.send_vision(pc.pos.x, pc.pos.y)
            self._pump(both, 0.5)
            self._pump_until(both, lambda: m.regis and m.regis[0]["id"] in c.latest.ents)
            self.assertEqual(len(m.regis), 1)
            regi = c.latest.ents[m.regis[0]["id"]]
            self.assertEqual(P.MINION_TYPES[regi[P.E_EXTRA]], "regigigas")
            self.assertEqual(h.view[1]["rejected"], 0)       # nessun comando scartato
        finally:
            h.shutdown()


class TestClockSync(unittest.TestCase):
    def test_pong_before_first_tick_is_ignored(self):
        """Durante il caricamento l'orologio della partita e' fermo: quei PONG non
        devono entrare nella stima (darebbero un offset sbagliato di tutta l'attesa)."""
        from net import ClientSession, LoopbackTransport
        _a, b = LoopbackTransport.pair()
        c = ClientSession(b, "Amico")
        t0 = c._t0
        # caricamento: 5 s di attesa con l'orologio dell'host fermo a 0
        for k in range(5):
            c._handle(P.CH_RELIABLE, P.enc_pong(k * 1000, 0.0, 0), t0 + k + 0.05)
        self.assertIsNone(c.clock.offset)
        # partita: l'host e' a 2,0 s quando il client e' a t0+10
        c._handle(P.CH_RELIABLE, P.enc_pong(10000, 2.0, 60), t0 + 10.05)
        self.assertAlmostEqual(c.clock.host_time(t0 + 10.05), 2.025, places=3)


if __name__ == "__main__":
    unittest.main()
