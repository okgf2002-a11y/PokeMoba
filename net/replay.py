"""Replay della partita online e verifica dell'host.

L'host simula la partita sul suo PC: a fine partita manda a tutti il registro di
cio' che ha dato in pasto alla simulazione, e ogni client la rifa' e confronta
con quello che aveva ricevuto dal vivo.

- Il seme del caso nasce da un numero segreto dell'host (di cui manda subito
  l'impronta) e da un numero di ogni client: nessuno lo sceglie da solo, e
  durante la partita nessun client puo' calcolarlo.
- Durante la partita l'host manda impronte dello stato (R_CHECK) e il client
  annota la vita delle unita' che vede: il registro non si puo' riscrivere dopo.

Il registro arriva da un PC di cui non ci fidiamo: si decomprime con un tetto e
ogni valore si controlla prima di usarlo.

NON scopre un host che si limita a guardare la mappa intera o che usa script.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import platform
import random
import sys
import threading
import zlib
from pathlib import Path

import config
from engine import rng as engine_rng
from engine.entities import Pokemon, Structure
from engine.vec import Vec2
from sim import commands as C

from . import validation as V
from .roles import LANE_OF, ROLES

ROOT = Path(__file__).resolve().parent.parent
CHECK_EVERY = 300                 # tick tra due impronte dello stato (10 s)
SAMPLE_EVERY = 60                 # tick minimi tra due campioni di vita del client
CHUNK = 16000                     # byte per pacchetto R_REPLAY
MAX_PACKED = 8 * 1024 * 1024
MAX_PLAIN = 64 * 1024 * 1024
MAX_TICKS = 30 * 60 * 180         # 3 ore
MAX_HALTS = 20                    # piu' blocchi "rete caduta" di cosi' sul proprio: sospetto

OK, MISMATCH, UNVERIFIABLE = "ok", "mismatch", "unverifiable"

_COMMANDS = {c.__name__: c for c in (
    C.MoveCommand, C.StopCommand, C.AttackCommand, C.AttackMoveCommand, C.CastMoveCommand,
    C.RankMoveCommand, C.ChooseUpgradeCommand, C.BuyItemCommand, C.SellItemCommand,
    C.UseItemCommand, C.RecallCommand, C.SmiteCommand, C.VisionCommand, C.TrinketCommand,
    C.SurrenderVoteCommand, C.AutoBuyCommand)}


class ReplayError(ValueError):
    """Registro malformato."""


def environment() -> dict:
    from game import version
    return {"build": int(version.BUILD), "py": list(sys.version_info[:2]),
            "os": f"{sys.platform}-{platform.machine().lower()}"}


def commitment(secret: bytes) -> bytes:
    return hashlib.sha256(secret).digest()


def match_seed(secret: bytes, nonces: dict) -> int:
    h = hashlib.sha256(secret)
    for slot in sorted(nonces):
        h.update(bytes([slot]) + nonces[slot])
    return int.from_bytes(h.digest(), "big")


# ======================================================================================
# Cio' che host e replay fanno allo stesso modo
# ======================================================================================
def build_match(setup: dict, gen: random.Random):
    """Costruisce la partita da `setup` = {"map": indice, "units": [{team, pos, poke,
    human, color, role}]}. Ritorna (world, match, sim, id delle unita' nell'ordine dato)."""
    from engine.content import load_map, load_pokemon_def
    from engine.florges import COLORS
    from engine.match import Match
    from engine.world import World
    from sim.simulation import Simulation
    map_data = load_map(str(ROOT / config.MAPS[setup["map"]][1]))
    offset = {"top": (-1.2, 0.0), "mid": (0.0, 0.0), "bot": (0.0, 1.2)}
    ids = []
    with engine_rng.use(gen):
        world = World(map_data.grid)
        match = Match(world, map_data)
        for u in setup["units"]:
            lane, team = LANE_OF[u["role"]], u["team"]
            pdef = load_pokemon_def(str(ROOT / config.ROSTER[u["poke"]]))
            pos = Vec2(*map_data.spawns[f"team{team}"]) + Vec2(0.5, 0.5) + Vec2(*offset[lane])
            p = world.spawn_pokemon(pos=pos, team=team, dex=pdef.dex, name=pdef.name,
                                    color=config.TEAM_COLORS[team], speed=pdef.base_speed,
                                    is_bot=not u["human"], assigned_lane=lane, types=pdef.types,
                                    base_stats=pdef.base_stats, growth=pdef.growth,
                                    moves=pdef.moves, evolutions=pdef.evolutions,
                                    role=pdef.role, passive=pdef.passive,
                                    attack_range=pdef.attack_range,
                                    attack_cooldown=pdef.attack_cooldown,
                                    attack_fx=pdef.attack_fx,
                                    rec_items=pdef.recommended_items)
            p.radius = pdef.radius
            p.is_jungler = u["role"] == "giungla"        # chi ha lo Smite, umano o bot
            p.bot_support = u["role"] == "support"       # IA (anche di chi cade: standin)
            if u["human"]:
                p.flower_color = COLORS[min(len(COLORS) - 1, u["color"])]
            ids.append(p.id)
        match.vision.update(world, 0)
        match.vision.update(world, 1)
    sim = Simulation(world, config.TICK_DT, match=match)
    sim.rng = gen
    return world, match, sim, ids


def halt(p) -> None:
    """Il Pokemon di chi non risponde resta dov'e': niente ritorno in base
    (sarebbe una fuga dai gank), niente ultimo ordine portato avanti da solo."""
    p.order = "stop"
    p.order_target_id = None
    p.order_point = None
    p.target_id = None
    p.pending_cast = None
    p.dozo_drop = True      # Dondozo: Tatsugiri scompare (engine/dondozo.py)
    p.stop()


def standin(p) -> None:
    p.is_bot = True
    p.bot_standin = True


def rejoin(p) -> None:
    p.is_bot = False
    p.bot_standin = False
    p.order, p.target_id, p.pending_cast = "stop", None, None
    p.stop()


HOST_ACTIONS = {"h": halt, "s": standin, "r": rejoin}


def state_digest(sim) -> bytes:
    """Impronta dello stato: unita', economia, ricariche e caso."""
    m = sim.match
    out = [sim.tick_count, m.time, m.winner, hash_rng(sim.rng)]
    for e in sim.world.entities.values():
        out.append((e.id, type(e).__name__, e.team, e.pos.x, e.pos.y, getattr(e, "hp", 0),
                    getattr(e, "max_hp", 0), getattr(e, "alive", True)))
        if isinstance(e, Pokemon):
            out.append((e.level, e.xp, e.gold, list(e.items),
                        [(s, ms.rank, ms.cooldown_remaining)
                         for s, ms in sorted(e.moveset.items())]))
    return hashlib.blake2b(repr(out).encode(), digest_size=16).digest()


