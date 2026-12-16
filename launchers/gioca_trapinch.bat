@echo off
REM TRAPINCH (Terra) dal liv.1: Vibrava (Terra/Drago) al liv.4, Flygon al liv.8.
REM Trappista: fosse di sabbia (Q), Trappoarena, Morso, Fossa.
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/trapinch.json
