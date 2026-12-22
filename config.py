"""Costanti globali del gioco.

Questo modulo contiene solo valori: può essere importato sia dalla simulazione
pura (engine/sim) sia dal client (game) senza creare dipendenze da pygame.
"""

# --- Mondo / griglia ---------------------------------------------------------
TILE_SIZE = 24          # dimensione di un tile in pixel (risoluzione nativa)
RENDER_SCALE = 3        # fattore di scaling della surface low-res sulla finestra

# --- Timing ------------------------------------------------------------------
TICK_RATE = 30          # tick di simulazione al secondo (server autoritativo)
TICK_DT = 1.0 / TICK_RATE
SNAPSHOT_RATE = 30      # snapshot di rete al secondo: uno per tick (a 20 partivano vecchi e irregolari)

# --- Finestra ----------------------------------------------------------------
WINDOW_WIDTH = 1280     # dimensione INIZIALE della finestra (ridimensionabile)
WINDOW_HEIGHT = 720
WINDOW_TITLE = "PokéVictoria"

# Risoluzione interna FISSA su cui si disegna il mondo (648x360 = 27x15 tile da
# 24 px, 16:9). Viene scalata per riempire la finestra mantenendo le proporzioni
# (lettera-box): così l'area di gioco visibile è la STESSA per tutti, a qualsiasi
# risoluzione o in fullscreen ("zoom fisso e uguale per tutti").
LOWRES_WIDTH = 648
LOWRES_HEIGHT = 360

# --- Movimento ---------------------------------------------------------------
# Velocità base in tile/secondo. La taratura precisa (lane base-base in 30-40s)
# arriva in Fase 2 con la mappa vera.
BASE_MOVE_SPEED = 3.6

# --- Camera ------------------------------------------------------------------
EDGE_SCROLL_MARGIN = 20     # px (in coordinate finestra) dai bordi per lo scroll
EDGE_SCROLL_SPEED = 400.0   # px/secondo di scorrimento camera

# --- Multiplayer (Fase 5) ----------------------------------------------------
DEFAULT_PORT = 50007
# Roster selezionabile in lobby (indice condiviso tra server e client).
ROSTER = [
    "data/pokemon/charmander.json",
    "data/pokemon/gastly.json",
    "data/pokemon/totodile.json",
    "data/pokemon/rowlet.json",
    "data/pokemon/snivy.json",
    "data/pokemon/nincada.json",
    "data/pokemon/poliwag.json",
    "data/pokemon/roggenrola.json",
    "data/pokemon/spiritomb.json",
    "data/pokemon/eevee.json",
    "data/pokemon/rookidee.json",
    "data/pokemon/charcadet.json",
    "data/pokemon/noibat.json",
    "data/pokemon/teddiursa.json",
    "data/pokemon/sneasel.json",
    "data/pokemon/mienfoo.json",
    "data/pokemon/duraludon.json",
    "data/pokemon/hatenna.json",
    "data/pokemon/magnemite.json",
    "data/pokemon/swinub.json",
    "data/pokemon/venonat.json",
    "data/pokemon/remoraid.json",
    "data/pokemon/flabebe.json",
    "data/pokemon/scyther.json",
    "data/pokemon/litten.json",
    "data/pokemon/delibird.json",
    "data/pokemon/pichu.json",
    "data/pokemon/chingling.json",
    "data/pokemon/jangmoo.json",
    "data/pokemon/trapinch.json",
    "data/pokemon/minccino.json",
    "data/pokemon/glimmet.json",
    "data/pokemon/dondozo.json",
    "data/pokemon/mareanie.json",
    "data/pokemon/larvesta.json",
    "data/pokemon/mawile.json",
    "data/pokemon/dreepy.json",
    "data/pokemon/snover.json",
    "data/pokemon/whismur.json",
    "data/pokemon/popplio.json",
]
DEFAULT_MAP = "data/maps/map_3v3.json"
# Mappe selezionabili dalla lobby (nome, percorso).
MAPS = [("3v3", "data/maps/map_3v3.json"), ("5v5", "data/maps/map_5v5.json")]

# --- Squadre -----------------------------------------------------------------
TEAM_COLORS = {
    0: (74, 136, 235),   # blu (base in basso a sinistra)
    1: (231, 86, 76),    # rosso (base in alto a destra)
}