def hash_rng(gen) -> str:
    return hashlib.sha256(repr((gen or random).getstate()).encode()).hexdigest()


def sample_hp(v) -> int:
    return max(0, min(65535, round(v)))     # come net/snapshot._hp


# ======================================================================================
# Registro (host)
# ======================================================================================
class Recorder:
    def __init__(self, setup: dict, secret: bytes, nonces: dict, seats: dict):
        self.head = {"setup": setup, "secret": secret.hex(),
                     "nonces": {str(k): v.hex() for k, v in nonces.items()},
                     "seats": {str(k): v for k, v in seats.items()},   # entity_id -> slot
                     "env": environment()}
        self.log: list = []

    def commands(self, tick: int, cmds: list) -> None:
        for c in cmds:
            self.log.append([tick, "c", type(c).__name__, dict(vars(c))])

    def action(self, tick: int, code: str, entity_id: int) -> None:
        self.log.append([tick, code, entity_id])

    def pack(self, end_tick: int) -> bytes:
        doc = {**self.head, "end": end_tick, "log": self.log}
        return zlib.compress(json.dumps(doc, separators=(",", ":")).encode(), 6)


def chunks(data: bytes) -> list:
    return [data[i:i + CHUNK] for i in range(0, len(data), CHUNK)]


# ======================================================================================
# Lettura (client)
# ======================================================================================
def _int(v, lo, hi) -> int:
    if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
        raise ReplayError(f"intero fuori misura: {v!r}")
    return v


