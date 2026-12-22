"""Effetti che DURANO, disegnati dallo stato della partita a ogni frame.

Stesso codice per la partita offline (MatchScene: `m` è il Match vero) e per
quella online (OnlineMatchScene: `m` è OnlineWorld.fxs, ricostruito dallo
stato visivo che manda l'host, net/visual.py). Le liste hanno gli stessi nomi
e gli stessi campi, quindi online si vede quello che si vede offline.

- draw_world_effects: tempesta di sabbia, valanghe, spiriti e mosse di
  Spiritomb, mosse di Eevee (sopra mappa e unità, sotto le particelle);
- draw_projectiles:   bolle in volo (Idropulsar), sopra le particelle;
- update_world_fx:    polvere delle valanghe e nube della Palla Fumo per tutta
  la sua durata (l'evento arriva una volta sola, la nube dura 3 s).
"""
from __future__ import annotations

import random

import pygame

import config

from . import (abo_fx, arch_fx, char_fx, charcadet_fx, cinc_fx, corvi_fx, deli_fx, den_fx, dozo_fx, drag_fx, eevee_fx, expl_fx, prim_fx, gastly_fx, maw_fx, glim_fx, hatt_fx, kommo_fx, flygon_fx, mag_fx, mien_fx, noivern_fx,
               chime_fx, flor_fx, moth_fx, octi_fx, pika_fx, poli_fx, scy_fx, sneasel_fx, spirit_fx, swine_fx, totodile_fx, tox_fx, ursa_fx)
from .fx import SHOT_LIFT, type_color
from .roggen_fx import draw_avalanche, draw_sandstorm


