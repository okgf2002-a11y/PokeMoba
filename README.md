# PokéVictoria

![Icona di PokéVictoria](assets/ui/icon.png)

(fino alla versione 3.4.2 si chiamava PokéMoba)

MOBA 2D con i Pokémon, in stile League of Legends, da giocare **online tra amici** o
contro i bot. È un progetto personale **non commerciale**. Gli sprite vengono da PMD
SpriteCollab (CC BY-NC 4.0, vedi [CREDITS.md](CREDITS.md) e la schermata **Crediti**
nel menu).

## Cosa c'è

- **Due mappe**: 3v3 (100×100) e 5v5 (150×150). Ognuna ha 3 lane, il fiume, la
  giungla e due tane. Ci sono 3 torri per lane per lato e 1 nucleo. Il nucleo si
  scopre quando una lane di quella squadra resta senza torri.
- **Roster di 40 linee evolutive**, tutte data-driven (`data/pokemon/*.json`).
  - Mosse Q/W/E/R con 4 gradi (la R ne ha 3).
  - Evoluzioni ai livelli 4 e 8, alcune ramificate (per scelta, combinazione
    di mosse, oro o oggetto).
  - Potenziamenti delle mosse stile Unite.
  - Tipi ed efficacia (niente immunità: 0× vale 0,25×), danno fisico e speciale
    con STAB, livelli fino al 15.
