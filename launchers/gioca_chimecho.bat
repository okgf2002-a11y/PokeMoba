@echo off
REM CHIMECHO al liv.8 con la CHIMECHITE in borsa: la R e' Desiderio Curativo. Premi il
REM tasto dello slot della Chimechite: per 10 s la R e' la Megaevoluzione (8 s di Mega
REM Chimecho). Ricarica della pietra 90 s.
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/chingling.json --level 8 --item chimechite
