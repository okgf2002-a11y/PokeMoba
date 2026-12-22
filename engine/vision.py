"""Visione e nebbia di guerra (puro, riusabile dal server in Fase 5).

Per ogni squadra calcola:
  - i tile attualmente visibili (unione dei campi visivi di unità, strutture e
    lumi alleati vivi);
  - i tile già esplorati (memoria persistente: terreno noto ma non più visibile);
  - gli ID delle UNITÀ e dei LUMI nemici attualmente visibili.

Regole:
  - Raggio visivo per entità (campo `vision`): Pokémon 9, torri 12, minion 6,
    lumi 7 (engine/wards.py).
  - I MURI (di giungla e di bordo) coprono la vista: un tile si vede solo se il
    segmento dal centro del tile della fonte al suo centro non attraversa un muro.
    La regola è simmetrica (se A vede B, B vede A). I pilastri di Rocciotomba,
    creati dalle mosse, NON coprono la vista.
  - Cespugli (TILE_BUSH): un nemico dentro un cespuglio è invisibile ai nemici
    fuori, a meno che una fonte alleata non stia nello STESSO cespuglio, non sia
    vicina (ci "sbircia" dentro, senza muri in mezzo) o che il nemico sia AGITATO
    (passiva Quiete della linea Hatenna: lo agitano solo i nemici).
  - I lumi nemici invisibili si vedono solo se RIVELATI (Spettrosonda, Lume
    Rivelatore) o dentro un ping.
  - Le strutture non vengono nascoste (sono elementi fissi noti della mappa);
    la nebbia nasconde solo le unità e i lumi nemici.

Prestazioni: il calcolo viene rifatto SOLO quando una fonte di visione cambia
tile (o compare/sparisce); il disegno della nebbia è a parte, nel client.
I tile visibili ed esplorati sono MASCHERE numpy (righe = y, colonne = x). Ogni
(tile, raggio) ha il suo campo visivo calcolato una volta con un'unica
operazione numpy (raggi precalcolati) e poi tenuto in cache: i muri cambiano di
rado (Vento forte), e solo allora la cache si svuota.
"""
from __future__ import annotations

import numpy as np

from .entities import Pokemon, Structure, Unit, Ward
from .grid import TILE_BUSH, TILE_PILLAR

_SEEN = (Unit, Structure, Ward)   # chi da' visione (e, da nemico, puo' essere visto)
BUSH_REVEAL = 2.6   # tile: un alleato entro questa distanza rivela il nemico nel cespuglio
MAX_RADIUS = 24     # tile: margine della griglia dei muri (nessuna fonte vede oltre)
_FOV_CACHE_MAX = 20000

_DISCS: dict = {}
_RAYS: dict = {}


def _disc(r: int):
    """Disco di raggio r tile (dx*dx + dy*dy <= r*r), lato 2r+1, in cache."""
    d = _DISCS.get(r)
    if d is None:
        k = np.arange(-r, r + 1)
        d = _DISCS[r] = (k[None, :] ** 2 + k[:, None] ** 2) <= r * r
    return d


def _rays(r: int):
    """Raggi di un disco di raggio r: (indici nel quadrato 2r+1 dei bersagli,
    dx dei campioni, dy dei campioni, campioni validi). Per il bersaglio (dx, dy)
    i campioni sono a t = i/n lungo il segmento centro-centro (n = 2 * il lato
    lungo), arrotondati al tile con sola aritmetica intera: lo stesso segmento
    percorso al contrario tocca gli stessi tile (visione simmetrica). I tile di
    partenza e di arrivo non contano come ostacoli."""
    c = _RAYS.get(r)
    if c is None:
        d = _disc(r)
        ys, xs = np.nonzero(d)
        dx, dy = xs - r, ys - r
        n = np.maximum(1, 2 * np.maximum(np.abs(dx), np.abs(dy)))
        i = np.arange(2 * r + 1)[None, :]
        i = np.minimum(i, n[:, None])
        sx = (2 * i * dx[:, None] + n[:, None]) // (2 * n[:, None])
        sy = (2 * i * dy[:, None] + n[:, None]) // (2 * n[:, None])
        valid = ~(((sx == 0) & (sy == 0))
                  | ((sx == dx[:, None]) & (sy == dy[:, None])))
        c = _RAYS[r] = (ys * (2 * r + 1) + xs, sx, sy, valid)
    return c


