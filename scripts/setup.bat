@echo off
rem Seed the local database (synthetic data). Set PI_DEMO_PASSWORD first; see README.
cd /d "%~dp0.."
python server\seed.py %*
