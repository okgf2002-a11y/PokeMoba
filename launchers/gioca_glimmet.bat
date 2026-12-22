@echo off
REM Parte al liv.1 come GLIMMET (Roccia/Veleno, maga di controllo della zona).
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/glimmet.json
