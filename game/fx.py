"""Effetti visivi delle mosse: forme geometriche + particelle, colorate per tipo.

Sistema separato dalla logica: legge gli "eventi FX" prodotti dalla simulazione
(engine/match.py, lista fx_events) e li trasforma in effetti puramente cosmetici.

Due livelli:
  - FORME (self.shapes): getti/fasci, anelli d'urto, coni, fendenti — ben visibili,
    disegnati con trasparenza su un overlay e dissolti nel tempo. Sono la parte
    "leggibile" dell'effetto (il getto d'acqua della Pistolacqua, ecc.).
  - PARTICELLE (self.particles): spruzzi/scie di contorno che danno vita.
"""
from __future__ import annotations

import math
import random

import pygame

import config

from . import structure_gfx
from . import aa_feel, aa_fx, death_fx
from .fx_lines import LINE_AA_TRAVEL, LINE_SHAPES, LINE_STYLES

# Forme "in volo" (testa che avanza da a verso b) che l'attacco base a distanza
# fa SEGUIRE al bersaglio; valore = frazione della vita in cui la testa arriva.
_AA_TRAVEL = {"energy": 1.0, "shot": 1.0, "leaf": 1.0, "flame": 1.0, "orb": 1.0,
              "shard": 1.0, "arrow": 1.0, "florpetal": 1.0, "sonicbolt": 0.8,
              "steelball": None, "mothscale": 0.85, "octipellet": 0.8}
_AA_TRAVEL.update(LINE_AA_TRAVEL)   # forme a ricerca delle linee (game/*_fx.py)
_AA_HOMING_MAX = 2.0   # s: come PROJ_MAX_LIFE del motore
# Skillshot "alla League": la hitbox del motore e' un cerchio sui PIEDI, ma i
# colpi in volo si disegnano sollevati all'altezza del busto (SHOT_LIFT tile),
# con un'ombra a terra sulla posizione vera. Cosi' quando la palla attraversa
# il corpo, l'ombra attraversa i piedi: si vede quello che il motore calcola.
# Le forme dedicate dei singoli Pokemon (owlarrow, octi, poli...) si sollevano
# da sole; qui si sollevano gli stili generici dei colpi istantanei.
SHOT_LIFT = 0.45
_LIFT_STYLES = {None: "line", "leaf": "head", "flame": "head", "orb": "head",
                "shard": "head", "arrow": "head", "arrow_big": "head",
                "bolt": "line", "jet": "line"}

# Colore per tipo (per le particelle).
TYPE_COLORS = {
    "Normal": (200, 200, 180), "Fire": (240, 120, 50), "Water": (80, 160, 245),
    "Electric": (240, 210, 70), "Grass": (110, 200, 100), "Ice": (150, 220, 230),
    "Fighting": (200, 90, 70), "Poison": (170, 90, 200), "Ground": (210, 170, 100),
    "Flying": (160, 190, 240), "Psychic": (240, 120, 170), "Bug": (170, 200, 80),
    "Rock": (190, 160, 110), "Ghost": (120, 90, 180), "Dragon": (120, 100, 230),
    "Dark": (150, 120, 160), "Steel": (170, 180, 195), "Fairy": (240, 170, 210),
}
MAX_PARTICLES = 1200
MAX_SHAPES = 240

# Colori dei proiettili per SQUADRA (non per tipo): blu = squadra 0, rosso = 1.
# Usati dai pallini dei minion a distanza e dalla sfera d'energia delle torri.
MINION_SHOT_COLORS = {0: (90, 170, 255), 1: (255, 110, 95)}
TOWER_SHOT_COLORS = {0: (120, 205, 255), 1: (255, 135, 70)}

# Stile d'attacco di default per ciascun tipo: usato per i colpi da tiro quando la
# mossa non dichiara un "fx" esplicito. Un "fx" sulla mossa (o "attack_fx" sul
# Pokémon) ha sempre la precedenza. Gli stili sono definiti in FXSystem._FX_STYLES.
TYPE_DEFAULT_FX = {
    "Fire": "flame",   "Water": "jet",    "Electric": "bolt",  "Grass": "leaf",
    "Ice": "shard",    "Rock": "shard",   "Ground": "shard",   "Steel": "shard",
    "Poison": "orb",   "Psychic": "orb",  "Ghost": "orb",      "Fairy": "orb",
    "Dragon": "orb",   "Dark": "orb",     "Bug": "orb",        "Normal": "orb",
    "Fighting": "orb", "Flying": "orb",
}


def type_color(t: str):
    return TYPE_COLORS.get(t, (230, 230, 230))


def _lighten(c, f=0.55):
    return (int(c[0] + (255 - c[0]) * f),
            int(c[1] + (255 - c[1]) * f),
            int(c[2] + (255 - c[2]) * f))


def _darken(c, f=0.5):
    return (int(c[0] * (1 - f)), int(c[1] * (1 - f)), int(c[2] * (1 - f)))


# Palette della roccia (linea Roggenrola, game/roggen_fx.py): la usano anche gli
# aiuti generici _dust/_debris qui sotto.
from .roggen_fx import DUST, ROCK_MID  # noqa: E402
# Spiritomb: spiriti verde lime, Buio violetto.
SPIRIT = (160, 236, 52)
SPIRIT_HI = (214, 255, 128)
SPIRIT_DK = (70, 140, 30)
DARKV = (96, 58, 140)
DARKV_DK = (40, 26, 58)

_PUFF_CACHE: dict = {}


def _smoke_puff(r: int, shade: int):
    """Nuvoletta di fumo grigio scuro in cache: strati concentrici a gradini (bordo
    morbido semitrasparente -> centro piu' scuro e opaco) + lobo chiaro in alto a
    sinistra per dare volume. Pixel-art: niente gradienti continui."""
    key = (r, shade)
    spr = _PUFF_CACHE.get(key)
    if spr is None:
        spr = pygame.Surface((r * 2 + 2, r * 2 + 2), pygame.SRCALPHA)
        c = r + 1
        g = 46 + 9 * shade
        for i, (f, al, dg) in enumerate(((1.0, 70, 0), (0.86, 120, 4), (0.7, 170, 9),
                                         (0.52, 205, 14))):
            pygame.draw.circle(spr, (g + dg, g + dg, g + dg + 6, al), (c, c), max(2, int(r * f)))
        _PUFF_CACHE[key] = spr
    return spr



