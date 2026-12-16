@echo off
REM Parte al liv.8 come KOMMO-O (Drago/Lotta, Codice del Guerriero).
REM R: Anima Rimbombante / Arena del Guerriero.
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/jangmoo.json --level 8
