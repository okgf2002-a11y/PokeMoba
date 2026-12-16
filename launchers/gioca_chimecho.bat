@echo off
REM CHIMECHO al liv.8 con la CHIMECHITE in borsa: scegli l'ultimate (Megaevoluzione /
REM Desiderio Curativo). Con il Desiderio, TIENI PREMUTO 10 s il tasto dello slot della
REM Chimechite: la prossima R sara' la Megaevoluzione (8 s di Mega Chimecho).
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/chingling.json --level 8 --item chimechite
