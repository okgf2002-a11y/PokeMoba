"""Evoluzioni e scelta dei potenziamenti.

Puro. L'evoluzione (cambio stadio: nome, dex, statistiche, dimensione) avviene
quando il livello raggiunge la soglia dello stadio. La scelta dei potenziamenti
(stile Pokémon Unite) e dell'ultimate R è gestita a parte dal Match.
"""
from __future__ import annotations

from . import skills

# Slot fittizio della FORMA DI TATSUGIRI (Dondozo, livello 4): si sceglie come un
# potenziamento, ma ha tre opzioni e non corrisponde a una mossa (engine/dondozo.py).
FORM_SLOT = "T"
FORM_OPTIONS = 3


def _requires_met(p, st) -> bool:
    """Valuta la condizione di una ramificazione d'evoluzione.

    Senza `requires` è il ramo di DEFAULT (vero). Condizioni supportate:
      {"has_item": "<id>"}  -> vero se l'oggetto è nell'inventario.
    La decisione si congela al momento dell'evoluzione (lo stadio sale e non
    si rivaluta più): comprare/vendere l'oggetto dopo non cambia nulla.
    """
    req = st.get("requires")
    if not req:
        return True
    need = req.get("has_item")
    if need is not None and need not in getattr(p, "items", []):
        return False
    # Linea Eevee: {"choices": {"Q": 0, "W": 1, ...}} -> indici dei potenziamenti
    # scelti. Finché uno slot non è scelto la condizione è falsa (non evolve).
    # Linea Charcadet: {"armature": "fausta"} -> vera se l'Armatura Fausta (danno
    # subito) supera l'Infausta (danno inflitto); "infausta" -> il contrario,
    # parità compresa.
    arm = req.get("armature")
    if arm == "fausta" and not p.fausta > p.infausta:
        return False
    if arm == "infausta" and p.fausta > p.infausta:
        return False
    # Linea Sneasel: {"oro": "neutrali"} -> vera se l'oro dai neutrali supera
    # quello dai minion; "minion" -> il contrario, parità compresa.
    gold = req.get("oro")
    if gold == "neutrali" and not p.gold_wild > p.gold_minion:
        return False
    if gold == "minion" and p.gold_wild > p.gold_minion:
        return False
    # Linea Scyther: {"evo_item": "metal_coat", "among": [...]} -> vera se, tra
    # gli oggetti evolutivi `among` posseduti, il PRIMO comprato (l'inventario è
    # in ordine d'acquisto) è `evo_item`. Senza nessuno dei due: falsa.
    evo = req.get("evo_item")
    if evo is not None:
        among = req.get("among") or [evo]
        first = next((i for i in getattr(p, "items", []) if i in among), None)
        if first != evo:
            return False
    # Linea Pichu: {"pika_stone": "raichu" | "alola"} -> vera se la Pietratuono
    # canalizzata (engine/pikachu.py) ha deciso quella forma.
    stone = req.get("pika_stone")
    if stone is not None and getattr(p, "pika_stone", "") != stone:
        return False
    choices = req.get("choices")
    if choices:
        for slot, idx in choices.items():
            ms = p.moveset.get(slot)
            if ms is None or ms.chosen is None or ms.chosen is ms.base:
                return False
            if ms.chosen not in ms.upgrades or ms.upgrades.index(ms.chosen) != idx:
                return False
    return True