# --- Partita (Fase 2, valori greybox da bilanciare) --------------------------
# Riferimento LoL (wiki ufficiale): prima ondata 0:30, poi ogni 30s (25s dai 14',
# 20s dai 30'); 3 melee + 3 caster per ondata, cannone ogni 3a ondata (dall'1:30).
# Qui accorciamo l'intervallo per partite LAN più ritmate.
FIRST_WAVE_TIME = 20.0      # quando parte la prima ondata
WAVE_INTERVAL = 25.0        # secondi tra un'ondata e l'altra
CANNON_EVERY = 3            # un minion cannone ogni N ondate
CANNON_EVERY_LATE = 2       # ...e ogni 2 ondate da CANNON_LATE_TIME in poi
CANNON_LATE_TIME = 900.0    # s: minuto 15
MELEE_PER_WAVE = 3          # minion corpo-a-corpo per lane per ondata
CASTER_PER_WAVE = 3         # minion caster (dalla distanza) per lane per ondata
MINION_SPAWN_GAP = 0.5      # ritardo tra un minion e il successivo nell'ondata

POKEMON_RESPAWN_TIME = 8.0  # respawn fisso in Fase 2 (cresce col livello in Fase 3)

# --- Oro e negozio (Fase 6) --------------------------------------------------
STARTING_GOLD = 500
GOLD_PASSIVE_PER_SEC = 3.0   # guadagno passivo nel tempo
GOLD_PASSIVE_START = 90.0    # s: l'oro passivo inizia a 1:30 (come in LoL)
# Minion cannone (d'assedio): oro base + 1/min fino a un tetto.
CANNON_GOLD_BASE = 50
CANNON_GOLD_PER_MIN = 1
CANNON_GOLD_MAX = 80
# Taglia delle uccisioni (punto 4): base + serie di uccisioni/morti + bonus.
KILL_BASE_BOUNTY = 300       # taglia base di un'uccisione
BOUNTY_MAX = 600             # tetto della taglia con la serie di uccisioni
BOUNTY_MIN = 150             # minimo della taglia con la serie di morti
KILL_STREAK_STEP = 0.15      # +15% per uccisione consecutiva (dalla 2ª)
DEATH_STREAK_STEP = 0.15     # -15% per morte consecutiva (dalla 2ª)
FIRST_BLOOD_BONUS = 100      # bonus al killer della prima uccisione
FIRST_BLOOD_ASSIST = 25      # bonus a ciascun assistente della prima uccisione
SHUTDOWN_FACTOR = 0.1        # 0,1 × (oro vittima − oro medio) al killer
SHUTDOWN_MAX = 700           # tetto della taglia sul vantaggio
ASSIST_SHARE = 0.5           # gli assistenti si dividono il 50% della taglia
GOLD_TOWER = 250
ASSIST_WINDOW = 10.0         # s: finestra per contare un assist
# Obiettivi (punto 6).
TOWER_GOLD_TEAM = 150        # oro a tutta la squadra per una torre
TOWER_GOLD_LOCAL = 100       # oro extra a chi era vicino alla torre
OBJECTIVE_NEAR_RADIUS = 8.0  # tile: raggio "vicino" per gli obiettivi
PLATE_GOLD = 120             # oro per placca, diviso tra i vicini
PLATE_COUNT = 5              # placche per torre
PLATE_WINDOW = 840.0         # s: le placche cadono solo nei primi 14 min
LEGENDARY_TEAM_GOLD = 300    # oro di squadra per un leggendario (meteo/Arceus)
COMEBACK_THRESHOLD = 3000    # oro di svantaggio oltre cui gli obiettivi neutrali raddoppiano
SHOP_RANGE = 6.0             # tile dalla base per poter usare il negozio
RECALL_TIME = 5.0            # secondi di canalizzazione del richiamo
RECALL_HEAL = 0.25           # cura all'arrivo in base (frazione degli HP max)

