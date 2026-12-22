"""Caso del motore: un generatore per partita, scelto per thread.

Le regole del gioco non usano il `random` globale (lo consumano anche grafica e
particelle): pescano da qui. Senza use() il generatore e' proprio quello globale,
cosi' offline, test e tools/rust_parity.py (random.seed) non cambiano. L'host
online usa un generatore suo, e il replay (net/replay.py) rifa' gli stessi tiri.
"""
from __future__ import annotations

import contextlib
import random as _random
import threading

_local = threading.local()


def _gen():
    return getattr(_local, "gen", None) or _random._inst


@contextlib.contextmanager
def use(gen: _random.Random | None):
    """Dentro il blocco (in questo thread) il motore pesca da `gen`."""
    prev = getattr(_local, "gen", None)
    _local.gen = gen
    try:
        yield
    finally:
        _local.gen = prev


def random() -> float:
    return _gen().random()


def uniform(a, b) -> float:
    return _gen().uniform(a, b)


def choice(seq):
    return _gen().choice(seq)


def randrange(*args) -> int:
    return _gen().randrange(*args)


def sample(population, k):
    return _gen().sample(population, k)