def _command(name, fields):
    cls = _COMMANDS.get(name)
    if cls is None or not isinstance(fields, dict):
        raise ReplayError("comando sconosciuto")
    default = cls(seq=0, entity_id=0)
    if set(fields) != set(vars(default)):
        raise ReplayError("campi del comando sbagliati")
    for k, v in fields.items():
        if k in ("x", "y"):
            if v is None and cls is C.UseItemCommand:
                continue
            if not isinstance(v, (int, float)) or not math.isfinite(v) or not -1e4 < v < 1e4:
                raise ReplayError("punto non valido")
        elif k == "hold":
            if not isinstance(v, (int, float)) or not 0 <= v <= 4:
                raise ReplayError("pressione non valida")
        elif k in ("yes", "on", "champs_only"):
            if not isinstance(v, bool):
                raise ReplayError("valore non valido")
        elif k in ("item_id", "kind") or (k == "slot" and isinstance(vars(default)[k], str)):
            if not isinstance(v, str) or len(v) > 64:
                raise ReplayError("testo non valido")
        else:
            _int(v, -1, 2 ** 31)
    return cls(**fields)


def unpack(data: bytes) -> dict:
    if len(data) > MAX_PACKED:
        raise ReplayError("registro troppo grande")
    try:
        z = zlib.decompressobj()
        raw = z.decompress(data, MAX_PLAIN)
        if z.unconsumed_tail or not z.eof:
            raise ReplayError("registro troppo grande o troncato")
        d = json.loads(raw)
        setup = d["setup"]
        _int(setup["map"], 0, len(config.MAPS) - 1)
        if not 1 <= len(setup["units"]) <= 10:
            raise ReplayError("numero di unita' sbagliato")
        for u in setup["units"]:
            _int(u["team"], 0, 1)
            _int(u["pos"], 0, 9)
            _int(u["color"], 0, 9)
            if u["role"] not in ROLES or not V.valid_roster_index(u["poke"]) or not isinstance(u["human"], bool):
                raise ReplayError("unita' non valida")
        secret = bytes.fromhex(d["secret"])
        nonces = {_int(int(k), 0, 255): bytes.fromhex(v) for k, v in d["nonces"].items()}
        seats = {int(k): _int(v, 0, 255) for k, v in d["seats"].items()}
        end = _int(d["end"], 0, MAX_TICKS)
        log, last = [], 0
        for rec in d["log"]:
            tick = _int(rec[0], last, end)
            last = tick
            if rec[1] == "c":
                log.append((tick, "c", _command(rec[2], rec[3])))
            elif rec[1] in HOST_ACTIONS:
                log.append((tick, rec[1], _int(rec[2], 0, 2 ** 31)))
            else:
                raise ReplayError("voce sconosciuta")
        env = d["env"]
    except ReplayError:
        raise
    except Exception as e:
        raise ReplayError(f"registro illeggibile: {e!r}") from None
    return {"setup": setup, "secret": secret, "nonces": nonces, "seats": seats, "end": end,
            "log": log, "env": env}


# ======================================================================================
# Verifica (client)
# ======================================================================================
class Evidence:
    """Cio' che il client ha visto e mandato dal vivo."""

    def __init__(self):
        self.commit = None          # impronta del segreto dell'host
        self.late = False           # entrato a partita in corso (rientro)
        self.nonce = b""
        self.slot = None
        self.sent: dict = {}        # ("c"/"a", seq) -> [(tipo, campi)]
        self.checks: dict = {}      # tick -> impronta dello stato
        self.samples: dict = {}     # tick -> {id: vita}
        self.players: list = []     # da R_START
        self.map_path = ""
        self.winner = None

    def sample(self, tick: int, ents: dict) -> None:
        if not self.samples or tick - next(reversed(self.samples)) >= SAMPLE_EVERY:
            self.samples[tick] = {eid: t[6] for eid, t in ents.items()}


class _Fail(Exception):
    pass