# --- Giungla, leggendari e meteo (Fase 7) ------------------------------------
WEATHER_FIRST_SPAWN = 300.0  # 5:00 - prima comparsa del leggendario meteo (e del suo meteo)
WEATHER_RESPAWN = 300.0      # ricompare 5 min dopo la sconfitta (meteo diverso)
ARCEUS_OPEN_3V3 = 900.0      # 15:00 - compare Arceus, se la tana alta è libera (3v3)
ARCEUS_OPEN_5V5 = 1200.0     # 20:00 - come sopra (5v5)
ARCEUS_RESPAWN = 360.0       # 6 min dopo la sconfitta
CAMP_RESPAWN = 120.0         # ricrescita dei campi neutrali (2 min)
JUDGMENT_DURATION = 180.0    # buff Giudizio (3 min)

NOTICE_TIME = 6.0            # s a schermo degli avvisi di tane, Sigilli e Chiave Regi

# Sigilli: premio permanente e cumulabile di ogni leggendario meteo sconfitto.
SEALS_FOR_AWAKENING = 3      # la prima squadra a 3 ottiene l'Archeorisveglio
SEAL_EARTH_POWER = 0.06      # Terra (Groudon): +6% Attacco e Att. Sp. per Sigillo
SEAL_SEA_REGEN = 0.005       # Mare (Kyogre): ogni secondo 0,5% degli HP mancanti per Sigillo
SEAL_SKY_SPEED = 0.04        # Cielo (Rayquaza): +4% velocità di movimento per Sigillo
# ArcheoGroudon: le mosse fanno eruttare il terreno sotto i nemici colpiti.
EARTH_ERUPT_DELAY = 0.6      # s tra il colpo e l'eruzione (si può schivare)
EARTH_ERUPT_RADIUS = 1.4     # tile
EARTH_ERUPT_BASE = 40        # danno speciale = base + per livello x livello
EARTH_ERUPT_PER_LEVEL = 10
EARTH_ERUPT_COOLDOWN = 5.0   # s tra due eruzioni sullo stesso bersaglio
# ArcheoKyogre: scendendo sotto la soglia di HP arriva un grande scudo.
SEA_SHIELD_THRESHOLD = 0.5
SEA_SHIELD_FRAC = 0.30       # scudo = 30% degli HP massimi
SEA_SHIELD_DURATION = 6.0
SEA_SHIELD_COOLDOWN = 60.0
# Mega Rayquaza: dopo l'ultimate si corre e si attraversano le unità.
SKY_RUSH_SPEED = 1.5         # moltiplicatore della velocità
SKY_RUSH_DURATION = 4.0

# Tana alta prima di Arceus: Unown e Regigigas (engine/high_den.py).
UNOWN_WAVES_3V3 = (150.0, 360.0)    # 2:30 e 6:00
UNOWN_WAVES_5V5 = (180.0, 420.0)    # 3:00 e 7:00
UNOWN_OFFSETS = ((-1.2, 0.0), (0.0, -1.2), (1.2, 0.0), (0.0, 1.2))   # posti attorno alla tana
UNOWN_HP = 320
UNOWN_DMG = 20
UNOWN_WAVE_SCALE = 0.8       # 2ª ondata: +80% di HP e danno
UNOWN_RANGE = 7.0            # tile: gittata
UNOWN_AGGRO = 4.5            # tile dal centro della tana: chi entra viene attaccato
UNOWN_COOLDOWN = 1.6
UNOWN_XP = 60
UNOWN_GOLD = 25
LETTERS_MAX = 8
LETTER_TOWER_DMG = 0.03      # danno alle torri per Lettera
LETTERS_FOR_ALLY = 4         # Lettere per evocare il piccolo Unown sulle torri
UNOWN_ALLY_TIME = 4.0
UNOWN_ALLY_COOLDOWN = 10.0   # s, per Pokémon
UNOWN_ALLY_PERIOD = 1.0      # s tra un colpo e l'altro (4 colpi in tutto)
UNOWN_ALLY_DMG = 20          # danno per colpo = base + per livello x livello
UNOWN_ALLY_DMG_LVL = 3
REGI_SPAWN_3V3 = 540.0       # 9:00
REGI_SPAWN_5V5 = 720.0       # 12:00
REGI_LEAVE_3V3 = 840.0       # 14:00 - se ne va
REGI_LEAVE_5V5 = 1140.0      # 19:00
REGI_HP = 7500
REGI_DMG = 125
REGI_XP = 600
REGI_KEY_GROUND = 30.0       # s in cui la Chiave Regi resta a terra
REGI_KEY_PICKUP = 0.8        # tile
REGI_KEY_TIME = 240.0        # 4 min per usarla
# Regigigas evocato con la Chiave.
REGI_ALLY_HP = 3500          # abbattibile in due o tre prima della testata (pochi secondi)
REGI_ALLY_SPEED = 3.0
REGI_ALLY_GOLD = 150         # a chi lo abbatte
REGI_ALLY_XP = 200
REGI_SLOW_TIME = 4.0         # Lentoinizio: durata...
REGI_SLOW_MULT = 0.3         # ...e velocità
REGI_CHARGE_SPEED = 11.0     # tile/s
REGI_CHARGE_FRAC = 0.40      # danno della testata: frazione degli HP massimi della torre
REGI_BOT_USE_RANGE = 14.0    # tile da una torre nemica: un bot usa la Chiave
REGI_BOT_SEEK_RANGE = 18.0   # tile: un bot va a raccogliere la Chiave

