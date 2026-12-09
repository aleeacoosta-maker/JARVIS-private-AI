#!/bin/bash
set -e

cd "$(dirname "$0")"

echo "=================================================="
echo "  J.A.R.V.I.S. COMMAND CENTER · Lanzador macOS"
echo "=================================================="

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: Python 3 no está instalado. Instálalo desde https://www.python.org/downloads/macos/ o con 'brew install python@3.12'."
  read -r -p "Pulsa Enter para salir..."
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "[1/3] Creando entorno virtual local (.venv)..."
  python3 -m venv .venv
fi

source .venv/bin/activate

if [ ! -f ".venv/.deps_installed" ]; then
  echo "[2/3] Instalando dependencias de voz e IA en macOS (solo la primera vez)..."
  python -m pip install --upgrade pip
  python -m pip install -r requirements.txt
  touch .venv/.deps_installed
fi

if ! python -c "import sounddevice" >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    echo "Instalando driver de audio PortAudio con Homebrew..."
    brew install portaudio
    python -m pip install --force-reinstall sounddevice
  fi
fi

echo "[3/3] Iniciando J.A.R.V.I.S. Command Center..."
echo "Nota macOS: Si el sistema te pregunta '¿Permitir acceso al micrófono?', pulsa Permitir."
python jarvis.py