class TileMask:
    """Maschera booleana di tile (mask[y, x]) che si interroga come un insieme di
    coppie (x, y): `(x, y) in m`, `len(m)` (tile accesi), `bool(m)`."""
    __slots__ = ("mask",)

    def __init__(self, mask):
        self.mask = mask

    def __contains__(self, xy) -> bool:
        x, y = xy
        h, w = self.mask.shape
        return 0 <= x < w and 0 <= y < h and bool(self.mask[y, x])

    def __len__(self) -> int:
        return int(np.count_nonzero(self.mask))

    def __bool__(self) -> bool:
        return bool(self.mask.any())


DESERT_SEE = 2.0   # Spirito del Deserto (engine/flygon.py): distanza a cui lo si vede

class VisionSystem:
    def __init__(self, grid):
        self.grid = grid
        self.visible_tiles: dict[int, TileMask] = {}
        self.explored: dict[int, TileMask] = {}
        self.visible_enemies: dict[int, set] = {}
        self.version: dict[int, int] = {}   # incrementa a ogni ricalcolo (per cache UI)
        # squadra -> ((versioni del terreno), fonti dell'ultimo calcolo, conteggi)
        self._counts: dict[int, tuple] = {}
        self._foe_sig: dict[int, tuple] = {}   # nemici (posizione e stato) idem
        # Zone che rivelano i nemici nascosti (ping di Ecolocalizzazione):
        # squadra -> lista di (x, y, raggio). Le imposta chi possiede la visione
        # (Match o scena online) prima di update().
        self.reveals: dict[int, list] = {}
        # Muri che coprono la vista, cespugli collegati e campi visivi in cache.
        self._grid_ver = None
        self._occ = None            # muri, con un bordo vuoto di MAX_RADIUS tile
        self._occ_ver = 0           # cambia solo se cambiano i MURI
        self._bush = None           # id del cespuglio per tile (0 = nessuno)
        self._fov_cache: dict = {}

    # --- terreno --------------------------------------------------------------
    def _sync_grid(self) -> None:
        ver = getattr(self.grid, "_ver", None)
        if ver == self._grid_ver and self._occ is not None:
            return
        self._grid_ver = ver
        h, w = self.grid.height, self.grid.width
        tiles = np.array(self.grid.tiles, dtype=np.int16).reshape(h, w)
        walls = self.grid._block_masks()[0] & (tiles != TILE_PILLAR)
        occ = np.pad(walls, MAX_RADIUS)
        if self._occ is None or not np.array_equal(occ, self._occ):
            self._occ = occ
            self._occ_ver += 1
            self._fov_cache.clear()
        self._bush = _label_patches(tiles == TILE_BUSH)

    def fov(self, cx: int, cy: int, r: int):
        """Campo visivo dal tile (cx, cy) con raggio r: maschera (2r+1)x(2r+1)
        centrata sulla fonte. In cache: NON modificarla."""
        self._sync_grid()
        return self._fov(cx, cy, r)

    def _fov(self, cx, cy, r):
        key = (cx, cy, r)
        m = self._fov_cache.get(key)
        if m is None:
            idx, sx, sy, valid = _rays(r)
            hit = self._occ[sy + (cy + MAX_RADIUS), sx + (cx + MAX_RADIUS)] & valid
            m = np.zeros((2 * r + 1) * (2 * r + 1), dtype=bool)
            m[idx] = ~hit.any(axis=1)
            m = m.reshape(2 * r + 1, 2 * r + 1)
            if len(self._fov_cache) >= _FOV_CACHE_MAX:
                self._fov_cache.clear()
            self._fov_cache[key] = m
        return m

    def line_clear(self, ax: float, ay: float, bx: float, by: float) -> bool:
        """True se tra i tile dei due punti non ci sono muri (qualunque distanza)."""
        self._sync_grid()
        x0, y0 = int(ax), int(ay)
        dx, dy = int(bx) - x0, int(by) - y0
        n = max(1, 2 * max(abs(dx), abs(dy)))
        occ = self._occ
        h, w = self.grid.height, self.grid.width
        for i in range(1, n):
            sx, sy = (2 * i * dx + n) // (2 * n), (2 * i * dy + n) // (2 * n)
            if (sx == 0 and sy == 0) or (sx == dx and sy == dy):
                continue
            x, y = x0 + sx, y0 + sy
            if 0 <= x < w and 0 <= y < h and occ[y + MAX_RADIUS, x + MAX_RADIUS]:
                return False
        return True

    def bush_id(self, x: float, y: float) -> int:
        """Id del cespuglio (macchia di tile collegati) sotto il punto; 0 = nessuno."""
        self._sync_grid()
        tx, ty = int(x), int(y)
        if not (0 <= tx < self.grid.width and 0 <= ty < self.grid.height):
            return 0
        return int(self._bush[ty, tx])

    # --- calcolo ----------------------------------------------------------------
    def update(self, world, team: int) -> bool:
        """Ricalcola la visione della squadra se qualcosa è cambiato.

        Due parti separate: i TILE visibili cambiano solo quando una fonte cambia
        tile (o compare/sparisce) o cambiano i muri; i NEMICI visibili anche
        quando un nemico si muove (davanti a un lume fermo). Ritorna True se ha
        ricalcolato qualcosa.
        """
        self._sync_grid()
        reveals = self.reveals.get(team) or ()
        sources, foes, key = [], [], []
        keys: dict = {}       # id fonte -> (tile x, tile y, raggio)
        veiled = self._veiled(world, team)
        for e in world.entities.values():
            if not isinstance(e, _SEEN) or not e.alive:
                continue
            pos = e.pos
            if e.team == team:
                r = e.vision
                if r > 0:
                    sources.append(e)
                    keys[e.id] = (int(pos.x), int(pos.y), min(MAX_RADIUS, int(r)))
                continue
            if isinstance(e, Structure):
                continue
            # Memento (invisibile), Quiete (agitato) e stato del lume cambiano
            # la visibilità anche senza muoversi di tile.
            is_ward = isinstance(e, Ward)
            foes.append((e, is_ward))
            key.append((e.id, int(pos.x), int(pos.y),
                        (e.hidden, e.revealed) if is_ward
                        else (getattr(e, "invisible", False), getattr(e, "agitated", False),
                              getattr(e, "desert_hide", None) is not None,
                              e.id not in veiled)))
        tiles_changed = self._update_tiles(team, keys)
        foe_sig = (tuple(key), tuple((round(x, 1), round(y, 1), r) for x, y, r in reveals)
                   if reveals else ())
        if not tiles_changed and foe_sig == self._foe_sig.get(team):
            return False
        self._foe_sig[team] = foe_sig
        self._update_enemies(team, sources, foes, reveals, veiled)
        return True

    @staticmethod
    def _veiled(world, team: int) -> frozenset:
        """Nemici in Bolla di Scena (linea Popplio) senza un Pokémon o una torre della
        squadra entro la loro distanza `prim_veil`: invisibili."""
        hid = [e for e in world.entities.values()
               if getattr(e, "prim_veil", 0.0) > 0.0 and e.team != team and e.alive]
        if not hid:
            return frozenset()
        eyes = [e for e in world.entities.values()
                if isinstance(e, (Pokemon, Structure)) and e.team == team and e.alive]
        return frozenset(u.id for u in hid
                         if not any(e.pos.dist(u.pos) <= u.prim_veil for e in eyes))

    def _update_tiles(self, team: int, keys: dict) -> bool:
        """Aggiorna i tile visibili: ogni tile conta quante fonti lo vedono, e si
        ritoccano solo le fonti che si sono mosse, sono comparse o sparite."""
        st = self._counts.get(team)
        if st is None or st[0] != (self._occ_ver, self._grid_ver):
            st = None
        elif st[1] == keys:
            return False
        w, h = self.grid.width, self.grid.height
        if st is None:      # prima volta, o terreno cambiato: si riparte da zero
            count, old = np.zeros((h, w), dtype=np.int16), {}
        else:
            count, old = st[2], st[1]
        for eid, k in old.items():
            if keys.get(eid) != k:
                self._stamp(count, k, -1)
        for eid, k in keys.items():
            if old.get(eid) != k:
                self._stamp(count, k, 1)
        self._counts[team] = ((self._occ_ver, self._grid_ver), keys, count)
        vm = count > 0
        # Un muro che confina con un tile visto si vede anche lui (solo estetica:
        # nei muri non cammina nessuno).
        vm |= self._occ[MAX_RADIUS:MAX_RADIUS + h, MAX_RADIUS:MAX_RADIUS + w] & _dilate(vm)
        self.visible_tiles[team] = TileMask(vm)
        exp = self.explored.get(team)
        if exp is None or exp.mask.shape != vm.shape:
            self.explored[team] = TileMask(vm.copy())
        else:
            exp.mask |= vm
        self.version[team] = self.version.get(team, 0) + 1
        return True

    def _stamp(self, count, key, sign: int) -> None:
        """Aggiunge (sign = 1) o toglie (-1) il campo visivo di una fonte."""
        cx, cy, r = key
        h, w = count.shape
        if not (0 <= cx < w and 0 <= cy < h):
            return
        x0, x1 = max(0, cx - r), min(w, cx + r + 1)
        y0, y1 = max(0, cy - r), min(h, cy + r + 1)
        d = self._fov(cx, cy, r)[y0 - (cy - r):y1 - (cy - r), x0 - (cx - r):x1 - (cx - r)]
        if sign > 0:
            count[y0:y1, x0:x1] += d
        else:
            count[y0:y1, x0:x1] -= d

    def _update_enemies(self, team: int, sources, foes, reveals, veiled=frozenset()) -> None:
        """Unità e lumi nemici visibili."""
        vm = self.visible_tiles[team].mask
        w, h = self.grid.width, self.grid.height
        enemies: set = set()
        bushes = None   # cespugli in cui sta una fonte alleata (calcolati solo se serve)
        for u, is_ward in foes:
            if any((u.pos.x - x) ** 2 + (u.pos.y - y) ** 2 <= r * r for x, y, r in reveals):
                enemies.add(u.id)   # ping: visibile anche in nebbia, cespuglio o invisibile
                continue
            if is_ward:
                if u.revealed:      # Spettrosonda / Lume Rivelatore
                    enemies.add(u.id)
                    continue
                if u.hidden:
                    continue
            tx, ty = int(u.pos.x), int(u.pos.y)
            if not (0 <= tx < w and 0 <= ty < h) or not vm[ty, tx]:
                continue
            if getattr(u, "invisible", False):   # Memento: invisibile ai nemici
                continue
            if u.id in veiled:                   # Bolla di Scena: troppo lontana per vederla
                continue
            if is_ward and u.kind == "bubble":   # bolla sospesa: si vede anche tra l'erba
                enemies.add(u.id)
                continue
            dh = getattr(u, "desert_hide", None)
            if dh is not None:
                # Spirito del Deserto (Flygon nella sua tempesta): lo vede solo un
                # Pokémon nemico dentro la tempesta ed entro 2 tile da lui.
                cx, cy, rr = dh
                if not any(isinstance(e, Pokemon)
                           and (e.pos.x - cx) ** 2 + (e.pos.y - cy) ** 2 <= rr * rr
                           and e.pos.dist(u.pos) <= DESERT_SEE for e in sources):
                    continue
            bush = int(self._bush[ty, tx])
            if bush and not getattr(u, "agitated", False):
                if bushes is None:
                    bushes = {self.bush_id(e.pos.x, e.pos.y) for e in sources}
                # Visibile solo con una fonte nello stesso cespuglio o vicina.
                if bush not in bushes and not any(
                        e.pos.dist(u.pos) <= BUSH_REVEAL
                        and self.line_clear(e.pos.x, e.pos.y, u.pos.x, u.pos.y)
                        for e in sources):
                    continue
            enemies.add(u.id)
        self.visible_enemies[team] = enemies

    # --- interrogazioni ------------------------------------------------------
    def is_tile_visible(self, team: int, x: int, y: int) -> bool:
        v = self.visible_tiles.get(team)
        return v is not None and (x, y) in v

    def is_tile_explored(self, team: int, x: int, y: int) -> bool:
        e = self.explored.get(team)
        return e is not None and (x, y) in e

    def is_enemy_visible(self, team: int, unit_id: int) -> bool:
        return unit_id in self.visible_enemies.get(team, ())


def _dilate(m):
    """Maschera allargata di un tile in tutte le direzioni (8 vicini)."""
    v = m.copy()
    v[1:] |= m[:-1]
    v[:-1] |= m[1:]
    out = v.copy()
    out[:, 1:] |= v[:, :-1]
    out[:, :-1] |= v[:, 1:]
    return out


def _label_patches(mask):
    """Numera le macchie di tile True collegati (8 vicini): 0 = fuori."""
    out = np.zeros(mask.shape, dtype=np.int32)
    todo = set(zip(*(a.tolist() for a in np.nonzero(mask))))
    n = 0
    while todo:
        n += 1
        stack = [todo.pop()]
        while stack:
            y, x = stack.pop()
            out[y, x] = n
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    q = (y + dy, x + dx)
                    if q in todo:
                        todo.remove(q)
                        stack.append(q)
    return out