LEGENDARY_HP = 4200
LEGENDARY_DMG = 95
LEGENDARY_XP = 450
LEGENDARY_GOLD = 300        # oro di squadra (non più last-hit): vedi LEGENDARY_TEAM_GOLD
ARCEUS_HP = 11000
ARCEUS_DMG = 150
ARCEUS_XP = 750
ARCEUS_GOLD = 300           # oro di squadra (non più last-hit)
CAMP_HP = 900
CAMP_DMG = 42
CAMP_XP = 170               # campo piccolo (punto 9); un giro completo ~1160 XP
CAMP_GOLD_SMALL = 70        # campo piccolo (×4)
CAMP_GOLD_BIG = 90          # campo buff (×2)
CAMP_GOLD_PER_LEVEL = 0.02  # +2% di oro per livello medio dei giocatori
# Campi "grandi" (buff), più tosti e redditizi dei piccoli.
CAMP_BIG_MULT = 1.8         # hp/danno dei campi grandi
CAMP_BIG_REWARD_MULT = 240.0 / 170.0  # buff camp = 240 XP (solo XP)
# Guinzaglio dei campi: chi viene colpito insegue l'attaccante; se lo trascinano
# troppo lontano dalla tana (o resta senza combattere) torna indietro
# invulnerabile e recupera tutta la vita. Niente piu' farm gratis dalla distanza.
CAMP_SPEED = 3.3             # tile/s nell'inseguimento (i campioni ~3,5-3,9)
CAMP_LEASH = 5.0             # tile: distanza massima dalla tana (>= gittata max dei campioni)
CAMP_RESET_IDLE = 4.0        # s senza subire danni e senza bersaglio -> reset
CAMP_RETURN_SPEED_MULT = 1.6 # velocita' del ritorno alla tana
CAMP_RESET_REGEN = 0.25      # frazione degli HP max/s recuperata mentre torna
# Comportamento di ogni campo (engine/jungle.py, CAMP_SPECIES).
CARNIVINE_PULL_MIN = 3.0     # tile: chi lo colpisce da piu' lontano viene attirato
CARNIVINE_PULL_SPEED = 12.0  # tile/s della liana
CARNIVINE_PULL_CD = 8.0      # s tra due liane
SPIDER_WEB_SLOW = {"ariados": (0.70, 1.5), "spinarak": (0.85, 1.0)}  # (molt. vel., durata)
HOPPIP_SPEED = 4.3           # tile/s: piu' veloci dei campioni
HOPPIP_FLEE = 1.4            # s di fuga dopo un colpo
HOPPIP_FLEE_CD = 3.0         # s prima di poter scappare di nuovo
# Buff dei campi grandi (a chi da' l'ultimo colpo; chi uccide il portatore lo
# prende per il tempo che resta, come in LoL). Durano 90 s, persi morendo.
CAMP_BUFF_DURATION = 90.0
SLOWBRO_BUFF_HASTE = 20.0     # Slowbro: +20 velocita' di ricarica (ricariche -17%)
MAGMA_BURN_DUR = 3.0          # Magmortar: gli attacchi base bruciano per 3 s...
MAGMA_BURN_BASE = 4.0         # ...per (4 + 1 x livello) danni senza tipo al secondo
MAGMA_BURN_PER_LEVEL = 1.0    # (si rinnova a ogni colpo, non si cumula)
# Passiva Corpofunesto (linea Gastly): cariche d'anima.
SOUL_PER_KILL = 10
SOUL_PER_ASSIST = 5
SOUL_MAX = 100
# Passiva Distacco (linea Rowlet): colpo furtivo da nascosto.
DISTACCO_RANGE_BONUS = 2.5    # gittata extra dell'auto-attacco se nascosto
DISTACCO_BONUS_MULT = 1.6     # danno del primo colpo furtivo
DISTACCO_REVEAL_BLOCK = 1.0   # resta nascosto per 1s dopo il colpo

