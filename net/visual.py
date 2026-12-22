"""STATO VISIVO per squadra (lato host): ciò che la partita offline disegna
leggendo il Match e che lo snapshot non porta.

Lo snapshot (net/snapshot.py) basta per muovere e colpire; gli EVENTI FX
(S_FX) portano i lampi istantanei. Restano fuori le cose che DURANO e che la
scena offline ridisegna a ogni frame dallo stato del motore:
- stati sulle unità (sonno, veleno, radici, congelato, affascinato, in aria,
  invisibile, Acidarmatura, tempesta di sabbia...): tutti i campi *_until;
- effetti persistenti del Match (bolle in volo, valanghe di Frana, ondata
  della Legione, legami di Malcomune, raggi spiritici, Tuono, Bora,
  Divinazione, Desiderio, Comete, nubi della Palla Fumo);
- pilastri di Rocciotomba e spiriti di Spiritomb (world.pillars/spirits);
- Pokémon a terra (anello di respawn, animazione di morte);
- per il proprio Pokémon: ricarica degli oggetti attivabili, passive, cariche.

Lo stesso filtro di visione dello snapshot: della squadra avversaria passa
solo ciò che sta su un tile che la squadra vede (come `seen` in MatchScene).
Il pacchetto (S_VIS sul canale state, R_VIS sul reliable se intero o grande) porta
solo le voci cambiate rispetto a uno stato confermato dal client (net/protocol).
"""
from __future__ import annotations

import dataclasses

from engine.entities import Minion, Pokemon, Ward, Wild
from engine.flygon import pit_visible
from engine.lines import net_table

SLOTS = ["Q", "W", "E", "R"]

# Le tabelle qui sotto uniscono la parte COMUNE (mosse generiche del motore e
# linee scritte direttamente in engine/match.py) e quella dichiarata da ogni
# linea nel suo LINE["net"] (engine/lines.py). Una linea nuova NON si aggiunge qui.

# Liste del Match: nome -> (chiave della posizione, chiave della squadra).
LISTS = {
    "projectiles": ("pos", "team"), "avalanches": ("pos", "team"),
    "item_clouds": ("center", "team"), "sun_zones": ("c", "team"),
    "elec_zones": ("c", "team"),
    "unown_allies": ("pos", "team"), "regi_keys": ("pos", "team"),   # tana alta
    **{name: (pk, "team") for name, pk in net_table("lists").items()},
}
# Liste che vedono entrambe le squadre (aree d'effetto da evitare, ostacoli...).
SHARED = net_table("shared")
# Liste prese a mano in capture_visual (regole di visibilità particolari).
CUSTOM = ("pain_binds", "wishes", "bear_leaps", "swine_tracks", "sand_pits")
# Tutte le liste che il client riceve (game/online_world.py le tiene in fxs).
ALL_LISTS = (*LISTS, *SHARED, *CUSTOM)
# Liste con pos/dir/speed che il client fa avanzare tra un pacchetto e l'altro.
MOVING = ("projectiles", "avalanches", *net_table("moving"))
# Campi solo di logica (oggetti del motore, insiemi di bersagli già colpiti).
SKIP = {"mv", "hit", "touched", "since", "rank", "explode", "first", "caught", "slept", "freed", "rel",
        "_pts", "tox"}
# Stati sulle unità che non sono timer *_until (valore "spento" a destra).
UNIT_FLAGS = {"air_z": 0.0, "sand_radius": 0.0, "invisible": False, "submerged": False,
              "heat_stacks": 0, "soul_charges": 0, "inversion_stacks": 0,
              "smoke_hidden": False, "sleep_arm_at": -1.0, "recalling": False,
              **net_table("unit_flags")}
# Il proprio Pokémon: passive e ricariche mostrate nell'interfaccia.
ME_FIELDS = tuple(dict.fromkeys((
    "passive_id", "soul_charges", "inversion_stacks", "muta_cd_until", "muta_cd_max",
    "form_until", "sandstorm_boost_until", "sand_radius", "recalling", "recall_until",
    "respawn_timer", "regi_key_until", "is_jungler", "smite_charges", "smite_regen_at", "smite_ready_at",
    "trinket", "ward_charges", "ward_regen_at", "ward_ready_at", "sweep_ready_at",
    "sweep_until",   # slot visione
    *net_table("me"))))

_timer_fields: dict = {}


def timer_fields(cls) -> tuple:
    """Campi float dell'entità che sono istanti di fine (…_until, …_ready_at)."""
    if cls not in _timer_fields:
        _timer_fields[cls] = tuple(
            f.name for f in dataclasses.fields(cls)
            if f.name.endswith(("_until", "_ready_at")) and isinstance(f.default, (int, float)))
    return _timer_fields[cls]


