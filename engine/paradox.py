"""Forme PARADOSSO (R che trasforma per pochi secondi) e campi che le accendono.

Puro: nessun pygame. Regole uguali per tutte, usate da engine/delibird.py
(Ferrosacco) e engine/volcarona.py (Slither Wing, Iron Moth):
  - FUTURO: dentro un campo con l'etichetta "campo_elettrico" (Elettroseme,
    Campo Elettrico di Magnezone);
  - PASSATO: col meteo Sole, globale o locale (Rocciacalda).
Una volta per trasformazione: per 12 s la statistica di base più alta sale del
30% e la forma resta almeno altrettanto, anche uscendo dal campo.

Un campo nuovo che deve accendere i paradossi del futuro: una lista del Match in
FIELD_LISTS, con {"c", "radius", "tag": ELECTRIC_TAG} in ogni voce.

I dati delle forme stanno in un blocco del JSON della linea (il caricatore del
roster scarta le chiavi che non conosce, quindi si leggono qui, una volta).
"""
from __future__ import annotations

import json
import os

from .moves import build_moveset
from .stats import Stats

ELECTRIC_TAG = "campo_elettrico"
FIELD_LISTS = ("elec_zones", "mag_fields")
BOOST_DUR = 12.0
BOOST_MULT = 1.3
BOOST_STATS = ("attack", "defense", "sp_attack", "sp_defense", "speed")

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CACHE: dict = {}
# Forma temporanea: dex -> (file della linea, chiave del blocco[, sotto-chiave]).
FORMS = {991: ("delibird", "ferro"), 988: ("larvesta", "forms", "slither"),
         994: ("larvesta", "forms", "moth")}
LINE_DEX = {"delibird": 225, "larvesta": 636}


def line_block(line: str, key: str) -> dict:
    """Blocco `key` di data/pokemon/<line>.json ({} se manca)."""
    k = (line, key)
    if k not in _CACHE:
        try:
            with open(os.path.join(_ROOT, "data", "pokemon", line + ".json"),
                      encoding="utf-8") as f:
                _CACHE[k] = json.load(f).get(key, {})
        except OSError:
            _CACHE[k] = {}
    return _CACHE[k]


def form_data(dex) -> dict:
    """Dati della forma temporanea con questo dex ({} se non è un paradosso)."""
    at = FORMS.get(int(dex)) if dex is not None else None
    if at is None:
        return {}
    d = line_block(at[0], at[1])
    for k in at[2:]:
        d = d.get(k, {})
    return d


# --- campi ----------------------------------------------------------------------
def in_electric_field(match, pos) -> bool:
    return any(z.get("tag") == ELECTRIC_TAG and z["c"].dist(pos) <= z["radius"]
               for name in FIELD_LISTS for z in getattr(match, name, ()))


def in_sun(match, pos) -> bool:
    return (match.jungle.weather == "sun"
            or any(z["c"].dist(pos) <= z["radius"] for z in match.sun_zones))


# --- bonus ------------------------------------------------------------------------
def boost(match, p, dur: float = BOOST_DUR) -> bool:
    """Accende il bonus (una volta per trasformazione). La durata della forma la
    allunga chi chiama, con p.quark_until."""
    if p.quark_active or not p.alive:
        return False
    p.quark_stat = max(BOOST_STATS, key=lambda k: getattr(p.base_stats, k, 0.0))
    p.quark_active = True
    p.quark_until = match.time + dur
    return True


def boost_mult(p, stat: str) -> float:
    return BOOST_MULT if p.quark_active and p.quark_stat == stat else 1.0


def clear_boost(p) -> None:
    p.quark_active = False
    p.quark_stat = ""


# --- cambio di forma ------------------------------------------------------------------
_KEPT = ("name", "dex", "base_stats", "passive_id", "attack_fx", "radius",
         "attack_range", "ranged")


def enter_form(match, p, fd: dict) -> dict:
    """Mette `p` nella forma `fd`: identità, statistiche e mosse (stessi gradi).
    HP: stessa percentuale. Ritorna ciò che serve a leave_form."""
    moves = fd.get("moves", {})
    saved = {k: getattr(p, k) for k in _KEPT}
    saved["types"] = list(p.types)
    saved["slots"] = {s: p.moveset.get(s) for s in moves}
    saved["t"] = match.time
    p.name = fd.get("name", p.name)
    p.dex = int(fd.get("dex", p.dex))
    p.types = list(fd.get("types", p.types))
    p.base_stats = Stats.from_dict(fd["base_stats"])
    p.passive_id = fd.get("passive", p.passive_id)
    p.attack_fx = fd.get("attack_fx", p.attack_fx)
    p.radius = float(fd.get("radius", p.radius))
    p.attack_range = float(fd.get("attack_range", p.attack_range))
    p.ranged = bool(fd.get("ranged", p.ranged))
    for s, ms in build_moveset({s: {"base": d} for s, d in moves.items()}).items():
        old = p.moveset.get(s)
        if old is not None:
            ms.rank = max(1, old.rank)
            ms.unlocked = old.unlocked
        p.moveset[s] = ms
    clear_boost(p)
    match._aa_cancel(p)
    match._recompute_stats(p, preserve_ratio=True)
    return saved


def leave_form(match, p, saved: dict) -> None:
    """Torna alla forma di prima: i gradi presi intanto restano, le ricariche
    delle mosse di prima sono andate avanti."""
    clear_boost(p)
    for k in _KEPT:
        setattr(p, k, saved[k])
    p.types = list(saved["types"])
    el = match.time - saved["t"]
    for s, old in saved["slots"].items():
        if old is None:
            continue
        cur = p.moveset.get(s)
        if cur is not None:   # punti spesi durante la forma
            old.rank = min(old.max_rank, old.rank + max(0, cur.rank - max(1, old.rank)))
        old.cooldown_remaining = max(0.0, old.cooldown_remaining - el)
        mv = old.chosen
        if mv is not None and mv.charges > 0 and 0 <= old.charges_cur < mv.charges:
            old.charges_cur = min(float(mv.charges),
                                  old.charges_cur + el / max(0.1, float(mv.d.get("charge_time", 1.0))))
        p.moveset[s] = old
    match._aa_cancel(p)
    match._recompute_stats(p, preserve_ratio=True)
