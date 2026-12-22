@echo off
REM SNOVER > Abomasnow (liv.8): jungler mago da mischia (Erba/Ghiaccio), dal liv.8.
REM Passiva Bufera Personale; R: Grande Inverno o Velaurora.
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/snover.json --level 8
