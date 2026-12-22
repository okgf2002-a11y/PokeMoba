@echo off
REM POPPLIO > Brionne (liv.4) > Primarina (liv.8): assassina maga da mid (Acqua/Folletto), dal liv.8.
REM Passiva Spartito (3 Strofe = Finale); R: Assolo o Gran Finale.
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/popplio.json --level 8
