#!/usr/bin/env python3
"""
Instalador de J.A.R.V.I.S. en un solo comando (solo usa la biblioteca estándar de Python).

  macOS / Linux:
    curl -fsSL https://raw.githubusercontent.com/alejandroacostaortega1-maker/JARVIS-private-AI/HEAD/instalar_jarvis.py | python3 -

  Windows (PowerShell o CMD):
    python -c "import urllib.request as u;exec(u.urlopen('https://raw.githubusercontent.com/alejandroacostaortega1-maker/JARVIS-private-AI/HEAD/instalar_jarvis.py').read())"

  O descargándolo antes:
    python3 instalar_jarvis.py [--dir CARPETA] [--url ZIP] [--no-model] [--no-deps] [--no-launcher]

Qué hace:
  1. Comprueba Python (3.10 – 3.13).
  2. Descarga el código de JARVIS (zip de GitHub) y lo descomprime en ~/JARVIS.
     Si ya existe, lo ACTUALIZA conservando tu configuración, agenda, memoria y voces.
  3. Crea un entorno virtual (.venv) e instala las dependencias.
  4. Descarga el modelo de IA local si tienes Ollama.
  5. Crea un acceso directo: JARVIS.app (macOS), acceso en el escritorio (Windows) o menú de apps (Linux).
"""
from __future__ import annotations

import argparse
import io
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

# ---------------------------------------------------------------------------
# Cambia esto por tu repositorio antes de publicar (usuario/repositorio).
# ---------------------------------------------------------------------------
REPO = os.environ.get("JARVIS_REPO", "alejandroacostaortega1-maker/JARVIS-private-AI")
BRANCH = os.environ.get("JARVIS_BRANCH", "HEAD")  # HEAD = rama principal del repositorio
DEFAULT_URL = f"https://github.com/{REPO}/archive/{BRANCH}.zip"
MODEL = os.environ.get("JARVIS_OLLAMA_MODEL", "qwen2.5:3b")

# Archivos y carpetas del usuario que una actualización NUNCA sobrescribe.
USER_DATA = {
    ".env", ".secrets_store.json", "config_jarvis.json", "memory.json", "contacts.json",
    "mobile_token.txt", "app_cache.json", "AGENDA", "Asignaturas", "_backup_jarvis",
    "accesos", "voces", ".venv",
}

SYSTEM = platform.system()  # Darwin | Windows | Linux
COLOR = sys.stdout.isatty() and SYSTEM != "Windows"


def say(msg: str, kind: str = "info") -> None:
    icons = {"ok": "✔", "warn": "!", "err": "✘", "info": "→"}
    colors = {"ok": "32", "warn": "33", "err": "31", "info": "36"}
    icon = icons.get(kind, "→")
    if COLOR:
        icon = f"\033[{colors[kind]}m{icon}\033[0m"
    print(f"  {icon} {msg}", flush=True)


def die(msg: str) -> None:
    say(msg, "err")
    sys.exit(1)


# ---------------------------------------------------------------------------
# 1. Requisitos
# ---------------------------------------------------------------------------
def find_python() -> str:
    """Devuelve un Python 3.10–3.13 para crear el entorno (puede no ser el que ejecuta esto)."""
    if (3, 10) <= sys.version_info[:2] <= (3, 13):
        return sys.executable
    candidates = ["python3.12", "python3.11", "python3.10", "python3.13"]
    if SYSTEM == "Windows":
        for v in ("3.12", "3.11", "3.10"):
            try:
                out = subprocess.run(["py", f"-{v}", "-c", "import sys;print(sys.executable)"],
                                     capture_output=True, text=True, timeout=20)
                if out.returncode == 0:
                    return out.stdout.strip()
            except (OSError, subprocess.TimeoutExpired):
                pass
    for c in candidates:
        path = shutil.which(c)
        if path:
            return path
    die("Necesitas Python 3.10–3.12. Descárgalo en https://www.python.org/downloads/ "
        "(macOS: brew install python@3.12)")
    return ""


