"""Partita in rete (client): rende dagli snapshot interpolati e invia input.

Non simula: lo stato autoritativo è sul server. Riusa renderer, minimappa,
animatori e la visione (per la nebbia) girandoli sul NetWorld ricostruito.
"""
from __future__ import annotations

from pathlib import Path

import pygame

import config
from engine import moves as moves_mod, paradox, skills
from engine.content import load_map, load_pokemon_def
from engine.entities import Pokemon, Structure, Unit
from engine.items import ItemCatalog
from engine.jungle import CODE_WEATHER, WEATHER_NAMES, apply_weather
from engine.vec import Vec2
from engine.vision import VisionSystem
from engine.evolution import FORM_SLOT
from net.protocol import CHOICE_SLOTS
from net.validation import allowed_map, valid_roster_index

from .. import chime_fx, dozo_fx, expl_fx, hud, mag_fx, maw_fx, pika_fx, scy_fx, volc_fx
from ..camera import Camera
from ..fx import type_color
from .. import keybinds, match_ui, target_pick
from ..ingame_menu import MatchMenuMixin
from ..input_controller import champs_only_held, needs_aim
from ..minimap import Minimap
from ..networld import NetWorld
from ..particles import ParticleSystem
from ..weather_fx import WeatherFx
from ..renderer import Renderer
from ..shop_ui import ShopUI
from ..team_comm import TeamComm
from ..sprites.animator import FallbackAnimator, SpriteAnimator
from ..sprites.spritesheet import (load_pokemon_animations, make_wild_animator,
                                  minion_sprite_mult, sprite_dir_for_dex)

ROOT = Path(__file__).resolve().parents[2]
ABILITY_KEYS = {pygame.K_q: 0, pygame.K_w: 1, pygame.K_e: 2, pygame.K_r: 3}
ITEM_KEYS = {k: i for i, k in enumerate((pygame.K_1, pygame.K_2, pygame.K_3,
                                         pygame.K_4, pygame.K_5, pygame.K_6))}