class FXSystem:
    def __init__(self):
        self.particles: list[list] = []  # [x, y, vx, vy, life, maxlife, (r,g,b), size]
        self.shapes: list[dict] = []     # forme geometriche animate
        self.hits = aa_fx.HitFx()        # scintille/fendenti dell'attacco base
        self.dmg_numbers = aa_feel.DmgNumbers()   # numeri del danno dei propri colpi
        self.rhythm = aa_feel.AARhythm()  # ciclo del proprio attacco base (barretta)
        self.deaths = death_fx.DeathFx()  # morte di minion/mostri + "+oro"
        self.me = None                   # id del proprio Pokemon (l'oro lo vede solo lui)
        self.pos_of = None               # id -> (x, y) o None (impostato dalla scena)

    # --- creazione -----------------------------------------------------------
    def _add(self, x, y, vx, vy, life, color, size):
        if len(self.particles) >= MAX_PARTICLES:
            return
        self.particles.append([x, y, vx, vy, life, life, color, size])

    def _shape(self, **kw):
        if len(self.shapes) >= MAX_SHAPES:
            return
        kw["maxlife"] = kw["life"]
        self.shapes.append(kw)

    def _ward_event(self, e: dict, kind: str) -> None:
        c = e.get("c")
        if c is None:
            return
        if kind == "ward_place":
            self._shape(kind="ring", c=c, r0=0.1, r1=0.9, col=(190, 245, 120), life=0.35,
                        wd=0.14)
            self._splash(c, 0.5, (190, 245, 120), n=8)
        elif kind == "ward_hit":
            a = e.get("a")
            if a is not None and (a[0] - c[0]) ** 2 + (a[1] - c[1]) ** 2 > 6.0:
                self._beam(a, c, (240, 240, 200), width=0.25, life=0.14)   # da lontano
            self._splash(c, 0.4, (255, 235, 170), n=8)
        elif kind == "ward_break":
            self._shape(kind="ring", c=c, r0=0.2, r1=1.3, col=(255, 220, 130), life=0.45,
                        wd=0.2)
            self._splash(c, 0.9, (200, 230, 140), n=20)
        elif kind == "ward_sweep":
            r = e.get("radius", 5.5)
            self._shape(kind="ring", c=c, r0=0.3, r1=r, col=(240, 100, 90), life=0.5,
                        wd=0.22)

    def spawn_events(self, events: list[dict]) -> None:
        self.rhythm.on_events(events, self.me)
        for e in events:
            col = type_color(e.get("mtype", "Normal"))
            kind = e.get("kind")
            # LIBRERIA STILI: se la mossa/Pokémon dichiara un "fx", disegna la forma
            # dedicata (ricolorata per tipo) invece del raggio/cerchio generico.
            # Aggiungere un effetto nuovo = una voce qui + (se serve) un ramo di
            # disegno in _draw_shapes. Vedi _FX_STYLES in fondo alla classe.
            style = e.get("fx")
            if kind == "aa_hit":
                self._aa_hit(e)
                continue
            if kind == "unit_death":      # gia' gestito da deaths.from_events
                continue
            if kind and kind.startswith("ward_"):   # lumi e Spettrosonda
                self._ward_event(e, kind)
                continue
            if kind == "gold":
                self.deaths.add_gold(e, self.me)
                continue
            aa_poke = kind == "attack" and e.get("src") is not None
            if aa_poke and e.get("melee", False) and style in (None, "slash"):
                continue   # fendente disegnato all'impatto (aa_hit), sincronizzato col danno
            # Se la mossa non dichiara uno stile, per i colpi "da tiro" (proiettili e
            # auto-attacchi a distanza) si usa lo stile di default del TIPO: così ogni
            # Pokémon nuovo prende da solo un effetto a tema, senza doverlo taggare.
            if not style and (kind == "projectile"
                              or (kind == "attack" and not e.get("melee", False))):
                style = TYPE_DEFAULT_FX.get(e.get("mtype", "Normal"))
            handler = self._FX_STYLES.get(style) if style else None
            if (aa_poke and not e.get("melee", False) and e.get("tgt") is not None
                    and self.pos_of is not None):
                self._aa_ranged(e, col, handler)
                continue
            if kind == "projectile" and style in _LIFT_STYLES:
                e = self._lift_shot(e, style)
            if handler is not None:
                handler(self, e, col)
                continue
            if kind == "projectile":
                self._beam(e["a"], e["b"], col, width=0.5, life=0.30)
                self._splash(e["b"], 0.6, col, n=10)
            elif kind == "attack":                       # auto-attacco
                if e.get("melee", False):
                    self._slash(e["a"], e["b"], col)
                else:
                    self._beam(e["a"], e["b"], col, width=0.3, life=0.20)
                    self._splash(e["b"], 0.4, col, n=6)
            elif kind == "dash":
                self._beam(e["a"], e["b"], col, width=0.8, life=0.28)
                self._splash(e["b"], 0.8, col, n=14)
            elif kind == "area":
                r = e.get("radius", 1.5)
                self._shape(kind="ring", c=e["c"], r0=r * 0.25, r1=r, col=col, life=0.45, wd=0.22)
                self._splash(e["c"], r, col, n=26)
            elif kind == "zone":
                # Zona persistente (VerdeBufera): anelli lunghi che si sovrappongono
                # tick dopo tick, così il campo resta visibile e "vivo".
                r = e.get("radius", 2.5)
                self._shape(kind="ring", c=e["c"], r0=r * 0.7, r1=r, col=col, life=0.9, wd=0.26)
                self._shape(kind="ring", c=e["c"], r0=r * 0.3, r1=r * 0.65,
                            col=_lighten(col, 0.25), life=0.7, wd=0.18)
                self._splash(e["c"], r * 0.95, col, n=22)
            elif kind == "dive":
                self._shape(kind="ring", c=e["c"], r0=0.2, r1=1.4, col=type_color("Water"),
                            life=0.5, wd=0.18)
                self._splash(e["c"], 1.0, type_color("Water"), n=16)
            elif kind == "blink":   # teletrasporto: poof ai due capi
                for pt in (e["a"], e["b"]):
                    self._shape(kind="ring", c=pt, r0=0.1, r1=1.0, col=col, life=0.35, wd=0.16)
                    self._splash(pt, 0.8, col, n=12)
            elif kind == "cone":
                self._shape(kind="arc", o=e["o"], base=math.atan2(e["dir"][1], e["dir"][0]),
                            half=math.radians(e.get("angle", 45)), rng=e.get("range", 4),
                            col=col, life=0.28)
                self._cone(e["o"], e["dir"], e.get("range", 4), e.get("angle", 45), col)
            elif kind == "buff":
                self._shape(kind="ring", c=e["c"], r0=1.4, r1=0.3, col=col, life=0.5, wd=0.2)
                self._rise(e["c"], col)
            elif kind == "minion_shot":
                self._minion_shot(e)
            elif kind == "tower_shot":
                self._tower_shot(e)

    # --- attacco base dei Pokémon -------------------------------------------
    def _aa_ranged(self, e, col, handler) -> None:
        """Proiettile dell'attacco base a distanza: lo stile del Pokémon disegna
        la sua forma, ma la testa SEGUE il bersaglio alla velocita' del proiettile
        del motore (non vola piu' verso un punto fisso in tempo fisso). Gli
        spruzzi/anelli d'arrivo dello stile si scartano: l'impatto arriva con
        l'evento aa_hit, nel momento esatto del danno."""
        n_s, n_p = len(self.shapes), len(self.particles)
        if handler is not None:
            handler(self, e, col)
        new = self.shapes[n_s:]
        del self.shapes[n_s:]
        del self.particles[n_p:]
        kept = [s for s in new if s.get("kind") in _AA_TRAVEL and "a" in s and "b" in s
                and s.get("wait", 0.0) <= 0.06]
        if not kept:   # stile istantaneo (saetta, raggio): pallino d'energia del tipo
            seg = self._ab(e)
            if seg is None:
                return
            kept = [{"kind": "energy", "a": seg[:2], "b": seg[2:], "col": col, "life": 0.3,
                     "maxlife": 0.3, "sz": 0.13, "lift_a": 0.45, "lift_b": 0.42, "trail": 4}]
        eb = e.get("b") or kept[0]["b"]
        for s in kept:
            fly = _AA_TRAVEL[s["kind"]]
            if fly is None:
                fly = s.get("fly", 0.7)
            s["hom"] = {"tgt": e["tgt"], "src": e.get("src"), "spd": float(e.get("spd", 20.0)),
                        "off": (s["b"][0] - eb[0], s["b"][1] - eb[1]),
                        "head": list(s["a"]), "fly": fly, "age": 0.0}
            if len(self.shapes) < MAX_SHAPES:
                self.shapes.append(s)

    def _home(self, s, dt) -> bool:
        """Avanza la testa di una forma a ricerca; False = arrivata o persa."""
        h = s["hom"]
        h["age"] += dt
        p = self.pos_of(h["tgt"]) if self.pos_of is not None else None
        if p is None or h["age"] > _AA_HOMING_MAX:
            return False
        bx, by = p[0] + h["off"][0], p[1] + h["off"][1]
        s["b"] = (bx, by)
        hx, hy = h["head"]
        dx, dy = bx - hx, by - hy
        d = math.hypot(dx, dy)
        step = h["spd"] * dt
        if d <= step:
            return False   # arrivata: il colpo lo mostra aa_hit
        hx += dx / d * step
        hy += dy / d * step
        h["head"] = [hx, hy]
        ax, ay = s["a"]
        done = math.hypot(hx - ax, hy - ay)
        prog = done / max(1e-6, done + d - step)
        s["life"] = max(1e-3, s["maxlife"] * (1.0 - prog * h["fly"]))
        return True

    def _aa_hit(self, e) -> None:
        """Colpo a segno: il proiettile sparisce e compare la scintilla (+ il
        fendente in corpo a corpo) ancorata al bersaglio."""
        tgt, src = e.get("hit"), e.get("src")
        if self.shapes:
            self.shapes = [s for s in self.shapes
                           if not (s.get("hom") and s["hom"]["tgt"] == tgt
                                   and s["hom"]["src"] == src)]
        c = e.get("c")
        if c is None:
            return
        ang = None
        ps = self.pos_of(src) if (self.pos_of is not None and src is not None) else None
        if ps is not None and (c[0] - ps[0]) ** 2 + (c[1] - ps[1]) ** 2 > 1e-4:
            ang = math.atan2(c[1] - ps[1], c[0] - ps[0])
        mine = self.me is not None and src == self.me
        self.hits.add(tgt, c, type_color(e.get("mtype", "Normal")),
                      bool(e.get("melee", False)), ang, mine=mine,
                      crit=bool(e.get("crit")))
        if mine:
            self.dmg_numbers.add(e)   # numero del danno dei propri colpi (game/aa_feel)

    def _minion_shot(self, e) -> None:
        """Pallino d'energia dei minion a distanza: piccolo (caster) o un po' piu
        grosso (cannone), blu o rosso per squadra, che vola verso il bersaglio.
        Pallino OPACO e netto (niente particelle che lo seguono)."""
        seg = self._ab(e)
        if seg is None:
            return
        ax, ay, bx, by = seg
        col = MINION_SHOT_COLORS.get(e.get("team", 0), (230, 230, 230))
        big = e.get("big", False)
        life = 0.26
        self._shape(kind="energy", a=(ax, ay), b=(bx, by), col=col, life=life,
                    sz=0.2 if big else 0.15, lift_a=0.45, lift_b=0.45, trail=4)
        self._impact((bx, by - 0.45), col, 0.35 if big else 0.25, life)

    def _tower_shot(self, e) -> None:
        """Sfera d'energia della torre (stile LoL): proiettile OPACO molto piu
        grande, colorato per squadra, con un alone luminoso. Niente particelle."""
        seg = self._ab(e)
        if seg is None:
            return
        ax, ay, bx, by = seg
        col = TOWER_SHOT_COLORS.get(e.get("team", 0), (230, 230, 230))
        life = 0.36
        # parte dalla GEMMA in cima alla torre e colpisce il bersaglio al busto
        self._shape(kind="energy", a=(ax, ay), b=(bx, by), col=col, life=life,
                    sz=0.3, lift_a=structure_gfx.gem_height_tiles(), lift_b=0.45, trail=7)
        self._impact((bx, by - 0.45), col, 0.7, life)

    def _impact(self, c, col, r, wait) -> None:
        """Lampo + anello d'impatto, che compaiono quando il colpo arriva."""
        self._shape(kind="flash", c=c, r=r, col=col, life=0.16, wait=wait)
        self._shape(kind="ring", c=c, r0=r * 0.3, r1=r * 1.4, col=col, life=0.2,
                    wd=0.07, wait=wait)

    # --- libreria stili d'attacco (ricolorabili) ----------------------------
    # Ogni stile è un metodo (self, evento, colore) che traduce un evento della
    # sim in forme/particelle. Il colore arriva già tinto per tipo, quindi la
    # stessa forma si "ricolora" da sola a seconda della mossa che la usa.
    def _lift_shot(self, e, style):
        """Skillshot istantanea: ombra a terra sulla linea vera (quella che il
        motore usa per la hitbox) e copia dell'evento sollevata di SHOT_LIFT,
        che lo stile disegna all'altezza del busto."""
        seg = self._ab(e)
        if seg is None:
            return e
        ax, ay, bx, by = seg
        mode = _LIFT_STYLES[style]
        if mode == "head":   # stessa durata del volo dello stile (_emit_travel/_emit_arrow)
            life = {"leaf": 0.32, "flame": 0.32, "orb": 0.32, "shard": 0.32,
                    "arrow": 0.32, "arrow_big": 0.32 * 1.8}[style]
            sz = 0.36 if style != "arrow_big" else 0.5
        else:
            life = {None: 0.30, "bolt": 0.22, "jet": 0.26}[style]
            sz = 0.0
        self._shape(kind="shotshadow", a=(ax, ay), b=(bx, by), mode=mode, sz=sz,
                    col=(0, 0, 0), life=life)
        e = dict(e)
        e["a"] = (ax, ay - SHOT_LIFT)
        e["b"] = (bx, by - SHOT_LIFT)
        return e

    @staticmethod
    def _ab(e):
        """Estremi (a, b) di un evento da tiro, con fallback a bruciapelo."""
        a, b = e.get("a"), e.get("b")
        if a is None or b is None:
            return None
        ax, ay = a
        bx, by = b
        if (bx - ax) ** 2 + (by - ay) ** 2 < 1e-4:
            bx, by = ax + 0.6, ay       # colpo a bruciapelo: dai comunque una direzione
        return ax, ay, bx, by

    def _emit_arrow(self, e, col, scale=1.0):
        seg = self._ab(e)
        if seg is None:
            return
        ax, ay, bx, by = seg
        base = 0.22 if e.get("melee", False) or e.get("kind") == "attack" else 0.32
        self._shape(kind="arrow", a=(ax, ay), b=(bx, by), col=col,
                    life=base * (1.0 + 0.5 * (scale - 1)), ln=0.9 * scale, sc=scale)
        self._splash((bx, by), 0.35 * scale, col, n=int(6 * scale))

    def _fx_arrow(self, e, col):
        """Freccia scoccata: un dardo che vola da A a B (tiro o auto-attacco), con un
        piccolo impatto all'arrivo. Usata dalla linea di Decidueye (arcieri)."""
        self._emit_arrow(e, col, scale=1.0)

    def _fx_arrow_big(self, e, col):
        """Freccia enorme stile ultimate (Cucitombra): dardo lungo e spesso con scia."""
        self._emit_arrow(e, col, scale=2.6)

    def _emit_travel(self, e, col, kind, spin=False, trail=0, size=0.5, life=0.32):
        """Proiettile generico che viaggia da A a B con una forma dedicata (kind).
        Base comune per leaf/flame/orb/shard: cambia solo il disegno in _draw_shapes."""
        seg = self._ab(e)
        if seg is None:
            return
        ax, ay, bx, by = seg
        self._shape(kind=kind, a=(ax, ay), b=(bx, by), col=col, life=life,
                    sz=size, spin=spin)
        if trail:
            ang = math.atan2(by - ay, bx - ax)
            for i in range(trail):
                t = i / max(1, trail)
                x = ax + (bx - ax) * t
                y = ay + (by - ay) * t
                self._add(x + random.uniform(-0.1, 0.1), y + random.uniform(-0.1, 0.1),
                          -math.cos(ang) * random.uniform(0.3, 1.0),
                          -math.sin(ang) * random.uniform(0.3, 1.0),
                          random.uniform(0.15, 0.3), _lighten(col, 0.35), random.randint(2, 3))
        self._splash((bx, by), 0.4 * (size / 0.5), col, n=8)

    def _fx_leaf(self, e, col):
        """Erba (default): foglia/lama rotante che plana sul bersaglio."""
        self._emit_travel(e, col, "leaf", spin=True, trail=4, size=0.42)

    def _fx_flame(self, e, col):
        """Fuoco (default): cometa infuocata con scia di braci."""
        self._emit_travel(e, col, "flame", trail=8, size=0.55)

    def _fx_orb(self, e, col):
        """Sfera di energia (default per Spettro/Psico/Drago/Veleno…)."""
        self._emit_travel(e, col, "orb", trail=5, size=0.5)

    def _fx_shard(self, e, col):
        """Scheggia cristallina (default per Ghiaccio/Roccia/Terra/Acciaio)."""
        self._emit_travel(e, col, "shard", spin=True, trail=3, size=0.45)

    def _fx_bolt(self, e, col):
        """Elettro (default): saetta spezzata istantanea da A a B + scintille."""
        seg = self._ab(e)
        if seg is None:
            return
        ax, ay, bx, by = seg
        self._shape(kind="bolt", a=(ax, ay), b=(bx, by), col=col, life=0.22)
        self._splash((bx, by), 0.45, col, n=10)

    def _fx_drain(self, e, col):
        """Assorbimento (Gigassorbimento): particelle/motes che risalgono dal
        bersaglio fino al lanciatore, come la cura "a risucchio" dei giochi.
        L'evento è un proiettile (a=lanciatore, b=bersaglio): qui si inverte il
        flusso, dai motes che partono da B e convergono su A."""
        seg = self._ab(e)
        if seg is None:
            return
        ax, ay, bx, by = seg                       # a = lanciatore, b = bersaglio
        ang = math.atan2(ay - by, ax - bx)
        px, py = -math.sin(ang), math.cos(ang)     # perpendicolare al flusso
        self._splash((bx, by), 0.45, col, n=8)     # tocco iniziale sul bersaglio
        for _ in range(12):
            off = random.uniform(-0.55, 0.55)      # ventaglio dal lato del bersaglio
            sx, sy = bx + px * off, by + py * off
            self._shape(kind="orb", a=(sx, sy), b=(ax, ay), col=col,
                        life=random.uniform(0.35, 0.65),
                        sz=random.uniform(0.13, 0.22))
        self._rise((ax, ay), _lighten(col, 0.3))   # scintilla di cura sul lanciatore

    def _fx_jet(self, e, col):
        """Acqua (default): getto spesso (raggio migliorato) con spruzzi."""
        seg = self._ab(e)
        if seg is None:
            return
        ax, ay, bx, by = seg
        self._beam((ax, ay), (bx, by), col, width=0.45, life=0.26)
        self._splash((bx, by), 0.6, col, n=12)

    def _fx_arcbubble(self, e, col):
        """Bolla: una vera bolla che vola in ARCO (sale e ridiscende) verso il
        punto mirato, con un cerchio-bersaglio TELEGRAFATO che si chiude mentre la
        bolla è in volo; all'atterraggio (evento 'area' separato) fa il botto."""
        a, b = e.get("a"), e.get("b")
        if a is not None and b is not None:
            r = float(e.get("radius", 1.6))
            delay = float(e.get("delay", 0.55))
            self._shape(kind="target", c=b, r=r, col=col, life=delay)
            self._shape(kind="bubbleorb", a=a, b=b, col=col, life=delay,
                        sz=0.5, arc=2.6)
        else:   # impatto all'atterraggio
            c = e.get("c")
            if c is None:
                return
            r = float(e.get("radius", 1.6))
            self._shape(kind="ring", c=c, r0=r * 0.2, r1=r,
                        col=_lighten(col, 0.25), life=0.42, wd=0.2)
            self._splash(c, r * 0.75, col, n=18)

    def _fx_vortex(self, e, col):
        """Mulinello: vortice PERSISTENTE a terra per tutta la durata (un'unica
        forma che gira), con un tocco di spruzzi iniziali."""
        c = e.get("c")
        if c is None:
            return
        r = float(e.get("radius", 2.0))
        dur = float(e.get("dur", 1.5))
        self._shape(kind="vortex", c=c, r=r, col=col, life=dur)
        self._splash(c, r * 0.6, col, n=12)

    def _fx_smoke(self, e, col):
        """Muro di Fumo: nube grigia soffice e persistente (indipendente dal tipo).
        Anelli morbidi + sbuffi che oscurano la zona per tutta la durata."""
        c = e.get("c")
        if c is None:
            return
        r = float(e.get("radius", 2.5))
        # L'evento si ripete ogni tick: rinnova la nuvola solo quando la precedente
        # sta per sparire (niente sfarfallio di nuvolette ricreate a caso).
        for s in self.shapes:
            if (s["kind"] == "smokecloud" and s["c"] == tuple(c)
                    and s["life"] > 0.8):
                return
        puffs = []
        n = max(18, int(r * r * 4))
        for _ in range(n):
            ang = random.uniform(0, math.tau)
            rad = r * 0.75 * math.sqrt(random.random())
            puffs.append((math.cos(ang) * rad, math.sin(ang) * rad * 0.85,
                          random.uniform(0.85, 1.25) * (1.1 - 0.3 * rad / r),
                          random.uniform(0, math.tau), random.uniform(0.0, 1.0)))
        self._shape(kind="smokecloud", c=tuple(c), col=(70, 70, 76), life=1.2,
                    puffs=puffs)

    def _fx_flurry(self, e, col):
        """Zuffa: raffica di PUGNI che volano attorno al lanciatore (sfalsati nel
        tempo), più un'onda d'urto. Rende visibile l'attivazione della mossa."""
        c = e.get("c") or e.get("o")
        if c is None:
            return
        cx, cy = c
        r = float(e.get("radius", 2.0))
        lite = _lighten(col, 0.25)
        self._shape(kind="ring", c=c, r0=0.3, r1=r, col=lite, life=0.4, wd=0.22)
        n = max(6, int(r * 4))
        for i in range(n):
            ang = random.uniform(0, math.tau)
            dist = random.uniform(r * 0.4, r)
            bx, by = cx + math.cos(ang) * dist, cy + math.sin(ang) * dist
            self._shape(kind="punch", a=(cx, cy), b=(bx, by), col=col,
                        life=0.22, sz=0.42, wait=i * 0.03)
        self._splash(c, r * 0.8, col, n=16)

    # --- linea Roggenrola: roccia, sabbia, onde d'urto ----------------------
    def _dust(self, c, radius, n=10, col=DUST, speed=(0.8, 2.6)):
        """Sbuffi di polvere TRASLUCIDI che si allargano e svaniscono (forme
        'puff': le particelle normali sfumano verso il nero, sembrerebbero
        puntini scuri). Circa uno sbuffo ogni due unità di `n`."""
        cx, cy = c
        for _ in range(max(2, n // 2)):
            a = random.uniform(0, math.tau)
            r = random.uniform(0, radius)
            sp = random.uniform(*speed) * 0.5
            self._shape(kind="puff", c=(cx + math.cos(a) * r, cy + math.sin(a) * r * 0.7),
                        v=(math.cos(a) * sp, math.sin(a) * sp * 0.6 - 0.25),
                        r0=random.uniform(0.12, 0.2), r1=random.uniform(0.3, 0.5),
                        col=col, life=random.uniform(0.45, 0.8))

    def _debris(self, c, radius, n, col=ROCK_MID, life=(0.3, 0.5), size=(0.16, 0.26)):
        """Schegge di roccia che volano via dal centro (forme 'shard')."""
        cx, cy = c
        for _ in range(n):
            a = random.uniform(0, math.tau)
            d = random.uniform(radius * 0.5, radius)
            self._shape(kind="shard", a=(cx, cy), b=(cx + math.cos(a) * d, cy + math.sin(a) * d),
                        col=col, life=random.uniform(*life), sz=random.uniform(*size), spin=True)

    # --- Spiritomb: spiriti verde lime, Buio ----------------------------------
    def _wisps(self, c, radius, n, col=SPIRIT, rise=1.4):
        """Fiammelle-sbuffo che salgono (sbuffi traslucidi verdi che derivano in su)."""
        cx, cy = c
        for _ in range(n):
            a = random.uniform(0, math.tau)
            r = random.uniform(0, radius)
            self._shape(kind="puff", c=(cx + math.cos(a) * r, cy + math.sin(a) * r * 0.6),
                        v=(math.cos(a) * 0.3, -random.uniform(0.6, rise)),
                        r0=random.uniform(0.08, 0.14), r1=random.uniform(0.2, 0.34),
                        col=col, life=random.uniform(0.4, 0.75))

    def _fx_spiritshot(self, e, col):
        """Auto-attacco di Spiritomb: fiammella verde che vola al bersaglio."""
        seg = self._ab(e)
        if seg is None:
            return
        ax, ay, bx, by = seg
        self._shape(kind="shot", a=(ax, ay), b=(bx, by), col=SPIRIT, life=0.24, sz=0.2,
                    glow=0.45)
        self._wisps((bx, by), 0.25, 2)

    def _fx_spiritpick(self, e, col):
        """Spirito raccolto: lampo verde e fiammelle che salgono."""
        c = e.get("c")
        if c is None:
            return
        self._shape(kind="flash", c=c, r=0.5, col=SPIRIT_HI, life=0.16)
        self._shape(kind="ring", c=c, r0=0.15, r1=0.9, col=SPIRIT, life=0.35, wd=0.12)
        self._wisps(c, 0.4, 7, rise=2.2)

    def _fx_spiritawaken(self, e, col):
        """Risveglio (36/72/108): colonna di spiriti attorno a Spiritomb."""
        c = e.get("c")
        if c is None:
            return
        lvl = int(e.get("lvl", 1))
        self._shape(kind="flash", c=c, r=1.0 + 0.3 * lvl, col=SPIRIT_HI, life=0.25)
        for k in range(3):
            self._shape(kind="ring", c=c, r0=0.3, r1=1.4 + 0.5 * lvl, col=SPIRIT,
                        life=0.5, wd=0.16, wait=k * 0.12)
        self._wisps(c, 1.0 + 0.3 * lvl, 14 + 6 * lvl, rise=3.0)

    def _fx_spiritburst(self, e, col):
        """Spirito Vagante: gli spiriti esplodono attorno al bersaglio."""
        c = e.get("c")
        if c is None:
            return
        r = float(e.get("radius", 1.0))
        self._shape(kind="ring", c=c, r0=0.2, r1=r, col=SPIRIT, life=0.35, wd=0.18)
        self._shape(kind="ring", c=c, r0=0.1, r1=r * 0.6, col=SPIRIT_HI, life=0.25, wd=0.1)
        self._wisps(c, r * 0.8, 6 + int(r * 4))

    def _fx_spiritbeamhit(self, e, col):
        """Stordiraggio/Neropulsar/Finta: colpo sul bersaglio o contro un muro."""
        c = e.get("c")
        if c is None:
            return
        tint = SPIRIT if e.get("mtype") == "Ghost" else DARKV
        self._shape(kind="flash", c=c, r=0.45, col=_lighten(tint, 0.4), life=0.14)
        self._shape(kind="ring", c=c, r0=0.1, r1=0.8 if e.get("wall") else 0.6, col=tint,
                    life=0.3, wd=0.12)
        self._wisps(c, 0.3, 4, col=tint)

    def _fx_spiritbind(self, e, col):
        """Combo di Stordiraggio: stelline di stordimento su entrambi i bersagli."""
        for pt in e.get("pts", []):
            self._shape(kind="ring", c=pt, r0=0.7, r1=0.2, col=(250, 230, 120), life=0.4,
                        wd=0.14)
            self._wisps(pt, 0.3, 4, col=(250, 230, 120))
        if len(e.get("pts", [])) < 2:   # contro un muro: crepa di luce sul muro
            self._shape(kind="flash", c=e["c"], r=0.6, col=SPIRIT_HI, life=0.18)

    def _fx_painlink(self, e, col):
        c = e.get("c")
        if c is not None:
            self._shape(kind="ring", c=c, r0=0.2, r1=1.0, col=SPIRIT, life=0.3, wd=0.1)

    def _fx_painsplit(self, e, col):
        """Fine di Malcomune: gli HP si dividono (lampo su tutti i legati)."""
        for pt in e.get("pts", []):
            self._shape(kind="flash", c=pt, r=0.5, col=(240, 200, 255), life=0.2)
            self._shape(kind="ring", c=pt, r0=0.9, r1=0.2, col=(200, 120, 230), life=0.35,
                        wd=0.12)
            self._wisps(pt, 0.35, 5, col=(200, 140, 240))

    def _fx_spiritwarp(self, e, col):
        """Teletrasporto di Richiamo degli Spiriti / ritorno da Memento."""
        for i, key in enumerate(("a", "b")):
            pt = e.get(key)
            if pt is None:
                continue
            self._shape(kind="ring", c=pt, r0=0.1 if i else 0.9, r1=0.9 if i else 0.1,
                        col=SPIRIT, life=0.35, wd=0.14)
            self._wisps(pt, 0.5, 9, rise=2.4)

    def _fx_legioncast(self, e, col):
        c = e.get("c")
        if c is None:
            return
        self._shape(kind="flash", c=c, r=1.4, col=SPIRIT_HI, life=0.22)
        self._wisps(c, 1.0, 18, rise=2.8)

    def _fx_legionally(self, e, col):
        c = e.get("c")
        if c is not None:
            self._shape(kind="ring", c=c, r0=0.9, r1=0.3, col=SPIRIT_HI, life=0.4, wd=0.12)
            self._wisps(c, 0.4, 5)

    def _fx_legionfear(self, e, col):
        c = e.get("c")
        if c is not None:
            self._shape(kind="ring", c=c, r0=0.2, r1=0.9, col=DARKV, life=0.35, wd=0.14)
            self._wisps(c, 0.4, 6, col=DARKV)

    def _fx_memento(self, e, col):
        """Memento: Spiritomb si dissolve in un'onda d'ombra."""
        c = e.get("c")
        if c is None:
            return
        r = float(e.get("radius", 4.0))
        self._shape(kind="ring", c=c, r0=0.3, r1=r, col=DARKV, life=0.5, wd=0.3)
        self._shape(kind="ring", c=c, r0=0.2, r1=r * 0.7, col=SPIRIT, life=0.4, wd=0.12)
        self._wisps(c, 0.6, 12, col=DARKV_DK, rise=1.8)
        self._wisps(c, r * 0.8, 14, col=DARKV)

    def _fx_mementocurse(self, e, col):
        c = e.get("c")
        if c is not None:
            self._wisps(c, 0.35, 6, col=DARKV_DK, rise=1.0)
            self._shape(kind="ring", c=c, r0=0.8, r1=0.2, col=DARKV, life=0.4, wd=0.12)

    def _arrow_fall(self, cx, cy, radius, col, n, height=5.0):
        """Gruppo di frecce che cadono dentro un cerchio (pioggia di frecce)."""
        for _ in range(n):
            ang = random.uniform(0, math.tau)
            r = random.uniform(0, radius)
            gx = cx + math.cos(ang) * r
            gy = cy + math.sin(ang) * r
            sx = gx + random.uniform(-0.6, 0.6)
            sy = gy - height - random.uniform(0, 1.2)       # parte dall'alto
            self._shape(kind="arrow", a=(sx, sy), b=(gx, gy),
                        col=col, life=random.uniform(0.35, 0.55), ln=0.8)

    def _fx_arrow_rain(self, e, col):
        """Pioggia di Frecce: cerchio bersaglio a terra + frecce che piovono."""
        c = e.get("c")
        if c is None:
            return
        r = e.get("radius", 2.0)
        self._shape(kind="ring", c=c, r0=r, r1=r, col=col, life=0.5, wd=0.14)
        self._arrow_fall(c[0], c[1], r, col, n=max(4, int(r * 4)))
        self._splash(c, r, col, n=14)

    def _beam(self, a, b, col, width, life):
        self._shape(kind="beam", a=a, b=b, col=col, w=width, life=life)
        # goccioline lungo il getto
        ax, ay = a
        bx, by = b
        n = 10
        for i in range(n):
            t = i / n
            x = ax + (bx - ax) * t
            y = ay + (by - ay) * t
            self._add(x + random.uniform(-0.1, 0.1), y + random.uniform(-0.1, 0.1),
                      random.uniform(-0.8, 0.8), random.uniform(-0.8, 0.8),
                      random.uniform(0.15, 0.35), _lighten(col, 0.3), random.randint(2, 3))

    def _slash(self, a, b, col):
        """Fendente dell'auto-attacco corpo a corpo: arco breve sul bersaglio."""
        ax, ay = a
        bx, by = b
        ang = math.atan2(by - ay, bx - ax)
        self._shape(kind="slash", c=b, ang=ang, col=_lighten(col, 0.25), life=0.20, rng=0.9)
        self._splash(b, 0.5, col, n=8)

    def _fx_xscissor(self, e, col):
        """Forbice X: due fendenti incrociati a forma di X, centrati sul Pokémon."""
        c = e.get("c") or e.get("o")
        if c is None:
            return
        rng = float(e.get("radius", 2.0))
        lite = _lighten(col, 0.3)
        for ang in (math.pi / 4.0, -math.pi / 4.0):   # le due lame della X
            self._shape(kind="slash", c=c, ang=ang, col=lite, life=0.32, rng=rng)
        self._splash(c, rng * 0.8, col, n=20)

    def _fx_slash(self, e, col):
        """Fendente stretto davanti al lanciatore (Frustata/Codacciaio): un arco
        deciso proprio di fronte, non un cono pieno."""
        o = e.get("o")
        if o is None:
            return
        dx, dy = e.get("dir", (1.0, 0.0))
        rng = float(e.get("range", 3.0))
        ang = math.atan2(dy, dx)
        reach = rng * 0.55
        c = (o[0] + dx * reach, o[1] + dy * reach)
        self._shape(kind="slash", c=c, ang=ang, col=_lighten(col, 0.3),
                    life=0.26, rng=max(1.0, rng * 0.55))
        self._splash(c, rng * 0.4, col, n=10)

    def _splash(self, c, radius, col, n=14):
        cx, cy = c
        for _ in range(n):
            a = random.uniform(0, math.tau)
            r = random.uniform(0, radius)
            sp = random.uniform(1.5, 4.5)
            self._add(cx + math.cos(a) * r, cy + math.sin(a) * r,
                      math.cos(a) * sp, math.sin(a) * sp,
                      random.uniform(0.25, 0.5), col, random.randint(2, 3))

    def _cone(self, o, d, rng, angle, col):
        ox, oy = o
        base = math.atan2(d[1], d[0])
        half = math.radians(angle)
        for _ in range(24):
            a = base + random.uniform(-half, half)
            r = random.uniform(0, rng)
            sp = random.uniform(2.0, 5.0)
            self._add(ox + math.cos(a) * r, oy + math.sin(a) * r,
                      math.cos(a) * sp, math.sin(a) * sp,
                      random.uniform(0.2, 0.45), col, random.randint(2, 3))

    def _rise(self, c, col):
        cx, cy = c
        for _ in range(20):
            self._add(cx + random.uniform(-0.9, 0.9), cy + random.uniform(-0.3, 0.3),
                      random.uniform(-0.3, 0.3), random.uniform(-1.8, -0.8),
                      random.uniform(0.4, 0.75), _lighten(col, 0.3), random.randint(2, 3))

    # --- aggiornamento / disegno --------------------------------------------
    def update(self, dt: float) -> None:
        alive = []
        for pt in self.particles:
            pt[4] -= dt
            if pt[4] <= 0:
                continue
            pt[0] += pt[2] * dt
            pt[1] += pt[3] * dt
            pt[2] *= 0.90
            pt[3] *= 0.90
            alive.append(pt)
        self.particles = alive
        sh = []
        for s in self.shapes:
            if s.get("wait", 0.0) > 0.0:   # forma in attesa (stagger, es. raffica di pugni)
                s["wait"] -= dt
                sh.append(s)
                continue
            if "hom" in s:   # attacco base a distanza: segue il bersaglio
                if self._home(s, dt):
                    sh.append(s)
                continue
            s["life"] -= dt
            if s["life"] > 0:
                sh.append(s)
        self.shapes = sh
        self.hits.update(dt)
        self.dmg_numbers.update(dt)
        self.rhythm.update(dt)
        self.deaths.update(dt)

    def draw(self, surface, camera) -> None:
        ts = config.TILE_SIZE
        if self.deaths.dying:
            self.deaths.draw_deaths(surface, camera, ts)
        if self.shapes:
            self._draw_shapes(surface, camera, ts)
        if self.hits.hits:
            self.hits.draw(surface, camera, ts, self.pos_of)
        bg = (18, 20, 24)
        for x, y, _vx, _vy, life, maxlife, col, size in self.particles:
            sx, sy = camera.world_to_screen(x * ts, y * ts)
            f = max(0.0, min(1.0, life / maxlife))
            c = (int(bg[0] + (col[0] - bg[0]) * f),
                 int(bg[1] + (col[1] - bg[1]) * f),
                 int(bg[2] + (col[2] - bg[2]) * f))
            pygame.draw.circle(surface, c, (sx, sy), size)
        if self.dmg_numbers.nums:        # numeri del danno, sotto il solo "+oro"
            self.dmg_numbers.draw(surface, camera, ts, self.pos_of)
        if self.deaths.golds:            # "+oro" sopra tutto il resto
            self.deaths.draw_gold(surface, camera, ts)

    def _layer(self, name, surface):
        """Livello trasparente grande come `surface`, riusato e svuotato a ogni frame."""
        layer = getattr(self, name, None)
        if layer is None or layer.get_size() != surface.get_size():
            layer = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
            setattr(self, name, layer)
        else:
            layer.fill((0, 0, 0, 0))
        return layer

    def _draw_shapes(self, surface, camera, ts):
        # livelli riusati: allocare 648x360 SRCALPHA costa ~0.2 ms, svuotarlo ~0.02
        overlay = self._layer("_overlay", surface)
        under = None   # ombre a terra: layer a parte, se no l'alone del colpo le sovrascrive

        def S(wx, wy):
            return camera.world_to_screen(wx * ts, wy * ts)

        for s in self.shapes:
            if s.get("wait", 0.0) > 0.0:   # non ancora comparsa (stagger)
                continue
            f = max(0.0, min(1.0, s["life"] / s["maxlife"]))
            a = 230 if "hom" in s else int(230 * f)   # a ricerca: niente dissolvenza in volo
            col = s["col"]
            kind = s["kind"]
            if kind == "shotshadow":
                # ombra a terra di una skillshot sollevata (_lift_shot)
                if under is None:
                    under = self._layer("_under", surface)
                ax, ay = S(*s["a"])
                bx, by = S(*s["b"])
                if s["mode"] == "head":
                    t = 1 - f
                    cx, cy = ax + (bx - ax) * t, ay + (by - ay) * t
                    w = max(4, int(s["sz"] * ts * 1.6))
                    h = max(2, w // 3)
                    pygame.draw.ellipse(under, (12, 10, 14, 120),
                                        pygame.Rect(int(cx - w / 2), int(cy - h / 2), w, h))
                else:
                    pygame.draw.line(under, (12, 10, 14, int(90 * f)), (ax, ay), (bx, by), 3)
                continue
            if kind == "beam":
                ax, ay = S(*s["a"])
                bx, by = S(*s["b"])
                w = max(2, int(s["w"] * ts))
                pygame.draw.line(overlay, (*col, a // 3), (ax, ay), (bx, by), w + 5)
                pygame.draw.line(overlay, (*col, a), (ax, ay), (bx, by), w)
                pygame.draw.line(overlay, (*_lighten(col), a), (ax, ay), (bx, by), max(2, w // 2))
            elif kind == "ring":
                cx, cy = S(*s["c"])
                r = int((s["r0"] + (s["r1"] - s["r0"]) * (1 - f)) * ts)
                wd = max(2, int(s.get("wd", 0.18) * ts))
                pygame.draw.circle(overlay, (*_lighten(col), a), (cx, cy), max(1, r), wd)
            elif kind == "arc":
                ox, oy = S(*s["o"])
                base, half, rng = s["base"], s["half"], s["rng"] * ts
                pts = [(ox, oy)]
                steps = 12
                for i in range(steps + 1):
                    ang = base - half + (2 * half) * (i / steps)
                    pts.append((ox + math.cos(ang) * rng, oy + math.sin(ang) * rng))
                pygame.draw.polygon(overlay, (*col, a // 2), pts)
                pygame.draw.polygon(overlay, (*_lighten(col), a), pts, 2)
            elif kind == "slash":
                cx, cy = S(*s["c"])
                rng = s["rng"] * ts
                perp = s["ang"] + math.pi / 2
                grow = (1 - f) * 0.5 + 0.6
                dx, dy = math.cos(perp) * rng * grow, math.sin(perp) * rng * grow
                pygame.draw.line(overlay, (*col, a), (cx - dx, cy - dy), (cx + dx, cy + dy),
                                 max(2, int(0.18 * ts)))
            elif kind == "arrow":
                ax, ay = S(*s["a"])
                bx, by = S(*s["b"])
                sc = s.get("sc", 1.0)
                ang = math.atan2(by - ay, bx - ax)
                t = 1 - f                                   # avanzamento 0->1 nel tempo
                tipx = ax + (bx - ax) * t
                tipy = ay + (by - ay) * t
                ca, sa = math.cos(ang), math.sin(ang)
                px, py = -sa, ca                            # versore perpendicolare
                shaft = s.get("ln", 0.9) * ts
                tailx, taily = tipx - ca * shaft, tipy - sa * shaft
                lite = _lighten(col)
                if sc > 1.5:   # frecce grandi (ulti): alone/scia luminosa dietro la punta
                    pygame.draw.line(overlay, (*col, a // 3),
                                     (tailx, taily), (tipx, tipy), max(3, int(0.26 * sc * ts)))
                # asta
                pygame.draw.line(overlay, (*col, a), (tailx, taily), (tipx, tipy),
                                 max(2, int(0.08 * sc * ts)))
                # punta (triangolo)
                hl, hw = 0.30 * sc * ts, 0.17 * sc * ts
                basex, basey = tipx - ca * hl, tipy - sa * hl
                pygame.draw.polygon(overlay, (*lite, a), [
                    (tipx, tipy),
                    (basex + px * hw, basey + py * hw),
                    (basex - px * hw, basey - py * hw)])
                # impennaggio (due alette alla coda)
                fw, fb = 0.15 * sc * ts, 0.22 * sc * ts
                for sgn in (1, -1):
                    pygame.draw.line(overlay, (*lite, a), (tailx, taily),
                                     (tailx - ca * fb + px * fw * sgn,
                                      taily - sa * fb + py * fw * sgn),
                                     max(1, int(0.05 * sc * ts)))
            elif kind in ("leaf", "flame", "orb", "shard"):
                # Proiettili che viaggiano da A a B; la punta avanza nel tempo.
                ax, ay = S(*s["a"])
                bx, by = S(*s["b"])
                t = 1 - f
                cx = ax + (bx - ax) * t
                cy = ay + (by - ay) * t
                r = max(2, int(s.get("sz", 0.5) * ts))
                lite = _lighten(col)
                ang = math.atan2(by - ay, bx - ax)
                if s.get("spin"):
                    ang += (1 - f) * 10.0                   # rotazione nel volo
                ca, sa = math.cos(ang), math.sin(ang)
                px, py = -sa, ca
                if kind == "orb":
                    pygame.draw.circle(overlay, (*col, a // 3), (int(cx), int(cy)), int(r * 1.8))
                    pygame.draw.circle(overlay, (*col, a), (int(cx), int(cy)), r)
                    pygame.draw.circle(overlay, (*lite, a), (int(cx), int(cy)), max(1, r // 2))
                elif kind == "flame":
                    # cometa: alone + testa + lingua di fuoco all'indietro
                    pygame.draw.circle(overlay, (*col, a // 3), (int(cx), int(cy)), int(r * 1.9))
                    tail = [(cx + ca * r, cy + sa * r),
                            (cx + px * r * 0.7, cy + py * r * 0.7),
                            (cx - ca * r * 2.2, cy - sa * r * 2.2),
                            (cx - px * r * 0.7, cy - py * r * 0.7)]
                    pygame.draw.polygon(overlay, (*col, a), tail)
                    pygame.draw.circle(overlay, (*lite, a), (int(cx), int(cy)), max(1, int(r * 0.7)))
                elif kind == "leaf":
                    # foglia: rombo appuntito (lama)
                    pts = [(cx + ca * r * 1.6, cy + sa * r * 1.6),
                           (cx + px * r * 0.6, cy + py * r * 0.6),
                           (cx - ca * r * 1.6, cy - sa * r * 1.6),
                           (cx - px * r * 0.6, cy - py * r * 0.6)]
                    pygame.draw.polygon(overlay, (*col, a), pts)
                    pygame.draw.polygon(overlay, (*lite, a), pts, 2)
                else:  # shard: cristallo angolare
                    pts = [(cx + ca * r * 1.5, cy + sa * r * 1.5),
                           (cx + px * r * 0.8, cy + py * r * 0.8),
                           (cx - ca * r * 0.8, cy - sa * r * 0.8),
                           (cx - px * r * 0.8, cy - py * r * 0.8)]
                    pygame.draw.polygon(overlay, (*lite, a), pts)
                    pygame.draw.polygon(overlay, (*col, a), pts, 2)
            elif kind == "shot":
                # Proiettile OPACO (minion/torre): sfera piena netta che avanza
                # da A a B. Niente scia di particelle; dissolve solo a fine volo.
                ax, ay = S(*s["a"])
                bx, by = S(*s["b"])
                t = 1 - f
                cx = int(ax + (bx - ax) * t)
                cy = int(ay + (by - ay) * t)
                r = max(2, int(s.get("sz", 0.2) * ts))
                aa = 255 if f > 0.22 else int(255 * max(0.0, f / 0.22))
                glow = s.get("glow", 0.0)
                if glow > 0.0:
                    pygame.draw.circle(overlay, (*col, int(aa * 0.35 * glow)),
                                       (cx, cy), int(r * 1.8))
                    pygame.draw.circle(overlay, (*col, int(aa * 0.45 * glow)),
                                       (cx, cy), int(r * 1.35))
                pygame.draw.circle(overlay, (*_darken(col, 0.45), aa), (cx, cy), r)
                pygame.draw.circle(overlay, (*col, aa), (cx, cy), max(1, r - max(1, r // 5)))
                # luce in alto-sinistra (coerente con l'illuminazione del gioco)
                hr = max(1, r // 2)
                pygame.draw.circle(overlay, (*_lighten(col, 0.6), aa),
                                   (cx - r // 3, cy - r // 3), hr)
            elif kind == "energy":
                # Proiettile d'ENERGIA (minion/torre): testa luminosa a 3 strati
                # (alone, corpo, nucleo quasi bianco) che tremola, coda a cometa
                # e una scia di bolle che si spengono. Vola da A (sollevato di
                # lift_a tile, es. la gemma della torre) a B (lift_b, il busto).
                t = 1 - f
                la, lb = s.get("lift_a", 0.0), s.get("lift_b", 0.0)
                ax, ay = s["a"]
                bx, by = s["b"]

                def at(tt):
                    return S(ax + (bx - ax) * tt, ay - la + (by - lb - ay + la) * tt)

                cx, cy = at(t)
                r = max(2, int(s.get("sz", 0.2) * ts))
                lite = _lighten(col, 0.5)
                core = _lighten(col, 0.85)
                ex, ey = bx - ax, (by - lb) - (ay - la)
                n = math.hypot(ex, ey) or 1.0
                ux, uy = ex / n, ey / n
                # scia: bolle che rimpiccioliscono e sbiadiscono all'indietro
                trail = s.get("trail", 4)
                for i in range(trail, 0, -1):
                    tt = t - i * 0.045
                    if tt <= 0:
                        continue
                    px_, py_ = at(tt)
                    k_ = 1 - i / (trail + 1)
                    pygame.draw.circle(overlay, (*col, int(150 * k_)), (px_, py_),
                                       max(1, int(r * 0.75 * k_)))
                # alone che tremola
                fl = 1.0 + 0.12 * math.sin(s["life"] * 90.0)
                pygame.draw.circle(overlay, (*col, 70), (cx, cy), int(r * 2.0 * fl))
                pygame.draw.circle(overlay, (*col, 120), (cx, cy), int(r * 1.45 * fl))
                # coda a cometa dietro la testa
                pxu, pyu = -uy, ux
                tail = [(cx + pxu * r * 0.9, cy + pyu * r * 0.9),
                        (cx - ux * r * 3.2, cy - uy * r * 3.2),
                        (cx - pxu * r * 0.9, cy - pyu * r * 0.9)]
                pygame.draw.polygon(overlay, (*col, 210), tail)
                pygame.draw.circle(overlay, (*col, 255), (cx, cy), r)
                pygame.draw.circle(overlay, (*lite, 255), (cx, cy), max(1, int(r * 0.7)))
                pygame.draw.circle(overlay, (*core, 255),
                                   (cx - max(0, r // 5), cy - max(0, r // 5)),
                                   max(1, int(r * 0.38)))
                # due scintille che girano attorno alla testa
                for j in (0, math.pi):
                    sa_ = s["life"] * 40.0 + j
                    overlay.fill((*core, 230), pygame.Rect(
                        cx + int(math.cos(sa_) * r * 1.5), cy + int(math.sin(sa_) * r * 1.5), 1, 1))
            elif kind == "flash":
                # lampo d'impatto: disco chiaro che si allarga e svanisce
                cx, cy = S(*s["c"])
                rr = max(2, int(s["r"] * ts * (1.0 + 0.6 * (1 - f))))
                pygame.draw.circle(overlay, (*col, int(110 * f)), (cx, cy), rr)
                pygame.draw.circle(overlay, (*_lighten(col, 0.6), int(170 * f)), (cx, cy),
                                   max(1, rr // 2))
            elif kind == "target":
                # Cerchio-bersaglio telegrafato (Bolla): disco traslucido + anello
                # esterno fisso + anello interno che si chiude verso l'impatto.
                cx, cy = S(*s["c"])
                r = max(2, int(s["r"] * ts))
                lite = _lighten(col)
                pygame.draw.circle(overlay, (*col, int(55 * f)), (cx, cy), r)
                pygame.draw.circle(overlay, (*lite, a), (cx, cy), r, max(2, int(0.1 * ts)))
                ir = max(1, int(r * (1 - f)))   # 1-f = avanzamento verso l'atterraggio
                pygame.draw.circle(overlay, (*lite, a), (cx, cy), ir, max(2, int(0.08 * ts)))
            elif kind == "bubbleorb":
                # Bolla in ARCO: posizione a terra lerp A->B, altezza a parabola
                # (sale e ridiscende). Ombra a terra + bolla traslucida con riflesso.
                ax, ay = s["a"]
                bx, by = s["b"]
                t = 1 - f
                wx = ax + (bx - ax) * t
                wy = ay + (by - ay) * t
                hz = s.get("arc", 2.5) * 4.0 * t * (1 - t)   # altezza in tile (0 ai capi)
                gx, gy = S(wx, wy)                 # ombra a terra
                bxs, bys = S(wx, wy - hz)          # bolla sollevata
                r = max(3, int(s.get("sz", 0.5) * ts))
                lite = _lighten(col, 0.5)
                sh = pygame.Surface((r * 3, r * 2), pygame.SRCALPHA)
                pygame.draw.ellipse(sh, (0, 0, 0, int(70 * f)), sh.get_rect())
                overlay.blit(sh, (gx - r * 3 // 2, gy - r))
                pygame.draw.circle(overlay, (*_lighten(col, 0.25), 150), (bxs, bys), r)
                pygame.draw.circle(overlay, (*lite, 230), (bxs, bys), r, 2)
                pygame.draw.circle(overlay, (255, 255, 255, 220),
                                   (bxs - r // 3, bys - r // 3), max(1, r // 4))
            elif kind == "vortex":
                # Vortice che GIRA per tutta la durata: 3 braccia a spirale + anello
                # esterno + centro scuro, leggermente schiacciate (imbuto a terra).
                cx, cy = S(*s["c"])
                r = s["r"] * ts
                age = s["maxlife"] - s["life"]
                phase = age * 7.0
                vis = min(1.0, age / 0.15, s["life"] / 0.25)   # dissolvenza in/out
                av = int(200 * max(0.0, vis))
                lite = _lighten(col, 0.35)
                sq = 0.75   # schiacciamento verticale
                pygame.draw.ellipse(overlay, (*_darken(col, 0.4), int(av * 0.5)),
                                    pygame.Rect(int(cx - r), int(cy - r * sq),
                                                int(r * 2), int(r * 2 * sq)))
                for k in range(3):
                    pts = []
                    for i in range(11):
                        u = i / 10.0
                        rad = r * (0.12 + 0.88 * u)
                        ang = phase + k * (math.tau / 3) + u * 2.6
                        pts.append((cx + math.cos(ang) * rad,
                                    cy + math.sin(ang) * rad * sq))
                    if len(pts) > 1:
                        pygame.draw.lines(overlay, (*lite, av), False, pts,
                                          max(2, int(0.12 * ts)))
                pygame.draw.ellipse(overlay, (*lite, av),
                                    pygame.Rect(int(cx - r), int(cy - r * sq),
                                                int(r * 2), int(r * 2 * sq)),
                                    max(2, int(0.08 * ts)))
                pygame.draw.circle(overlay, (*_darken(col, 0.5), av),
                                   (cx, cy), max(2, int(r * 0.12)))
            elif kind == "smokecloud":
                # Nuvola di fumo: tante nuvolette grigio scuro tondeggianti che si
                # sovrappongono, ognuna con corpo scuro, mezzatinta e un lobo piu'
                # chiaro in alto a sinistra (luce); ondeggiano piano.
                cx, cy = S(*s["c"])
                age = s["maxlife"] - s["life"]
                vis = max(0.0, min(1.0, age / 0.35, s["life"] / 0.45))
                for dx, dy, pr, ph, sh in s["puffs"]:
                    wob = math.sin(age * 2.2 + ph)
                    px = cx + int((dx + 0.1 * wob) * ts)
                    py = cy + int((dy - 0.07 * math.cos(age * 1.7 + ph) - age * 0.1) * ts)
                    rr = max(6, int(pr * ts * (1.0 + 0.07 * wob)))
                    spr = _smoke_puff(rr - rr % 3, int(sh * 3))
                    spr.set_alpha(int(235 * vis))
                    overlay.blit(spr, (px - spr.get_width() // 2, py - spr.get_height() // 2))
            elif kind == "punch":
                # Pugno che vola: scia + nucleo chiaro, con stella d'impatto a fine corsa.
                ax, ay = S(*s["a"])
                bx, by = S(*s["b"])
                t = 1 - f
                cx = ax + (bx - ax) * t
                cy = ay + (by - ay) * t
                r = max(2, int(s.get("sz", 0.4) * ts))
                ang = math.atan2(by - ay, bx - ax)
                ca, sa = math.cos(ang), math.sin(ang)
                lite = _lighten(col, 0.55)
                tailx, taily = cx - ca * r * 2.2, cy - sa * r * 2.2
                pygame.draw.line(overlay, (*col, a), (tailx, taily), (cx, cy),
                                 max(2, int(0.12 * ts)))
                pygame.draw.circle(overlay, (*col, a), (int(cx), int(cy)), r)
                pygame.draw.circle(overlay, (*lite, a), (int(cx), int(cy)), max(1, r // 2))
                if t > 0.55:   # impatto: piccola stella
                    for sa2 in range(6):
                        aa2 = sa2 * math.tau / 6
                        ex = cx + math.cos(aa2) * r * 1.9
                        ey = cy + math.sin(aa2) * r * 1.9
                        pygame.draw.line(overlay, (*lite, a),
                                         (int(cx), int(cy)), (int(ex), int(ey)), 2)
            elif kind == "hexshell":
                # Ferroscudo: esagono metallico che si stringe sul Pokémon e brilla.
                cx, cy = S(*s["c"])
                t = 1 - f
                r = s["r"] * ts * (1.4 - 0.4 * min(1.0, t * 3))
                pts = [(cx + math.cos(k * math.tau / 6 + math.pi / 6) * r,
                        cy - 0.25 * ts + math.sin(k * math.tau / 6 + math.pi / 6) * r)
                       for k in range(6)]
                pygame.draw.polygon(overlay, (*col, int(60 * f)), pts)
                pygame.draw.polygon(overlay, (*_lighten(col, 0.5), a), pts, 2)
                k = int(t * 6) % 6   # bagliore che corre sui lati
                pygame.draw.line(overlay, (255, 255, 255, a), pts[k], pts[(k + 1) % 6], 2)
            elif kind == "puff":
                # Sbuffo di polvere: si allarga, deriva frenando e sbiadisce.
                age = s["maxlife"] - s["life"]
                u = age / s["maxlife"]
                drift = age * (1.0 - 0.5 * u)
                px, py = S(s["c"][0] + s["v"][0] * drift, s["c"][1] + s["v"][1] * drift)
                rr = max(1, int((s["r0"] + (s["r1"] - s["r0"]) * u) * ts))
                av = int(120 * f * min(1.0, age / 0.06))
                pygame.draw.circle(overlay, (*col, av), (px, py), rr)
                pygame.draw.circle(overlay, (*_lighten(col, 0.25), av // 2),
                                   (px - rr // 3, py - rr // 3), max(1, rr // 2))
            elif kind == "flash":
                cx, cy = S(*s["c"])
                pygame.draw.circle(overlay, (*col, int(230 * f)), (cx, cy), int(s["r"] * ts * (1.2 - 0.4 * f)))
            elif kind == "bolt":
                # saetta: polilinea spezzata da A a B (istantanea)
                ax, ay = S(*s["a"])
                bx, by = S(*s["b"])
                ang = math.atan2(by - ay, bx - ax)
                px, py = -math.sin(ang), math.cos(ang)
                dist = math.hypot(bx - ax, by - ay)
                seg = max(3, int(dist / (0.6 * ts) + 1))
                pts = []
                for i in range(seg + 1):
                    u = i / seg
                    jitter = 0 if i in (0, seg) else random.uniform(-0.22, 0.22) * ts
                    pts.append((ax + (bx - ax) * u + px * jitter,
                                ay + (by - ay) * u + py * jitter))
                lite = _lighten(col)
                pygame.draw.lines(overlay, (*col, a // 3), False, pts, max(3, int(0.22 * ts)))
                pygame.draw.lines(overlay, (*lite, a), False, pts, max(2, int(0.08 * ts)))
            elif kind in LINE_SHAPES:   # linee con grafica propria (game/fx_lines.py)
                LINE_SHAPES[kind](overlay, s, S, ts, f, a)
        if under is not None:
            surface.blit(under, (0, 0))
        surface.blit(overlay, (0, 0))

    # Registro degli stili d'attacco: nome ("fx" nel JSON / "attack_fx") -> handler.
    # Questa è la "libreria": per aggiungerne uno, scrivi un _fx_* qui sopra, una voce
    # qui, e (se è una forma nuova) un ramo di disegno in _draw_shapes.
    _FX_STYLES = {
        "arrow": _fx_arrow,
        "arrow_big": _fx_arrow_big,
        "arrow_rain": _fx_arrow_rain,
        "leaf": _fx_leaf,
        "flame": _fx_flame,
        "orb": _fx_orb,
        "shard": _fx_shard,
        "bolt": _fx_bolt,
        "jet": _fx_jet,
        "arcbubble": _fx_arcbubble,
        "vortex": _fx_vortex,
        "smoke": _fx_smoke,
        "flurry": _fx_flurry,
        "drain": _fx_drain,
        "slash": _fx_slash,
        "xscissor": _fx_xscissor,
        # Spiritomb
        "spiritshot": _fx_spiritshot,
        "spiritpick": _fx_spiritpick,
        "spiritawaken": _fx_spiritawaken,
        "spiritburst": _fx_spiritburst,
        "spiritbeamhit": _fx_spiritbeamhit,
        "spiritbind": _fx_spiritbind,
        "painlink": _fx_painlink,
        "painsplit": _fx_painsplit,
        "spiritwarp": _fx_spiritwarp,
        "legioncast": _fx_legioncast,
        "legionally": _fx_legionally,
        "legionfear": _fx_legionfear,
        "memento": _fx_memento,
        "mementocurse": _fx_mementocurse,
        # linee con grafica propria (game/fx_lines.py)
        **LINE_STYLES,
    }