ARCEUS_PLATES = ["Fire", "Water", "Grass", "Electric", "Psychic", "Ghost", "Dragon", "Steel"]
# Moltiplicatori del meteo sui danni delle mosse.
WEATHER_DMG = {
    "sun":  {"Fire": 1.5, "Water": 0.5},
    "rain": {"Water": 1.5, "Fire": 0.5},
    "wind": {},
    "clear": {},
}
PUDDLE_SLOW = 0.65           # rallentamento nelle pozze per i non-Acqua
WIND_FLYING_SPEED = 1.35     # bonus velocità ai Volanti col Vento forte

# --- Ritmo partita / strutture (per partite da ~15-25 min, stile Wild Rift) --
# Il nucleo è invulnerabile finché la squadra ha più di questo numero di torri.
CORE_EXPOSE_TOWERS_LEFT = 0
# Il nucleo si scopre anche appena UNA lane (top/mid/bot) della squadra non ha piu torri
# vive: le altre torri non servono (le torri morte spariscono dal mondo).
CORE_OPEN_ON_EMPTY_LANE = True
TOWER_HP_OUTER = 2900       # torre esterna (tier 1)
TOWER_HP_INNER = 3900       # torre interna (tier 2), più vicina al nucleo
TOWER_DAMAGE = 110
# Gittata delle torri, definita in "unit" stile LoL (750) con 1 tile = 125 unit.
UNITS_PER_TILE = 125
TOWER_RANGE_UNITS = 750
TOWER_RANGE = TOWER_RANGE_UNITS / UNITS_PER_TILE   # = 6.0 tile
# Ingombro fisico della torre (tile): le unità non attraversano lo sprite.
TOWER_BLOCK_RADIUS = 0.85
CORE_HP = 9500
# I minion grattano le strutture (pressione lenta) ma cresce col tempo.
STRUCT_MINION_DMG_MULT = 0.5
# Le torri "scaldano": ogni colpo sullo stesso bersaglio aumenta il danno,
# così fare dive senza minion davanti è molto pericoloso.
TOWER_RAMP_PER_HIT = 0.28
TOWER_RAMP_MAX = 3.0
# I minion crescono col tempo: rompono gli stalli e fanno finire le partite
# (verso i 18-24 min diventano forti abbastanza da sfondare). Vita e danno
# contro minion e strutture crescono del 22%/min; il danno contro i campioni
# molto meno, cosi' a fine partita un'ondata non scioglie chi la difende.
MINION_SCALE_PER_MIN = 0.22
MINION_CHAMP_SCALE_PER_MIN = 0.07
# Il cannone e' l'unita' d'assedio: alle strutture fa il doppio degli altri.
CANNON_STRUCT_DMG_MULT = 1.0
# Oro e XP di corpo a corpo e a distanza crescono un po' col tempo (con tetto).
MINION_GOLD_PER_MIN = 0.5    # +0,5 oro/min...
MINION_GOLD_MAX_BONUS = 7    # ...fino a +7 (minuto 14)
MINION_XP_PER_MIN = 0.015    # +1,5% XP/min...
MINION_XP_MAX_BONUS = 0.25   # ...fino a +25% (minuto ~17)

# Visione (usata davvero in Fase 4 per la nebbia; qui solo come dato).
VISION_POKEMON = 9.0
VISION_TOWER = 12.0
VISION_MINION = 6.0

# --- Debug -------------------------------------------------------------------
SHOW_GRID_LINES = False
SHOW_PATH = True
SHOW_HP_BARS = True
