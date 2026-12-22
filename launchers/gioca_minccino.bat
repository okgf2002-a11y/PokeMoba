@echo off
REM Parte al liv.1 come MINCCINO (Normale, schermagliatore on-hit).
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/minccino.json
