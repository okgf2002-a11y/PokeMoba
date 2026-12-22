"""HUD di partita (piena risoluzione), uguale offline e online.

- BARRA IN BASSO: statistiche | ritratto + livello | passiva + mosse Q W E R
  (nome leggibile DENTRO ogni casella) con, sotto, la barra della VITA e quella
  dell'ESPERIENZA verso il livello successivo | oggetti + oro.
- STRISCIA IN ALTO: tempo, vita dei due nuclei, squadre (vivi / respawn),
  prossima ondata e meteo.
- AVVISI al centro (richiamo, abbattuto, vittoria) e messaggi temporanei.
- POPUP delle evoluzioni: layout_popups li mette in fila sopra la barra
  senza sovrapporsi (ognuno il piu' vicino possibile alla sua casella).

Le scene costruiscono PlayerView/SlotView/MatchView dai loro dati (Match locale
o stato di rete) e chiamano le funzioni di disegno: nessuna logica di gioco qui.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pygame

import config
from engine.high_den import unown_symbol
from engine.seals import AWAKENING_NAMES
from engine.stats import CUMULATIVE_XP, MAX_LEVEL

# --- palette ---------------------------------------------------------------------------
PANEL = (16, 19, 24)
PANEL_IN = (26, 30, 38)
TRIM = (150, 126, 68)          # cornice dorata
TRIM_HI = (226, 196, 116)
TEXT = (232, 232, 236)
DIM = (150, 152, 162)
GOLD = (246, 206, 92)
HP_HI, HP_LO = (98, 206, 92), (44, 128, 52)
HP_LOW = (226, 88, 70)
XP_HI, XP_LO = (154, 112, 236), (90, 60, 168)
BLUE, RED = (92, 160, 250), (240, 92, 84)

_FONTS: dict = {}


def font(size: int, bold: bool = False):
    key = (size, bold)
    f = _FONTS.get(key)
    if f is None:
        f = pygame.font.SysFont("consolas", size, bold=bold)
        _FONTS[key] = f
    return f


_TEXT_CACHE: dict = {}
_TEXT_CACHE_MAX = 2048


def _render(s, size, bold, col):
    """Immagine del testo, in cache: l'HUD ridisegna le stesse scritte ogni frame."""
    key = (s, size, bold, tuple(col))
    img = _TEXT_CACHE.get(key)
    if img is None:
        if len(_TEXT_CACHE) >= _TEXT_CACHE_MAX:
            _TEXT_CACHE.clear()
        img = _TEXT_CACHE[key] = font(size, bold).render(s, True, col)
    return img


def text(surface, s, pos, size=14, col=TEXT, bold=False, center=False, right=False,
         shadow=True):
    """Testo con ombra netta (1px basso-destra): leggibile anche sopra la mappa."""
    img = _render(s, size, bold, col)
    x, y = pos
    if center:
        x -= img.get_width() // 2
    elif right:
        x -= img.get_width()
    if shadow:
        surface.blit(_render(s, size, bold, (0, 0, 0)), (x + 1, y + 1))
    surface.blit(img, (x, y))
    return img.get_width()


_PANEL_CACHE: dict = {}


def panel(surface, rect, alpha=236, trim=TRIM, radius=6):
    """Pannello scuro semitrasparente con cornice dorata e filo chiaro interno."""
    key = (rect.size, alpha, radius)
    bg = _PANEL_CACHE.get(key)
    if bg is None:
        if len(_PANEL_CACHE) >= 256:
            _PANEL_CACHE.clear()
        bg = _PANEL_CACHE[key] = pygame.Surface(rect.size, pygame.SRCALPHA)
        pygame.draw.rect(bg, (*PANEL, alpha), bg.get_rect(), border_radius=radius)
    surface.blit(bg, rect.topleft)
    pygame.draw.rect(surface, (0, 0, 0), rect.inflate(2, 2), 1, border_radius=radius + 1)
    pygame.draw.rect(surface, trim, rect, 1, border_radius=radius)