def draw_world_effects(surface, camera, world, m, team, vision, now, player_id,
                       reach=None, pick=None) -> None:
    def enemy_seen(p):
        return p.team == team or vision is None or vision.is_enemy_visible(team, p.id)

    def seen(pos, t=None):
        return (t == team or vision is None
                or vision.is_tile_visible(team, int(pos.x), int(pos.y)))

    # Tana alta: Chiave Regi e piccoli Unown sulle torri.
    den_fx.draw(surface, camera, world, m, now, seen, enemy_seen)
    # Linea Roggenrola: tempesta di Sabbiafiume (aura) e valanghe di Frana.
    for p in world.pokemons():
        if p.alive and p.sand_radius > 0.0 and enemy_seen(p):
            draw_sandstorm(surface, camera, p.pos, p.sand_radius, now)
    for av in m.avalanches:
        if now >= av["start"]:
            draw_avalanche(surface, camera, av, now)
    # Spiritomb: solo i PROPRI spiriti (quelli di un altro Spiritomb alleato non
    # si possono raccogliere), ondata della Legione, Malcomune, Stordiraggio.
    mine = [s for s in getattr(world, "spirits", ()) if s.owner_id == player_id]
    spirit_fx.draw_spirits(surface, camera, mine, team, now, reach=reach, pick=pick)
    for w in m.legion_waves:
        spirit_fx.draw_legion_wave(surface, camera, w, now)
    for bd in m.pain_binds:
        c = world.get(bd["caster_id"])
        if c is not None and seen(c.pos, c.team):
            spirit_fx.draw_pain_bind(surface, camera, bd, world, now)
    for b in m.spirit_beams:
        if seen(b["pos"], b["team"]):
            spirit_fx.draw_spirit_beam(surface, camera, b, now)
    # Linea Eevee: Tuono, Bora, Divinazione, Desiderio, Comete.
    for th in m.thunders:
        if seen(th["c"], th["team"]):
            eevee_fx.draw_thunder(surface, camera, th, now)
    for bz in m.blizzards:
        if seen(bz["c"], bz["team"]):
            eevee_fx.draw_blizzard(surface, camera, bz, now)
    for fs in m.future_sights:
        if seen(fs["c"], fs["team"]):
            eevee_fx.draw_future_sight(surface, camera, fs, now)
    for w in m.wishes:
        tgt = world.get(w["target_id"])
        if tgt is not None and seen(tgt.pos, tgt.team):
            eevee_fx.draw_wish(surface, camera, w, world, now)
    for st in m.swift_stars:
        if seen(st["pos"], st["team"]):
            eevee_fx.draw_swift_star(surface, camera, st, now)
    # Linea Jangmo-o: laccio di Sfida tra il legato e Kommo-o.
    for p in world.pokemons():
        if getattr(p, "kommo_tie_src", -1) >= 0 and p.alive and enemy_seen(p):
            src = world.get(p.kommo_tie_src)
            if src is not None and getattr(src, "alive", False):
                kommo_fx.draw_tether(surface, camera, p.pos, src.pos, now,
                                     p.pos.dist(src.pos) > 5.0)
    # Linea Rookidee: correnti di Ventoincoda e Taxi Volante (il punto
    # d'atterraggio lo vedono anche i nemici).
    for tw in getattr(m, "tailwinds", ()):
        if seen(tw["c"], tw["team"]):
            corvi_fx.draw_tailwind(surface, camera, tw, now)
    for fl in getattr(m, "taxi_flights", ()):
        corvi_fx.draw_taxi(surface, camera, fl, now)
    # Linea Charcadet: Pulifumo, Psichico, Ombra Notturna, carica di Armor
    # Cannon, raffica della Lama dei Rancori.
    for s in getattr(m, "smogs", ()):
        if seen(s["c"], s["team"]):
            charcadet_fx.draw_smog(surface, camera, s, now)
    for z in getattr(m, "psy_zones", ()):
        if seen(z["c"], z["team"]):
            charcadet_fx.draw_psy_zone(surface, camera, z, now)
    for sh in getattr(m, "shades", ()):
        if seen(sh["pos"], sh["team"]):
            charcadet_fx.draw_shade(surface, camera, sh, now)
    for cc in getattr(m, "cannon_charges", ()):
        if seen(cc["pos"], cc["team"]):
            charcadet_fx.draw_cannon_charge(surface, camera, cc, now)
    for fl in getattr(m, "flurries", ()):
        if seen(fl["pos"], fl["team"]):
            charcadet_fx.draw_flurry(surface, camera, fl, now)
    # Linea Noibat: ping di Ecolocalizzazione, Tifone, Dragobolide in arrivo.
    for pg in getattr(m, "sonar_pings", ()):
        if seen(pg["c"], pg["team"]):
            noivern_fx.draw_ping(surface, camera, pg, now)
    for h in getattr(m, "hurricanes", ()):
        if seen(h["c"], h["team"]):
            noivern_fx.draw_hurricane(surface, camera, h, now)
    for mt in getattr(m, "meteors", ()):
        if seen(mt["c"], mt["team"]):
            noivern_fx.draw_meteor_warn(surface, camera, mt, now)
    # Linea Teddiursa: nuvola di Profumino, balzi (Luna Piena in arrivo), Terremoto.
    for z in getattr(m, "honey_zones", ()):
        if seen(z["c"], z["team"]):
            ursa_fx.draw_honey_zone(surface, camera, z, now)
    for q in getattr(m, "quakes", ()):
        if seen(q["c"], q["team"]):
            ursa_fx.draw_quake(surface, camera, q, now)
    for lp in getattr(m, "bear_leaps", ()):
        if seen(lp["c"], lp["team"]) or lp.get("fx") == "fullmoon":   # l'atterraggio lo vedono tutti
            ursa_fx.draw_leap(surface, camera, lp, now)
    # Linea Sneasel: fango di Sporcolancio, balzi (scavalcamento, Agguato dalla Rupe).
    for lb in getattr(m, "sludge_lobs", ()):
        if seen(lb["c"], lb["team"]):
            sneasel_fx.draw_lob(surface, camera, lb, now)
    for lp in getattr(m, "claw_leaps", ()):
        if seen(lp["c"], lp["team"]):
            sneasel_fx.draw_claw_leap(surface, camera, lp, now)
    # Linea Mienfoo: mirino d'atterraggio di Calcinvolo.
    for lp in getattr(m, "mien_leaps", ()):
        if seen(lp["c"], lp["team"]):
            mien_fx.draw_jump(surface, camera, lp, now)
    # Linea Duraludon: Tuononda in arrivo, fulmini di Tuono, carica di Elettroraggio
    # (la carica la vedono tutti, anche la squadra avversaria).
    for z in getattr(m, "wave_zones", ()):
        if seen(z["c"], z["team"]):
            arch_fx.draw_wave_zone(surface, camera, z, now)
    for tm in getattr(m, "thunder_marks", ()):
        if seen(tm["c"], tm["team"]):
            arch_fx.draw_thunder_mark(surface, camera, tm, now)
    for ch in getattr(m, "beam_charges", ()):
        arch_fx.draw_beam_charge(surface, camera, ch, now)
    # Linea Hatenna: Distortozona (visibile a tutti), Confusione in arrivo,
    # carica della Strega della Foresta, sfere di Forza Lunare in volo.
    for z in getattr(m, "trick_rooms", ()):
        hatt_fx.draw_trick_room(surface, camera, z, now)
    for z in getattr(m, "hatt_marks", ()):
        if seen(z["c"], z["team"]):
            hatt_fx.draw_mark(surface, camera, z, now)
    for w in getattr(m, "witch_waves", ()):
        if seen(w["c"], w["team"]):
            hatt_fx.draw_witch_charge(surface, camera, w, now)
    for o in getattr(m, "moon_orbs", ()):
        if seen(o["pos"], o["team"]):
            hatt_fx.draw_moon_orb(surface, camera, o, now)
    # Linea Magnemite: Campo Elettrico, pilastro di Bombagnete e cariche sui muri
    # (visibili a tutti), Scia Ionica, interazioni in corso, Tuonoshock in volo.
    for z in getattr(m, "mag_fields", ()):
        mag_fx.draw_mag_field(surface, camera, z, now)
    for tr in getattr(m, "ion_trails", ()):
        if seen(tr["c"], tr["team"]):
            mag_fx.draw_ion_trail(surface, camera, tr, now)
    for pl in getattr(m, "mag_pillars", ()):
        mag_fx.draw_mag_pillar(surface, camera, pl, now)
    for w in getattr(m, "mag_walls", ()):
        mag_fx.draw_wall_charge(surface, camera, w, now)
    for ln in getattr(m, "mag_links", ()):
        if seen(ln["c"], ln["team"]):
            mag_fx.draw_mag_link(surface, camera, ln, now)
    for o in getattr(m, "mag_bolts", ()):
        if seen(o["pos"], o["team"]):
            mag_fx.draw_bolt(surface, camera, o, now)
    # Linea Swinub: Scia Ghiacciata, bufera e blocco di Era Glaciale, impronte
    # del Fiuto (solo per la squadra che fiuta, anche nella nebbia).
    for tr in getattr(m, "ice_trails", ()):
        if seen(tr["c"], tr["team"]):
            swine_fx.draw_ice_trail(surface, camera, tr, now)
    for z in getattr(m, "ice_storms", ()):
        if seen(z["c"], z["team"]):
            swine_fx.draw_ice_storm(surface, camera, z, now)
    for o in getattr(m, "glacial_blocks", ()):
        if seen(o["pos"], o["team"]):
            swine_fx.draw_glacial_block(surface, camera, o, now)
    # Linea Venonat: nubi di polvere e Tempesta di Polveri.
    for cl in getattr(m, "powder_clouds", ()):
        if seen(cl["c"], cl["team"]):
            moth_fx.draw_powder_cloud(surface, camera, cl, now)
    # Linea Flabébé: Radici e Campo Nebbioso (visibili a tutti; i fiori li
    # disegna il renderer a terra, ordinati con le unità).
    for z in getattr(m, "flor_roots", ()):
        flor_fx.draw_roots(surface, camera, z, now)
    for z in getattr(m, "flor_mists", ()):
        flor_fx.draw_mist(surface, camera, z, now)
    # Linea Scyther: campi di schegge e Taglio d'Albero in carica (visibili a tutti).
    for fl in getattr(m, "scy_fields", ()):
        scy_fx.draw_field(surface, camera, fl, now)
    for ch in getattr(m, "scy_chops", ()):
        scy_fx.draw_chop(surface, camera, ch, now)
    # Linea Trapinch: Tempesta di Sabbia (a tutti) e Geoforza in arrivo. Le fosse
    # e la sabbia di Fossa Trappola stanno a terra, sotto le unità (renderer).
    for st in getattr(m, "flygon_storms", ()):
        flygon_fx.draw_storm(surface, camera, st, now)
    for q in getattr(m, "flygon_quakes", ()):
        if seen(q["c"], q["team"]):
            flygon_fx.draw_quake(surface, camera, q, now)
    # Linea Minccino: semi di Semitraglia e bersaglio di Punto Debole.
    for s in getattr(m, "cinc_shots", ()):
        if seen(s["pos"], s["team"]):
            cinc_fx.draw_seed(surface, camera, s, now)
    for p in world.pokemons():
        if getattr(p, "cinc_weak_n", 0) > 0 and p.alive:
            tgt = world.get(getattr(p, "cinc_weak_tgt", -1))
            if tgt is not None and getattr(tgt, "alive", False) and enemy_seen(tgt):
                cinc_fx.draw_weak_mark(surface, camera, tgt, p.cinc_weak_n, now)
    # Linea Glimmet: schegge in volo e Raggiometeora in carica (la carica la vedono
    # tutti). I cristalli stanno a terra, sotto le unità (renderer).
    for s in getattr(m, "glim_shots", ()):
        if seen(s["pos"], s["team"]):
            glim_fx.draw_shot(surface, camera, s, now)
    for b in getattr(m, "glim_beams", ()):
        glim_fx.draw_beam_charge(surface, camera, b, now)
    # Dondozo: onda di Surf e Tatsugiri sputato con Comanda.
    for w in getattr(m, "dozo_waves", ()):
        if seen(w["pos"], w["team"]):
            dozo_fx.draw_wave(surface, camera, w, now)
    for s in getattr(m, "dozo_spits", ()):
        if seen(s["b"], s["team"]):
            dozo_fx.draw_spit(surface, camera, s, now)
    # Linea Mareanie: cupole (visibili a tutti), aculei in volo, Marea Tossica.
    for z in getattr(m, "tox_domes", ()):
        tox_fx.draw_dome(surface, camera, z, now, team)
    for w in getattr(m, "tox_tides", ()):
        if seen(w["c"], w["team"]):
            tox_fx.draw_tide(surface, camera, w, now)
    for s in getattr(m, "tox_shots", ()):
        if seen(s["pos"], s["team"]):
            tox_fx.draw_shot(surface, camera, s, now)
    # Mawile: bagliore di spalle, mascella in volo, nemici tirati o in bocca.
    for w in getattr(m, "maw_winds", ()):
        if seen(w["c"], w["team"]):
            maw_fx.draw_wind(surface, camera, w, now)
    for o in getattr(m, "maw_jaws", ()):
        if seen(o["pos"], o["team"]):
            c = world.get(o["caster_id"])
            maw_fx.draw_jaw(surface, camera, o, now,
                            c.pos if c is not None and enemy_seen(c) else None)
    maw_fx.draw_grips(surface, camera, world, now, enemy_seen)
    # Linea Dreepy: Dreepy in volo e in caduta (Bombardamento, visibile a tutti).
    for o in getattr(m, "drag_shots", ()):
        if seen(o["pos"], o["team"]):
            drag_fx.draw_shot(surface, camera, o, now)
    for b in getattr(m, "drag_bombs", ()):
        drag_fx.draw_bomb_fall(surface, camera, b, now)
    # Linea Snover: fiocchi della bufera e semi in volo (visti da tutte e due le squadre).
    abo_fx.draw_air(surface, camera, m, world, now, team, seen, enemy_seen)
    # Linea Whismur: onde della Q e bocca in carica.
    for o in getattr(m, "expl_waves", ()):
        if seen(o["pos"], o["team"]):
            expl_fx.draw_wave(surface, camera, o, now)
    for o in getattr(m, "expl_charges", ()):
        if seen(o["c"], o["team"]):
            expl_fx.draw_mouth(surface, camera, o, now)
    # Linea Popplio: bolle in volo, sospese e richiamate dal Canto.
    for o in getattr(m, "prim_bubbles", ()):
        if seen(o["pos"], o["team"]):
            prim_fx.draw_bubble(surface, camera, o, now, team)
    for o in getattr(m, "prim_homing", ()):
        if seen(o["pos"], o["team"]):
            prim_fx.draw_homing(surface, camera, o, now, team)
    # Linea Delibird: Punte, pacchi in volo, Pacco a Sorpresa, Consegna Speciale.
    for sp in getattr(m, "deli_spikes", ()):
        if seen(sp["c"], sp["team"]):
            deli_fx.draw_spike(surface, camera, sp, now)
    for b in getattr(m, "deli_bombs", ()):
        if seen(b["c"], b["team"]):
            deli_fx.draw_bomb(surface, camera, b, now)
    for g in getattr(m, "deli_gifts", ()):
        if seen(g["pos"], g["team"]):
            deli_fx.draw_gift(surface, camera, g, now)
    for d in getattr(m, "deli_drops", ()):
        if seen(d["c"], d["team"]):
            deli_fx.draw_drop(surface, camera, d, now)
    # Linea Pichu: colpi della Q in volo, Tuono/Psichico in arrivo, Diecimilavolt
    # in carica (la carica la vedono tutti, anche la squadra avversaria).
    for m_ in getattr(m, "pika_marks", ()):
        if seen(m_["c"], m_["team"]):
            pika_fx.draw_mark(surface, camera, m_, now)
    for b in getattr(m, "pika_beams", ()):
        pika_fx.draw_beam_charge(surface, camera, b, now)
    # Linea Chingling: Echeggiavoce ripetuta (Mega) in arrivo.
    for w in getattr(m, "chime_waves", ()):
        if seen(w["pos"], w["team"]):
            chime_fx.draw_wave_pending(surface, camera, w, now)
    for b in getattr(m, "pika_bolts", ()):
        if seen(b["pos"], b["team"]):
            pika_fx.draw_bolt(surface, camera, b, now)
    # Linea Remoraid: proiettili di Pistolacqua / Raffica / Colpo Perforante.
    for o in getattr(m, "octi_shots", ()):
        if seen(o["pos"], o["team"]):
            octi_fx.draw_shot(surface, camera, o, now)
    tracks = getattr(m, "swine_tracks", ())
    if tracks:
        swine_fx.draw_tracks(surface, camera, tracks, team, now)


