@echo off
REM Parte al liv.8 come TOXAPEX (cupole contro i proiettili).
REM R: Barriera Corallina / Marea Tossica.
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/mareanie.json --level 8
