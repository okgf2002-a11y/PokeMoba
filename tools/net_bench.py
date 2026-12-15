"""Banco di prova del TRASPORTO online: WebRTC vero (aiortc) in un solo processo,
con una rete degradata simulata (ritardo, irregolarità, perdita, interruzione).

    python tools/net_bench.py                          # 40 ms, 1% perdita, buco di 400 ms
    python tools/net_bench.py --delay 80 --loss 0.05 --jitter 30 --outage 0
    python tools/net_bench.py --stock                  # SCTP di aiortc senza _patch_sctp
    python tools/net_bench.py --vis-reliable           # stato visivo come prima (R_VIS)

Il traffico imita una partita 5v5 misurata (~11 KB/s per amico): host->client
snapshot a 30 Hz (~250 B, canale state), effetti (~160 B, state), stato visivo
(~70 B, 6 cambi/s: S_VIS sul canale state, ripetuto ogni VIS_RESEND finché il client
non lo conferma nell'input, come net/host.py; con --vis-reliable sul reliable come
prima); client->host input a 60 Hz (~30 B, state) e ping 1/s. Il ritardo dello
stato visivo va dal cambio al primo pacchetto arrivato che lo contiene.
Stampa il ritardo di consegna di ogni tipo e i buchi fra snapshot: è il numero
che si sente in partita (scatti e unità "in ritardo").

Niente STUN esterni: i due capi parlano in locale; la rete degradata si ottiene
ritardando/scartando i datagrammi UDP sotto aioice.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import random
import struct
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from net import ice_config, rtc  # noqa: E402
from net.protocol import CH_RELIABLE, CH_STATE  # noqa: E402
from net.transport import CONNECTED  # noqa: E402

from net.host import VIS_RESEND  # noqa: E402

KINDS = {0x20: "snapshot", 0x21: "effetti", 0x22: "visivo", 0x4F: "visivo", 0x10: "input",
         0x50: "ping"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--delay", type=float, default=40, help="ms di sola andata")
    ap.add_argument("--jitter", type=float, default=10, help="ms in più a caso (0..jitter)")
    ap.add_argument("--loss", type=float, default=0.01, help="perdita dei datagrammi (0-1)")
    ap.add_argument("--outage", type=float, default=400, help="ms di rete muta a metà prova")
    ap.add_argument("--secs", type=float, default=40)
    ap.add_argument("--stock", action="store_true", help="SCTP di aiortc senza correzioni")
    ap.add_argument("--vis-reliable", action="store_true",
                    help="stato visivo sul canale reliable (come prima di S_VIS)")
    a = ap.parse_args()

    ice_config.ICE_SERVERS = []
    rng = random.Random(7)
    impair = [False]
    outage = [None]

    import aioice.ice as ice
    orig_send = ice.StunProtocol.send_data

    async def send_data(self, data, addr):
        if not impair[0]:
            return await orig_send(self, data, addr)
        now = time.perf_counter()
        if outage[0] and outage[0][0] <= now < outage[0][1]:
            return
        if rng.random() < a.loss:
            return
        d = (a.delay + rng.uniform(0, a.jitter)) / 1000
        asyncio.get_running_loop().call_later(
            d, lambda: asyncio.ensure_future(orig_send(self, data, addr)))
    ice.StunProtocol.send_data = send_data
    if a.stock:
        rtc._patch_sctp = lambda: None

    host, cli = rtc.RtcPeer(), rtc.RtcPeer()
    answer = cli.accept_offer(host.create_offer().result(30)).result(30)
    host.accept_answer(answer).result(30)
    t0 = time.time()
    while not (host.state == CONNECTED and cli.state == CONNECTED):
        if time.time() - t0 > 30:
            sys.exit("connessione non riuscita")
        time.sleep(0.01)
    impair[0] = True
    time.sleep(1.0)

    lat = {k: [] for k in KINDS.values()}
    arrivals = []
    stop = [False]
    born = {}            # versione dello stato visivo -> istante del cambio
    vis = {"seq": 0, "ack": 0, "got": 0, "sent_at": -1e9, "bytes": 0}

    def reader(peer):
        while not stop[0]:
            for _ch, d in peer.recv():
                now = time.perf_counter()
                k = KINDS[d[0]]
                if d[0] == 0x22:                 # copre tutte le versioni fino alla sua
                    v = struct.unpack("<I", d[9:13])[0]
                    for x in range(vis["got"] + 1, v + 1):
                        lat[k].append(now - born[x])
                    vis["got"] = max(vis["got"], v)
                    continue
                if d[0] == 0x10:
                    vis["ack"] = max(vis["ack"], struct.unpack("<I", d[9:13])[0])
                lat[k].append(now - struct.unpack("<d", d[1:9])[0])
                if k == "snapshot":
                    arrivals.append(now)
            time.sleep(0.002)

    def msg(kind, size):
        return bytes([kind]) + struct.pack("<d", time.perf_counter()) + bytes(max(0, size - 9))

    for p in (cli, host):
        threading.Thread(target=reader, args=(p,), daemon=True).start()
    start = time.perf_counter()
    if a.outage:
        outage[0] = (start + a.secs / 2, start + a.secs / 2 + a.outage / 1000)
    frame, nxt = 0, start
    while time.perf_counter() - start < a.secs:
        nxt += 1 / 60
        if frame % 2 == 0:
            host.send(CH_STATE, msg(0x20, rng.choice([200, 240, 260, 330, 560, 840])))
            if rng.random() < 0.58:
                host.send(CH_STATE, msg(0x21, 160))
            changed = rng.random() < 0.2
            now = time.perf_counter()
            if a.vis_reliable:
                if changed:
                    host.send(CH_RELIABLE, msg(0x4F, 70))
                    vis["bytes"] += 70
            else:
                if changed:
                    vis["seq"] += 1
                    born[vis["seq"]] = now
                if vis["ack"] < vis["seq"] and (changed or now - vis["sent_at"] >= VIS_RESEND):
                    # differenze dall'ultima versione confermata: più cambi, più byte
                    size = 50 + 20 * min(5, vis["seq"] - vis["ack"])
                    host.send(CH_STATE, msg(0x22, size)[:9] + struct.pack("<I", vis["seq"])
                              + bytes(size - 13))
                    vis["sent_at"] = now
                    vis["bytes"] += size
        cli.send(CH_STATE, msg(0x10, 30)[:9] + struct.pack("<I", vis["got"]) + bytes(17))
        if frame % 60 == 0:
            cli.send(CH_RELIABLE, msg(0x50, 17))
        frame += 1
        time.sleep(max(0.0, nxt - time.perf_counter()))
    time.sleep(1.5)
    stop[0] = True

    def q(v, p):
        v = sorted(v)
        return v[min(len(v) - 1, int(len(v) * p))] * 1000

    print(f"rete: {a.delay:.0f} ms (+0..{a.jitter:.0f}), perdita {a.loss * 100:.1f}%, "
          f"interruzione {a.outage:.0f} ms   SCTP {'di serie' if a.stock else 'corretto'}")
    for k, v in lat.items():
        if v:
            print(f"  {k:9s} n={len(v):5d}  p50 {q(v, .5):5.0f}  p95 {q(v, .95):5.0f}  "
                  f"p99 {q(v, .99):5.0f}  max {max(v) * 1000:5.0f} ms")
    print(f"  stato visivo: {vis['bytes'] / a.secs / 1000:.2f} KB/s "
          f"({'reliable' if a.vis_reliable else 'S_VIS con conferme'})")
    gaps = [b - a_ for a_, b in zip(arrivals, arrivals[1:])]
    print(f"  buchi fra snapshot: >100 ms {sum(g > 0.1 for g in gaps)}, "
          f">250 ms {sum(g > 0.25 for g in gaps)}, il più lungo {max(gaps) * 1000:.0f} ms")
    sys.stdout.flush()
    os._exit(0)          # niente chiusura ordinata dei peer: non serve a una misura


if __name__ == "__main__":
    main()
