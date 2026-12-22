"""Partita ONLINE (WebRTC): estende NetMatchScene con predizione del proprio
personaggio, interpolazione degli altri, effetti visivi dall'host, HUD di
debug della rete (F3) e fine partita pulita se l'host cade.

Gli EFFETTI che durano (stati sulle unità, valanghe, spiriti, Tuono/Bora,
nube della Palla Fumo...), le morti che sfumano, gli anelli di respawn, le
passive e le ricariche degli oggetti arrivano con lo STATO VISIVO
(net/visual.py) e si disegnano con lo stesso codice della partita offline
(game/world_fx.py, game/hud_passives.py).

Lo stesso codice serve all'host (sessione collegata in memoria alla propria
HostSession) e agli amici (sessione su WebRTC). L'host ha in più il pannello
degli slot (F2) per far rientrare chi è caduto.
"""
from __future__ import annotations

import math
import time

import pygame

import config
from engine.match import CAST_ANIMS
from engine.vec import Vec2, direction_index
from net import client as C
from net import protocol as P
from net.prediction import Predictor

from .. import anim_tuning, arch_fx, hatt_fx, hud, hud_tooltip, keybinds, mag_fx, match_ui, moth_fx, sfx, swine_fx
from ..aa_predict import AAPredict
from ..cast_predict import CastPredict, can_cast
from ..fx import FXSystem
from ..hud_passives import PassiveCtx, draw_passive
from ..online_world import MovementModel, OnlineWorld
from ..sprites.animator import SpriteAnimator, make_death_animator
from ..world_fx import draw_projectiles, draw_world_effects, update_world_fx
from .match_scene import DEATH_FADE
from .net_match_scene import NetMatchScene

DIM = (165, 170, 180)
GONE_WAIT = 0.4      # s: un Pokémon sparito è morto se lo stato visivo lo dà a terra