def _unit_state(e, now) -> dict:
    out = {}
    for name in timer_fields(type(e)):
        v = getattr(e, name, -1.0)
        if v > now:
            out[name] = float(v)
    for name, off in UNIT_FLAGS.items():
        v = getattr(e, name, off)
        if v != off:
            out[name] = v
    return out


def _clean(d) -> dict:
    return {k: v for k, v in d.items() if k not in SKIP}


def _hide_origin(vis, team: int, d: dict, pk: str, owner) -> dict:
    """Un colpo nemico in vista non dice da dove e' partito: il punto di lancio
    nella nebbia si accorcia fino al bordo (serve solo a disegnare la scia)."""
    o = d.get("origin")
    if o is None or owner == team or vis.is_tile_visible(team, int(o.x), int(o.y)):
        return d
    p = d[pk]
    n = max(1, int(o.dist(p) * 4) + 1)
    for i in range(1, n + 1):
        q = o + (p - o) * (i / n)
        if vis.is_tile_visible(team, int(q.x), int(q.y)):
            return {**d, "origin": q}
    return {**d, "origin": p}


def capture_visual(match, team: int, player=None) -> dict:
    """Tutto ciò che vede un giocatore: parte della squadra + parte sua."""
    hidden = match.prim_isolated(team, getattr(player, "id", None))
    return {**capture_team_visual(match, team, hidden), **capture_own_visual(match, player)}


def capture_own_visual(match, player) -> dict:
    """Solo per il proprietario: passive, ricariche, riepilogo della morte."""
    out = {}
    if isinstance(player, Pokemon):
        out["me"] = capture_me_visual(match, player)
        if not player.alive and player.death_recap:
            out["recap"] = player.death_recap   # riepilogo della morte (solo a chi e' morto)
    return out


def capture_team_visual(match, team: int, hidden=frozenset()) -> dict:
    """Uguale per tutta la squadra: l'host la calcola una volta per snapshot. `hidden`:
    alleati isolati da Assolo (Primarina), che i compagni non vedono."""
    world, vis, now = match.world, match.vision, match.time

    def seen(pos, t=None):
        return t == team or vis.is_tile_visible(team, int(pos.x), int(pos.y))

    units = {}
    for e in world.entities.values():
        if isinstance(e, (Pokemon, Minion, Wild, Ward)) and e.alive and e.id not in hidden and (
                e.team == team or vis.is_enemy_visible(team, e.id)):
            st = _unit_state(e, now)
            if st:
                units[e.id] = st
    out = {"u": units}
    for name, (pk, tk) in LISTS.items():
        items = [_hide_origin(vis, team, _clean(d), pk, d.get(tk))
                 for d in getattr(match, name, ())
                 if pk in d and seen(d[pk], d.get(tk))]
        if items:
            out[name] = items
    binds = []
    for bd in getattr(match, "pain_binds", ()):
        c = world.get(bd["caster_id"])
        if c is not None and seen(c.pos, c.team):
            binds.append(_clean(bd))
    if binds:
        out["pain_binds"] = binds
    wishes = []
    for w in getattr(match, "wishes", ()):
        t = world.get(w["target_id"])
        if t is not None and seen(t.pos, t.team):
            wishes.append(_clean(w))
    if wishes:
        out["wishes"] = wishes
    # Liste che vedono tutti (LINE["net"]["shared"]): Taxi Volante, carica di
    # Elettroraggio, Distortozona, cariche sui muri, fiori, schegge...
    for name in SHARED:
        items = [_clean(d) for d in getattr(match, name, ())]
        if items:
            out[name] = items
    # Fiuto (linea Swinub): le impronte dei nemici le vede SOLO la squadra che
    # fiuta, anche nella nebbia.
    tracks = [{"pos": d["pos"], "t": round(d["t"], 2), "dir": d["dir"], "side": d["side"],
               "big": d["big"], "viewer": d["viewer"]}
              for d in getattr(match, "swine_tracks", ()) if d.get("viewer") == team]
    if tracks:
        out["swine_tracks"] = tracks
    # Fosse di sabbia (linea Trapinch): nei cespugli i nemici non le vedono
    # finché Spettrosonda o Fiuto non le rivelano.
    pits = [_clean(d) for d in getattr(match, "sand_pits", ())
            if pit_visible(d, team, lambda c: seen(c))]
    if pits:
        out["sand_pits"] = pits
    # Balzi della linea Teddiursa: l'atterraggio di Luna Piena lo vedono tutti.
    leaps = [_clean(lp) for lp in getattr(match, "bear_leaps", ())
             if lp.get("fx") == "fullmoon" or seen(lp["c"], lp["team"])]
    if leaps:
        out["bear_leaps"] = leaps
    pillars = [{"pos": pl.pos, "tx": pl.tx, "ty": pl.ty, "team": pl.team, "born": pl.born,
                "until": pl.until, "radius": pl.radius}
               for pl in getattr(world, "pillars", ())
               # Nemici solo se il tile e' in vista: altrimenti un client modificato
               # vedrebbe nella nebbia dove l'avversario ha appena lanciato la mossa.
               # Al client servono solo per disegnarli (la collisione e' dell'host).
               if seen(pl.pos, pl.team)]
    if pillars:
        out["pillars"] = pillars
    spirits = [{"pos": sp.pos, "owner_id": sp.owner_id, "team": sp.team, "born": sp.born,
                "seed": sp.seed}
               for sp in getattr(world, "spirits", ()) if sp.team == team]
    if spirits:
        out["spirits"] = spirits
    dead = [p for p in world.pokemons() if not p.alive]
    if dead:
        out["dead"] = [p.id for p in dead]
        # L'anello avanza a scatti di RESPAWN_STEP, tutti i morti nello stesso
        # istante: ognuno per conto suo farebbe ripartire la voce quasi a ogni tick.
        ago = now % RESPAWN_STEP
        out["respawn"] = [(p.spawn_pos.x, p.spawn_pos.y, p.team,
                           max(0.0, round(1.0 - (max(0.0, p.respawn_timer) + ago)
                                          / max(0.1, p.respawn_max), 2)))
                          for p in dead]
    out["score"] = capture_score(match)
    if match.seals[0] or match.seals[1]:   # Sigilli dei leggendari: li vedono tutti
        out["seals"] = [list(match.seals[0]), list(match.seals[1])]
        if match.awakened_team is not None:
            out["awakened"] = match.awakened_team
    if match.letters[0] or match.letters[1]:   # Lettere degli Unown: idem
        out["letters"] = [list(match.letters[0]), list(match.letters[1])]
    notices = match.visible_notices(team)   # avvisi di tane, Sigilli e Chiave
    if notices:
        out["notices"] = notices
    if hasattr(match, "surrender_state"):
        out["surrender"] = match.surrender_state(team)   # voto di resa della squadra
    return out


