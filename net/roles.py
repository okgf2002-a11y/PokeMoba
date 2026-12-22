"""RUOLI della partita online: chi sta dove (top, giungla, mid, bottom, support).

Solo logica pura. La usano l'host (posti della lobby, draft), il replay (corsia e
jungler di ogni unita') e la schermata della lobby, che cosi' mostra in anticipo
dove andranno i bot.

Ogni squadra ha un POSTO per ruolo e in ogni posto sta al massimo un giocatore:
- 5v5: cinque posti per cinque giocatori;
- 3v3: quattro posti (niente support) per tre giocatori, quindi uno resta scoperto.
I bot prendono i posti lasciati liberi (fill_team).
"""
from __future__ import annotations

ROLES = ("top", "giungla", "mid", "bottom", "support")   # l'indice viaggia in rete
LANE_OF = {"top": "top", "giungla": "mid", "mid": "mid", "bottom": "bot", "support": "bot"}
# Ordine dei bot (prima la giungla: e' chi ha lo Smite) e di chi entra senza scegliere.
BOT_ORDER = ("giungla", "top", "bottom", "mid", "support")
HUMAN_ORDER = ("top", "mid", "bottom", "support", "giungla")


def seats(team_size: int) -> tuple:
    """Ruoli disponibili in una squadra, nell'ordine in cui si mostrano."""
    return ROLES[:4] if team_size <= 3 else ROLES


def pick_seat(team_size, others, team, role=None):
    """Posto (squadra, ruolo) per un giocatore; others = [(squadra, ruolo)] degli altri
    umani. role None = il primo libero. None se la squadra e' piena o il posto e' preso."""
    taken = {r for t, r in others if t == team}
    if len(taken) >= team_size:
        return None
    free = [r for r in seats(team_size) if r not in taken]
    if role is None:
        return team, next(r for r in HUMAN_ORDER if r in free)
    return (team, role) if role in free else None


def fill_team(team_size, mine, foes=()) -> list:
    """Ruoli dei bot di una squadra con gli umani in `mine`; `foes` = ruoli degli umani
    avversari: se i posti sono piu' dei giocatori (3v3) i bot coprono prima quelli,
    cosi' nessun giocatore resta senza avversario in corsia."""
    free = [r for r in BOT_ORDER if r in seats(team_size) and r not in mine]
    free.sort(key=lambda r: (r != "giungla", r not in foes))
    return free[:max(0, team_size - len(set(mine)))]
