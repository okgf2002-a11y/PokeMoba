@echo off
REM Parte al liv.1 come MAREANIE (Veleno/Acqua, supporto tank).
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/mareanie.json
