@echo off
REM CHINGLING (Psico, supporto) dal liv.1: Chimecho al liv.8. Potenziamenti di Q/W/E ai liv.5/6/7.
REM R al liv.8: Desiderio Curativo (Megaevoluzione solo con la Chimechite).
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/chingling.json
