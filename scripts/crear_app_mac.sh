#!/usr/bin/env bash
# =============================================================================
#  Crea JARVIS.app (icono en el Dock/Launchpad) que abre esta carpeta de JARVIS.
#  Uso:  bash scripts/crear_app_mac.sh [carpeta_destino]   (por defecto ~/Applications)
#  La app no copia el código: apunta a esta carpeta, así que no la muevas después
#  (si la mueves, vuelve a ejecutar este script).
# =============================================================================
set -euo pipefail
SRC_DIR="$(cd "$(dirname "$0")/.." && pwd)"
JARVIS_DIR="${JARVIS_DIR:-$SRC_DIR}"
DEST="${1:-$HOME/Applications}"
APP="$DEST/JARVIS.app"

mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$SRC_DIR/assets/JARVIS.icns" "$APP/Contents/Resources/JARVIS.icns"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>JARVIS</string>
  <key>CFBundleDisplayName</key><string>JARVIS</string>
  <key>CFBundleIdentifier</key><string>local.jarvis.assistant</string>
  <key>CFBundleVersion</key><string>3.0</string>
  <key>CFBundleShortVersionString</key><string>3.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>JARVIS</string>
  <key>CFBundleIconFile</key><string>JARVIS</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>JARVIS necesita el micrófono para escuchar «Hey Jarvis» y tus órdenes de voz.</string>
  <key>NSAppleEventsUsageDescription</key><string>JARVIS usa el Terminal para instalarse la primera vez.</string>
</dict>
</plist>
PLIST

cat > "$APP/Contents/MacOS/JARVIS" <<LAUNCH
#!/bin/bash
# Lanzador de JARVIS.app
JARVIS_DIR="$JARVIS_DIR"
LOG="\$HOME/Library/Logs/JARVIS.log"
export PATH="/opt/homebrew/bin:/usr/local/bin:\$PATH"
if [ ! -f "\$JARVIS_DIR/jarvis.py" ]; then
  osascript -e "display alert \"JARVIS\" message \"No encuentro la carpeta de JARVIS en \$JARVIS_DIR. Vuelve a crear la app con scripts/crear_app_mac.sh.\""
  exit 1
fi
cd "\$JARVIS_DIR"
if [ ! -x .venv/bin/python ] || [ ! -f .venv/.deps_installed ]; then
  osascript <<OSA
display dialog "Es la primera vez que abres JARVIS. Se abrirá el Terminal para instalar sus componentes (10-15 minutos). Cuando termine, vuelve a abrir JARVIS." buttons {"Cancelar", "Instalar"} default button "Instalar" cancel button "Cancelar" with title "JARVIS" with icon note
tell application "Terminal"
  activate
  do script "cd " & quoted form of "\$JARVIS_DIR" & " && bash install.sh && echo && echo '✔ Listo. Ya puedes cerrar esta ventana y abrir JARVIS.'"
end tell
OSA
  exit 0
fi
# Arranca Ollama si está instalado y no está en marcha (JARVIS también lo intenta).
if command -v ollama >/dev/null 2>&1 && ! pgrep -x ollama >/dev/null 2>&1; then
  (ollama serve >/dev/null 2>&1 &)
fi
echo "=== JARVIS \$(date) ===" >> "\$LOG"
exec ./.venv/bin/python jarvis.py >> "\$LOG" 2>&1
LAUNCH
chmod +x "$APP/Contents/MacOS/JARVIS"
command -v xattr >/dev/null 2>&1 && xattr -cr "$APP" 2>/dev/null || true
touch "$APP"
echo "✔ App creada: $APP"
echo "  Ábrela desde Launchpad o Finder. Si macOS la bloquea: clic derecho › Abrir."
