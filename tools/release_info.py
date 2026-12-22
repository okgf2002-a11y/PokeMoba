"""Dati della prossima Release, ricavati dalla voce piu' recente di data/news.json.

Usato da .github/workflows/release.yml: la Release si fa SOLO quando in cima alle
novita' c'e' una versione che non e' ancora stata pubblicata. La versione "SERIE.N"
decide il numero della build (BUILD = SERIES_BASE + N, vedi game/version.py) e
quindi il tag "v<BUILD>" che l'updater confronta.

    python tools/release_info.py            # stampa i dati
    python tools/release_info.py --notes    # scrive le note in notes.md
    python tools/release_info.py --github   # notes.md + version/build/tag in $GITHUB_OUTPUT
"""
from __future__ import annotations

import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from game import version  # noqa: E402


def build_of(ver: str) -> int:
    """'3.1.2' -> 10 con SERIES "3.1", SERIES_BASE 7 e REBUILDS (8,)
    (la patch parte da 0: 3.1.0 = 7, ricostruita come 8); '3.4.0.1' -> 16 con
    SERIES "3.4", SERIES_BASE 15 e HOTFIXES (16,).
    Errore se la serie non e' quella
    di game/version.py (per una serie nuova si cambiano SERIES e SERIES_BASE)."""
    rest = ver[len(version.SERIES) + 1:] if ver.startswith(version.SERIES + ".") else ""
    parts = rest.split(".")
    if not rest or len(parts) > 2 or not all(x.isdigit() for x in parts):
        raise ValueError(f"versione {ver!r} fuori dalla serie {version.SERIES}.N "
                         "(aggiorna SERIES/SERIES_BASE in game/version.py)")
    # L'ultima build con quel nome: con le ricostruzioni (version.REBUILDS) la
    # stessa versione puo' avere piu' build, e si pubblica la piu' recente.
    # Le hotfix "SERIE.N.K" esistono solo se la build e' in version.HOTFIXES.
    top = (version.SERIES_BASE + int(parts[0]) + len(version.REBUILDS)
           + len(version.HOTFIXES) + 1)
    builds = [b for b in range(version.SERIES_BASE, top) if version.name_of(b) == ver]
    if not builds:
        raise ValueError(f"versione {ver!r} senza build: una hotfix va aggiunta "
                         "a HOTFIXES in game/version.py")
    return max(builds)


def notes(entry: dict) -> str:
    lines = [f"**{entry.get('title', '')}**", ""]
    lines += [f"- {it}" for it in entry.get("items", [])]
    lines += ["", "**Download:** scarica ed esegui **PokeVictoria-Setup.exe**. Chi ha già "
              "il gioco riceve l'aggiornamento da solo all'avvio.", "",
              "<sub>PokeMoba.exe (il vecchio nome del gioco) è il file usato dall'aggiornamento automatico.</sub>"]
    return "\n".join(lines) + "\n"


def info(path: pathlib.Path = ROOT / "data" / "news.json") -> dict:
    news = json.loads(path.read_text(encoding="utf-8"))
    if not news:
        raise ValueError("data/news.json e' vuoto")
    top = news[0]
    build = build_of(top["version"])
    return {"version": top["version"], "build": build, "tag": f"v{build}",
            "notes": notes(top)}


def main() -> None:
    d = info()
    if "--github" in sys.argv or "--notes" in sys.argv:
        (ROOT / "notes.md").write_text(d["notes"], encoding="utf-8")
    if "--github" in sys.argv:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            for k in ("version", "build", "tag"):
                print(f"{k}={d[k]}", file=fh)
    print(f"versione {d['version']}  build {d['build']}  tag {d['tag']}")
    print(d["notes"])


if __name__ == "__main__":
    main()
