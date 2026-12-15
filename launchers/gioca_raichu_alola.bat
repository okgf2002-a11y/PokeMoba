@echo off
REM RAICHU DI ALOLA (Elettro/Psico, passiva Surfasfalto) al liv.8.
REM R: Cavalcaonda (Ingaggio, 12 tile nel fiume) / Psichico (Distanza).
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/pichu.json --level 8 --pietra alola
