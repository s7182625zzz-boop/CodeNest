@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYEXE=%~dp0runtime\python.exe"
if not exist "%PYEXE%" set "PYEXE=python.exe"
"%PYEXE%" mail_forwarder.py --stop
pause