def check_evolution(p) -> bool:
    """Porta il Pokémon allo stadio più alto consentito dal suo livello.

    Supporta le EVOLUZIONI RAMIFICATE: più voci possono condividere lo stesso
    `stage` (stesso livello) con una `requires` diversa; si sceglie il ramo con
    condizione soddisfatta, altrimenti il ramo senza `requires` (default).

    Ritorna True se lo stadio è cambiato (il Match ricalcola le statistiche).
    """
    if not p.evolutions:
        return False
    if "everstone" in getattr(p, "items", ()):
        return False   # Pietrastante: evoluzione rimandata finche' non la vende
    # Stadi raggiungibili col livello, dal piu' alto: vince il primo con un ramo
    # possibile (Pichu al liv.8 senza Pietratuono si ferma a Pikachu).
    stages = sorted({int(st.get("stage", 0)) for st in p.evolutions
                     if p.level >= st.get("level", 1) and st.get("stage", 0) > p.stage},
                    reverse=True)
    st = None
    target = p.stage
    for target in stages:
        # Tra le voci dello stadio bersaglio, scegli il ramo adatto: prima una
        # ramificazione con `requires` soddisfatta, altrimenti il default.
        cands = [c for c in p.evolutions if c.get("stage", 0) == target]
        st = next((c for c in cands if c.get("requires") and _requires_met(p, c)), None)
        if st is None:
            st = next((c for c in cands if _requires_met(p, c)), None)
        if st is not None:
            break
    if st is None:
        return False
    p.stage = target
    p.name = st.get("name", p.name)
    p.dex = st.get("dex", p.dex)
    p.stat_mult = float(st.get("stat_mult", p.stat_mult))
    p.radius = float(st.get("radius", p.radius))
    # Campi d'identità che possono cambiare con la forma (ramo scelto).
    if "passive" in st:
        p.passive_id = st["passive"]
    if "role" in st:
        p.role = st["role"]
    if "color" in st:
        p.color = tuple(st["color"])
    if "attack_fx" in st:
        p.attack_fx = st["attack_fx"]
    if "attack_range" in st:
        p.attack_range = float(st["attack_range"])
    # Mosse specifiche della forma (ramo scelto): es. la R di Politoad è diversa
    # da quella di Poliwrath. Ricostruisce solo gli slot elencati, conservando il
    # grado/sblocco già raggiunti.
    if "moves" in st:
        from .moves import build_moveset
        for slot, slot_obj in build_moveset(st["moves"]).items():
            old = p.moveset.get(slot)
            if old is not None:
                slot_obj.rank = old.rank
                slot_obj.unlocked = old.unlocked
                slot_obj.cooldown_remaining = old.cooldown_remaining
                # Linea Pichu ("keep_choice"): la variante resta quella con lo
                # stesso indice (stile dell'ultimate), senza una nuova scelta.
                if (st.get("keep_choice") and old.chosen is not None
                        and old.chosen in old.upgrades and slot_obj.upgrades):
                    i = min(old.upgrades.index(old.chosen), len(slot_obj.upgrades) - 1)
                    slot_obj.chosen = slot_obj.upgrades[i]
                # La vecchia variante era gia' scelta (es. la R fissa di Scyther
                # al liv.8) ma la forma nuova ha solo varianti: si sceglie di nuovo.
                if (old.chosen is not None and slot_obj.chosen is None
                        and slot_obj.upgrades and slot not in p.pending_choices):
                    p.pending_choices.append(slot)
            p.moveset[slot] = slot_obj
    # Il tipo può cambiare con l'evoluzione (es. Poliwhirl Acqua -> Poliwrath
    # Acqua/Lotta): aggiorna debolezze, STAB ed effetti del meteo.
    if "types" in st:
        p.types = list(st["types"])
    # Linea Eevee: Q/W/E restano le stesse mosse ma prendono il tipo della forma
    # (STAB compreso). Move.d è una copia per Pokémon: niente effetti sugli altri.
    if "move_type" in st:
        for slot in ("Q", "W", "E"):
            ms = p.moveset.get(slot)
            if ms is None:
                continue
            for mv in [ms.base, *ms.upgrades]:
                if mv is not None:
                    mv.d["type"] = st["move_type"]
    # Linea Eevee: le mosse di danno seguono la statistica offensiva migliore
    # della forma (fisiche di base, speciali per Jolteon/Espeon/Glaceon/Sylveon/Vaporeon).
    if "move_category" in st:
        for slot in ("Q", "W", "E"):
            ms = p.moveset.get(slot)
            if ms is None:
                continue
            for mv in [ms.base, *ms.upgrades]:
                if mv is not None and mv.d.get("category") in ("physical", "special"):
                    mv.d["category"] = st["move_category"]
    # Statistiche base REALI proprie della forma evoluta (se definite nel JSON):
    # il Match ricalcola tutte le stat derivate da queste. La classe di gittata
    # puo' cambiare con la forma (aggiorna la penalita' AD ranged).
    if "base_stats" in st:
        from .stats import Stats, range_class
        p.base_stats = Stats.from_dict(st["base_stats"])
        if "ranged" in st:
            p.ranged = bool(st["ranged"])
        else:
            p.ranged = range_class(p.base_stats) == "ranged"
    return True


def apply_choice(p, slot: str, index: int) -> bool:
    """Applica la scelta del potenziamento (o ultimate) per uno slot.

    Il grado della mossa si conserva (cambia solo la variante). Per la R,
    scegliere l'ultimate sblocca lo slot e le da' il 1° grado, pagato col
    punto del liv.8 (tenuto da parte da skills.available_points).
    Slot FORM_SLOT: forma di Tatsugiri (Dondozo), permanente.
    """
    if slot == FORM_SLOT:
        if slot not in p.pending_choices:
            return False
        p.dozo_form = 1 + max(0, min(int(index), FORM_OPTIONS - 1))
        p.pending_choices.remove(slot)
        return True
    ms = p.moveset.get(slot)
    if ms is None or not ms.upgrades:
        return False
    if slot not in p.pending_choices:
        return False
    if slot == "R" and "everstone" in getattr(p, "items", ()):
        return False   # Pietrastante: l'ultimate resta bloccata
    index = max(0, min(index, len(ms.upgrades) - 1))
    ms.chosen = ms.upgrades[index]
    if slot == "R":
        ms.unlocked = True
        # Scelta l'ultimate, il punto del liv.8 ci va da solo: non serve
        # "attivarla" a mano dopo averla scelta, e non resta un punto in più.
        if ms.rank <= 0:
            ms.rank = 1
            p.skill_points_spent += 1
    p.pending_choices.remove(slot)
    skills._apply_passive(p)
    return True