# ---------------------------------------------------------------------------
# 2. Descarga e instalación de archivos
# ---------------------------------------------------------------------------
def download(url: str) -> bytes:
    if os.path.isfile(url):
        return Path(url).read_bytes()
    say(f"Descargando {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "JARVIS-installer"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read()
    except Exception as exc:  # noqa: BLE001
        die(f"No se pudo descargar JARVIS ({exc}). Revisa tu conexión o la URL del repositorio.")
    return b""


def project_root(extracted: Path) -> Path:
    """Localiza la carpeta que contiene jarvis.py dentro del zip (GitHub añade 'repo-main/')."""
    for path in sorted(extracted.rglob("jarvis.py"), key=lambda p: len(p.parts)):
        if (path.parent / "requirements.txt").exists():
            return path.parent
    die("El zip descargado no contiene JARVIS (no encuentro jarvis.py).")
    return extracted


def install_files(zip_bytes: bytes, dest: Path) -> bool:
    """Copia el código a `dest`. Devuelve True si era una actualización."""
    updating = (dest / "jarvis.py").exists()
    with tempfile.TemporaryDirectory() as tmp:
        try:
            zipfile.ZipFile(io.BytesIO(zip_bytes)).extractall(tmp)
        except zipfile.BadZipFile:
            die("El archivo descargado no es un zip válido.")
        src = project_root(Path(tmp))
        dest.mkdir(parents=True, exist_ok=True)
        for item in src.iterdir():
            target = dest / item.name
            if updating and item.name in USER_DATA and target.exists():
                continue  # nunca pisar datos del usuario
            if item.is_dir():
                shutil.copytree(item, target, dirs_exist_ok=True)
            else:
                shutil.copy2(item, target)
    for script in ("install.sh", "iniciar_mac.command", "scripts/crear_app_mac.sh"):
        p = dest / script
        if p.exists():
            p.chmod(p.stat().st_mode | 0o111)
    return updating


# ---------------------------------------------------------------------------
# 3. Entorno virtual y dependencias
# ---------------------------------------------------------------------------
def venv_python(dest: Path) -> Path:
    return dest / ".venv" / ("Scripts/python.exe" if SYSTEM == "Windows" else "bin/python")


def install_deps(dest: Path, base_python: str) -> None:
    vpy = venv_python(dest)
    if not vpy.exists():
        say("Creando entorno virtual (.venv)")
        subprocess.run([base_python, "-m", "venv", str(dest / ".venv")], check=True)
    if SYSTEM == "Darwin" and shutil.which("brew"):
        subprocess.run(["brew", "list", "portaudio"], capture_output=True).returncode == 0 or \
            subprocess.run(["brew", "install", "portaudio"])
    say("Instalando dependencias: la primera vez tarda varios minutos (torch y Whisper ocupan ~1 GB)")
    subprocess.run([str(vpy), "-m", "pip", "install", "--upgrade", "pip", "wheel", "-q"], check=True)
    res = subprocess.run([str(vpy), "-m", "pip", "install", "-r", str(dest / "requirements.txt")])
    if res.returncode != 0:
        die("Falló la instalación de dependencias. Revisa el mensaje de arriba "
            "(Linux: sudo apt install libportaudio2 portaudio19-dev python3-venv).")
    (dest / ".venv" / ".deps_installed").touch()
    say("Dependencias instaladas", "ok")


def pull_model() -> None:
    ollama = shutil.which("ollama")
    if not ollama:
        say("Ollama no está instalado: descárgalo en https://ollama.com/download "
            "y luego ejecuta: ollama pull " + MODEL, "warn")
        return
    say(f"Descargando el modelo de IA {MODEL} (~2 GB, solo la primera vez)")
    if subprocess.run([ollama, "pull", MODEL]).returncode == 0:
        say("Modelo listo", "ok")
    else:
        say("No se pudo descargar el modelo; JARVIS lo intentará al arrancar", "warn")


# ---------------------------------------------------------------------------
# 4. Acceso directo
# ---------------------------------------------------------------------------
def create_launcher(dest: Path) -> str:
    if SYSTEM == "Darwin":
        apps = Path.home() / "Applications"
        subprocess.run(["bash", str(dest / "scripts" / "crear_app_mac.sh"), str(apps)], check=False)
        return f"Abre JARVIS desde Launchpad o {apps / 'JARVIS.app'}"
    if SYSTEM == "Windows":
        bat = dest / "Iniciar JARVIS.bat"
        bat.write_text('@echo off\r\ncd /d "%~dp0"\r\nstart "" ".venv\\Scripts\\pythonw.exe" jarvis.py\r\n', encoding="utf-8")
        desktop = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"
        try:
            ps = (
                "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('" + str(desktop / "JARVIS.lnk") + "');"
                "$s.TargetPath='" + str(bat) + "';$s.WorkingDirectory='" + str(dest) + "';"
                "$s.IconLocation='" + str(dest / "assets" / "jarvis.ico") + "';$s.Save()"
            )
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, capture_output=True)
            return "Abre JARVIS con el acceso «JARVIS» de tu escritorio"
        except (OSError, subprocess.CalledProcessError):
            return f"Abre JARVIS con {bat}"
    apps_dir = Path.home() / ".local" / "share" / "applications"
    apps_dir.mkdir(parents=True, exist_ok=True)
    (apps_dir / "jarvis.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=JARVIS\nComment=Asistente de voz local\n"
        f"Exec=sh -c 'cd \"{dest}\" && .venv/bin/python jarvis.py'\n"
        f"Icon={dest / 'assets' / 'jarvis_icon.png'}\nTerminal=false\nCategories=Utility;\n",
        encoding="utf-8",
    )
    return "Abre JARVIS desde el menú de aplicaciones"


# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Instala o actualiza J.A.R.V.I.S.")
    ap.add_argument("--dir", default=str(Path.home() / "JARVIS"), help="carpeta de instalación (por defecto ~/JARVIS)")
    ap.add_argument("--url", default=DEFAULT_URL, help="zip a instalar (URL o ruta local)")
    ap.add_argument("--no-deps", action="store_true", help="no crear .venv ni instalar dependencias")
    ap.add_argument("--no-model", action="store_true", help="no descargar el modelo de Ollama")
    ap.add_argument("--no-launcher", action="store_true", help="no crear el acceso directo")
    args = ap.parse_args(argv if argv is not None else [a for a in sys.argv[1:] if a != "-"])

    print("\n  ==============================================")
    print("    J.A.R.V.I.S. · instalador")
    print("  ==============================================")
    base_python = find_python()
    say(f"Python: {base_python}", "ok")
    if "TU_USUARIO" in args.url:
        die("Este instalador aún no apunta a ningún repositorio. Edita REPO en instalar_jarvis.py "
            "o usa --url con el enlace del zip.")

    dest = Path(args.dir).expanduser().resolve()
    updating = install_files(download(args.url), dest)
    say(("Actualizado" if updating else "Instalado") + f" en {dest}" +
        (" (tu configuración se ha conservado)" if updating else ""), "ok")

    if not args.no_deps:
        install_deps(dest, base_python)
    if not args.no_model:
        pull_model()
    how = f"cd \"{dest}\" && .venv/bin/python jarvis.py"
    if not args.no_launcher:
        how = create_launcher(dest)

    print()
    say("¡Listo!", "ok")
    say(how)
    say("Primera vez: acepta el permiso de micrófono y di «Hey Jarvis».")


if __name__ == "__main__":
    main()
