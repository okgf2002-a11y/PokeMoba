@echo off
REM MAWILE (Acciaio/Folletto, supporto con la presa), dal liv.8.
REM R: Fauci Serrate; premuta la Mawilite (200 oro) la R diventa la Megaevoluzione.
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/mawile.json --level 8
