# -*- mode: python ; coding: utf-8 -*-
# Receta de PyInstaller para Jarvis (Windows, Python 3.12).
# Uso:  python -m PyInstaller --noconfirm --clean jarvis.spec
import glob
import os
import site

from PyInstaller.utils.hooks import collect_all

# True  -> abre una consola con los errores (usalo en las primeras pruebas)
# False -> version final, sin ventana negra
DEBUG_CONSOLE = True

# Solo se empaquetan las dos paginas. NO se incluyen accesos/, memory.json, config_jarvis.json
# ni AGENDA: son datos personales y Jarvis los crea vacios en cada PC.
datas = [
    ("hud.html", "."),
    ("orb.html", "."),
    ("theme_customizer.css", "."),
    ("theme_customizer.js", "."),
    ("settings_panel.css", "."),
    ("settings_panel.js", "."),
    ("accounts_panel.css", "."),
    ("accounts_panel.js", "."),
    ("hud_modern.css", "."),
    ("hud_modern.js", "."),
    ("VERSION", "."),
    ("assets", "assets"),
]
binaries = []
hiddenimports = [
    "ollama_boot",
    "agenda_bridge",
    "comms_hub",
    "document_engine",
    "games_norton",
    "hud_extras",
    "multi_agent",
    "outlook_bridge",
    "system_optimizer",
    "voice_engine",
    "moodle_account",
    "conversation_memory",
    "updater",
    "ai_providers",
    "keyring",
    "chrome_mcp",
    "dotenv",
    "docx",
    "pptx",
    "openpyxl",
    "fitz",
    "fastapi",
    "uvicorn",
    "pydantic",
]

# Paquetes con DLLs / modelos / datos que PyInstaller no siempre detecta solo
for pkg in (
    "webview",
    "faster_whisper",
    "ctranslate2",
    "openwakeword",
    "silero_vad",
    "onnxruntime",
    "_sounddevice_data",
    "edge_tts",
    "certifi",
    "av",
    "tokenizers",
    "huggingface_hub",
):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception as e:
        print(f"[spec] AVISO: no pude recoger '{pkg}': {e}")

# DLLs de CUDA (cuBLAS / cuDNN) de los paquetes pip "nvidia-*": se copian a la
# raiz para que Windows las encuentre
site_dirs = []
try:
    site_dirs.extend(site.getsitepackages())
except Exception:
    pass
try:
    user_site = site.getusersitepackages()
    if user_site and user_site not in site_dirs:
        site_dirs.append(user_site)
except Exception:
    pass

for sp in site_dirs:
    for dll in glob.glob(os.path.join(sp, "nvidia", "*", "bin", "*.dll")):
        binaries.append((dll, "."))

a = Analysis(
    ["jarvis.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "notebook"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Jarvis",
    debug=False,
    strip=False,
    upx=False,
    console=DEBUG_CONSOLE,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Jarvis",
)
