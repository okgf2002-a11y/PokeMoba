@echo off
REM RAICHU (Elettro, passiva Parafulmine) al liv.8. R: Scarica (Ingaggio) / Megavolt (Distanza).
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/pichu.json --level 8 --pietra raichu
