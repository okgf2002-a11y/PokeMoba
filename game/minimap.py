"""Minimappa cliccabile in basso a destra.

Mostra terreno, strutture, tane, alleati e nemici VISIBILI, la nebbia di guerra
e il riquadro della camera. Disegnata a piena risoluzione (finestra). Clic
sinistro = sposta lì la camera; clic destro = ordina al Pokémon di andare lì.
"""
from __future__ import annotations

import numpy as np
import pygame

import config
from engine.entities import Core, Minion, Pokemon, Structure
from game import ward_fx
from engine.grid import (TILE_BUSH, TILE_JUNGLE_WALL, TILE_LANE, TILE_PUDDLE,
                         TILE_RIVER, TILE_WALL)

SIZE = 190
MARGIN = 12
_TILE_COL = {0: (52, 80, 56), TILE_LANE: (150, 134, 92), TILE_RIVER: (64, 110, 160),
             TILE_BUSH: (34, 70, 44), TILE_WALL: (40, 42, 48),
             TILE_JUNGLE_WALL: (52, 60, 50), TILE_PUDDLE: (70, 120, 150)}
_FOG_UNSEEN = (5, 6, 11, 240)     # tile mai visto
_FOG_SEEN = (8, 10, 16, 150)      # tile esplorato ma non visibile ora
DEN_COL = {"low": (240, 150, 60), "high": (180, 120, 230)}


