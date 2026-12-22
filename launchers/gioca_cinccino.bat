@echo off
REM Parte al liv.8 come CINCCINO (Abillegame: la Q colpisce 5 volte).
REM R: Coda Frenetica / Grandi Pulizie.
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/minccino.json --level 8
