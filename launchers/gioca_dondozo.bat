@echo off
REM DONDOZO con Tatsugiri (Acqua), gia' al liv.8. Senza --tatsugiri la forma si sceglie in base (1/2/3).
REM R a scelta: Marea / Maledizione.
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/dondozo.json --level 8
