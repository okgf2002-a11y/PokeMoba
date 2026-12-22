"""Taglio dei fogli sprite PMD in fotogrammi, con cache.

Usa pygame. Carica, per ogni animazione descritta in AnimData.xml, il relativo
foglio *-Anim.png e lo taglia in una matrice [direzione][frame].

I frame restano a risoluzione nativa: vengono disegnati sulla surface low-res,
che poi viene scalata in blocco (pixel nitidi), quindi non serve scalarli qui.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pygame

from .animdata import AnimInfo, parse_anim_data

NUM_DIRECTIONS = 8
LEFT_DIRS = (5, 6, 7)   # UpLeft, Left, DownLeft (engine.vec.DIR_NAMES)


@dataclass
class LoadedAnim:
    frames: list[list[pygame.Surface]]  # frames[direction][frame_idx]
    durations: list[int]                # durata (in unità) di ogni frame
    hit_frame: int = -1                 # <HitFrame> di AnimData.xml (-1 = assente)
    # Animazione SOSTITUTIVA (manca nella cartella): effetto disegnato a runtime
    # dall'animatore sopra i fotogrammi presi in prestito (vedi _fill_missing):
    # "bob" (dondolio di chi levita), "hop" (rimbalzo a ogni passo), "squash"
    # (schiacciamento + lampo bianco), "hurt" (lampo rosso + scossa), "faint"
    # (sbiadisce e scende). "" = animazione vera.
    fx: str = ""

    @property
    def frame_count(self) -> int:
        return len(self.durations)


class AnimationSet:
    """Tutte le animazioni di un Pokémon, pronte per il rendering."""

    def __init__(self, anims: dict[str, LoadedAnim], key: str | None = None,
                 levitate: bool = False):
        self.anims = anims
        # Nome della cartella sprite (es. "0856"): chiave delle regolazioni
        # dell'editor delle animazioni (game/anim_tuning.py).
        self.key = key
        self.levitate = levitate   # segnato "levita" nel JSON del Pokémon

    def has(self, name: str) -> bool:
        return name in self.anims

    def get(self, name: str) -> LoadedAnim | None:
        return self.anims.get(name)


def _source_sheet_name(info: AnimInfo) -> str:
    # Se l'anim è un CopyOf, il foglio è quello della sorgente.
    base = info.copy_of if info.copy_of else info.name
    return f"{base}-Anim.png"


_ROOT = Path(__file__).resolve().parents[2]


# Sprite originali fuori misura rispetto al roster: rimpiccioliti al caricamento
# (nearest), cosi' partita, online e menu usano la stessa grandezza. Solo grafica:
# l'ingombro in gioco (radius) non cambia.
SPRITE_SHRINK = {"0977": 0.72}   # Dondozo: 66x57 px -> 47x41 (Archaludon e' 36x36)


# --- Animazioni sostitutive ------------------------------------------------------
# Se a uno sprite manca un'animazione che il gioco usa, il loader la sostituisce
# (senza errori) e lo scrive in console, una volta per cartella:
#   Walk                 -> Idle con dondolio (chi levita) o rimbalzo a ogni passo
#   Attack/Shoot/Charge  -> Rotate (una volta), altrimenti Idle schiacciata + lampo
#   Hurt                 -> Idle con lampo rosso e scossa orizzontale
#   Faint                -> Idle che sbiadisce e scende di 6 px in 0,6 s
# I fotogrammi sono gli stessi (nessuna Surface nuova): l'effetto lo applica
# l'animatore al disegno (game/sprites/animator.py, campo LoadedAnim.fx).
FALLBACK_LOG: list[str] = []      # messaggi gia' scritti (anche per i test)
FX_TIME = {"squash": 0.08, "hurt": 0.12, "faint": 0.6}   # s dell'effetto
_LEVITATING: set | None = None


def _norm_dir(path) -> str:
    """Percorso di una cartella sprite relativo al gioco, con le barre in avanti."""
    p = Path(path)
    if p.is_absolute():
        try:
            p = p.relative_to(_ROOT)
        except ValueError:
            pass
    return p.as_posix().strip("/").lower()


def levitating_dirs() -> set:
    """Cartelle sprite segnate "levita": true nei JSON del roster (in qualunque
    blocco con "sprite_dir": forma base, evoluzioni, forme temporanee). Letto
    una volta sola: e' solo grafica (Walk sostitutiva con dondolio)."""
    global _LEVITATING
    if _LEVITATING is None:
        import json
        found: set = set()

        def walk(node):
            if isinstance(node, dict):
                if node.get("levita") and node.get("sprite_dir"):
                    found.add(_norm_dir(node["sprite_dir"]))
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)
        for f in sorted((_ROOT / "data" / "pokemon").glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if data.get("levita") and data.get("sprite_dir"):
                found.add(_norm_dir(data["sprite_dir"]))
            walk(data)
        _LEVITATING = found
    return _LEVITATING


def _log_fallback(key: str, name: str, how: str) -> None:
    msg = f"[sprite] {key}: manca {name} -> {how}"
    if msg not in FALLBACK_LOG:
        FALLBACK_LOG.append(msg)
        print(msg)


def _fill_missing(loaded: dict, key: str, levitate: bool) -> None:
    """Aggiunge le animazioni sostitutive (vedi sopra) a quelle caricate."""
    idle = loaded.get("Idle") or loaded.get("Walk") or next(iter(loaded.values()))
    still = [[row[0]] for row in idle.frames if row]   # primo fotogramma per direzione
    if "Walk" not in loaded:
        loaded["Walk"] = LoadedAnim(frames=idle.frames, durations=list(idle.durations),
                                    fx="bob" if levitate else "hop")
        _log_fallback(key, "Walk", "Idle con dondolio" if levitate
                      else "Idle con rimbalzo a ogni passo")
    rot = loaded.get("Rotate")
    for name in ("Attack", "Shoot", "Charge"):
        if name in loaded:
            continue
        if rot is not None:
            loaded[name] = LoadedAnim(frames=rot.frames, durations=list(rot.durations),
                                      hit_frame=rot.hit_frame)
            _log_fallback(key, name, "Rotate (una volta)")
        else:
            loaded[name] = LoadedAnim(frames=still, durations=[8], fx="squash")
            _log_fallback(key, name, "Idle schiacciata con lampo bianco")
    if "Hurt" not in loaded:
        loaded["Hurt"] = LoadedAnim(frames=still, durations=[4], fx="hurt")
        _log_fallback(key, "Hurt", "Idle con lampo rosso e scossa")
    if "Faint" not in loaded:
        loaded["Faint"] = LoadedAnim(frames=still, durations=[18], fx="faint")
        _log_fallback(key, "Faint", "Idle che sbiadisce e scende")


def load_pokemon_animations(sprite_dir: str | Path,
                            levitate: bool | None = None) -> AnimationSet | None:
    """Carica le animazioni da una cartella sprite PMD.

    Ritorna None se la cartella o AnimData.xml non esistono: in tal caso il
    client userà il fallback a cerchio colorato. Le animazioni mancanti vengono
    sostituite (_fill_missing); `levitate` None = lo dice il JSON ("levita").
    """
    d = Path(sprite_dir)
    if not d.is_absolute():
        # Relativa alla cartella del gioco, non a quella di avvio: nell'exe
        # (PyInstaller) gli asset stanno nella cartella estratta, non accanto.
        d = _ROOT / d
    xml_path = d / "AnimData.xml"
    if not d.is_dir() or not xml_path.is_file():
        return None

    try:
        infos = parse_anim_data(xml_path)
    except Exception:
        return None

    loaded: dict[str, LoadedAnim] = {}
    sheet_cache: dict[str, pygame.Surface] = {}
    shrink = SPRITE_SHRINK.get(d.name, 1.0)

    for info in infos.values():
        if info.frame_width <= 0 or info.frame_height <= 0 or info.frame_count == 0:
            continue
        sheet_name = _source_sheet_name(info)
        sheet_path = d / sheet_name
        if not sheet_path.is_file():
            continue
        if sheet_name not in sheet_cache:
            try:
                sheet_cache[sheet_name] = pygame.image.load(str(sheet_path)).convert_alpha()
            except Exception:
                continue
        sheet = sheet_cache[sheet_name]
        frames = _cut_frames(sheet, info.frame_width, info.frame_height, info.frame_count)
        if shrink != 1.0:
            size = (round(info.frame_width * shrink), round(info.frame_height * shrink))
            frames = [[pygame.transform.scale(f, size) for f in row] for row in frames]
        if frames:
            loaded[info.name] = LoadedAnim(frames=frames, durations=list(info.durations),
                                         hit_frame=info.hit_frame)

    if not loaded:
        return None
    # Chiave = nome della cartella; per una sottocartella di forma (es. 0358/Mega)
    # anche la cartella del Pokémon, cosi' due forme "Mega" non si confondono.
    key = d.name
    if d.parent.name.isdigit() and not d.name[:1].isdigit() and not d.name.startswith("unown"):
        key = f"{d.parent.name}/{d.name}"
    if levitate is None:
        levitate = _norm_dir(d) in levitating_dirs()
    _fill_missing(loaded, key, levitate)
    return AnimationSet(loaded, key=key, levitate=levitate)


def _cut_frames(sheet: pygame.Surface, fw: int, fh: int, frame_count: int) -> list[list[pygame.Surface]]:
    """Taglia il foglio in [direzione][frame]. Le righe sono le 8 direzioni."""
    sheet_w, sheet_h = sheet.get_size()
    cols = max(1, sheet_w // fw)
    rows = max(1, sheet_h // fh)
    n_frames = min(frame_count, cols)
    n_dirs = min(NUM_DIRECTIONS, rows)

    out: list[list[pygame.Surface]] = []
    for row in range(n_dirs):
        row_frames: list[pygame.Surface] = []
        for col in range(n_frames):
            rect = pygame.Rect(col * fw, row * fh, fw, fh)
            frame = sheet.subsurface(rect).copy()
            row_frames.append(frame)
        out.append(row_frames)

    if len(out) == 1:
        # Una sola direzione: verso sinistra (Su-Sx, Sx, Giu'-Sx) la si ribalta.
        flipped = [pygame.transform.flip(f, True, False) for f in out[0]]
        return [flipped if d in LEFT_DIRS else out[0] for d in range(NUM_DIRECTIONS)]
    # Se il foglio ha meno di 8 righe, riusa l'ultima per le direzioni mancanti.
    while len(out) < NUM_DIRECTIONS and out:
        out.append(out[-1])
    return out


# Forme con lo sprite in una SOTTOCARTELLA (non assets/pokemon/<dex>): dex della
# forma -> cartella. Mega Chimecho (forma temporanea della R, engine/chimecho.py)
# ha un dex interno (CHIME_MEGA_DEX) perche' la Megaevoluzione non ha un id suo.
FORM_SPRITE_DIRS = {10358: "assets/pokemon/0358/Mega",
                    10303: "assets/pokemon/0303/Mega"}   # Mega Mawile (engine/mawile.py)
# Cartella della forma -> cartella dello sprite usato per la MORTE: Mega Chimecho
# sconfitto torna allo sprite di Chimecho e ne usa la Faint.
DEATH_BASE = {"0358/Mega": "assets/pokemon/0358", "0303/Mega": "assets/pokemon/0303"}


def sprite_dir_for_dex(dex: int) -> str:
    """Cartella sprite di un dex (forme in sottocartella comprese)."""
    return FORM_SPRITE_DIRS.get(int(dex), f"assets/pokemon/{int(dex):04d}")


# Leggendari neutrali della giungla: (cartella sprite, scala).
_WILD_LEGEND_SPRITES = {
    "rain": ("assets/pokemon/0382", 1.3),   # Kyogre
    "sun": ("assets/pokemon/0383", 1.25),    # Groudon
    "wind": ("assets/pokemon/0384", 1.0),  # Rayquaza (sprite molto alto)
}
_ARCEUS_SPRITE = ("assets/pokemon/0493", 1.3)
_REGI_SPRITE = ("assets/pokemon/0486", 1.5)        # custode della tana alta
TATSU_SPRITES = {"tatsugiri_arricciato": "assets/pokemon/0978",
                 "tatsugiri_afflosciato": "assets/pokemon/0978/Afflosciato",
                 "tatsugiri_teso": "assets/pokemon/0978/Teso"}
_REGI_ALLY_SPRITE = ("assets/pokemon/0486", 1.25)  # evocato con la Chiave Regi


def unown_dir(form: str) -> str:
    """Cartella dello sprite di un Unown (forma: high_den.UNOWN_FORMS)."""
    return f"assets/pokemon/0201/unown_{form}"


# Campi della giungla: ogni unita' ha la sua specie (Wild.species, engine/jungle.py
# CAMP_SPECIES) -> (cartella, scala). Tangela, ragni e Hoppip sono unita' vere,
# ognuna col suo sprite; un campo senza specie (mappa di prova) resta un cerchio.
_P = "assets/pokemon/"
_CAMP_SPRITES = {
    "slowbro": (_P + "0080", 1.0), "magmortar": (_P + "0467", 1.0),
    "carnivine": (_P + "0455", 1.0), "tangela": (_P + "0114", 0.85),
    "ariados": (_P + "0168", 1.0), "spinarak": (_P + "0167", 0.6),
    "hoppip": (_P + "0187", 1.0),
}


# Il cannone e' l'unita' d'assedio: stesso sprite, disegnato piu' grande
# (l'ingombro in gioco, Minion.radius, non cambia).
CANNON_SPRITE_MULT = 1.25


def minion_sprite_mult(unit) -> float:
    return CANNON_SPRITE_MULT if getattr(unit, "minion_type", "") == "cannon" else 1.0


def wild_sprite_group(unit):
    """Membri di sprite [(cartella, scala, dx, dy), ...] di un neutrale (leggendari,
    custodi e campi con sprite) o del Regigigas evocato; None per gli altri
    (cerchio colorato)."""
    kind = getattr(unit, "kind", "")
    if kind == "camp":
        spr = _CAMP_SPRITES.get(getattr(unit, "species", ""))
        return [(spr[0], spr[1], 0, 0)] if spr else None
    tatsu = TATSU_SPRITES.get(getattr(unit, "minion_type", ""))
    if tatsu is not None:            # Tatsugiri fuori dalla bocca di Dondozo
        d, sc = tatsu, 1.0
    elif getattr(unit, "minion_type", "") == "regigigas":
        d, sc = _REGI_ALLY_SPRITE
    elif kind == "arceus":
        d, sc = _ARCEUS_SPRITE
    elif kind == "regigigas":
        d, sc = _REGI_SPRITE
    elif kind == "unown":
        d, sc = unown_dir(unit.form or "a"), 1.25
    elif kind == "meteo" and getattr(unit, "weather", "") in _WILD_LEGEND_SPRITES:
        d, sc = _WILD_LEGEND_SPRITES[unit.weather]
    else:
        return None
    return [(d, sc, 0, 0)]


def make_wild_animator(unit, load):
    """Animator di un neutrale con sprite (`load` = cache cartella->AnimationSet),
    o None. Con piu' membri ritorna un GroupAnimator."""
    from .animator import GroupAnimator, SpriteAnimator
    group = wild_sprite_group(unit)
    if not group:
        return None
    sets = [load(d) for d, _, _, _ in group]
    if sets[0] is None:
        return None
    comps = [(SpriteAnimator(a, scale=g[1]), g[2], g[3])
             for a, g in zip(sets[1:], group[1:]) if a is not None]
    return GroupAnimator(sets[0], scale=group[0][1], companions=comps)
