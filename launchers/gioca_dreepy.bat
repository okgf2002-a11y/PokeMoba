@echo off
REM DREEPY > Drakloak (liv.4) > Dragapult (liv.8): tiratore fisico (Drago/Spettro), dal liv.8.
REM Equipaggio: 1/2/3/4 Dreepy ai livelli 1/4/8/12; R: Stormo o Bombardamento.
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/dreepy.json --level 8
