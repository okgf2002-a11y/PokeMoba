"""Versione del gioco e repository delle GitHub Releases.

BUILD a zero vuol dire "copia di sviluppo" (python run_client.py o exe fatto in
casa con crea_exe.bat): niente controllo degli aggiornamenti. La GitHub Action
(.github/workflows/release.yml) parte quando in cima a data/news.json c'e' una
versione SERIE.N non ancora pubblicata: riscrive BUILD = SERIES_BASE + N
(tools/release_info.py) prima di creare l'exe, e pubblica la Release col tag
"v<BUILD>" (numerico: l'updater confronta quello) e il nome "PokéVictoria <name()>".

Versione mostrata: SERIE (decisa a mano, es. "3.0") + numero di patch:
patch = BUILD - SERIES_BASE. Per passare a una serie nuova
(es. 3.1 o 4.0) si cambiano SERIES e SERIES_BASE = numero dell'ultima build
della serie precedente.

RICOSTRUZIONI (REBUILDS): build in piu' della STESSA versione (es. un asset
dimenticato nella Release). L'updater confronta solo il numero di build, quindi
gli exe installati le scaricano, ma il nome resta quello della versione
precedente e le patch successive slittano di uno (build 8 = 3.1.0 ricostruita,
build 10 = 3.1.1). Per farne una: aggiungere qui la build nuova e fare push su
main (la Release parte anche per le modifiche a questo file).

HOTFIX (HOTFIXES): build d'emergenza che correggono la versione precedente senza
consumare un numero di patch: si chiamano come lei con un quarto numero
(build 16 = 3.4.0.1, una seconda di fila 3.4.0.2) e le patch successive slittano
di uno (build 17 = 3.4.1). Per farne una: aggiungere qui la build e mettere in cima
a data/news.json la voce "SERIE.N.K" (K = 1, 2...).
"""

BUILD = 0
REPO = "OWNER/REPO"          # "utente/nome-repo" su github.com
# Nomi del repo ammessi per gli aggiornamenti, a parita' di proprietario: se il repo
# cambia nome GitHub reindirizza l'API, ma gli allegati hanno l'indirizzo nuovo.
REPO_NAMES = ("PokeMoba", "PokeVictoria")
# File allegato a ogni Release. Resta il vecchio nome del gioco: e' quello che
# cercano gli exe gia' installati (fino alla 3.4.2).
ASSET = "PokeMoba.exe"
# Chiave PUBBLICA Ed25519 (64 cifre esadecimali) con cui l'updater verifica la firma
# dell'exe nuovo (game/updater.py). Vuota = firma non richiesta. Si genera con
#   python tools/release_sign.py setup
# (la privata va SOLO nel secret UPDATE_SIGNING_KEY dell'environment "release"
# del repo, mai mostrata ne' salvata). ATTENZIONE: gli exe
# pubblicati con la chiave impostata rifiutano le Release non firmate.
UPDATE_PUBKEY = "db61360c46f3c55824e68701c6680c293ebde6ae6473518a327e9f40c8844c92"
SERIES = "4.0"               # 4.0.0 = PokéVictoria (prima PokéMoba)
SERIES_BASE = 19             # build 19 = 4.0.0 (serie 3.4: build 15 = 3.4.0 ... build 18 = 3.4.2)
REBUILDS = ()                # build in piu' della stessa versione (vedi sopra)
HOTFIXES = ()                # build d'emergenza "SERIE.N.K" (es. 16 = 3.4.0.1)


def name() -> str:
    """Versione leggibile, es. "3.1.0" ("3.1 dev" per le copie di sviluppo)."""
    return name_of(BUILD)


def name_of(build: int) -> str:
    """Nome leggibile di una build qualunque (es. quella appena scaricata)."""
    if not build:
        return f"{SERIES} dev"
    hot, b = 0, build
    while b in HOTFIXES:         # hotfix di fila: quarto numero 1, 2...
        hot, b = hot + 1, b - 1
    shifted = sum(1 for x in (*REBUILDS, *HOTFIXES) if SERIES_BASE < x <= b)
    base = f"{SERIES}.{max(0, b - SERIES_BASE - shifted)}"
    return f"{base}.{hot}" if hot else base


def release_name_of(build: int) -> str:
    """Nome della GitHub Release: come name_of, ma le ricostruzioni dicono la build
    (es. "3.1.0 (build 9)"), cosi' le Release con la stessa versione si distinguono."""
    base = name_of(build)
    return f"{base} (build {build})" if build in REBUILDS else base


def label() -> str:
    return f"v{name()}" if BUILD else name()
