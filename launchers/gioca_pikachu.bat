@echo off
REM PIKACHU al liv.8 con la PIETRATUONO in borsa: scegli lo stile dell'ultimate in base,
REM poi attiva la pietra (tasto dello slot): nel fiume Raichu di Alola, altrimenti Raichu.
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/pichu.json --level 8 --item thunder_stone
