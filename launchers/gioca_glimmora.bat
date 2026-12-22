@echo off
REM Parte al liv.8 come GLIMMORA (6 cristalli, Fioritura Minerale).
REM R: Raggiometeora / Giardino di Cristallo.
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/glimmet.json --level 8