_WIRE_NAME = {"RankMoveCommand": "ACT_RANK", "ChooseUpgradeCommand": "ACT_CHOOSE",
              "BuyItemCommand": "ACT_BUY", "SellItemCommand": "ACT_SELL",
              "UseItemCommand": "ACT_USE", "SurrenderVoteCommand": "ACT_SURRENDER",
              "VisionCommand": "ACT_VISION", "TrinketCommand": "ACT_TRINKET",
              "AutoBuyCommand": "ACT_AUTOBUY", "MoveCommand": "CMD_MOVE",
              "AttackCommand": "CMD_ATTACK", "AttackMoveCommand": "CMD_ATTACKMOVE",
              "CastMoveCommand": "CMD_CAST", "StopCommand": "CMD_STOP",
              "RecallCommand": "CMD_RECALL", "SmiteCommand": "CMD_SMITE"}


def _own_command_sent(ev: Evidence, cmd, grid) -> bool:
    """Il comando registrato a mio nome e' uno di quelli che ho mandato davvero?"""
    from . import protocol as P
    name = type(cmd).__name__
    wire = _WIRE_NAME[name]
    kinds = {getattr(P, wire)}
    if name == "AttackMoveCommand":
        kinds.add(P.CMD_ATTACKMOVE_CHAMP)
    queue = ev.sent.get(("a" if wire.startswith("ACT_") else "c", cmd.seq), [])
    for i, (kind, f) in enumerate(queue):
        if kind not in kinds:
            continue
        if isinstance(cmd, (C.MoveCommand, C.AttackMoveCommand, C.CastMoveCommand,
                            C.VisionCommand)):
            pt = V.clamp_point(f["x"], f["y"], grid.width, grid.height)
            # il filo quantizza le coordinate (1/128 di tile)
            if pt is None or abs(pt[0] - cmd.x) > 0.05 or abs(pt[1] - cmd.y) > 0.05:
                continue
        if isinstance(cmd, C.AttackCommand) and f["target_id"] != cmd.target_id:
            continue
        if isinstance(cmd, C.CastMoveCommand) and P.SLOTS_QWER[f["slot"]] != cmd.slot:
            continue
        if isinstance(cmd, C.BuyItemCommand) and f["item_id"] != cmd.item_id:
            continue
        if isinstance(cmd, (C.RankMoveCommand, C.ChooseUpgradeCommand)):
            if P.CHOICE_SLOTS[f["slot"]] != cmd.slot:
                continue
        if isinstance(cmd, C.ChooseUpgradeCommand) and f["index"] != cmd.index:
            continue
        if isinstance(cmd, (C.SellItemCommand, C.UseItemCommand)) and f["slot"] != cmd.slot:
            continue
        if isinstance(cmd, C.TrinketCommand) and P.TRINKET_KINDS[f["index"]] != cmd.kind:
            continue
        if isinstance(cmd, C.SurrenderVoteCommand) and bool(f["yes"]) != cmd.yes:
            continue
        if isinstance(cmd, C.AutoBuyCommand) and bool(f["on"]) != cmd.on:
            continue
        del queue[i]               # ogni comando mandato vale una volta sola
        return True
    return False


def _legal(world, match, cmd) -> bool:
    """Le regole che l'host applica ai comandi dei client valgono anche per i suoi."""
    if not isinstance(cmd, C.AttackCommand):
        return True
    p, tgt = world.get(cmd.entity_id), world.get(cmd.target_id)
    if p is None or tgt is None or not getattr(tgt, "alive", False) or tgt.team == p.team:
        return False
    return isinstance(tgt, Structure) or match.vision.is_enemy_visible(p.team, tgt.id)


def _clock(tick: int) -> str:
    s = int(tick * config.TICK_DT)
    return f"{s // 60:02d}:{s % 60:02d}"


def verify(data: bytes, ev: Evidence, progress=None) -> tuple:
    """Rifa' la partita dal registro. Ritorna (esito, spiegazione)."""
    try:
        rep = unpack(data)
    except ReplayError as e:
        return MISMATCH, str(e)
    try:
        _replay(rep, ev, progress)
    except _Fail as e:
        mine = environment()
        if rep["env"] != mine:
            return UNVERIFIABLE, ("versione del gioco o sistema diversi da quelli dell'host "
                                  f"({e})")
        return MISMATCH, str(e)
    except Exception as e:
        logging.getLogger(__name__).exception("verifica del replay fallita")
        return UNVERIFIABLE, f"errore durante la verifica ({type(e).__name__})"
    return OK, "la partita rifatta coincide con quella giocata"


