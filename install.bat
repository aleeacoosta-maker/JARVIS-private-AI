@echo off
REM Private-assist-Jarvis - instalador para Windows (doble clic)
REM Ejecuta install.ps1: instala Python y Ollama con winget si faltan, dependencias y accesos directos.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
pause