RESPAWN_STEP = 0.5  # s tra due avanzamenti dell'anello di respawn
SCORE_EVERY = 1.0   # s tra due aggiornamenti del tabellone online


def capture_score(match) -> list:
    """Tabellone (TAB) e fine partita: uguale per tutti, rifatto al massimo
    una volta al SECONDO (a fine partita subito). Danno arrotondato alle
    centinaia: online riparte solo la riga cambiata, al massimo una volta al secondo."""
    cache = getattr(match, "_score_cache", None)
    if (cache is not None and 0.0 <= match.time - cache[0] < SCORE_EVERY
            and match.winner is None):
        return cache[1]
    rows = [[p.id, p.name, p.team, p.dex, p.stat_kills, p.stat_deaths, p.stat_assists, p.stat_cs,
             p.level, int(round(p.stat_dmg, -2)), list(p.items)]
            for p in match.world.pokemons() if not getattr(p, "is_decoy", False)]
    match._score_cache = (match.time, rows)
    return rows


def capture_me_visual(match, p) -> dict:
    me = {name: getattr(p, name) for name in ME_FIELDS if hasattr(p, name)}
    me["respawn_timer"] = round(max(0.0, p.respawn_timer))
    # Gittata dell'attacco base (cerchio del proprio Pokémon): portata con
    # oggetti e passive + raggio, come la disegna la partita offline.
    me["aa_range"] = round(match._auto_reach(p) + p.radius, 2)
    if p.alive and p.moving and p.path:
        # Percorso da disegnare, solo al proprietario: serve quando il client non
        # lo predice (inseguimento di un bersaglio, ripresa dopo una mossa).
        me["route"] = tuple((round(v.x, 1), round(v.y, 1)) for v in p.path)
    if p.passive_id == "armature":   # Charcadet: barre di Armature (arrotondate)
        me["fausta"], me["infausta"] = round(p.fausta), round(p.infausta)
    if p.passive_id == "soleluna":   # Sneasel: oro dai minion e dai neutrali
        me["gold_minion"], me["gold_wild"] = round(p.gold_minion), round(p.gold_wild)
    # statistiche per l'HUD (barra in basso): arrotondate, cambiano di rado
    me["stats"] = (int(p.eff_attack()), int(p.eff_defense()), int(p.eff_sp_defense()),
                   int(p.eff_sp_attack()), round(p.ability_mult, 2),
                   "+" if p.atk_mult > 1.0 else "",
                   "+" if p.def_buff_active else ("-" if p.def_debuff_active else ""))
    me["item_cd"] = {k: float(v) for k, v in p.item_cd.items() if v > match.time}
    charges = {}
    for s in SLOTS:
        ms = p.moveset.get(s)
        if ms is not None and ms.chosen is not None and ms.chosen.charges > 0:
            charges[s] = float(ms.charges_cur)
    if charges:
        me["charges"] = charges
    try:
        me["in_rain"] = bool(match._in_rain(p))
    except Exception:
        me["in_rain"] = False
    return me