class NetMatchScene(MatchMenuMixin):
    _comm_first = False      # OnlineMatchScene passa gli eventi a TeamComm prima di ESC
    def __init__(self, app, client, start_info):
        self.app = app
        self.client = client
        self.next_scene = None
        self.your_id = start_info["your_entity_id"]
        self.team = 0
        self.pokemon_index = 0
        for p in start_info["players"]:
            if p["client_id"] == client.client_id:
                self.team = p["team"]
                self.pokemon_index = p["pokemon"]
        if not valid_roster_index(self.pokemon_index):
            raise ValueError(f"Pokémon non ammesso: {self.pokemon_index!r}")
        self.pdef = load_pokemon_def(str(ROOT / config.ROSTER[self.pokemon_index]))
        self.disp_moveset = moves_mod.build_moveset(self.pdef.moves)

        # Il percorso arriva dalla rete (host online o server LAN): solo mappe note.
        map_path = allowed_map(start_info.get("map", config.DEFAULT_MAP))
        if map_path is None:
            raise ValueError(f"mappa non ammessa: {start_info.get('map')!r}")
        self.map_data = load_map(str(ROOT / map_path))
        self.world = NetWorld(self.map_data.grid)
        self.vision = VisionSystem(self.map_data.grid)
        self.minimap = Minimap(self.map_data.grid, self.map_data)
        self._mm_version = -1

        mw = self.map_data.grid.width * config.TILE_SIZE
        mh = self.map_data.grid.height * config.TILE_SIZE
        self.camera = Camera(config.LOWRES_WIDTH, config.LOWRES_HEIGHT, mw, mh)
        self.renderer = Renderer()
        self.renderer.map.set_camps(self.map_data.camps)   # sentieri di terra verso le lane
        # Particelle d'atmosfera (lucciole/polline/foglie): cosmetiche, aggiornate
        # solo dentro la camera, al massimo ~60 a schermo. Stesse della partita
        # locale: la grafica della giungla e' identica anche online.
        self.particles = ParticleSystem()
        self.weather_fx = WeatherFx()      # atmosfera a schermo del meteo
        # Ping sulla mappa e chat rapida di squadra (relay dell'host; LAN: niente).
        self.comm = TeamComm(getattr(client, "send_team", None),
                             getattr(client, "name", None) or "Tu")
        self.animators = {}
        self._unit_dex = {}   # dex per unità (per ricreare lo sprite al cambio forma)
        self.camera_locked = True
        self.aiming_slot = None
        self.aim_start = 0             # ms: inizio della mira (pressione tenuta)
        self._sprite_cache = {}
        self.item_catalog = ItemCatalog.load(str(ROOT / "data/items.json"))
        self.shop = ShopUI()
        self.base = Vec2(*self.map_data.spawns[f"team{self.team}"]) + Vec2(0.5, 0.5)
        # Terreno giungla sincronizzato col meteo del server (stessa logica).
        g = self.map_data.grid
        self._base_tiles = [row[:] for row in g.tiles]
        self.renderer.map.set_terrain(self._base_tiles, self.map_data)
        self._applied_weather = None
        self._choice_rects = []   # righe cliccabili dei popup delle evoluzioni
        self._auto_buy_sent = False   # auto-acquisto mandato all'host (al primo HUD)
        client.on_snapshot = self._on_snapshot

    def _sync_terrain(self):
        h = self.world.hud
        if not h:
            return
        weather = CODE_WEATHER.get(h.get("weather", 0), "clear")
        if weather == self._applied_weather:
            return
        apply_weather(self.map_data.grid, self._base_tiles, weather,
                      puddles=self.map_data.puddles,
                      puddle_spots=self.map_data.puddle_spots,
                      wind_passages=self.map_data.wind_passages)
        self._applied_weather = weather
        self._mm_version = -1   # forza il ridisegno della nebbia sulla minimappa

    def _on_snapshot(self, snap, local_time):
        self.world.push(snap, local_time)

    # --- ciclo ---------------------------------------------------------------
    def handle_events(self, events):
        for ev in events:
            if self.match_menu is not None:      # opzioni aperte: input solo a loro
                self._menu_event(ev)
                continue
            if not self._comm_first and self.comm.handle_event(ev, self.camera, self.minimap):
                continue
            if ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE:
                self._escape()
            elif ev.type == pygame.KEYDOWN and ev.key == keybinds.key("shop"):
                self.shop.toggle()
            elif (self.shop.open and ev.type == pygame.MOUSEBUTTONDOWN
                  and self.shop.consumes(ev.pos)):
                action = self.shop.handle_event(ev)
                if action is not None:
                    kind, val = action
                    if kind == "buy":
                        self.client.send_buy(val)
                    elif kind == "trinket":
                        if hasattr(self.client, "send_trinket"):
                            self.client.send_trinket(val)
                    else:
                        self.client.send_sell(val)
            elif ev.type == pygame.KEYDOWN and ev.key == keybinds.key("camera"):
                self.camera_locked = not self.camera_locked
            elif ev.type == pygame.KEYDOWN and ev.key == keybinds.key("recall"):
                self.client.send_recall()
            elif ev.type == pygame.KEYDOWN and ev.key == keybinds.key("smite"):
                self.client.send_smite()
            elif ev.type == pygame.KEYDOWN and ev.key == keybinds.key("vision"):
                if hasattr(self.client, "send_vision"):    # la vecchia LAN non ce l'ha
                    self.client.send_vision(*self._tile(pygame.mouse.get_pos()))
            elif ev.type == pygame.KEYDOWN and ev.key in (pygame.K_1, pygame.K_2, pygame.K_3) \
                    and self._pending() and self._near_base() \
                    and (ev.key != pygame.K_3 or CHOICE_SLOTS[self._pending()[0]] == FORM_SLOT):
                slot = self._pending()[0]
                self.client.send_choose(slot, {pygame.K_1: 0, pygame.K_2: 1, pygame.K_3: 2}[ev.key])
            elif ev.type == pygame.KEYDOWN and ev.key in ITEM_KEYS:
                if hasattr(self.client, "send_use_item"):  # oggetto attivabile dello slot
                    self.client.send_use_item(ITEM_KEYS[ev.key],
                                              *self._tile(pygame.mouse.get_pos()))
            elif (self.minimap is not None and ev.type == pygame.MOUSEBUTTONDOWN
                  and self.minimap.contains(ev.pos)):
                self._minimap_click(ev)
            elif ev.type == pygame.KEYDOWN and keybinds.slot_for(ev.key):
                slot = "QWER".index(keybinds.slot_for(ev.key))
                if pygame.key.get_mods() & pygame.KMOD_CTRL:
                    self.client.send_rank(slot)
                elif self._slot_castable(slot):
                    self.aim_start = pygame.time.get_ticks()
                    if keybinds.smart_cast and not needs_aim(self._aim_move(slot)):
                        self._cast(slot, pygame.mouse.get_pos())   # lancio rapido
                    else:
                        self.aiming_slot = slot
            elif ev.type == pygame.KEYUP and keybinds.slot_for(ev.key):
                if self.aiming_slot == "QWER".index(keybinds.slot_for(ev.key)):
                    self._cast(self.aiming_slot, pygame.mouse.get_pos())
                    self.aiming_slot = None
            elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                if self.aiming_slot is not None:
                    self._cast(self.aiming_slot, ev.pos); self.aiming_slot = None
                elif not self._skillbar_click(ev.pos):
                    self._left_click(ev.pos)
            elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 3:
                if self.aiming_slot is not None:
                    self.aiming_slot = None
                else:
                    tx, ty = self._tile(ev.pos)
                    self.client.send_move(tx, ty)
            elif ev.type == pygame.KEYDOWN and ev.key == keybinds.key("stop"):
                self.client.send_stop()
            elif ((ev.type == pygame.MOUSEWHEEL
                   or (ev.type == pygame.KEYDOWN and ev.key == keybinds.key("score")))
                  and self.aiming_slot is not None
                  and mag_fx.has_polarity(self._aim_move(self.aiming_slot))):
                mag_fx.toggle_polarity()   # Bombagnete / Campo Elettrico: + <-> -

    # --- opzioni in partita (game/ingame_menu.py) ------------------------------
    def _send_auto_buy(self) -> None:
        self._auto_buy_sent = True
        send = getattr(self.client, "send_autobuy", None)   # la vecchia LAN non ce l'ha
        if send is not None:
            send(keybinds.auto_buy)

    def _cancel_aim(self) -> None:
        self.aiming_slot = None

    def _leave_match(self) -> None:
        """LAN: chiude la connessione (e il server, se ospitato qui), torna al menu."""
        self.client.close()
        if getattr(self.app, "server", None) is not None:
            self.app.server.stop()
            self.app.server = None
        from .menu_scene import MenuScene
        self.next_scene = MenuScene(self.app)

    def _aim_ready(self, me):
        """Mossa di cui si vede il mirino (tasto tenuto e mossa pronta), o None."""
        if self.aiming_slot is None or me is None or not self.world.hud:
            return None
        name = ["Q", "W", "E", "R"][self.aiming_slot]
        s = self.world.hud["slots"][name]
        mv = self._variant_move(self.disp_moveset.get(name), s["variant"])
        ready = mv is not None and s["rank"] > 0 and s["cd"] <= 0 and s["variant"] != -2
        return mv if ready else None

    def _attack_range_ring(self, me, aim):
        """(posizione, raggio) della gittata del proprio attacco base; None se
        spenta nelle opzioni, da morto, a partita finita o mentre si mira una
        mossa. Il raggio vero (oggetti, passive, forma) lo manda l'host nello
        stato visivo."""
        if (not keybinds.show_aa_range or me is None or aim is not None
                or self.world.winner is not None
                or me.id in getattr(self.world, "dead", ())):
            return None
        reach = self._me_vis().get("aa_range")
        if reach is None:      # LAN (niente stato visivo): portata base della forma
            reach = self.pdef.attack_range
            dex = getattr(me, "dex", None)
            for e in self.pdef.evolutions or ():
                if e.get("dex") is not None and int(e["dex"]) == dex:
                    reach = e.get("attack_range", reach)
            reach = paradox.form_data(dex).get("attack_range", reach)
            reach = float(reach) + me.radius
        return me.pos, reach

    def _skillbar_click(self, pos) -> bool:
        """Clic sui popup delle evoluzioni (sceglie) o su una casella (alza il grado),
        come offline. True se il clic e' stato usato dall'HUD."""
        for r, slot, idx in self._choice_rects:
            if r.collidepoint(pos):
                self.client.send_choose(slot, idx)
                return True
        bar = getattr(self, "_bar", None)
        if bar is not None:
            for sl, r in bar.slot_rects.items():
                if r.collidepoint(pos):
                    self.client.send_rank("QWER".index(sl))
                    return True
        return False

    def _tile(self, pos):
        wx, wy = self.camera.screen_window_to_world(*pos)
        return wx / config.TILE_SIZE, wy / config.TILE_SIZE

    def _aim_move(self, slot):
        """Variante attiva della mossa dello slot (indice 0-3), o None."""
        h = self.world.hud
        if not h:
            return None
        name = ["Q", "W", "E", "R"][slot]
        return self._variant_move(self.disp_moveset.get(name), h["slots"][name]["variant"])

    def _cast(self, slot, pos):
        tx, ty = self._tile(pos)
        hold = min(1.5, max(0.0, (pygame.time.get_ticks() - self.aim_start) / 1000.0))
        hold = mag_fx.cast_hold(self._aim_move(slot), hold)   # R a polarità: il segno
        self.client.send_cast(slot, tx, ty, hold=hold)

    def _left_click(self, pos):
        tx, ty = self._tile(pos)
        champs = champs_only_held()   # Maiusc: "solo Pokémon"
        wx, wy = self.camera.screen_window_to_world(*pos)
        tgt = target_pick.pick(self.world, self.team, wx, wy, champs)   # sullo sprite
        if tgt is not None:
            self.client.send_attack(tgt.id)
        else:
            self.client.send_attackmove(tx, ty, champs_only=champs)

    def _pick_enemy(self, tx, ty, champs_only=False):
        ts = config.TILE_SIZE
        return target_pick.pick(self.world, self.team, tx * ts, ty * ts, champs_only)

    def _minimap_click(self, ev):
        tx, ty = self.minimap.to_world_tile(ev.pos)
        if ev.button == 3:
            self.client.send_move(tx, ty)
        elif ev.button == 1:
            self.camera_locked = False
            self.camera.center_on(tx * config.TILE_SIZE, ty * config.TILE_SIZE)

    def _load(self, sprite_dir):
        if sprite_dir not in self._sprite_cache:
            self._sprite_cache[sprite_dir] = load_pokemon_animations(sprite_dir)
        return self._sprite_cache[sprite_dir]

    def _net_animator(self, u):
        from engine.entities import Minion, Pokemon
        if isinstance(u, Pokemon):
            aset = self._load(sprite_dir_for_dex(u.dex))
            if aset is not None:
                return SpriteAnimator(aset)
        if isinstance(u, Minion):
            aset = self._load(f"assets/minions/{u.team}_{u.minion_type}")
            if aset is not None:
                wf = aset.get("Walk") or aset.get("Idle")
                fh = wf.frames[0][0].get_height() if (wf and wf.frames and wf.frames[0]) else 48
                return SpriteAnimator(aset, scale=max(16, int(u.radius * config.TILE_SIZE * 4.5
                                                        * minion_sprite_mult(u))) / max(1, fh))
        wild = make_wild_animator(u, self._load)
        if wild is not None:
            return wild
        return FallbackAnimator(getattr(u, "color", (200, 200, 200)),
                                int(u.radius * config.TILE_SIZE))

    def _near_base(self):
        me = self.world.get(self.your_id)
        return me is not None and me.pos.dist(self.base) <= config.SHOP_RANGE

    def _pika_view(self):
        """Linea Pichu: oggetto minimo per pika_fx.style_rows (moveset mostrato,
        evoluzioni del JSON), oppure None per le altre linee."""
        if self.pdef.passive not in pika_fx.PIKA_PASSIVES:
            return None
        from types import SimpleNamespace
        return SimpleNamespace(moveset=self.disp_moveset, evolutions=self.pdef.evolutions,
                               passive_id="guanceelettriche")

    def _pending(self):
        h = self.world.hud
        if not h:
            return []
        bits = h["pending"]
        return [i for i in range(len(CHOICE_SLOTS)) if bits & (1 << i)]

    def _slot_castable(self, slot):
        h = self.world.hud
        if not h:
            return False
        s = h["slots"][["Q", "W", "E", "R"][slot]]
        return s["variant"] >= 0 and s["rank"] > 0

    def fixed_update(self):
        pass  # niente simulazione lato client

    def update(self, dt):
        import time
        self.client.poll()
        now = time.monotonic()
        if self.world.winner is not None:
            self.match_menu = None      # fine partita: resta la schermata finale
        if not self._auto_buy_sent and self.world.hud is not None:
            self._send_auto_buy()       # partita partita: l'host sa l'auto-acquisto scelto
        self.comm.update(now)
        msgs = getattr(self.client, "team_msgs", None)
        while msgs:
            self.comm.receive(msgs.popleft())
        send_surr = getattr(self.client, "send_surrender", None)
        if send_surr is not None:
            self.comm.on_surrender = send_surr
            names = getattr(self, "_names", {})
            self.comm.set_vote((getattr(self.client, "visual", None) or {}).get("surrender"),
                               self.world.match_time, self.your_id,
                               lambda i: names.get(i, "?"))
        self.world.interpolate(now)
        self._sync_terrain()
        me = self.world.get(self.your_id)
        if me is not None:
            in_menu = self.match_menu is not None
            self.camera.update(dt, self.camera_locked, me.pos.x * config.TILE_SIZE,
                               me.pos.y * config.TILE_SIZE, pygame.mouse.get_pos(),
                               pygame.key.get_pressed()[pygame.K_SPACE] and not in_menu,
                               edge_ok=not in_menu and not (self.minimap is not None
                                            and self.minimap.blocks_edge_scroll(pygame.mouse.get_pos())))
        for u in self.world.units():
            from engine.entities import Pokemon
            # Ricrea l'animatore se il dex cambia (es. forma Shedinja: 291 -> 292).
            if (u.id in self.animators and isinstance(u, Pokemon)
                    and self._unit_dex.get(u.id) != u.dex):
                self.animators.pop(u.id, None)
            if u.id not in self.animators:
                self.animators[u.id] = self._net_animator(u)
                if isinstance(u, Pokemon):
                    self._unit_dex[u.id] = u.dex
            anim = self.animators[u.id]
            anim.pose = ("Sleep" if getattr(u, "sleep_until", -1.0) > self.world.match_time
                         else None)   # addormentato (sonno, Riposo)
            anim.update(dt, u.moving, u.facing)
        # Particelle d'atmosfera: aggiornate solo nel rettangolo visibile.
        self.particles.update(dt, self.camera, self.map_data.grid)
        # Ping di Ecolocalizzazione (Noibat): l'host li manda nello stato visivo;
        # i nemici che rivelano arrivano nello snapshot, qui non vanno rinascosti.
        fxs = getattr(self.world, "fxs", None)
        self.vision.reveals[self.team] = [
            (pg["c"].x, pg["c"].y, pg["radius"]) for pg in getattr(fxs, "sonar_pings", ())
            if pg.get("team") == self.team and pg.get("end", 0.0) > self.world.match_time]
        # Profumino (Teddiursa): i nemici nella nuvola restano visibili.
        self.vision.reveals[self.team] += [
            (z["c"].x, z["c"].y, z["radius"]) for z in getattr(fxs, "honey_zones", ())
            if z.get("team") == self.team and z.get("end", 0.0) > self.world.match_time]
        # Darkest Lariat (Incineroar): si rivela, visibile anche nella nebbia.
        self.vision.reveals[self.team] += [
            (u.pos.x, u.pos.y, max(0.3, u.radius)) for u in self.world.pokemons()
            if u.team != self.team and u.alive and getattr(u, "incin_revealed", False)]
        self.vision.update(self.world, self.team)
        v = self.vision.version.get(self.team, 0)
        if v != self._mm_version:
            self._mm_version = v
            self.minimap.rebuild_fog(self.vision, self.team)

    def draw(self, surface):
        me = self.world.get(self.your_id)
        aim = self._aim_ready(me)
        fx = getattr(self, "fx", None)   # barretta del ciclo d'attacco (game/aa_feel)
        self.renderer.aa_meter = fx.rhythm.meter() if fx is not None and me is not None else None
        self.renderer.draw(surface, self.world, self.camera, self.animators,
                           selected_path=self._my_path(me),
                           selected_id=me.id if me else None,
                           dens=self.map_data.dens or None,
                           respawning=getattr(self.world, "respawning", None) or None,
                           vision=self.vision, player_team=self.team,
                           now=self.world.match_time,
                           attack_range=self._attack_range_ring(me, aim))
        # Gittata delle torri nemiche: cerchio di pericolo quando ti avvicini.
        self.renderer.draw_tower_ranges(surface, self.camera, self.world, self.team,
                                        now=self.world.match_time,
                                        player_pos=me.pos if me else None, near=6.0)
        self._draw_world_extras(surface)
        # Particelle d'atmosfera della giungla (sopra mappa e unita, sotto la UI).
        self.particles.draw(surface, self.camera)
        self.weather_fx.draw(surface, self.camera, self._applied_weather or "clear")
        self._draw_after_particles(surface)
        self.comm.draw_world(surface, self.camera)
        if aim is not None:            # niente mirino se in cooldown o non pronta
            mx, my = pygame.mouse.get_pos()
            wx, wy = self.camera.screen_window_to_world(mx, my)
            hold = (pygame.time.get_ticks() - self.aim_start) / 1000.0
            self.renderer.draw_aim(surface, self.camera, me.pos,
                                   (wx / config.TILE_SIZE, wy / config.TILE_SIZE), aim,
                                   hold=hold, rain=getattr(me, "arch_rain", False),
                                   ammo=getattr(me, "ammo", "Water"),
                                   queue=getattr(me, "deli_queue", None),
                                   storm=getattr(me, "abo_radius", 0.0),
                                   body=me.radius, mega=getattr(me, "chime_armed", False),
                                   maw=maw_fx.aim_state(me, self.world.match_time))

    def _my_path(self, me):
        """Percorso di movimento del proprio Pokémon (la scena online lo ha)."""
        return None

    def _draw_world_extras(self, surface):
        """Effetti che durano, sopra mappa e unità (la scena online li ha)."""

    def _draw_after_particles(self, surface):
        """Morti che sfumano e proiettili in volo (la scena online li ha)."""

    def _me_vis(self) -> dict:
        """Ricariche e passive del proprio Pokémon (stato visivo online; LAN: vuoto)."""
        return getattr(self.world, "me_vis", None) or {}

    @staticmethod
    def _variant_move(ms, variant):
        if ms is None or variant < 0:
            return None
        if variant == 0:
            return ms.base
        if 1 <= variant <= len(ms.upgrades):
            return ms.upgrades[variant - 1]
        return ms.base

    def hud_lines(self):
        # L'HUD vero e' in draw_fullres (game/hud.py); qui solo messaggi temporanei.
        return []

    HELP = "ONLINE  Dx muovi  Sx attacca  Q/W/E/R mosse  clic o Ctrl+tasto grado  ESC opzioni"

    # --- HUD a piena risoluzione (game/hud.py, uguale alla partita locale) -------------
    def _my_form(self, me):
        """(nome, sprite_dir) della forma attuale, dal dex dell'entità."""
        dex = getattr(me, "dex", None) if me is not None else None
        for e in self.pdef.evolutions or ():
            if e.get("dex") is not None and int(e["dex"]) == dex:
                return e.get("name") or self.pdef.name, e.get("sprite_dir") or self.pdef.sprite_dir
        fd = paradox.form_data(dex)   # Ferrosacco, Slither Wing, Iron Moth
        if fd:
            return fd["name"], fd["sprite_dir"]
        if dex == 10358:   # Chimecho nella forma Mega Chimecho (Megaevoluzione)
            return "Mega Chimecho", sprite_dir_for_dex(dex)
        if dex == maw_fx.MEGA_DEX:
            return "Mega Mawile", sprite_dir_for_dex(dex)
        return self.pdef.name, self.pdef.sprite_dir

    def _player_view(self, h, me) -> hud.PlayerView:
        name, sd = self._my_form(me)
        port = getattr(self, "_portrait", None)
        dead = me is None or me.id in getattr(self.world, "dead", ())
        return hud.PlayerView(
            name=name, level=h["level"], xp=h["xp"],
            hp=me.hp if me is not None else 0.0,
            max_hp=me.max_hp if me is not None else 1.0,
            portrait=port(sd, hud.PORT - 14) if (port and sd) else None,
            gold=int(h.get("gold", 0)), items=list(h.get("items", [])),
            stats=self._info_rows(h, me), alive=not dead, points=h["points"],
            rank_hint="Ctrl+Q/W/E/R", team=self.team, spell=self._spell_view(),
            vision=self._vision_view(h["level"]),
            key_left=max(0.0, self._me_vis().get("regi_key_until", -1.0)
                         - getattr(self.world, "match_time", 0.0)))

    def _vision_view(self, level):
        """Slot visione dal "me" dello stato visivo (LAN: niente casella)."""
        mv = self._me_vis()
        if "trinket" not in mv:
            return None
        return hud.vision_view(mv["trinket"], mv.get("ward_charges", 0),
                               mv.get("ward_regen_at", -1.0), mv.get("ward_ready_at", 0.0),
                               mv.get("sweep_ready_at", 0.0), mv.get("sweep_until", -1.0),
                               level, getattr(self.world, "match_time", 0.0))

    def _spell_view(self):
        """Smite dal "me" dello stato visivo (LAN senza stato visivo o non jungler:
        niente casella)."""
        mv = self._me_vis()
        if "smite_charges" not in mv or not mv.get("is_jungler", False):
            return None
        return hud.smite_view(mv["smite_charges"], mv.get("smite_ready_at", -1.0),
                              mv.get("smite_regen_at", -1.0),
                              getattr(self.world, "match_time", 0.0))

    def _info_rows(self, h, me) -> list:
        """Statistiche dallo stato visivo ("me" -> "stats", come offline); senza
        (LAN) ruolo, tipi e oggetti (righe senza etichetta: ("", testo, colore))."""
        st = self._me_vis().get("stats")
        if st and len(st) >= 7:
            atk, df, sdf, spa, abil, atkm, difm = st[:7]
            return [("Attacco", int(atk), atkm), ("Difesa", int(df), difm),
                    ("Dif. Sp.", int(sdf), ""), ("Att. Sp.", int(spa), ""),
                    ("Abilità", f"x{float(abil):.2f}", "")]
        role, types = self.pdef.role, self.pdef.types
        dex = getattr(me, "dex", None)
        types = paradox.form_data(dex).get("types", types)
        for e in self.pdef.evolutions or ():   # ruolo e tipi della forma attuale
            if e.get("dex") is not None and int(e["dex"]) == dex:
                role, types = e.get("role") or role, e.get("types") or types
        rows = [("", (role or "").capitalize(), hud.TRIM_HI)]
        rows += [("", t, type_color(t)) for t in types[:2]]
        rows.append(("Oggetti", f"{len(h.get('items', []))}/6", ""))
        return rows

    def _sync_moveset(self):
        """Mosse della forma attuale (dal dex), come engine/evolution.py: senza,
        le forme con mosse proprie (es. la R di Eevee o Charcadet) restano
        "bloccate" nell'HUD online anche dopo lo sblocco."""
        dex = getattr(self.world.get(self.your_id), "dex", None)
        # Forme paradosso: le loro mosse finché durano, poi quelle di prima.
        fd = paradox.form_data(dex)
        if fd:
            if getattr(self, "_paradox_dex", None) != dex:
                self._paradox_dex = dex
                new = moves_mod.build_moveset({s: {"base": d} for s, d in fd["moves"].items()})
                self._paradox_kept = {s: self.disp_moveset.get(s) for s in new}
                self.disp_moveset.update(new)
            return
        if getattr(self, "_paradox_dex", None) is not None and dex is not None:
            self._paradox_dex = None
            self.disp_moveset.update({s: ms for s, ms in self._paradox_kept.items() if ms})
        for e in self.pdef.evolutions or ():
            if e.get("moves") and e.get("dex") is not None and int(e["dex"]) == dex:
                if dex != getattr(self, "_moves_dex", None):
                    self._moves_dex = dex
                    self.disp_moveset.update(moves_mod.build_moveset(e["moves"]))
                return

    def _slot_views(self, h) -> list:
        self._sync_moveset()
        pend = {CHOICE_SLOTS[i] for i in self._pending()}
        charges = self._me_vis().get("charges", {})
        out = []
        for sl in ("Q", "W", "E", "R"):
            s = h["slots"][sl]
            ms = self.disp_moveset.get(sl)
            mv = self._variant_move(ms, s["variant"])
            maxr = ms.max_rank if ms is not None else (3 if sl == "R" else 4)
            v = hud.SlotView(key=sl, rank=s["rank"], max_rank=maxr,
                             can_rank=(h["points"] > 0 and skills.rank_allowed(
                                 sl, s["rank"], maxr, h["level"])),
                             evolvable=sl in pend and ms is not None and bool(ms.upgrades))
            if sl == "R":   # Chimechite premuta: bordo-miccia della Megaevoluzione
                v.now = self.world.match_time
                v.fuse = chime_fx.mega_window(self.world.get(self.your_id), v.now)
            if mv is not None:
                v.name, v.mtype = mv.name, mv.type
                ch = charges.get(sl)
                if ch is not None and s["rank"] > 0 and mv.charges > 0:
                    whole = max(0, min(mv.charges, int(ch + 1e-6)))
                    v.charges = (whole, mv.charges, 1.0 if whole >= mv.charges else ch - int(ch))
                elif s["rank"] > 0 and s["cd"] > 0:
                    v.cd_left = s["cd"]
                    v.cd_frac = s["cd"] / max(0.1, mv.cooldown_at(s["rank"]))
                if expl_fx.voiceless(self.world.get(self.your_id), mv, self.world.match_time):
                    v.locked = "Muto"              # Senza Voce (Exploud)
            else:
                v.can_rank = False
                v.locked = ("Liv. 8" if h["level"] < 8
                            else "Scegli" if s["variant"] == -2 else "Evolvi")
                if ms is None:
                    v.max_rank = 0
            out.append(v)
        return out

    def _match_view(self, h) -> hud.MatchView:
        cores = {c.team: c for c in self.world.cores()}
        dead = getattr(self.world, "dead", set())
        teams = tuple(tuple(-1.0 if (q.id in dead or not getattr(q, "alive", True)) else 0.0
                            for q in self.world.pokemons() if q.team == t) for t in (0, 1))
        return hud.MatchView(
            time=h["time"],
            cores=tuple((cores[t].hp, cores[t].max_hp) if t in cores
                        else (float(h.get(f"core{t}", 0)), float(config.CORE_HP))
                        for t in (0, 1)),
            teams=teams, next_wave=None,
            weather=WEATHER_NAMES.get(CODE_WEATHER.get(h.get("weather", 0), "clear"), ""),
            winner=self.world.winner, player_team=self.team,
            seals=getattr(self.world, "seals", ((), ())),
            awakened=getattr(self.world, "awakened", -1),
            letters=getattr(self.world, "letters", ((), ())))

    def draw_fullres(self, surface, font):
        h = self.world.hud
        if h is None:
            return
        me = self.world.get(self.your_id)
        self.minimap.draw(surface, self.world, self.camera, self.vision, self.team,
                          self.map_data.dens, me)
        right = self.minimap.rect.x
        hud.draw_top(surface, self._match_view(h), getattr(self, "fps", None))
        hud.text(surface, self.HELP, (8, 6), 12, hud.DIM)
        icon = lambda iid, size: self.shop._icon(self.item_catalog, iid, size, font)
        self._views = self._slot_views(h)
        self._bar = hud.draw_bar(surface, self._player_view(h, me), self._views,
                                 type_color, icon, right_limit=right)
        # Popup delle evoluzioni: clic su una riga, o 1/2 per la prima in coda.
        self._choice_rects = []
        pend = [CHOICE_SLOTS[i] for i in self._pending()]
        pend = [sl for sl in pend if sl == FORM_SLOT
                or (self.disp_moveset.get(sl) and self.disp_moveset[sl].upgrades)]
        if pend:
            near = self._near_base()
            pika = self._pika_view()   # linea Pichu: stile dell'ultimate con le 3 forme
            sizes = [dozo_fx.CHOICE_SIZE if sl == FORM_SLOT else pika_fx.choice_size(pika) if (pika is not None and sl == "R")
                     else hud.choice_size(sl, self.disp_moveset[sl].upgrades[:2]) for sl in pend]
            anchors = [self._bar.slot_rects["R" if sl == FORM_SLOT else sl].centerx for sl in pend]
            bottom = self._bar.rect.y - (30 if h["points"] > 0 else 8)
            for k, (sl, r) in enumerate(zip(pend, hud.layout_popups(sizes, anchors, bottom,
                                                                      right))):
                if not near:
                    title, col = f"Evolvi {sl} - torna in BASE", (236, 170, 110)
                elif k == 0:
                    title, col = f"Evolvi {sl} - clic o 1/2", hud.GOLD
                else:
                    title, col = f"Evolvi {sl} - clic", hud.GOLD
                if sl == FORM_SLOT:   # forma di Tatsugiri (Dondozo, liv.4)
                    rows = dozo_fx.draw_form_choice(surface, r, near, k == 0, hud)
                elif pika is not None and sl == "R":
                    rows = pika_fx.draw_style_choice(surface, r, pika, near, type_color, hud)
                else:
                    rows = hud.draw_choice(surface, r, title, self.disp_moveset[sl].upgrades[:2],
                                           type_color, near, col)
                slot = CHOICE_SLOTS.index(sl)
                self._choice_rects += [(rr, slot, i) for i, rr in enumerate(rows)]
        top = hud.CENTER_Y
        if self.world.winner is not None:
            if self._score_rows() is None:      # LAN: avviso semplice
                win = self.world.winner == self.team
                hud.draw_banner(surface, "VITTORIA!" if win else "SCONFITTA",
                                f"Ha vinto la squadra {'BLU' if self.world.winner == 0 else 'ROSSA'}",
                                (255, 230, 120) if win else (240, 120, 110),
                                y=surface.get_height() // 3)
            return   # online: la schermata di fine partita la disegna OnlineMatchScene
        elif me is None or me.id in getattr(self.world, "dead", ()):
            left = self._me_vis().get("respawn_timer")
            top = hud.draw_banner(surface, "ABBATTUTO", f"Rinasci tra {left:.0f}s" if left
                                  else "Rinasci in base tra poco",
                                  (240, 120, 110)).bottom + 6
            match_ui.draw_death_recap(surface, self._death_recap(),
                                      self._bar.rect.y - (34 if h.get("points", 0) > 0 else 10))
        elif self._me_vis().get("recalling"):
            left = max(0.0, self._me_vis().get("recall_until", 0.0) - self.world.match_time)
            top = hud.draw_banner(surface, f"RICHIAMO  {left:.1f}s",
                                  "muoviti o subisci danno per annullare", (150, 200, 255),
                                  frac=1.0 - min(1.0, left / config.RECALL_TIME)).bottom + 6
        hud.draw_notices(surface, getattr(self.world, "notices", ()),
                         getattr(self.world, "match_time", 0.0), top)

        self.comm.draw_minimap(surface, self.minimap)
        self.comm.draw_overlay(surface, self._bar.rect.y)
        if self.shop.open:
            near = me is not None and me.pos.dist(self.base) <= config.SHOP_RANGE
            self.shop.draw(surface, font, self.item_catalog, h.get("gold", 0),
                           h.get("items", []), self.pdef.recommended_items or self.pdef.role,
                           near, self._me_vis().get("item_cd", {}), self.world.match_time,
                           evo=scy_fx.evo_hint(self.world.get(self.your_id)),   # Scyther
                           hints=volc_fx.shop_hints(self.world.get(self.your_id)),   # Volcarona
                           trinket=self._me_vis().get("trinket"),
                           dead=me is None or me.id in getattr(self.world, "dead", ()),
                           auto_buy=keybinds.auto_buy)
        rows = self._score_rows()
        if (rows and pygame.key.get_pressed()[keybinds.key("score")] and self.aiming_slot is None):
            match_ui.draw_scoreboard(surface, rows, self.team, self.world.match_time, icon,
                                     self._score_portrait)

    # --- tabellone / riepilogo (riempiti da OnlineMatchScene) -------------------
    def _score_rows(self):
        return None

    def _death_recap(self):
        return None

    def _score_portrait(self, dex):
        port = getattr(self, "_portrait", None)
        return port(sprite_dir_for_dex(dex), match_ui.PORT - 4) if port else None
