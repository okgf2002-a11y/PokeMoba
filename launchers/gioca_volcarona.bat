@echo off
REM Parte al liv.8 come VOLCARONA (Braci, Corpodifuoco).
REM R: Risveglio Ancestrale (Slither Wing) / Protocollo Futuro (Iron Moth).
cd /d "%~dp0.."
python run_client.py --single --pokemon data/pokemon/larvesta.json --level 8
