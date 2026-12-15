@echo off
REM PICHU (Elettro) dal liv.1: Pikachu al liv.4 con i potenziamenti di Q/W/E tutti insieme.
REM Al liv.8 si sceglie lo stile dell'ultimate (Ingaggio / Distanza).
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/pichu.json
