@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
title 多邮箱 Bark 转发监控
set "PYEXE=%~dp0runtime\python.exe"
if not exist "%PYEXE%" set "PYEXE=python.exe"
"%PYEXE%" mail_forwarder.py
echo.
pause
