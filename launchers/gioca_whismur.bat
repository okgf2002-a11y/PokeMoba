@echo off
REM WHISMUR > Loudred (liv.4) > Exploud (liv.8): tiratore fisico immobile (Normale), dal liv.8.
REM Passiva Volume (a 100 resta senza voce); R: Gran Concerto o Ondaboato.
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/whismur.json --level 8