def bar(surface, rect, frac, hi, lo, back=(22, 24, 30), ticks=0):
    """Barra a due toni (luce in alto) con contorno scuro e tacche opzionali."""
    frac = max(0.0, min(1.0, frac))
    pygame.draw.rect(surface, back, rect)
    w = int(rect.w * frac)
    if w > 0:
        pygame.draw.rect(surface, lo, (rect.x, rect.y, w, rect.h))
        pygame.draw.rect(surface, hi, (rect.x, rect.y, w, max(1, rect.h // 2)))
    if ticks > 1:
        for i in range(1, ticks):
            tx = rect.x + rect.w * i // ticks
            pygame.draw.line(surface, (0, 0, 0), (tx, rect.y), (tx, rect.y + rect.h // 2))
    pygame.draw.rect(surface, (0, 0, 0), rect, 1)


def xp_progress(level: int, xp_total: float):
    """(xp nel livello, xp richiesta) per il livello corrente; None al massimo."""
    if level >= MAX_LEVEL:
        return None
    lo, hi = CUMULATIVE_XP[level], CUMULATIVE_XP[level + 1]
    return max(0.0, xp_total - lo), hi - lo


# --- dati che le scene passano ---------------------------------------------------------
@dataclass
class SlotView:
    key: str
    name: str = ""               # vuoto = nessuna mossa
    mtype: str = ""              # tipo (colore della casella)
    locked: str = ""             # testo al posto del nome (es. "Liv. 8")
    rank: int = 0
    max_rank: int = 4
    cd_left: float = 0.0
    cd_frac: float = 0.0         # 1 = appena usata
    charges: tuple | None = None  # (pronte, massimo, avanzamento della prossima)
    can_rank: bool = False       # c'e' un punto da spendere qui
    evolvable: bool = False      # potenziamento da scegliere
    fuse: float = 0.0            # miccia sul bordo: parte rimasta (Megaevoluzione, 1 -> 0)
    now: float = 0.0             # tempo della partita (anima la miccia)


@dataclass
class SpellView:
    """Incantesimo dell'evocatore (per ora solo lo Smite, tasto D)."""
    key: str = "smite"           # azione di keybinds
    name: str = "Punizione"
    charges: int = 2
    max_charges: int = 2
    cd_left: float = 0.0         # secondi prima di poterlo usare (blocco o ricarica)
    cd_frac: float = 0.0         # 1 = appena usato
    regen_frac: float = 1.0      # avanzamento della prossima carica (1 = piene)


def smite_view(charges, ready_at, regen_at, now, max_charges=2, lock=15.0,
               recharge=90.0) -> SpellView:
    """SpellView dello Smite dai campi del Pokemon (stessi nomi offline e online)."""
    charges = int(charges)
    if charges > 0:
        left = max(0.0, ready_at - now)
        frac = left / lock if lock > 0 else 0.0
    else:
        left = max(0.0, regen_at - now, ready_at - now)
        frac = left / recharge if recharge > 0 else 0.0
    regen = 1.0 if regen_at < 0 or charges >= max_charges else         1.0 - max(0.0, regen_at - now) / recharge
    return SpellView(charges=charges, max_charges=max_charges, cd_left=left,
                     cd_frac=min(1.0, frac), regen_frac=max(0.0, min(1.0, regen)))


@dataclass
class PlayerView:
    name: str
    level: int
    xp: float                    # esperienza TOTALE
    hp: float
    max_hp: float
    portrait: object = None      # Surface o None
    gold: int = 0
    items: list = field(default_factory=list)
    stats: list = field(default_factory=list)   # [(etichetta, valore, segno)]
    alive: bool = True
    respawn_left: float = 0.0
    recall_left: float = 0.0
    recall_max: float = 0.0
    points: int = 0
    rank_hint: str = "clic sul + o Ctrl+tasto"
    team: int = 0
    spell: SpellView | None = None
    vision: object = None   # VisionView: strumento dello slot visione
    key_left: float = 0.0        # secondi per usare la Chiave Regi (0 = non ce l'ha)


@dataclass
class MatchView:
    time: float
    cores: tuple = ((0.0, 1.0), (0.0, 1.0))      # (hp, max) BLU, ROSSO
    teams: tuple = ((), ())                       # per squadra: [respawn_left o 0 se vivo]
    next_wave: float | None = None
    weather: str = ""
    winner: int | None = None
    player_team: int = 0
    seals: tuple = ((), ())                      # per squadra: meteo dei Sigilli, in ordine
    awakened: int = -1                           # squadra con l'Archeorisveglio (-1: nessuna)
    letters: tuple = ((), ())                    # per squadra: forme degli Unown sconfitti


@dataclass
class BarLayout:
    rect: pygame.Rect
    slot_rects: dict             # "Q" -> Rect della casella
    passive_at: tuple            # (x, y, h) dove disegnare la passiva


# --- misure della barra ----------------------------------------------------------------
SLOT = 52                        # altezza della casella della mossa (nome DENTRO)
SLOT_W = 72                      # larghezza
SLOT_GAP = 5
STATS_W = 100
PORT = 62
PASSIVE_W = 84                   # la piu larga (Armature) e bh + 30
ITEM = 27
ITEM_GAP = 3
SPELL = 38                       # casella dell'incantesimo (Smite), a destra degli oggetti
SPELL_W = SPELL + 14
BAR_H = 120


def bar_rect(W: int, H: int, right_limit: int | None = None,
             spell: bool = True) -> pygame.Rect:
    """`spell` = False (non jungler: niente Punizione) -> barra senza la casella."""
    skills_w = 4 * SLOT_W + 3 * SLOT_GAP
    w = (8 + STATS_W + 8 + PORT + 10 + PASSIVE_W + skills_w + 10 + 3 * ITEM + 2 * ITEM_GAP + 8
         + (SPELL_W if spell else 0))
    x = (W - w) // 2
    if right_limit is not None and x + w > right_limit - 8:
        x = max(4, right_limit - 8 - w)
    return pygame.Rect(x, H - BAR_H - 6, w, BAR_H)


def name_size(names, maxw: int) -> int:
    """Carattere UNICO per tutti i nomi della barra: il piu' grande (13..11) con
    cui ci stanno tutti su una riga; chi non ci sta comunque va a capo."""
    for size in (12, 11):
        f = font(size, True)
        if all(f.size(n)[0] <= maxw for n in names if n):
            return size
    return 11


def _wrap_name(name: str, maxw: int, size: int):
    """Una riga se ci sta, altrimenti due (sugli spazi, o col trattino)."""
    f = font(size, True)
    if f.size(name)[0] <= maxw:
        return [name]
    words = name.split()
    best = None
    for k in range(1, len(words)):
        a, b = " ".join(words[:k]), " ".join(words[k:])
        wmax = max(f.size(a)[0], f.size(b)[0])
        if best is None or wmax < best[0]:
            best = (wmax, [a, b])
    if best is not None:
        return best[1]
    # parola unica: trattino a fine sillaba, alla buona ("Nitro-carica",
    # "Gigas-sorbimento", "Accom-pagnatore"), il piu' vicino a meta'
    vow = set("aeiouàèéìòùAEIOU")
    mid = len(name) / 2

    def syll(k):
        a, b, c = name[k - 1], name[k], name[k + 1]
        if a in vow and b not in vow and c in vow:              # V | C V
            return True
        z = name[k - 2]
        if not (z in vow and a not in vow and b not in vow and c in vow):   # V C | C V
            return False
        # doppie si dividono (s|s, t|t); "s+cons", "gn" e "cons+r/l/h" no
        return a == b or (a != "s" and a + b != "gn" and b not in "hrl")

    cuts = [k for k in range(3, len(name) - 2) if syll(k)
            and f.size(name[:k] + "-")[0] <= maxw and f.size(name[k:])[0] <= maxw]
    cut = min(cuts, key=lambda k: abs(k - mid)) if cuts else max(3, (len(name) + 1) // 2)
    return [name[:cut] + "-", name[cut:]]


def draw_slot(surface, r: pygame.Rect, s: SlotView, type_color, nsize: int = 11) -> None:
    """Casella della mossa col NOME DENTRO (in basso), tasto in alto a sinistra,
    "+" del grado in alto a destra, ricarica/cariche in alto al centro."""
    has = bool(s.name) and not s.locked
    tc = type_color(s.mtype) if has and s.mtype else (90, 92, 104)
    # fondo: tinta del tipo scura, con luce in alto e striscia del tipo in basso
    base = tuple(int(c * 0.30 + 12) for c in tc)
    pygame.draw.rect(surface, base, r, border_radius=5)
    hi = tuple(min(255, int(c * 0.50 + 18)) for c in tc)
    pygame.draw.rect(surface, hi, (r.x + 2, r.y + 2, r.w - 4, r.h // 3), border_radius=4)
    if has:
        pygame.draw.rect(surface, tc, (r.x + 3, r.bottom - 4, r.w - 6, 2))
    cx = r.centerx
    if has and s.rank == 0:          # non ancora imparata: casella spenta
        ov = pygame.Surface(r.size, pygame.SRCALPHA)
        ov.fill((8, 10, 14, 150))
        surface.blit(ov, r.topleft)
    # ricarica: velo che sale dal basso + secondi in alto al centro
    if s.cd_left > 0 and has:
        hh = int(r.h * max(0.0, min(1.0, s.cd_frac)))
        if hh > 0:
            ov = pygame.Surface((r.w, hh), pygame.SRCALPHA)
            ov.fill((6, 8, 12, 170))
            surface.blit(ov, (r.x, r.bottom - hh))
        t = f"{s.cd_left:.0f}" if s.cd_left >= 1.0 else f"{s.cd_left:.1f}"
        text(surface, t, (cx, r.y + 1), 16, (255, 255, 255), bold=True, center=True)
    # cariche: pallino col numero in alto al centro
    if s.charges is not None and has and s.rank > 0:
        whole, mx, prog = s.charges
        if whole == 0:
            hh = int(r.h * (1.0 - prog))
            ov = pygame.Surface((r.w, hh), pygame.SRCALPHA)
            ov.fill((6, 8, 12, 170))
            surface.blit(ov, r.topleft)
        badge = (120, 220, 140) if whole > 0 else (160, 160, 170)
        by = r.y + 10
        pygame.draw.circle(surface, (12, 16, 20), (cx, by), 8)
        pygame.draw.circle(surface, badge, (cx, by), 8, 1)
        text(surface, str(whole), (cx, by - 7), 12, badge, bold=True, center=True, shadow=False)
        if 0 < whole < mx:
            pr = pygame.Rect(r.x + 4, r.bottom - 7, int((r.w - 8) * prog), 2)
            pygame.draw.rect(surface, (120, 200, 140), pr)
    # nome dentro la casella, in basso (una o due righe)
    _draw_slot_name(surface, r, s, nsize)
    # cornice: oro se c'e' da scegliere l'evoluzione, verde se si puo' salire di grado
    if s.evolvable:
        frame = TRIM_HI
    elif s.can_rank:
        frame = (120, 220, 120)
    else:
        frame = (0, 0, 0)
    pygame.draw.rect(surface, frame, r, 2 if frame != (0, 0, 0) else 1, border_radius=5)
    # tasto in alto a sinistra
    from . import keybinds   # tasto assegnato nelle Opzioni (predefinito = lettera dello slot)
    lab = keybinds.key_name(s.key) if s.key in keybinds.SLOTS else s.key
    lab = lab[:4]
    ksz = 12 if len(lab) == 1 else 10
    kr = pygame.Rect(r.x + 2, r.y + 2, max(15, font(ksz, True).size(lab)[0] + 6), 15)
    pygame.draw.rect(surface, (10, 12, 16), kr, border_radius=4)
    pygame.draw.rect(surface, TRIM, kr, 1, border_radius=4)
    text(surface, lab, (kr.centerx, kr.y + (1 if ksz == 12 else 2)), ksz, GOLD, bold=True,
         center=True, shadow=False)
    # "+" per salire di grado: in alto a destra
    if s.can_rank:
        pc = (r.right - 9, r.y + 9)
        pygame.draw.circle(surface, (16, 40, 18), pc, 7)
        pygame.draw.circle(surface, (120, 220, 120), pc, 7, 2)
        pygame.draw.line(surface, (170, 255, 170), (pc[0] - 3, pc[1]), (pc[0] + 3, pc[1]), 2)
        pygame.draw.line(surface, (170, 255, 170), (pc[0], pc[1] - 3), (pc[0], pc[1] + 3), 2)
    # tacche del grado sotto la casella
    if s.max_rank > 0:
        pw = (r.w - 4) // s.max_rank
        for k in range(s.max_rank):
            pr = pygame.Rect(r.x + 2 + k * pw, r.bottom + 2, pw - 2, 4)
            pygame.draw.rect(surface, (126, 214, 112) if k < s.rank else (52, 56, 66), pr)
            pygame.draw.rect(surface, (0, 0, 0), pr, 1)
    if s.fuse > 0.0:             # per ultima: la scintilla sta sopra le tacche
        from .chime_fx import draw_fuse
        draw_fuse(surface, r, s.fuse, s.now)


def _draw_slot_name(surface, r: pygame.Rect, s: SlotView, size: int) -> None:
    plus = False
    if s.locked:
        # lucchetto piccolo + testo
        cx, cy = r.centerx, r.y + 16
        pygame.draw.rect(surface, (120, 120, 130), (cx - 6, cy - 1, 12, 9), border_radius=2)
        pygame.draw.arc(surface, (120, 120, 130), (cx - 4, cy - 8, 8, 12), 0, 3.15, 2)
        lines, size, col = [s.locked], 11, DIM
    elif s.name:
        # "Mossa +" (variante potenziata): il "+" diventa un segno dorato a parte
        plus = s.name.endswith(" +")
        lines = _wrap_name(s.name[:-2] if plus else s.name, r.w - 6, size)
        col = (160, 162, 170) if (s.cd_left > 0 or s.rank == 0) else TEXT
    else:
        return
    lh = size + 1
    y = r.bottom - 6 - len(lines) * lh
    for k, ln in enumerate(lines):
        w = text(surface, ln, (r.centerx, y), size, col, bold=True, center=True)
        if plus and k == len(lines) - 1:
            text(surface, "+", (r.centerx + w // 2, y - 1), size, GOLD, bold=True)
        y += lh


# fulmine dello Smite, pixel art (13x18): o = contorno, d = ombra, y = corpo, w = luce
_BOLT = (
    "......oooooo.",
    ".....owwyyyo.",
    ".....owyyydo.",
    "....owyyydo..",
    "....owyyyo...",
    "...owyyydo...",
    "...owyyyoooo.",
    "..owyyyyyyyo.",
    "..owwwyyyydo.",
    "..oooooyyydo.",
    "......oyyyo..",
    ".....owyydo..",
    ".....owyyo...",
    "....owyydo...",
    "....owydo....",
    "...owydo.....",
    "...oydo......",
    "...ooo.......",
)
_BOLT_COLS = {"o": (40, 22, 6), "d": (214, 128, 24), "y": (255, 206, 60), "w": (255, 250, 214)}
_BOLT_CACHE: dict = {}


def bolt_icon(scale: int = 2, grey: bool = False):
    """Fulmine dello Smite in cache (scalato NEAREST, versione spenta in grigio)."""
    key = (scale, grey)
    img = _BOLT_CACHE.get(key)
    if img is None:
        h, w = len(_BOLT), len(_BOLT[0])
        base = pygame.Surface((w, h), pygame.SRCALPHA)
        for y, row in enumerate(_BOLT):
            for x, ch in enumerate(row):
                c = _BOLT_COLS.get(ch)
                if c is not None:
                    if grey and ch != "o":
                        g = (c[0] + c[1] + c[2]) // 3
                        c = (g * 3 // 4, g * 3 // 4, g * 3 // 4 + 8)
                    base.set_at((x, y), c)
        img = pygame.transform.scale(base, (w * scale, h * scale))
        _BOLT_CACHE[key] = img
    return img


def draw_spell(surface, r: pygame.Rect, sp: SpellView) -> None:
    """Casella dello Smite: fulmine, tasto, ricarica, pallini delle cariche."""
    ready = sp.cd_left <= 0 and sp.charges > 0
    pygame.draw.rect(surface, (52, 34, 14) if ready else (30, 28, 30), r, border_radius=5)
    pygame.draw.rect(surface, (92, 60, 22) if ready else (44, 42, 46),
                     (r.x + 2, r.y + 2, r.w - 4, r.h // 3), border_radius=4)
    img = bolt_icon(2, grey=not ready)
    surface.blit(img, (r.centerx - img.get_width() // 2 + 1, r.centery - img.get_height() // 2))
    if sp.cd_left > 0:
        hh = int(r.h * max(0.0, min(1.0, sp.cd_frac)))
        if hh > 0:
            ov = pygame.Surface((r.w, hh), pygame.SRCALPHA)
            ov.fill((6, 8, 12, 150))
            surface.blit(ov, (r.x, r.bottom - hh))
        t = f"{sp.cd_left:.0f}" if sp.cd_left >= 1.0 else f"{sp.cd_left:.1f}"
        text(surface, t, (r.centerx, r.centery - 8), 15, (255, 255, 255), bold=True, center=True)
    pygame.draw.rect(surface, TRIM_HI if ready else (0, 0, 0), r, 2 if ready else 1,
                     border_radius=5)
    from . import keybinds
    lab = keybinds.key_name(sp.key)[:4]
    ksz = 11 if len(lab) == 1 else 9
    kr = pygame.Rect(r.x - 3, r.y - 3, max(13, font(ksz, True).size(lab)[0] + 5), 13)
    pygame.draw.rect(surface, (10, 12, 16), kr, border_radius=3)
    pygame.draw.rect(surface, TRIM, kr, 1, border_radius=3)
    text(surface, lab, (kr.centerx, kr.y + 1), ksz, GOLD, bold=True, center=True, shadow=False)
    # cariche: pallini sotto (pieni = pronte), barretta della prossima che si ricarica
    n = max(1, sp.max_charges)
    for k in range(n):
        c = (r.centerx - (n - 1) * 6 + k * 12, r.bottom + 6)
        pygame.draw.circle(surface, (0, 0, 0), c, 4)
        pygame.draw.circle(surface, (255, 200, 70) if k < sp.charges else (58, 58, 66), c, 3)
    if sp.charges < sp.max_charges:
        pr = pygame.Rect(r.x + 3, r.bottom + 12, r.w - 6, 3)
        pygame.draw.rect(surface, (22, 24, 30), pr)
        pygame.draw.rect(surface, (230, 160, 50), (pr.x, pr.y, int(pr.w * sp.regen_frac), pr.h))
    text(surface, sp.name, (r.centerx, r.bottom + 17), 10, DIM, center=True, shadow=False)


def draw_vision_slot(surface, r: pygame.Rect, left: float) -> None:
    """Slot visione con la Chiave Regi: icona, tasto e tempo rimasto per usarla."""
    from . import keybinds
    from .den_fx import key_icon
    panel(surface, r.inflate(16, 16).move(0, 4), trim=GOLD)
    pygame.draw.rect(surface, (52, 40, 14), r, border_radius=5)
    img = key_icon(2)
    surface.blit(img, (r.centerx - img.get_width() // 2, r.centery - img.get_height() // 2))
    pygame.draw.rect(surface, TRIM_HI, r, 2, border_radius=5)
    lab = keybinds.key_name("vision")[:4]
    kr = pygame.Rect(r.x - 3, r.y - 3, max(13, font(11, True).size(lab)[0] + 5), 13)
    pygame.draw.rect(surface, (10, 12, 16), kr, border_radius=3)
    pygame.draw.rect(surface, TRIM, kr, 1, border_radius=3)
    text(surface, lab, (kr.centerx, kr.y + 1), 11, GOLD, bold=True, center=True, shadow=False)
    t = int(left)
    text(surface, f"{t // 60}:{t % 60:02d}", (r.centerx, r.bottom), 11,
         (255, 120, 100) if left < 30 else GOLD, bold=True, center=True)


@dataclass
class VisionView:
    """Strumento dello slot visione (engine/wards.py), uguale offline e online."""
    kind: str = "ward"           # "ward" | "sweeper"
    charges: int = 0             # Lume: cariche pronte
    max_charges: int = 2
    next_left: float = 0.0       # Lume: secondi alla prossima carica
    next_frac: float = 0.0       #   quanta parte della ricarica e' fatta
    cd_left: float = 0.0         # secondi prima di poterlo usare
    cd_frac: float = 0.0         #   quanta parte dell'attesa resta
    active_left: float = 0.0     # Spettrosonda in funzione


def vision_view(kind, charges, regen_at, ready_at, sweep_ready_at, sweep_until, level,
                now) -> VisionView:
    from engine import wards
    v = VisionView(kind=kind, charges=int(charges), max_charges=wards.WARD_CHARGES)
    if kind == wards.SPETTROSONDA:
        v.cd_left = max(0.0, sweep_ready_at - now)
        v.cd_frac = min(1.0, v.cd_left / wards.sweep_cooldown(level))
        v.active_left = max(0.0, sweep_until - now)
        return v
    if regen_at >= 0.0 and v.charges < v.max_charges:
        v.next_left = max(0.0, regen_at - now)
        v.next_frac = 1.0 - min(1.0, v.next_left / wards.ward_recharge(level))
    if v.charges <= 0:
        v.cd_left, v.cd_frac = v.next_left, 1.0 - v.next_frac
    else:
        v.cd_left = max(0.0, ready_at - now)
        v.cd_frac = min(1.0, v.cd_left / wards.WARD_LOCK)
    return v


def draw_trinket(surface, r: pygame.Rect, v: VisionView) -> None:
    """Slot visione con il Lume o la Spettrosonda: icona, tasto, attesa, cariche."""
    from . import keybinds, ward_fx
    from engine.wards import TRINKET_NAMES
    panel(surface, r.inflate(16, 16).move(0, 4))
    pygame.draw.rect(surface, PANEL_IN, r, border_radius=5)
    img = ward_fx.icon(v.kind, r.w - 4)
    surface.blit(img, (r.x + 2, r.y + 2))
    if v.cd_left > 0.0:
        h = max(1, int(r.h * v.cd_frac))
        veil = pygame.Surface((r.w, h), pygame.SRCALPHA)
        veil.fill((6, 8, 12, 180))
        surface.blit(veil, (r.x, r.bottom - h))
        t = f"{v.cd_left:.0f}" if v.cd_left >= 1.0 else f"{v.cd_left:.1f}"
        text(surface, t, (r.centerx, r.centery - 9), 15, (255, 255, 255), bold=True,
             center=True)
    if v.active_left > 0.0:
        pygame.draw.rect(surface, (255, 120, 100), r, 3, border_radius=5)
    else:
        usable = v.cd_left <= 0.0 and (v.kind != "ward" or v.charges > 0)
        pygame.draw.rect(surface, TRIM_HI if usable else (64, 68, 80), r, 2, border_radius=5)
    lab = keybinds.key_name("vision")[:4]
    kr = pygame.Rect(r.x - 3, r.y - 3, max(13, font(11, True).size(lab)[0] + 5), 13)
    pygame.draw.rect(surface, (10, 12, 16), kr, border_radius=3)
    pygame.draw.rect(surface, TRIM, kr, 1, border_radius=3)
    text(surface, lab, (kr.centerx, kr.y + 1), 11, GOLD, bold=True, center=True, shadow=False)
    if v.kind == "ward":        # cariche: pallini; barretta della prossima
        for k in range(v.max_charges):
            c = (r.centerx - (v.max_charges - 1) * 6 + k * 12, r.bottom + 6)
            pygame.draw.circle(surface, (0, 0, 0), c, 4)
            pygame.draw.circle(surface, (170, 245, 90) if k < v.charges else (58, 58, 66), c, 3)
        if v.charges < v.max_charges:
            pr = pygame.Rect(r.x + 3, r.bottom + 12, r.w - 6, 3)
            pygame.draw.rect(surface, (22, 24, 30), pr)
            pygame.draw.rect(surface, (110, 180, 70),
                             (pr.x, pr.y, int(pr.w * v.next_frac), pr.h))
    size = 10 if font(10, False).size(TRINKET_NAMES[v.kind])[0] <= r.w + 12 else 9
    text(surface, TRINKET_NAMES[v.kind], (r.centerx, r.bottom + 17), size, DIM, center=True,
         shadow=False)


def draw_bar(surface, pv: PlayerView, slots: list, type_color, item_icon=None,
             right_limit=None) -> BarLayout:
    """Barra in basso. `item_icon(iid, size)` -> Surface (icone del negozio)."""
    W, H = surface.get_size()
    R = bar_rect(W, H, right_limit, spell=pv.spell is not None)
    panel(surface, R)
    x = R.x + 8
    # --- statistiche --------------------------------------------------------------
    sr = pygame.Rect(x, R.y + 8, STATS_W, R.h - 16)
    pygame.draw.rect(surface, PANEL_IN, sr, border_radius=4)
    y = sr.y + 5
    for lab, val, mark in pv.stats:
        if not lab:      # riga senza etichetta (online: ruolo e tipi)
            text(surface, str(val), (sr.x + 5, y), 12, mark or TEXT, bold=True, shadow=False)
            y += 15
            continue
        text(surface, lab, (sr.x + 5, y), 12, DIM, shadow=False)
        col = (130, 230, 130) if mark == "+" else (240, 120, 110) if mark == "-" else TEXT
        text(surface, f"{val}{mark}", (sr.right - 5, y), 12, col, bold=True, right=True,
             shadow=False)
        y += 15
    # oro in fondo alle statistiche
    gy = sr.bottom - 18
    pygame.draw.line(surface, (52, 56, 66), (sr.x + 4, gy - 3), (sr.right - 4, gy - 3))
    pygame.draw.circle(surface, (150, 110, 30), (sr.x + 11, gy + 8), 6)
    pygame.draw.circle(surface, GOLD, (sr.x + 10, gy + 7), 5)
    pygame.draw.circle(surface, (255, 240, 170), (sr.x + 9, gy + 5), 1)
    text(surface, f"{pv.gold}", (sr.right - 5, gy), 14, GOLD, bold=True, right=True,
         shadow=False)
    x = sr.right + 8
    # --- ritratto + livello -------------------------------------------------------
    pr = pygame.Rect(x, R.y + 9, PORT, PORT)
    pygame.draw.rect(surface, (34, 40, 52), pr, border_radius=6)
    pygame.draw.rect(surface, (46, 54, 70), (pr.x + 3, pr.y + 3, pr.w - 6, pr.h // 2),
                     border_radius=5)
    if pv.portrait is not None:
        img = pv.portrait
        surface.blit(img, (pr.centerx - img.get_width() // 2,
                           pr.centery - img.get_height() // 2 + 2))
    if not pv.alive:
        ov = pygame.Surface(pr.size, pygame.SRCALPHA)
        ov.fill((10, 10, 14, 175))
        surface.blit(ov, pr.topleft)
        text(surface, f"{pv.respawn_left:.0f}", (pr.centerx, pr.centery - 12), 22,
             (255, 120, 100), bold=True, center=True)
    pygame.draw.rect(surface, TRIM_HI, pr, 2, border_radius=6)
    # livello: medaglione sul bordo basso del ritratto
    lc = (pr.centerx, pr.bottom)
    pygame.draw.circle(surface, (12, 14, 18), lc, 12)
    pygame.draw.circle(surface, TRIM_HI, lc, 12, 2)
    text(surface, str(pv.level), (lc[0], lc[1] - 8), 14, (255, 240, 200), bold=True,
         center=True, shadow=False)
    nm_size = 12 if font(12, True).size(pv.name)[0] <= PORT + 16 else 11
    text(surface, pv.name, (pr.centerx, pr.bottom + 14), nm_size, TEXT, bold=True, center=True)
    x = pr.right + 10
    # --- passiva + mosse ----------------------------------------------------------
    sy = R.y + 20
    passive_at = (x + 2, sy, SLOT)
    x += PASSIVE_W
    slot_rects = {}
    nsize = name_size([s.name.replace(" +", "+") for s in slots if not s.locked], SLOT_W - 6)
    for i, s in enumerate(slots):
        r = pygame.Rect(x + i * (SLOT_W + SLOT_GAP), sy, SLOT_W, SLOT)
        slot_rects[s.key] = r
        draw_slot(surface, r, s, type_color, nsize)
    skills_l = x - PASSIVE_W + 2
    skills_r = x + 4 * SLOT_W + 3 * SLOT_GAP
    # --- vita ed esperienza (sotto le mosse, larghe come passiva + mosse) ----------
    hb = pygame.Rect(skills_l, R.bottom - 28, skills_r - skills_l, 13)
    frac = pv.hp / max(1.0, pv.max_hp)
    hi, lo = (HP_HI, HP_LO) if frac > 0.3 else (HP_LOW, (150, 50, 40))
    bar(surface, hb, frac, hi, lo, ticks=max(1, int(pv.max_hp // 500)))
    text(surface, f"{int(pv.hp)} / {int(pv.max_hp)}", (hb.centerx, hb.y), 11,
         (255, 255, 255), bold=True, center=True)
    xb = pygame.Rect(skills_l, R.bottom - 14, skills_r - skills_l, 11)
    prog = xp_progress(pv.level, pv.xp)
    if prog is None:
        bar(surface, xb, 1.0, XP_HI, XP_LO)
        xp_txt = "ESPERIENZA - LIVELLO MASSIMO"
    else:
        have, need = prog
        bar(surface, xb, have / need, XP_HI, XP_LO)
        xp_txt = f"ESPERIENZA  {int(have)} / {int(need)}  ->  Lv.{pv.level + 1}"
    text(surface, xp_txt, (xb.centerx, xb.y - 1), 10, (236, 226, 255), bold=True, center=True)
    # --- oggetti ------------------------------------------------------------------
    ix = skills_r + 10
    iy = R.y + 10
    for k in range(6):
        cr = pygame.Rect(ix + (k % 3) * (ITEM + ITEM_GAP), iy + (k // 3) * (ITEM + ITEM_GAP),
                         ITEM, ITEM)
        pygame.draw.rect(surface, PANEL_IN, cr, border_radius=4)
        iid = pv.items[k] if k < len(pv.items) else None
        if iid and item_icon is not None:
            img = item_icon(iid, ITEM - 3)
            if img is not None:
                surface.blit(img, (cr.centerx - img.get_width() // 2,
                                   cr.centery - img.get_height() // 2))
        pygame.draw.rect(surface, (64, 68, 80), cr, 1, border_radius=4)
        text(surface, str(k + 1), (cr.x + 2, cr.bottom - 10), 9, DIM, shadow=False)
    icx = ix + (3 * ITEM + 2 * ITEM_GAP) // 2
    iy2 = iy + 2 * (ITEM + ITEM_GAP) + 4
    text(surface, "P: negozio", (icx, iy2), 11, DIM, center=True)
    text(surface, "B: richiamo", (icx, iy2 + 14), 11, DIM, center=True)
    # --- incantesimo (Smite) ------------------------------------------------------
    if pv.spell is not None:
        sx = ix + 3 * ITEM + 2 * ITEM_GAP + 10
        draw_spell(surface, pygame.Rect(sx + 2, R.y + 14, SPELL, SPELL), pv.spell)
    # Slot visione: a sinistra della barra (sopra ci sono i popup delle
    # evoluzioni). La Chiave Regi, finche' la si porta, prende il posto del lume.
    vr = pygame.Rect(max(10, R.x - SPELL - 16), R.y + 14, SPELL, SPELL)
    if pv.key_left > 0:
        draw_vision_slot(surface, vr, pv.key_left)
    elif pv.vision is not None:
        draw_trinket(surface, vr, pv.vision)
    # punti mossa da spendere: targhetta sopra la barra
    if pv.points > 0:
        msg = f"+{pv.points} punto mossa" if pv.points == 1 else f"+{pv.points} punti mossa"
        msg += f"  ({pv.rank_hint})"
        w = font(12, True).size(msg)[0] + 14
        tr = pygame.Rect(R.x, R.y - 22, w, 18)
        panel(surface, tr, trim=(120, 220, 120), radius=4)
        text(surface, msg, (tr.x + 7, tr.y + 2), 12, (150, 240, 150), bold=True, shadow=False)
    return BarLayout(R, slot_rects, passive_at)


def draw_top(surface, mv: MatchView, fps: float | None = None) -> None:
    """Striscia in alto: nuclei, tempo, squadre, ondata e meteo."""
    W, _ = surface.get_size()
    w = 470
    R = pygame.Rect(W // 2 - w // 2, 6, w, 46)
    panel(surface, R)
    t = int(mv.time)
    tr = pygame.Rect(R.centerx - 36, R.y + 4, 72, 24)
    text(surface, f"{t // 60:02d}:{t % 60:02d}", (tr.centerx, tr.y + 1), 20, (255, 244, 214),
         bold=True, center=True)
    for team in (0, 1):
        hp, mx = mv.cores[team]
        col = BLUE if team == 0 else RED
        dark = tuple(int(c * 0.55) for c in col)
        br = pygame.Rect(R.x + 12, R.y + 10, 140, 12) if team == 0 else \
            pygame.Rect(R.right - 152, R.y + 10, 140, 12)
        bar(surface, br, hp / max(1.0, mx), col, dark)
        lab = "BLU" if team == 0 else "ROSSO"
        if team == mv.player_team:
            lab += " (tu)"
        if team == 0:
            text(surface, lab, (br.x, br.bottom + 3), 12, col, bold=True)
        else:
            text(surface, lab, (br.right, br.bottom + 3), 12, col, bold=True, right=True)
        # pallini dei Pokémon: pieno = vivo, vuoto + secondi = in attesa di rinascere
        members = mv.teams[team]
        n = len(members)
        for k, left in enumerate(members):
            if team == 0:
                cx = br.right - 6 - (n - 1 - k) * 15
            else:
                cx = br.x + 6 + k * 15
            cy = br.bottom + 10
            if left <= 0:
                pygame.draw.circle(surface, col, (cx, cy), 5)
                pygame.draw.circle(surface, (0, 0, 0), (cx, cy), 5, 1)
            else:
                pygame.draw.circle(surface, (60, 60, 68), (cx, cy), 5)
                pygame.draw.circle(surface, dark, (cx, cy), 5, 1)
    sub = []
    if mv.next_wave is not None:
        sub.append(f"ondata {int(mv.next_wave)}s")
    if mv.weather:
        sub.append(mv.weather)
    if sub:
        text(surface, "  ".join(sub), (R.centerx, R.y + 28), 12, DIM, center=True)
    # tempi di rinascita dei caduti (sotto la striscia, per squadra)
    for team in (0, 1):
        dead = [x for x in mv.teams[team] if x > 0]
        if dead:
            col = BLUE if team == 0 else RED
            s = "rinasce " + ", ".join(f"{d:.0f}s" for d in sorted(dead))
            if team == 0:
                text(surface, s, (R.x + 6, R.bottom + 4), 12, col)
            else:
                text(surface, s, (R.right - 6, R.bottom + 4), 12, col, right=True)
    _draw_seals(surface, mv, R)
    _draw_letters(surface, mv, R)
    if fps is not None:
        text(surface, f"FPS {fps:.0f}", (W - 8, 6), 12, DIM, right=True)


# Sigilli dei leggendari meteo: colore e iniziale (Terra, Mare, Cielo).
SEAL_STYLE = {"sun": ((206, 108, 48), "T"), "rain": ((60, 122, 214), "M"),
              "wind": ((58, 166, 112), "C")}


def _draw_seals(surface, mv: MatchView, R: pygame.Rect) -> None:
    """Rombi dei Sigilli sotto la striscia, ai lati del centro; sotto, il nome
    dell'Archeorisveglio della squadra che l'ha ottenuto."""
    step, r = 19, 8
    for team in (0, 1):
        got = mv.seals[team]
        if not got:
            continue
        cy = R.bottom + 12
        side = -1 if team == 0 else 1
        for k in range(len(got)):
            # il primo Sigillo sta in fondo al lato esterno, l'ultimo verso il centro
            slot = len(got) - 1 - k if team == 0 else k
            cx = R.centerx + side * (18 + slot * step)
            col, letter = SEAL_STYLE.get(got[k], (DIM, "?"))
            pts = [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]
            pygame.draw.polygon(surface, col, pts)
            gold = mv.awakened == team
            pygame.draw.polygon(surface, GOLD if gold else (12, 12, 16), pts, 2)
            text(surface, letter, (cx + 1, cy - 7), 11, (255, 255, 255), bold=True,
                 center=True)
        if mv.awakened == team:
            name = AWAKENING_NAMES.get(got[-1], "")
            x = R.centerx + side * 10
            text(surface, name, (x, cy + r + 2), 12, GOLD, bold=True, right=team == 0)


def _draw_letters(surface, mv: MatchView, R: pygame.Rect) -> None:
    """Lettere degli Unown sotto la striscia, verso i lati esterni; bordo d'oro
    quando bastano per evocare il piccolo Unown sulle torri."""
    step = 13
    for team in (0, 1):
        got = mv.letters[team]
        col = GOLD if len(got) >= config.LETTERS_FOR_ALLY else (92, 98, 112)
        for k, form in enumerate(got):
            x = R.x + 4 + k * step if team == 0 else R.right - 4 - (len(got) - k) * step
            r = pygame.Rect(x, R.bottom + 22, step - 1, 15)
            pygame.draw.rect(surface, (16, 18, 24), r, border_radius=3)
            pygame.draw.rect(surface, col, r, 1, border_radius=3)
            text(surface, unown_symbol(form), (r.centerx, r.y + 1), 11, TEXT, bold=True,
                 center=True, shadow=False)


CENTER_Y = 96                    # sotto la striscia, i Sigilli e le Lettere


def draw_notices(surface, notices, now: float, y: int) -> None:
    """Avvisi di tane, Sigilli e Chiave: [(istante, testo, squadra)], i più recenti
    in alto, sotto un eventuale avviso al centro (`y`). Sfumano alla fine."""
    W, _ = surface.get_size()
    f = font(16, True)
    for t0, msg, team in sorted(notices, key=lambda n: -n[0])[:4]:
        left = config.NOTICE_TIME - (now - t0)
        if left <= 0.0:
            continue
        col = {0: BLUE, 1: RED}.get(team, GOLD)
        w, h = f.size(msg)[0] + 28, 26
        box = pygame.Surface((w, h), pygame.SRCALPHA)
        r = box.get_rect()
        panel(box, r, trim=col)
        text(box, msg, (r.centerx, 4), 16, col, bold=True, center=True)
        if left < 1.0:
            box.set_alpha(int(255 * left))
        surface.blit(box, (W // 2 - w // 2, y))
        y += h + 4


def draw_banner(surface, title, sub="", col=(255, 230, 120), frac=None, y=None) -> pygame.Rect:
    """Avviso al centro (richiamo, abbattuto, vittoria), con barra opzionale.
    Ritorna il suo rettangolo."""
    W, H = surface.get_size()
    f = font(22, True)
    w = max(f.size(title)[0], font(14).size(sub)[0]) + 48
    h = 40 + (18 if sub else 0) + (10 if frac is not None else 0)
    # sotto la striscia in alto: non copre mai barra, popup o il proprio Pokémon
    R = pygame.Rect(W // 2 - w // 2, y if y is not None else CENTER_Y, w, h)
    panel(surface, R, trim=col)
    text(surface, title, (R.centerx, R.y + 8), 22, col, bold=True, center=True)
    yy = R.y + 36
    if sub:
        text(surface, sub, (R.centerx, yy), 14, TEXT, center=True)
        yy += 18
    if frac is not None:
        bar(surface, pygame.Rect(R.x + 16, yy, R.w - 32, 6), frac, (150, 200, 255), (70, 110, 200))
    return R


def draw_messages(surface, lines, x=8, y=60) -> None:
    for ln in lines:
        text(surface, ln, (x, y), 14, TEXT)
        y += 18


def layout_popups(sizes, anchors, bottom: int, W: int, gap: int = 6) -> list:
    """Rettangoli per i popup (w, h) ognuno centrato sulla sua ancora x, in fila
    sopra `bottom` SENZA sovrapporsi: si spingono a destra quanto basta, poi si
    riportano dentro lo schermo; se la fila non ci sta si va a capo verso l'alto."""
    order = sorted(range(len(sizes)), key=lambda i: anchors[i])
    rows, cur, cur_w = [], [], 0
    for i in order:
        w = sizes[i][0]
        if cur and cur_w + gap + w > W - 8:
            rows.append(cur)
            cur, cur_w = [], 0
        cur.append(i)
        cur_w += (gap if cur_w else 0) + w
    if cur:
        rows.append(cur)
    out = [None] * len(sizes)
    y_bottom = bottom
    for row in rows:
        xs = []
        right = -10 ** 9
        for i in row:
            w = sizes[i][0]
            x = max(int(anchors[i] - w / 2), right + gap)
            xs.append(x)
            right = x + w
        # rientra a destra, poi a sinistra
        over = right - (W - 4)
        if over > 0:
            xs = [x - over for x in xs]
        if xs and xs[0] < 4:
            d = 4 - xs[0]
            xs = [x + d for x in xs]
        rh = max(sizes[i][1] for i in row)
        for i, x in zip(row, xs):
            w, h = sizes[i]
            out[i] = pygame.Rect(x, y_bottom - h, w, h)
        y_bottom -= rh + gap
    return out


# --- popup di scelta del potenziamento -------------------------------------------------
def choice_size(sl: str, moves: list) -> tuple:
    f = font(14, True)
    w = max([f.size(f"Evolvi {sl} - torna in BASE")[0]]
            + [f.size(f"{i + 1}. {mv.name}")[0] + 16 + font(11).size(mv.type)[0]
               for i, mv in enumerate(moves)])
    return w + 24, 32 + 24 * len(moves)


def draw_choice(surface, rect, title: str, moves: list, type_color, active: bool,
                title_col=GOLD) -> list:
    """Popup con le opzioni (nome + tipo). Ritorna i rettangoli delle righe se
    cliccabili (`active`), altrimenti []. La riga sotto il mouse si illumina."""
    panel(surface, rect, trim=TRIM_HI)
    text(surface, title, (rect.x + 10, rect.y + 6), 14, title_col, bold=True)
    mouse = pygame.mouse.get_pos()
    rows = []
    for i, mv in enumerate(moves):
        r = pygame.Rect(rect.x + 6, rect.y + 28 + i * 24, rect.w - 12, 22)
        if active:
            pygame.draw.rect(surface, (64, 70, 90) if r.collidepoint(mouse) else (38, 42, 54),
                             r, border_radius=4)
            rows.append(r)
        text(surface, f"{i + 1}. {mv.name}", (r.x + 6, r.y + 3), 14, TEXT, bold=True)
        tw = font(11).size(mv.type)[0]
        text(surface, mv.type, (r.right - 6 - tw, r.y + 5), 11, type_color(mv.type))
    return rows
