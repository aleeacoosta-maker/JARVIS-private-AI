#!/usr/bin/env bash
# =============================================================================
#  J.A.R.V.I.S. · instalador para macOS y Linux
#  Uso:   bash install.sh            (instalación completa)
#         bash install.sh --check    (solo comprueba requisitos, no instala nada)
#         bash install.sh --no-model (no descarga el modelo de Ollama)
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")"

CHECK_ONLY=0; PULL_MODEL=1
for a in "$@"; do
  case "$a" in
    --check) CHECK_ONLY=1 ;;
    --no-model) PULL_MODEL=0 ;;
  esac
done
MODEL="${JARVIS_OLLAMA_MODEL:-qwen2.5:3b}"
OS="$(uname -s)"
ok()   { printf '  \033[32m✔\033[0m %s\n' "$1"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$1"; }
fail() { printf '  \033[31m✘\033[0m %s\n' "$1"; exit 1; }

echo "=============================================="
echo "  J.A.R.V.I.S. · Instalador ($OS)"
echo "=============================================="

# 0. macOS: Homebrew instala lo que falte (Python 3.12, Ollama, PortAudio)
if [ "$OS" = "Darwin" ] && [ $CHECK_ONLY -eq 0 ] && command -v brew >/dev/null 2>&1; then
  command -v python3.12 >/dev/null 2>&1 || { echo "→ Instalando Python 3.12 con Homebrew"; brew install python@3.12 || true; }
  command -v ollama >/dev/null 2>&1 || { echo "→ Instalando Ollama con Homebrew"; brew install ollama || true; }
fi

# 1. Python 3.10 – 3.12 (torch aún no siempre tiene ruedas para versiones más nuevas)
PY=""
for c in python3.12 /opt/homebrew/bin/python3.12 /usr/local/bin/python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1; then
    if "$c" -c 'import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,13) else 1)' 2>/dev/null; then PY="$c"; break; fi
  fi
done
[ -n "$PY" ] || fail "Necesitas Python 3.10–3.12. macOS: brew install python@3.12 · Linux: sudo apt install python3.12 python3.12-venv"
ok "Python: $($PY --version)"

# 2. PortAudio (micrófono)
if [ "$OS" = "Darwin" ]; then
  if command -v brew >/dev/null 2>&1; then
    if brew list portaudio >/dev/null 2>&1; then ok "PortAudio instalado"
    elif [ $CHECK_ONLY -eq 0 ]; then brew install portaudio && ok "PortAudio instalado"
    else warn "Falta PortAudio (se instalará con Homebrew)"; fi
  else
    warn "Homebrew no está instalado (https://brew.sh). sounddevice suele funcionar igualmente en macOS."
  fi
else
  if ldconfig -p 2>/dev/null | grep -q libportaudio; then ok "PortAudio instalado"
  else warn "Falta PortAudio: sudo apt install libportaudio2 portaudio19-dev (o el equivalente de tu distro)"; fi
fi

# 3. Ollama (IA local)
if command -v ollama >/dev/null 2>&1; then
  ok "Ollama instalado"
else
  warn "Ollama no está instalado: descárgalo en https://ollama.com/download (macOS: brew install ollama)"
fi

if [ $CHECK_ONLY -eq 1 ]; then
  echo; echo "Comprobación terminada (no se ha instalado nada)."; exit 0
fi

# 4. Entorno virtual + dependencias
if [ ! -d .venv ]; then
  echo "→ Creando entorno virtual .venv"
  "$PY" -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip wheel >/dev/null
echo "→ Instalando dependencias (la primera vez tarda varios minutos: torch y Whisper pesan ~1 GB)"
python -m pip install -r requirements.txt
touch .venv/.deps_installed
ok "Dependencias instaladas"

# 5. Modelo de IA local
if [ $PULL_MODEL -eq 1 ] && command -v ollama >/dev/null 2>&1; then
  if ! curl -s -o /dev/null http://127.0.0.1:11434 2>/dev/null; then
    (ollama serve >/dev/null 2>&1 &) ; sleep 3
  fi
  echo "→ Descargando modelo $MODEL (unos 2 GB, solo la primera vez)"
  ollama pull "$MODEL" || warn "No se pudo descargar el modelo; JARVIS lo intentará al arrancar"
fi

# 6. Comprobación rápida
python - <<'PY'
import importlib
for mod in ("numpy", "sounddevice", "faster_whisper", "edge_tts", "webview", "keyring"):
    try:
        importlib.import_module(mod)
        print(f"  ✔ {mod}")
    except Exception as e:
        print(f"  ! {mod}: {e}")
PY

echo
ok "Instalación completa."
echo "   Arrancar:   source .venv/bin/activate && python jarvis.py"
if [ "$OS" = "Darwin" ]; then
  bash scripts/crear_app_mac.sh "$HOME/Applications" >/dev/null && ok "JARVIS.app creada en ~/Applications (ábrela desde Launchpad o Spotlight)"
fi
