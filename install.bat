@echo off
REM ===========================================================================
REM  J.A.R.V.I.S. - instalador para Windows
REM  Uso: doble clic, o en CMD:  install.bat   (install.bat --check solo comprueba)
REM ===========================================================================
setlocal EnableExtensions
cd /d "%~dp0"
chcp 65001 >nul
echo ==============================================
echo   J.A.R.V.I.S. - Instalador (Windows)
echo ==============================================

set "PY="
for %%V in (3.12 3.11 3.10) do (
  if not defined PY (
    py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
  )
)
if not defined PY (
  python -c "import sys; sys.exit(0 if (3,10)<=sys.version_info[:2]<=(3,13) else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo [X] Necesitas Python 3.10-3.12: https://www.python.org/downloads/windows/  (marca "Add to PATH")
  pause & exit /b 1
)
echo [OK] Python encontrado: %PY%

where ollama >nul 2>&1 && (echo [OK] Ollama instalado) || (echo [!] Instala Ollama: https://ollama.com/download)

if /I "%~1"=="--check" (
  echo Comprobacion terminada, no se ha instalado nada.
  pause & exit /b 0
)

if not exist ".venv" (
  echo Creando entorno virtual .venv ...
  %PY% -m venv .venv || (echo [X] No se pudo crear el entorno virtual & pause & exit /b 1)
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip wheel
echo Instalando dependencias (varios minutos la primera vez)...
python -m pip install -r requirements.txt || (echo [X] Fallo instalando dependencias & pause & exit /b 1)
type nul > .venv\.deps_installed

where ollama >nul 2>&1 && ollama pull qwen2.5:3b

> "Iniciar JARVIS.bat" echo @echo off
>> "Iniciar JARVIS.bat" echo cd /d "%%~dp0"
>> "Iniciar JARVIS.bat" echo call .venv\Scripts\activate.bat
>> "Iniciar JARVIS.bat" echo start "" pythonw jarvis.py

echo.
echo [OK] Instalacion completa. Abre JARVIS con "Iniciar JARVIS.bat".
echo      Para un .exe: .venv\Scripts\python -m pip install pyinstaller ^&^& .venv\Scripts\python -m PyInstaller --noconfirm --clean jarvis.spec
pause
