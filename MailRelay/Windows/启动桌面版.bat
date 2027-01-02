@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYEXE=%~dp0runtime\pythonw.exe"
if not exist "%PYEXE%" set "PYEXE=pythonw.exe"
start "" "%PYEXE%" "%~dp0app_gui.py"