class Minimap:
    def __init__(self, grid, map_data):
        self.grid = grid
        self.map = map_data
        w, h = grid.width, grid.height
        self.scale = SIZE / max(w, h)
        self.mw = int(w * self.scale)
        self.mh = int(h * self.scale)
        self.base = self._render_base()
        self._fog = None
        self.rect = pygame.Rect(0, 0, self.mw, self.mh)  # aggiornato al draw

    def _render_base(self):
        """Terreno a risoluzione di tile (numpy, tabella dei colori) scalato
        NEAREST: pochi ms, quindi si rifa' quando il meteo cambia la griglia."""
        self._base_ver = getattr(self.grid, "_ver", None)
        lut = np.empty((256, 3), np.uint8)
        lut[:] = _TILE_COL[0]
        for k, c in _TILE_COL.items():
            lut[k] = c
        idx = np.asarray(self.grid.tiles, np.int64).clip(0, 255)
        img = np.ascontiguousarray(lut[idx].transpose(1, 0, 2))       # (w, h, 3)
        small = pygame.surfarray.make_surface(img)
        return pygame.transform.scale(small, (self.mw, self.mh))

    def _sync_base(self) -> None:
        if getattr(self.grid, "_ver", None) != self._base_ver:
            self.base = self._render_base()

    def rebuild_fog(self, vision, team):
        """Ricostruisce l'overlay di nebbia (solo quando la visione cambia).

        Una immagine RGBA a risoluzione di TILE costruita con numpy dalle maschere
        della visione (visibile = trasparente, esplorato = velo leggero, mai visto =
        velo scuro) e poi scalata NEAREST alla dimensione della minimappa."""
        w, h = self.grid.width, self.grid.height
        img = np.empty((h, w, 4), dtype=np.uint8)
        img[:] = _FOG_UNSEEN
        exp = vision.explored.get(team)
        if exp is not None:
            img[exp.mask] = _FOG_SEEN
        vis = vision.visible_tiles.get(team)
        if vis is not None:
            img[vis.mask] = 0
        small = pygame.image.frombuffer(img.tobytes(), (w, h), "RGBA").convert_alpha()
        self._fog = pygame.transform.scale(small, (self.mw, self.mh))

    # --- conversioni ---------------------------------------------------------
    def _m(self, wx, wy):
        return (self.rect.x + int(wx * self.scale), self.rect.y + int(wy * self.scale))

    def contains(self, pos) -> bool:
        return self.rect.collidepoint(pos)

    def blocks_edge_scroll(self, pos) -> bool:
        """Mouse sopra la minimappa O nella cornice tra lei e l'angolo basso-destra
        della finestra: niente scorrimento della camera ai bordi. La cornice
        (MARGIN) e' piu' stretta della fascia di scorrimento, quindi dopo un clic
        sulla minimappa bastava uscirne di poco perche' la camera scivolasse
        da sola verso l'angolo in basso a destra."""
        surf = pygame.display.get_surface()
        if surf is None:
            return self.contains(pos)
        W, H = surf.get_size()
        r = self.rect
        return r.x <= pos[0] < W and r.y <= pos[1] < H

    def to_world_tile(self, pos):
        lx = (pos[0] - self.rect.x) / self.scale
        ly = (pos[1] - self.rect.y) / self.scale
        return lx, ly

    # --- disegno -------------------------------------------------------------
    def draw(self, surface, world, camera, vision, player_team, dens, player=None,
             now=1e18):
        W, H = surface.get_size()
        self.rect.topleft = (W - self.mw - MARGIN, H - self.mh - MARGIN)
        self._sync_base()
        surface.blit(self.base, self.rect)
        if self._fog is not None:
            surface.blit(self._fog, self.rect)
        explored = vision.explored.get(player_team, ()) if vision is not None else None

        # Tane (se esplorate).
        for name, (dx, dy) in (dens or {}).items():
            if explored is None or (int(dx), int(dy)) in explored:
                pygame.draw.circle(surface, DEN_COL.get(name, (220, 220, 220)),
                                   self._m(dx, dy), 3)
        # Strutture.
        for s in world.structures():
            if not s.alive:
                continue
            if explored is not None and (int(s.pos.x), int(s.pos.y)) not in explored:
                continue
            col = config.TEAM_COLORS.get(s.team, (200, 200, 200))
            r = 4 if isinstance(s, Core) else 2
            pygame.draw.rect(surface, col, pygame.Rect(self._m(s.pos.x, s.pos.y), (r, r)))
        # Spiriti di Spiritomb: li vede (e raccoglie) solo il proprietario.
        for sp in getattr(world, "spirits", ()):
            if sp.team == player_team and (player is None or sp.owner_id == player.id):
                x, y = self._m(sp.pos.x, sp.pos.y)
                pygame.draw.circle(surface, (40, 80, 20), (x, y), 3)
                pygame.draw.circle(surface, (170, 245, 60), (x, y), 2)
        # Unità: alleati sempre, nemici solo se visibili.
        for u in world.alive_units():
            if u.team != player_team:
                if vision is not None and not vision.is_enemy_visible(player_team, u.id):
                    continue
            elif ((player is None or u.id != player.id)
                  and getattr(u, "prim_solo_until", -1.0) > now):
                continue
            col = config.TEAM_COLORS.get(u.team, (220, 220, 220))
            r = 3 if isinstance(u, Pokemon) else 1
            pygame.draw.circle(surface, col, self._m(u.pos.x, u.pos.y), r)
        # Lumi: i propri sempre, quelli nemici solo se visti (o scoperti).
        for w in getattr(world, "wards", lambda: ())():
            if w.alive and (w.team == player_team or vision is None
                            or vision.is_enemy_visible(player_team, w.id)):
                x, y = self._m(w.pos.x, w.pos.y)
                r = 4 if w.kind == "control" else 3
                pts = ((x, y - r), (x + r, y), (x, y + r), (x - r, y))
                pygame.draw.polygon(surface, ward_fx.GLOW[w.kind], pts)
                pygame.draw.polygon(surface, config.TEAM_COLORS.get(w.team, (220, 220, 220)),
                                    pts, 1)
        # Giocatore evidenziato.
        if player is not None and player.alive:
            pygame.draw.circle(surface, (255, 255, 255), self._m(player.pos.x, player.pos.y), 3, 1)
        # Riquadro della camera.
        ts = config.TILE_SIZE
        vx = camera.x / ts
        vy = camera.y / ts
        vw = camera.view_w / ts
        vh = camera.view_h / ts
        cam_rect = pygame.Rect(self._m(vx, vy), (int(vw * self.scale), int(vh * self.scale)))
        pygame.draw.rect(surface, (235, 235, 235), cam_rect, 1)
        pygame.draw.rect(surface, (120, 120, 130), self.rect, 1)
