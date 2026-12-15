@echo off
rem Start the server on 127.0.0.1 and open http://127.0.0.1:8085/
cd /d "%~dp0.."
if not exist data\propins.db python server\seed.py
python server\app.py
