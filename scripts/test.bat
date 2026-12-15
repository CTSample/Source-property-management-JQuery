@echo off
cd /d "%~dp0.."
python -m unittest discover -s tests -p "test_*.py" -v || exit /b 1
if "%1"=="--ui" python tests\ui\run_ui.py
