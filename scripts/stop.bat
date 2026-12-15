@echo off
rem Stop the server: press Ctrl+C in its window, or use the line below.
for /f "tokens=5" %%p in ('netstat -ano ^| findstr "127.0.0.1:8085" ^| findstr LISTENING') do taskkill /PID %%p /F