def draw_projectiles(surface, camera, m, now=0.0) -> None:
    """Proiettili che viaggiano (bolla Idropulsar, palla di Armor Cannon)."""
    ts = config.TILE_SIZE
    for pr in m.projectiles:
        if pr.get("fx") == "armorcannon":
            charcadet_fx.draw_cannonball(surface, camera, pr, now)
            continue
        if pr.get("fx") == "charblast":   # Fuocobomba
            char_fx.draw_blast(surface, camera, pr, now)
            continue
        if pr.get("fx") in ("gastshadowball", "gasthypnosis"):   # Palla Ombra, Ipnosi
            gastly_fx.draw_projectile(surface, camera, pr, now)
            continue
        if pr.get("fx") == "totopulse":   # Idropulsar
            totodile_fx.draw_projectile(surface, camera, pr, now)
            continue
        if pr.get("fx") == "polibeam":   # Bollaraggio
            poli_fx.draw_projectile(surface, camera, pr, now)
            continue
        gx, gy = camera.world_to_screen(pr["pos"].x * ts, pr["pos"].y * ts)
        col = type_color(pr["mtype"])
        r = max(3, int(pr["radius"] * ts))
        # ombra a terra sulla posizione vera (hitbox), sfera sollevata al busto
        sh = pygame.Rect(0, 0, int(r * 1.6), max(2, int(r * 0.55)))
        sh.center = (gx, gy + 2)
        pygame.draw.ellipse(surface, (16, 14, 18), sh)
        gy -= int(SHOT_LIFT * ts)
        glow = pygame.Surface((r * 4, r * 4), pygame.SRCALPHA)
        pygame.draw.circle(glow, (*col, 70), (r * 2, r * 2), r * 2)
        surface.blit(glow, (gx - r * 2, gy - r * 2))
        pygame.draw.circle(surface, col, (gx, gy), r)
        pygame.draw.circle(surface, (255, 255, 255), (gx, gy), r, 1)


def update_world_fx(fx, m, now) -> None:
    # Frana: polvere sollevata dietro la valanga che rotola.
    for av in m.avalanches:
        if now >= av["start"] and random.random() < 0.6:
            d, r = av["dir"], av["radius"]
            fx._dust((av["pos"].x - d.x * r, av["pos"].y - d.y * r), r * 0.7,
                     n=2, speed=(0.3, 1.2))
    # Palla Fumo: la nube si rinnova finché esiste (fx._fx_smoke non ne crea
    # una nuova finché la precedente è ancora fitta).
    clouds = getattr(m, "item_clouds", ())
    if clouds:
        fx.spawn_events([{"kind": "zone", "c": (c["center"].x, c["center"].y),
                          "radius": c["radius"], "mtype": "Normal", "fx": "smoke"}
                         for c in clouds])
