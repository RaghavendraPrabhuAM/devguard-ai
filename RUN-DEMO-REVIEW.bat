@echo off
title DevGuard demo review
rem Reviews the built-in vulnerable demo pull request again. Start DevGuard first.
cd /d "%~dp0backend"
findstr /r /c:"^GEMINI_MODEL=." "%~dp0.env" >nul 2>nul || set GEMINI_MODEL=gemini-3.5-flash-lite
.venv\Scripts\python.exe -m app.demo --email demo@example.com
pause