- **Giungla viva**:
  - Campi neutrali.
  - Il **leggendario meteo** dal minuto 5: appena compare cambia il meteo e
    trasforma la giungla in 3 varianti (Sole, Pioggia, Vento). La sua tana è sul
    fiume, spostata verso la corsia bot.
  - **Sigilli**: ogni leggendario meteo sconfitto dà alla squadra un bonus
    permanente che si accumula (Groudon: Attacco e Att. Sp.; Kyogre:
    rigenerazione degli HP mancanti; Rayquaza: velocità). La prima squadra a 3
    Sigilli ottiene l'**Archeorisveglio** del terzo: ArcheoGroudon (le mosse
    fanno eruttare il terreno), ArcheoKyogre (grande scudo sotto metà HP) o Mega
    Rayquaza (dopo l'ultimate si corre e si attraversano le unità). Poi i
    leggendari danno solo oro, esperienza e meteo.
  - **Tana alta**, sul fiume verso la corsia top, aperta dall'inizio. Ospita in
    sequenza i custodi di Arceus e poi Arceus:
    - **Unown**: 2 ondate da 4 (2:30 e 6:00 nella 3v3, 3:00 e 7:00 nella 5v5).
      Ognuno dà alla squadra una **Lettera** (massimo 8): +3% di danno alle torri.
      Da 4 Lettere, colpire una torre evoca un piccolo Unown che la attacca.
    - **Regigigas**: una volta sola (9:00-14:00 nella 3v3, 12:00-19:00 nella 5v5).
      Lascia la **Chiave Regi**: chi la raccoglie ha 4 minuti per evocarlo (tasto
      V). Dopo il Lentoinizio carica la torre nemica più vicina, le dà una
      testata (40% degli HP massimi) e sparisce: i nemici possono evitarla solo
      sconfiggendolo prima.
    - **Arceus**: dal minuto 15 nella 3v3 e dal 20 nella 5v5, a tana libera; dà il
      buff *Giudizio*.
  - **Smite** per i jungler.
- **Oro e negozio**:
  - Catalogo a 3 livelli (`data/items.json`), con effetti in
    `engine/item_effects.py`.
  - 6 slot oggetto, acquisti solo in base.
- **Visione** (`engine/vision.py`, `engine/wards.py`), calcolata nel motore puro;
  online l'host manda a ogni squadra solo ciò che vede.
  - I **muri coprono la vista** (i pilastri delle mosse no). Raggi: Pokémon 9
    tile, torri 12, minion 6.
  - **Cespugli**: chi è dentro si vede solo con una fonte alleata nello stesso
    cespuglio o entro 2,6 tile.
  - **Slot visione** (tasto V, si cambia gratis dal negozio in base):
    - **Lume**: si pianta entro 5 tile, anche oltre un muro. Vede 7 tile per 2
      minuti, dopo 1 s è invisibile ai nemici, si rompe con 3 attacchi base. 2
      cariche (si parte con 1), ricarica da 150 s (liv.1) a 90 s (liv.15), massimo
      3 lumi a testa.
    - **Spettrosonda**: per 7 s scopre i lumi nemici entro 5,5 tile (si vedono, si
      attaccano e non danno più visione). Ricarica da 90 a 60 s.
    - La **Chiave Regi**, finché la si porta, prende il posto dello strumento.
  - **Lume Rivelatore** (consumabile, 75 oro, massimo 2, uno in piedi): visibile,
    permanente, 4 colpi, vede 6 tile e rivela e acceca i Lumi nemici entro 6.
  - Rompere un lume nemico dà 30 oro. Mosse e minion non toccano i lumi.
  - I bot piantano lumi, usano la Spettrosonda (jungler dal liv.6) e il Lume
    Rivelatore, e rompono i lumi che vedono.
- **Bot**: lane, jungler e supporto. Comprano oggetti, tornano in base, assediano
  il nucleo scoperto e vanno in roam.
- **Online WebRTC** senza server: i codici si scambiano su Discord o WhatsApp.
  - L'host è autoritativo.
  - Il client usa predizione e interpolazione.
  - Draft a turni: 3v3 uno a testa; 5v5 B1, R1 R2, B2 B3, R3 R4, B4 B5, R5.
    I bot scelgono a caso dopo i giocatori.
  - Guida per gli amici: [GIOCARE_ONLINE.md](GIOCARE_ONLINE.md).
- **LAN (vecchia modalità, resta come riferimento)**: dalla schermata Gioca,
  Ospita [H] / Unisciti con l'IP [J]; server dedicato con `python run_server.py`.
  Il codice è in `net/lan/` e verrà tolto quando l'online sarà collaudato.
- **Menu**: Gioca, Personalizzazione (nickname e immagine profilo), Crediti, Tier
  list (personale e "developer", ricavata da tornei di bot), Editor delle animazioni
  e Opzioni.

Il profilo si salva in `%APPDATA%\PokeMoba\profile.json`, fuori dalla cartella del
gioco. Gli avatar si riscaricano con `python tools/fetch_avatars.py`.

## Requisiti e installazione

- Python 3.11+ (sviluppato su 3.13)
- [pygame-ce](https://pyga.me/), [aiortc](https://github.com/aiortc/aiortc) (online)

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
pip install -r requirements-dev.txt   # solo per i test (pytest)
```

## Avvio

```bash
python run_client.py
```

Oppure fai doppio clic su `gioca.bat`. Dal menu: **Gioca**, poi scegli la mappa
(partita offline contro i bot) oppure **Ospita / Unisciti** per l'online.

Per partire subito in una partita offline (comodo per i test):

```bash
python run_client.py --single --map data/maps/map_5v5.json --pokemon data/pokemon/sneasel.json --level 8
```

Altre opzioni: `--item <id>` (ripetibile), `--armature fausta|infausta`,
`--oro minion|neutrali`, `--colore rosso|giallo|...`. I launcher di prova per ogni
Pokémon sono in [launchers/](launchers/), per esempio `launchers/gioca_weavile.bat`.

Altri strumenti:

- Test online su un solo PC: `python tools/net_local_test.py`.
- Motore Rust (`native/`): l'exe pubblicato lo usa sempre e senza non parte.
  Dal sorgente si compila con `python tools/build_native.py` (serve
  [Rust](https://rustup.rs) e `maturin`, vedi `requirements-build.txt`); se manca,
  il gioco gira in Python puro. Chi cambia in Python una funzione che esiste
  anche in Rust deve cambiarle entrambe: lo controlla `python tools/rust_parity.py`.
- Exe unico da mandare agli amici: `crea_exe.bat` (compila il motore e crea
  `dist\PokeVictoria.exe`).
- Installer: `crea_installer.bat` (crea `dist\PokeVictoria-Setup.exe` dall'exe, serve
  Inno Setup 6). Le Release su GitHub pubblicano l'installer da sole; il gioco
  installato si aggiorna poi da solo come prima.

## GitHub Actions

- **CI** (`.github/workflows/ci.yml`): i test (`pytest`) su ogni Pull Request verso
  `main` e su ogni push su `main`. Non crea exe né Release.
- **Release** (`.github/workflows/release.yml`): NON parte a ogni merge. Parte solo
  quando su `main` arriva una voce nuova in cima a `data/news.json`
  (`python -m game.news 3.0.N "Titolo" "punto"...`) con una versione non ancora
  pubblicata, oppure a mano da Actions → Release → Run workflow. Versione, tag
  (`v<build>`) e note della Release vengono da quella voce
  (`tools/release_info.py`).

## Comandi in partita

| Comando | Azione |
|---|---|
| Tasto destro | Muovi (percorso A*) |
| Tasto sinistro | Attacca un nemico; a terra = attack-move |
| `Maiusc` + sinistro | Attack-move solo sui Pokémon |
| `Q` `W` `E` `R` (tieni premuto) | Mira la mossa; rilascia o clic sinistro per lanciare, clic destro annulla |
| `Ctrl` + `Q` `W` `E` `R` | Assegna un punto grado alla mossa |
| `1` / `2` (in base) | Scegli il potenziamento o l'evoluzione in sospeso |
| `1`–`6` | Usa l'oggetto attivabile dello slot |
| `D` | Smite (solo offline, per ora) |
| `B` | Torna in base |
| `P` | Negozio (acquisti solo in base) |
| `S` | Ferma il Pokémon |
| `Y` | Blocca o sblocca la camera; mouse ai bordi per scorrere |
| `Spazio` (tenuto) | Ricentra la camera |
| Minimappa | Sinistro: sposta la camera. Destro: muovi lì |
| `Tab` / rotella | Cambia polarità (Magnezone, mentre miri) |
| `F11` / `F` | Schermo intero |
| `Esc` | Chiude il negozio; apre e chiude le opzioni (da lì si esce) |

La finestra si può ridimensionare. L'area di gioco resta fissa e uguale per tutti,
scalata con le bande nere, così nessuno vede più mappa degli altri.

## Struttura del progetto

```
engine/     Simulazione PURA (niente pygame): griglia, A*, visione, entità,
            match.py (ondate, torri, IA, combattimento, vittoria) + un mixin per
            ogni linea di Pokémon (engine/<pokemon>.py).
sim/        Comandi di input + passo a tick fisso.
game/       Client pygame: app, camera, renderer, map_renderer (mappa a layer
            pre-renderizzati), hud, negozio, scene/, sprites/, effetti *_fx.py.
net/        Online WebRTC: host autoritativo, snapshot per squadra, delta,
            predizione e interpolazione (vedi net/__init__.py).
            net/lan/ = vecchia modalità LAN UDP.
data/       Contenuti JSON: mappe, Pokémon, oggetti, tier list, animazioni.
tools/      Generatori di mappe, download di sprite e icone, torneo di bot per la
            tier list (tier_sim.py / tier_build.py), sincronizzazione animazioni.
assets/     Sprite PMD SpriteCollab, icone, UI.
launchers/  .bat di prova (un Pokémon già a un certo livello).
tests/      Test della logica pura.
```

Vincolo chiave: `engine/` e `sim/` non importano mai pygame. La stessa simulazione
gira così sull'host online e si testa senza grafica.

Le regole grafiche e lo storico dei passaggi visivi sono in [CLAUDE.md](CLAUDE.md).

## Test

```bash
python -m pytest tests/ -q
```

Senza pytest: `python -m unittest discover -s tests`.

## Mappe

Le mappe (`data/maps/map_3v3.json`, `map_5v5.json`) sono generate da script e
contengono:

- `tiles`: la griglia.
- `lanes`, `structures`, `camps`, `dens`, `spawns`: lane, strutture, campi, tane
  e punti di partenza.
- `puddle_spots`, `wind_passages`: i punti che cambiano col meteo.

Per rigenerarle dopo aver cambiato i parametri dei generatori:

```bash
python tools/gen_map_3v3.py
python tools/gen_map_5v5.py
```
