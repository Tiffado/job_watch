@echo off
rem Job Watch sur PC : double-cliquer pour ouvrir l'appli dans le navigateur.
rem Au premier lancement, installe l'environnement Python (.venv) avec Streamlit.
cd /d "%~dp0"
if not exist .venv\Scripts\streamlit.exe (
    echo Premiere installation de l'environnement Python...
    python -m venv .venv
    .venv\Scripts\python -m pip install --quiet -r pc_app\requirements.txt
)
.venv\Scripts\streamlit run pc_app\app.py --browser.gatherUsageStats false
pause
