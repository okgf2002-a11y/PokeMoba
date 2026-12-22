"""Pop-up con la descrizione di passiva e mosse passando il mouse sulla barra
(uguale offline e online). Solo lettura: nessuna logica di gioco.

I testi sono quelli dell'Enciclopedia (data/encyclopedia.json + describe_move).
Ogni riquadro si disegna UNA volta e resta in cache; a ogni frame solo blit.
"""
from __future__ import annotations

import pygame

from . import hud, ui_theme as UI
from . import status_glossary as SG
from .move_preview import describe_move
from .scenes.char_select_scene import TYPE_COLORS
from .scenes.encyclopedia_scene import (CAT_IT, _load_json, _wrap, load_lines, move_lines,
                                        type_chip)

WIDTH = 340
PAD = 10
PASSIVE_COL = (150, 220, 170)
STATUS_COL = (235, 165, 120)

_data = None          # (linee per nome di ogni forma, testi a mano delle mosse)
_cache: dict = {}     # chiave -> Surface


def _load():
    global _data
    if _data is None:
        by_name = {}
        for ln in load_lines():
            for name in [ln.name] + [e.get("name") for e in ln.evolutions]:
                if name:
                    by_name[name] = ln
        _data = by_name, _load_json("data/encyclopedia.json").get("moves", {}) or {}
    return _data


def _box(blocks) -> pygame.Surface:
    """blocks = [(testo, colore, font)]: ogni voce va a capo da sola."""
    rows = [(t, col, f) for text, col, f in blocks   # " " = riga vuota (spaziatura)
            for t in _wrap(f, text, WIDTH - 2 * PAD) or [""]]
    h = 2 * PAD + sum(f.get_linesize() for _, _, f in rows)
    surf = pygame.Surface((WIDTH, h), pygame.SRCALPHA)
    hud.panel(surf, surf.get_rect(), alpha=246, trim=hud.TRIM_HI)
    y = PAD
    for t, col, f in rows:
        surf.blit(f.render(t, True, col), (PAD, y))
        y += f.get_linesize()
    return surf


def _passive_box(line, pid):
    info = line.enc.get("passives", {}).get(pid)
    if not info:
        return None
    key = ("passive", line.stem, pid)
    if key not in _cache:
        _cache[key] = _box([(info.get("name", pid), PASSIVE_COL, UI.font(15, bold=True)),
                            ("Passiva", hud.DIM, UI.font(12)),
                            (info.get("text", ""), hud.TEXT, UI.font(13))])
    return _cache[key]


def _move_blocks(line, m, name_font, f):
    """Nome, cosa fa, stati inflitti e numeri di una mossa (dizionario del JSON)."""
    _, move_text = _load()
    desc = describe_move(m, move_text, line.stem)
    own = [line.name] + [e.get("name", "") for e in line.evolutions]
    out = [(m.get("name", "?"), hud.GOLD, name_font), (desc, hud.TEXT, f)]
    target = SG.target_line(m, desc, own)
    if target:
        out.append(("Sul bersaglio: " + target, STATUS_COL, f))
    return out


def _move_box(line, m, rank, max_rank):
    key = ("move", line.stem, m.get("id"), m.get("name"), rank, max_rank)
    if key not in _cache:
        f = UI.font(13)
        blocks = _move_blocks(line, m, UI.font(15, bold=True), f)
        # riga sotto il nome: spazio per il tipo (disegnato dopo) e il grado
        grade = f"Grado {rank}/{max_rank}" if rank > 0 else "Non ancora imparata"
        cat = CAT_IT.get(m.get("category"), "")
        chip_font = UI.font(11, bold=True)
        blocks.insert(1, (" ", hud.DIM, UI.font(15)))
        blocks += [(t, col, f) for t, col in move_lines(m)]
        surf = _box(blocks)
        x, y = PAD, PAD + UI.font(15, bold=True).get_linesize() + 1
        if m.get("type") in TYPE_COLORS:
            x = type_chip(surf, x, y, m["type"], chip_font).right + 6
        info = "  ·  ".join(s for s in (cat, grade) if s)
        surf.blit(UI.font(12).render(info, True, hud.DIM), (x, y))
        _cache[key] = surf
    return _cache[key]


def _pending_box(line, slot, locked, ms):
    """Casella senza mossa: perché, e tra cosa si sceglierà."""
    ups = list(ms.upgrades[:2]) if ms is not None else []
    key = ("pending", line.stem, slot, locked, tuple(u.d.get("id") for u in ups))
    if key not in _cache:
        f = UI.font(13)
        why = {"Liv. 8": "Si sblocca al livello 8.",
               "Evolvi": "Arriva con l'evoluzione.",
               "Scegli": "Scegli il potenziamento in base."}.get(locked, "Non disponibile.")
        blocks = [(f"Mossa {slot}", hud.GOLD, UI.font(15, bold=True)), (why, hud.DIM, f)]
        for u in ups:
            blocks.append((" ", hud.DIM, UI.font(6)))
            blocks += _move_blocks(line, u.d, UI.font(14, bold=True), f)
        _cache[key] = _box(blocks)
    return _cache[key]


def draw(surface, pdef_name, p, moveset, views, lay) -> None:
    """Il riquadro di ciò che sta sotto il mouse, sopra la barra.

    `views` sono le SlotView appena disegnate (grado e stato "bloccata"),
    `moveset` quello del motore (offline) o di visualizzazione (online)."""
    mouse = pygame.mouse.get_pos()
    line = _load()[0].get(pdef_name)
    if line is None or p is None or not lay.rect.collidepoint(mouse):
        return
    box = anchor = None
    q = lay.slot_rects["Q"]
    passive = pygame.Rect(q.x - hud.PASSIVE_W, q.y - 18, hud.PASSIVE_W - 3, q.h + 30)
    if passive.collidepoint(mouse):
        box, anchor = _passive_box(line, p.passive_id), passive
    else:
        for v in views:
            r = lay.slot_rects.get(v.key)
            if r is None or not r.collidepoint(mouse):
                continue
            ms = moveset.get(v.key)
            if ms is not None and ms.chosen is not None and not (v.locked and v.locked != "Muto"):
                box = _move_box(line, ms.chosen.d, v.rank, v.max_rank)
            else:
                box = _pending_box(line, v.key, v.locked, ms)
            anchor = r
    if box is None:
        return
    x = max(4, min(anchor.centerx - box.get_width() // 2, surface.get_width() - box.get_width() - 4))
    y = max(4, lay.rect.y - box.get_height() - 8)
    surface.blit(box, (x, y))