class OnlineMatchScene(NetMatchScene):
    _comm_first = True
    def __init__(self, app, session, host=None):
        # NetMatchScene carica mappa, minimappa, negozio; la mappa grafica del
        # renderer si costruisce invece al PRIMO draw (10-20 s). R_LOADED parte
        # solo dopo quel primo draw: l'host non avvia la simulazione finché
        # tutti non sono davvero pronti (altrimenti chi carica si perde l'inizio).
        super().__init__(app, session, session.start_info)
        self.session = session
        self.host = host
        self.predictor = Predictor(MovementModel(self.map_data.grid), config.TICK_DT)
        self.world = OnlineWorld(self.map_data.grid, self.your_id, self.predictor, session)
        session.on_frame = self.world.push_frame
        session.on_command = self._on_command
        self.fx = FXSystem()
        self._sfx = sfx.Watcher()
        self.fx.pos_of = self._unit_pos   # proiettili dell attacco base che seguono il bersaglio
        self.fx.me = self.your_id         # "+oro" dell'ultimo colpo: solo il proprio
        self.aa_pred = AAPredict()        # caricamento del proprio attacco base, subito
        self.cast_pred = CastPredict()    # posa e suono delle proprie mosse, subito
        # Regolazioni visive dell'editor delle animazioni (partenza proiettili).
        self._fx_tuner = anim_tuning.FxTuner(config.TILE_SIZE)
        self.show_debug = True
        self.slot_panel = None
        self._acc = 0.0
        self._names = {p["entity_id"]: p["name"] for p in session.start_info["players"]}
        self._loaded_sent = False
        self._seen_poke: dict = {}     # eid -> (pos, facing) all'ultimo frame
        self._gone: dict = {}          # eid -> (pos, facing, animatore, istante)
        self._dying: dict = {}         # come MatchScene: posa Hurt che si dissolve
        self._portraits: dict = {}
        self._end_btn = None
        self._slot_status: dict = {}  # host: stato degli slot al frame prima (riapertura)

    def _on_command(self, seq, kind, f):
        target = (f["x"], f["y"]) if "x" in f else None
        self.predictor.command(seq, kind, target)
        self._predict_aa(kind, f.get("target_id"))
        if kind == P.CMD_CAST:
            self._predict_cast(seq, f["slot"], target)

    def _predict_cast(self, seq, slot, target):
        """Tasto di una mossa pronta: posa, direzione e suono partono subito, senza
        aspettare l'host (game/cast_predict)."""
        me, h = self.world.get(self.your_id), self.world.hud
        if me is None or not h or me.id in self.world.dead:
            return
        s = h["slots"]["QWER"[slot]]
        mv = self._aim_move(slot)
        if (mv is None or s["rank"] <= 0 or s["cd"] > 0 or s["variant"] < 0
                or not can_cast(me, self.world.match_time)):
            return
        got = self.cast_pred.try_start(mv.id, mv.shape, self.session.clock.rtt)
        if got is None:
            return
        dx, dy = target[0] - me.pos.x, target[1] - me.pos.y
        if dx or dy:
            d = math.hypot(dx, dy)
            self.predictor.face(seq, direction_index(dx / d, dy / d))
        an = self.animators.get(self.your_id)
        if an is not None and hasattr(an, "cancel_aa"):
            an.cancel_aa()          # lanciare annulla l'attacco base in caricamento
            an.play_once(CAST_ANIMS.get(mv.shape) or "", action=f"move:{mv.id}")
        if got[1] is not None:
            sfx.play_at(got[1], (me.pos.x, me.pos.y), self.camera, 0.85)

    def _predict_aa(self, kind, target_id):
        """Clic su un nemico: caricamento e suono dell'attacco base partono subito
        se l'host lo farà partire (game/aa_predict); un altro ordine lo annulla."""
        an = self.animators.get(self.your_id)
        attack = kind == P.CMD_ATTACK
        if self.aa_pred.on_command(attack, target_id):
            if an is not None and hasattr(an, "cancel_aa"):
                an.cancel_aa()
        if not attack or an is None or not hasattr(an, "play_aa"):
            return
        me, tgt = self.world.get(self.your_id), self.world.get(int(target_id))
        reach = self._me_vis().get("aa_range")
        if me is None or tgt is None or reach is None or not getattr(tgt, "alive", True):
            return
        dist = me.pos.dist(tgt.pos)
        reach += getattr(tgt, "radius", 0.0)
        p = self.aa_pred.try_start(tgt.id, dist, reach, not self.fx.rhythm.active,
                                   self.session.clock.rtt)
        if p is None:
            return
        wu, cy, melee = p
        an.play_aa(wu, cy, "Attack" if melee else "Shoot")
        try:
            sfx.play_windup(melee, (me.pos.x, me.pos.y), self.camera, True)
        except Exception:
            pass

    # --- input --------------------------------------------------------------------------
    def handle_events(self, events):
        rest = []
        for ev in events:
            if self.slot_panel is not None and self.slot_panel.handle_event(ev):
                continue
            over = self.session.phase in (C.ENDED, C.LOST) or self.world.winner is not None
            if over:
                self.match_menu = None
            elif self.match_menu is not None:    # opzioni aperte: input solo a loro
                self._menu_event(ev)
                continue
            if (self.world.winner is None and self.slot_panel is None
                    and self.comm.handle_event(ev, self.camera, self.minimap)):
                continue
            if ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE:
                if self.slot_panel is not None:
                    self.slot_panel = None
                elif over:
                    self._leave()
                else:
                    rest.append(ev)      # negozio o opzioni (NetMatchScene)
                continue
            if ev.type == pygame.KEYDOWN and ev.key == pygame.K_F3:
                self.show_debug = not self.show_debug
                continue
            if ev.type == pygame.KEYDOWN and ev.key == pygame.K_F2 and self.host is not None:
                from .online_lobby_scene import SlotPanel
                self.slot_panel = None if self.slot_panel else SlotPanel(self.host, in_match=True)
                continue
            if (self.session.phase == C.LOST and self.host is None and self.world.winner is None
                    and ev.type == pygame.KEYDOWN and ev.key == pygame.K_r):
                self._rejoin()
                continue
            if over:
                if ((ev.type == pygame.KEYDOWN and ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER))
                        or (ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1
                            and self._end_btn is not None and self._end_btn.collidepoint(ev.pos))):
                    self._leave()
                continue
            rest.append(ev)
        super().handle_events(rest)

    def _leave_match(self) -> None:
        self._leave()

    def _leave_note(self) -> str:
        return ("Sei l'host: uscendo la partita si chiude per tutti."
                if self.host is not None else "")

    def _leave(self):
        """Torna al menu chiudendo tutto in modo pulito (host: avvisa gli amici)."""
        if self.host is not None:
            self.host.shutdown()
        else:
            self.session.close()
        from .menu_scene import MenuScene
        self.next_scene = MenuScene(self.app)

    def _rejoin(self):
        """Connessione persa a partita in corso: si torna alla schermata
        "Unisciti" per incollare il NUOVO codice dell'host (stesso slot e Pokémon)."""
        self.session.close()
        from .online_lobby_scene import OnlineJoinScene
        self.next_scene = OnlineJoinScene(self.app)
        self.next_scene.notice = ("RIENTRO: chiedi all'host il nuovo codice (lo trova con F2) "
                                  "e incollalo qui.")

    def _auto_reopen(self):
        """Host: quando un amico cade a partita in corso, il suo slot si riapre da
        solo (nuovo codice di rientro, visibile con F2) e compare un avviso."""
        seen = self._slot_status
        for v in self.host.view:
            prev = seen.get(v["index"])
            seen[v["index"]] = v["status"]
            if v["status"] == "disconnected" and prev != "disconnected" and v["entity_id"]:
                self.host.open_slot(v["index"])
                self.session.events.append((time.monotonic(),
                                            f"Codice di rientro per {v['name']} pronto: premi F2"))

    def _unit_pos(self, uid):
        u = self.world.get(int(uid))
        return (u.pos.x, u.pos.y) if u is not None else None

    # --- aggiornamento --------------------------------------------------------------------
    def update(self, dt):
        # Predizione a tick fissi, come l'host (1/30 s), prima di ricevere gli
        # snapshot del frame: la riconciliazione confronta tick con tick.
        self._acc = min(self._acc + dt, 0.25)
        while self._acc >= config.TICK_DT:
            self.predictor.step()
            self._acc -= config.TICK_DT
        super().update(dt)          # poll della sessione + interpolazione + animatori
        if self.session.fx_queue:
            events, self.session.fx_queue = self.session.fx_queue, []
            self.aa_pred.on_events(events, self.your_id)   # conferma della previsione
            self.cast_pred.on_events(events, self.your_id, sfx.sound_of)
            try:   # minion e mostri morti: morte rapida (death_fx)
                self.fx.deaths.from_events(events, self.animators)
            except Exception:
                pass
            try:
                sfx.play_events(events, self.camera, self.your_id)
            except Exception:
                pass
            try:
                anim_tuning.apply_unit_events(self.animators, events, self.your_id,
                                             self._unit_pos)
            except Exception:       # evento cosmetico incompleto: si salta
                pass
            try:
                self.fx.spawn_events(self._fx_tuner.process(
                    events, self.animators, self._unit_pos))
            except Exception:       # evento cosmetico incompleto: si salta
                pass
        if self.aa_pred.update(dt):     # previsione non confermata: niente attacco
            an = self.animators.get(self.your_id)
            if an is not None and hasattr(an, "cancel_aa"):
                an.cancel_aa()
        for mid in self.cast_pred.update(dt):   # l'host non ha lanciato: posa annullata
            an = self.animators.get(self.your_id)
            if hasattr(an, "cancel_move"):
                an.cancel_move(mid)
        late = self._fx_tuner.due(dt)   # proiettili in attesa del loro fotogramma
        if late:
            try:
                self.fx.spawn_events(late)
            except Exception:
                pass
        update_world_fx(self.fx, self.world.fxs, self.world.match_time)
        self._update_deaths(dt)
        self.fx.update(dt)
        self._sound_state()
        if self.session.phase in (C.ENDED, C.LOST):
            self.match_menu = None      # partita chiusa: resta l'avviso finale
        if self.slot_panel is not None:
            self.slot_panel.update()
        if self.host is not None and self.session.phase == C.MATCH:
            self._auto_reopen()

    def _sound_state(self):
        """Suoni dei cambi di stato del proprio Pokemon e della partita (come offline)."""
        h = getattr(self.world, "hud", None) or {}
        if not h:
            return
        me = self.world.get(self.your_id)
        alive = me is not None and me.id not in getattr(self.world, "dead", ())
        kills = None
        for r in (self.session.visual or {}).get("score") or ():
            if r and r[0] == self.your_id:
                kills = r[4]
                break
        w = self.world.winner
        if w is None and self.session.phase == C.ENDED and self.session.end_info:
            w = self.session.end_info.get("winner")
        self._sfx.update(level=h.get("level"), form=getattr(me, "dex", None) if me else None,
                         alive=alive, items=h.get("items"), gold=int(h.get("gold", 0)),
                         kills=kills,
                         structures=sum(1 for s in self.world.structures() if s.alive),
                         result=None if w is None else ("win" if w == self.team else "lose"))

    def _update_deaths(self, dt):
        """Morte: posa Hurt + dissolvenza come offline. Lo snapshot toglie il
        Pokémon morto; se lo stato visivo lo dà a terra (dead) parte la dissolvenza,
        altrimenti era solo uscito dalla visione."""
        from engine.entities import Pokemon
        now = time.monotonic()
        alive = {}
        for u in self.world.units():
            if isinstance(u, Pokemon) and u.alive:
                alive[u.id] = (Vec2(u.pos.x, u.pos.y), u.facing)
        for eid, (pos, facing) in self._seen_poke.items():
            if eid not in alive and eid not in self._gone:
                self._gone[eid] = (pos, facing, self.animators.get(eid), now)
        self._seen_poke = alive
        for eid, (pos, facing, anim, t0) in list(self._gone.items()):
            if eid in alive:
                del self._gone[eid]
            elif eid in self.world.dead:
                del self._gone[eid]
                if isinstance(anim, SpriteAnimator):
                    death = make_death_animator(anim, facing, self._load)
                    self._dying[eid] = {"anim": death, "pos": pos, "t": 0.0}
            elif now - t0 > GONE_WAIT:
                del self._gone[eid]
        for eid, d in list(self._dying.items()):
            d["t"] += dt
            d["anim"].update(dt, False, d["anim"].facing)   # Faint di chi levita
            if eid in alive or d["t"] >= DEATH_FADE:
                del self._dying[eid]

    def _my_path(self, me):
        """Percorso del PROPRIO Pokémon, come offline: quello predetto (subito
        al clic) o, se si segue l'host, quello che manda l'host."""
        if me is None or me.id in self.world.dead:
            return None
        pr = self.predictor
        pts = self._me_vis().get("route", ()) if pr.follow else pr.path
        return [me.pos] + [Vec2(x, y) for x, y in pts]

    def _draw_world_extras(self, surface):
        me = self.world.get(self.your_id)
        self.renderer.flower_source = lambda: self.world.fxs.flowers
        self.renderer.arena_source = lambda: getattr(self.world.fxs, "kommo_arenas", ())
        self.renderer.pit_source = lambda: self.world.fxs   # fosse della linea Trapinch
        draw_world_effects(surface, self.camera, self.world, self.world.fxs, self.team,
                           self.vision, self.world.match_time,
                           me.id if me is not None else self.your_id)

    def _draw_after_particles(self, surface):
        ts = config.TILE_SIZE
        for d in self._dying.values():
            gx, gy = self.camera.world_to_screen(d["pos"].x * ts, d["pos"].y * ts)
            alpha = int(255 * max(0.0, 1.0 - d["t"] / DEATH_FADE))
            d["anim"].draw(surface, gx, gy, alpha=alpha)
        draw_projectiles(surface, self.camera, self.world.fxs, self.world.match_time)

    def draw(self, surface):
        super().draw(surface)
        self.fx.draw(surface, self.camera)
        arch_fx.draw_shake(surface, self.fx)   # Elettroraggio: lo schermo trema
        if not self._loaded_sent:
            self._loaded_sent = True
            self.session.send_loaded()

    # --- HUD --------------------------------------------------------------------------------
    def hud_lines(self):
        lines = super().hud_lines()
        s = self.session
        now = time.monotonic()
        for t, txt in list(s.events):
            if now - t < 6.0:
                lines.append(f"* {txt}")
        if self.show_debug:
            ping = f"{s.clock.rtt * 1000:.0f} ms" if s.clock.rtt is not None else "?"
            tick = s.latest.tick if s.latest else 0
            pr = self.predictor
            buf = self.world.render_clock.buffered
            view = (f"{(buf + (s.clock.rtt or 0.0) / 2) * 1000:.0f} ms" if buf is not None else "?")
            lines.append(f"RETE  ping {ping}   ritardo visivo {view}   perdita {s.loss.loss * 100:.1f}%   tick {tick}   "
                         f"snapshot {s.snap_bytes.last} B (media {s.snap_bytes.value:.0f})   "
                         f"input {s.input_bytes.last} B   keyframe {s.keyframes}")
            lines.append(f"      predizione: replay {pr.replays}  scatti {pr.snaps}  "
                         f"ultimo errore {pr.last_error:.2f} tile  comandi in volo {len(s.unacked)}")
        return lines

    def draw_fullres(self, surface, font):
        super().draw_fullres(surface, font)
        self._draw_passive(surface, font)
        self._draw_tooltip(surface)
        self._draw_disconnected(surface, font)
        self._draw_stall(surface)
        if self.slot_panel is not None:
            self.slot_panel.draw(surface, font)
        winner = self.world.winner
        if winner is None and self.session.phase == C.ENDED and self.session.end_info:
            winner = self.session.end_info.get("winner")
        if winner is not None and self._score_rows():
            icon = lambda iid, size: self.shop._icon(self.item_catalog, iid, size, font)
            self._end_btn = match_ui.draw_end_screen(surface, self._score_rows(), winner,
                                                     self.team, self.world.match_time, icon,
                                                     self._score_portrait)
        elif self.session.phase in (C.ENDED, C.LOST):
            self._draw_end(surface)
        self._draw_verification(surface, font)

    def _draw_verification(self, surface, font):
        """A fine partita: esito del replay che controlla l'host (net/replay.py)."""
        v = self.session.verification()
        if v is None:
            return
        col = {"ok": (150, 225, 140), "mismatch": (245, 120, 100)}.get(v[0], (225, 215, 170))
        lines = [font.render(t, True, col) for t in _wrap(v[1], 90)[:3]]
        w = max(t.get_width() for t in lines) + 28
        h = sum(t.get_height() + 2 for t in lines) + 12
        panel = pygame.Rect(0, 0, w, h)
        panel.midtop = (surface.get_width() // 2, 8)
        bg = pygame.Surface(panel.size, pygame.SRCALPHA)
        bg.fill((14, 16, 22, 235))
        surface.blit(bg, panel)
        pygame.draw.rect(surface, col, panel, 2)
        y = panel.y + 7
        for t in lines:
            surface.blit(t, (panel.centerx - t.get_width() // 2, y))
            y += t.get_height() + 2

    def _score_rows(self):
        score = (self.session.visual or {}).get("score")
        if not score:
            return None
        return match_ui.rows_from_score(score, self.your_id, self._names,
                                        set(getattr(self.world, "dead", ()) or ()))

    def _death_recap(self):
        return (self.session.visual or {}).get("recap")

    @property
    def HELP(self):
        return ("ONLINE  Dx muovi  Sx attacca  Q/W/E/R mosse  Ctrl+tasto grado  F3 rete"
                + ("  F2 slot" if self.host else "") + "  ESC opzioni")

    def _portrait(self, sprite_dir, side):
        """Ritratto di una forma (primo fotogramma Idle), come MatchScene._portrait."""
        key = (sprite_dir, side)
        if key not in self._portraits:
            img = None
            aset = self._load(sprite_dir)
            idle = aset.get("Idle") if aset is not None else None
            if idle is not None and idle.frames and idle.frames[0]:
                fr = idle.frames[0][0]
                fr = fr.subsurface(fr.get_bounding_rect()).copy()
                k = side / max(fr.get_width(), fr.get_height())
                img = pygame.transform.scale(fr, (max(1, int(fr.get_width() * k)),
                                                  max(1, int(fr.get_height() * k))))
            self._portraits[key] = img
        return self._portraits[key]

    def _draw_passive(self, surface, font):
        """Passiva accanto alla barra delle mosse, come offline: i campi arrivano
        dallo stato visivo e si copiano sull'entità del proprio Pokémon."""
        me = self.world.get(self.your_id)
        mv = self.world.me_vis
        h = self.world.hud
        if me is None or not mv or h is None:
            return
        for k, v in mv.items():
            if k not in ("item_cd", "charges", "in_rain"):
                setattr(me, k, v)
        # Eevee: candidati e forma si leggono da evoluzioni e scelte fatte.
        me.evolutions = self.pdef.evolutions
        for sl, ms in self.disp_moveset.items():
            ms.chosen = self._variant_move(ms, h["slots"][sl]["variant"])
        me.moveset = self.disp_moveset
        bar = getattr(self, "_bar", None)
        if bar is None:
            return
        px, py, ph = bar.passive_at
        from engine.jungle import CODE_WEATHER
        draw_passive(surface, hud.font(13), me, px, py, ph, PassiveCtx(
            now=self.world.match_time, portrait=self._portrait,
            in_rain=bool(mv.get("in_rain")),
            weather=CODE_WEATHER.get(h.get("weather", 0), "clear"),
            agitated=hatt_fx.count_agitated(self.world, me, self.world.match_time),
            charged=mag_fx.count_charged(self.world, me, self.world.match_time),
            frost_ready=swine_fx.count_frozen_ready(self.world, me, self.world.match_time),
            poisoned=moth_fx.count_poisoned(self.world, me, self.world.match_time),
            flowers=tuple(f for f in self.world.fxs.flowers if f.get("owner") == me.id),
            level=int(h.get("level", 1))))

    def _draw_tooltip(self, surface):
        """Descrizione di passiva o mossa sotto il mouse, come offline."""
        me = self.world.get(self.your_id)
        bar = getattr(self, "_bar", None)
        if (me is None or bar is None or self.shop.open or self.world.winner is not None
                or (pygame.key.get_pressed()[keybinds.key("score")] and self.aiming_slot is None)):
            return
        hud_tooltip.draw(surface, self.pdef.name, me, self.disp_moveset, self._views, bar)

    def _draw_disconnected(self, surface, font):
        """Etichetta sopra i Pokémon dei giocatori caduti."""
        for eid in self.world.disconnected:
            e = self.world.get(eid)
            if e is None:
                continue
            cam = self.camera
            lx, ly = cam.world_to_screen(e.pos.x * config.TILE_SIZE, e.pos.y * config.TILE_SIZE)
            sx = cam.vp_ox + lx * cam.vp_scale
            sy = cam.vp_oy + ly * cam.vp_scale
            name = self._names.get(eid, "")
            t = font.render(f"{name} DISCONNESSO", True, (250, 120, 110))
            surface.blit(t, (sx - t.get_width() // 2, sy - 70))

    def _draw_stall(self, surface):
        """Buco di rete: avviso in alto finché l'host non torna a farsi sentire
        (la partita si dà per persa solo dopo HOST_TIMEOUT)."""
        quiet = self.session.stall()
        if not quiet or self.host is not None:
            return
        left = max(0, int(C.HOST_TIMEOUT - quiet + 0.999))
        big = hud.font(18)
        small = hud.font(13)
        t1 = big.render(f"Connessione con l'host interrotta da {int(quiet)} s", True, (255, 220, 120))
        t2 = small.render(f"Riprovo da solo: la partita resta in attesa per altri {left} s",
                          True, (225, 225, 225))
        w = max(t1.get_width(), t2.get_width()) + 32
        panel = pygame.Rect(0, 0, w, t1.get_height() + t2.get_height() + 22)
        panel.midtop = (surface.get_width() // 2, 64)
        bg = pygame.Surface(panel.size, pygame.SRCALPHA)
        bg.fill((20, 16, 12, 215))
        surface.blit(bg, panel.topleft)
        pygame.draw.rect(surface, (210, 150, 70), panel, 2)
        surface.blit(t1, (panel.centerx - t1.get_width() // 2, panel.y + 8))
        surface.blit(t2, (panel.centerx - t2.get_width() // 2, panel.y + 12 + t1.get_height()))

    def _draw_end(self, surface):
        s = self.session
        W, H = surface.get_size()
        if s.phase == C.ENDED and s.end_info and s.end_info["winner"] is not None:
            w = s.end_info["winner"]
            title = "VITTORIA!" if w == self.team else "SCONFITTA"
            sub = f"Ha vinto la squadra {'BLU' if w == 0 else 'ROSSA'}."
        else:
            title = "PARTITA TERMINATA"
            sub = (s.end_info or {}).get("message") or s.lost_reason or "Connessione chiusa."
        panel = pygame.Rect(W // 2 - 330, H // 2 - 90, 660, 180)
        bg = pygame.Surface(panel.size, pygame.SRCALPHA)
        bg.fill((14, 16, 22, 235))
        surface.blit(bg, panel)
        pygame.draw.rect(surface, (210, 190, 110), panel, 2)
        big = pygame.font.SysFont("consolas", 30, bold=True)
        small = pygame.font.SysFont("consolas", 17)
        tt = big.render(title, True, (255, 230, 120))
        surface.blit(tt, (panel.centerx - tt.get_width() // 2, panel.y + 22))
        for i, line in enumerate(_wrap(sub, 70)[:3]):
            st = small.render(line, True, (230, 230, 230))
            surface.blit(st, (panel.centerx - st.get_width() // 2, panel.y + 74 + i * 22))
        can_rejoin = s.phase == C.LOST and self.host is None
        hint = small.render("R: rientra in partita      INVIO o ESC: torna al menu" if can_rejoin
                            else "INVIO o ESC: torna al menu", True, DIM)
        surface.blit(hint, (panel.centerx - hint.get_width() // 2, panel.bottom - 30))


def _wrap(text, n):
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > n:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines
