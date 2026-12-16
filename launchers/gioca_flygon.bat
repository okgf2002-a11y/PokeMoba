@echo off
REM Parte al liv.8 come FLYGON (Terra/Drago, Spirito del Deserto).
REM R: Tempesta di Sabbia / Sabbiotomba Gigante.
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/trapinch.json --level 8