def _replay(rep, ev: Evidence, progress) -> None:
    if ev.commit is None or commitment(rep["secret"]) != ev.commit:
        raise _Fail("il seme del caso non e' quello annunciato")
    if not ev.late and rep["nonces"].get(ev.slot) != ev.nonce:
        raise _Fail("il tuo contributo al seme non e' stato usato")
    if config.MAPS[rep["setup"]["map"]][1] != ev.map_path:
        raise _Fail("mappa diversa")
    gen = random.Random(match_seed(rep["secret"], rep["nonces"]))
    world, match, sim, ids = build_match(rep["setup"], gen)
    my_id = None
    for pl in ev.players:
        eid = pl["entity_id"]
        if eid not in ids:
            raise _Fail("giocatori diversi")
        u = rep["setup"]["units"][ids.index(eid)]
        if (u["team"], u["poke"]) != (pl["team"], pl["pokemon"]) or rep["seats"].get(eid) != pl["slot"]:
            raise _Fail("squadre o Pokemon diversi")
        if pl["slot"] == ev.slot:
            my_id = eid
    log, i, halts = rep["log"], 0, 0
    last_needed = max([0, *ev.checks, *ev.samples])
    if rep["end"] < last_needed:
        raise _Fail("il registro finisce prima della partita")
    for tick in range(rep["end"] + 1):
        cmds = []
        while i < len(log) and log[i][0] == tick:
            _t, code, x = log[i]
            i += 1
            if code == "c":
                cmds.append(x)
                continue
            p = world.get(x)
            if not isinstance(p, Pokemon) or x not in rep["seats"]:
                raise _Fail(f"azione dell'host su un'unita' non sua ({_clock(tick)})")
            if x == my_id and not ev.late:
                halts += code == "h"
                if code == "s" or halts > MAX_HALTS:
                    raise _Fail(f"l'host ha preso il controllo del tuo Pokemon ({_clock(tick)})")
            HOST_ACTIONS[code](p)
        for c in cmds:
            if c.entity_id not in rep["seats"]:
                raise _Fail(f"comando dato a un bot ({_clock(tick)})")
            if not _legal(world, match, c):
                raise _Fail(f"comando non permesso, bersaglio non visibile ({_clock(tick)})")
            if c.entity_id == my_id and not ev.late and not _own_command_sent(ev, c, world.grid):
                raise _Fail(f"comando a tuo nome mai mandato ({_clock(tick)})")
        # stato dopo `tick` step: quello delle impronte e degli snapshot del client
        if tick in ev.checks and state_digest(sim) != ev.checks[tick]:
            raise _Fail(f"lo stato non coincide ({_clock(tick)})")
        for eid, hp in ev.samples.get(tick, {}).items():
            e = world.get(eid)
            if e is None or sample_hp(e.hp) != hp:
                raise _Fail(f"la vita vista dal vivo non coincide ({_clock(tick)})")
        if tick == rep["end"]:
            break
        for c in cmds:
            sim.queue_command(c)
        sim.step()
        match.fx_events.clear()
        if progress is not None and tick % 300 == 0:
            progress(tick / max(1, rep["end"]))
    if match.winner != ev.winner:
        raise _Fail("il vincitore non coincide")


class Verifier:
    """Verifica in un thread, per non fermare la schermata di fine partita."""

    def __init__(self, data: bytes, ev: Evidence):
        self.progress = 0.0
        self.result = None          # (esito, spiegazione) quando ha finito
        self._thread = threading.Thread(target=self._run, args=(data, ev), daemon=True,
                                        name="replay-verify")
        self._thread.start()

    def _run(self, data, ev):
        self.result = verify(data, ev, lambda f: setattr(self, "progress", f))

    def join(self, timeout=None):
        self._thread.join(timeout)
