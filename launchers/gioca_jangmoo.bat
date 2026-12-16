@echo off
REM JANGMO-O (Drago) dal liv.1: Hakamo-o al liv.4, Kommo-o (Drago/Lotta) al liv.8.
REM Duellante split-pusher: Codice del Guerriero (Duello / in inferiorita' / da solo).
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/jangmoo.json
