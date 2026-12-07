@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Starting transcriber tray... / Zapusk v tree...
echo.
".venv\Scripts\pythonw.exe" -m transcriber.tray
