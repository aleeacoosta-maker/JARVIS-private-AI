"""Actualizaciones de Private-assist-Jarvis desde GitHub.

* check_for_update(): compara el archivo VERSION local con el del repositorio.
* apply_update(): si la instalación es un clon de git hace `git pull --ff-only`;
  si no, descarga el zip del repositorio y sustituye el código conservando los
  datos del usuario (configuración, agenda, memoria, voces...). Si cambia
  requirements.txt reinstala las dependencias.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from typing import Any

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get("JARVIS_REPO", "aleeacoosta-maker/JARVIS-private-AI")
RAW = f"https://raw.githubusercontent.com/{REPO}/HEAD"
ZIP_URL = f"https://github.com/{REPO}/archive/HEAD.zip"
UA = {"User-Agent": "Private-assist-Jarvis-updater"}


def local_version() -> str:
    try:
        with open(os.path.join(BASE_DIR, "VERSION"), encoding="utf-8") as fh:
            return fh.read().strip() or "0.0.0"
    except OSError:
        return "0.0.0"


def _parse(v: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", v or "")[:3]]
    return tuple(nums + [0] * (3 - len(nums)))


def _get(url: str, timeout: float = 8.0) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as resp:
        return resp.read()


def _release_notes(changelog: str, version: str) -> list[str]:
    """Primeras viñetas de la sección de esa versión en CHANGELOG.md."""
    m = re.search(rf"^## \[{re.escape(version)}\].*?$(.*?)(?=^## \[|\Z)", changelog, re.M | re.S)
    if not m:
        return []
    notes = [ln.strip()[2:].strip() for ln in m.group(1).splitlines() if ln.strip().startswith("- ")][:6]
    return [re.sub(r"[*`_]{1,2}", "", n) for n in notes]  # sin marcas de Markdown


def check_for_update() -> dict[str, Any]:
    current = local_version()
    if getattr(sys, "frozen", False):
        return {"available": False, "current": current, "error": "Versión empaquetada: descarga la nueva desde GitHub."}
    try:
        latest = _get(f"{RAW}/VERSION").decode("utf-8").strip()
    except Exception as exc:
        return {"available": False, "current": current, "error": f"No se pudo comprobar ({exc})."}
    notes: list[str] = []
    if _parse(latest) > _parse(current):
        try:
            notes = _release_notes(_get(f"{RAW}/CHANGELOG.md").decode("utf-8"), latest)
        except Exception:
            notes = []
    return {"available": _parse(latest) > _parse(current), "current": current, "latest": latest, "notes": notes}


def _hash(path: str) -> str:
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return ""


def _pip_install(log) -> bool:
    req = os.path.join(BASE_DIR, "requirements.txt")
    log("Instalando dependencias nuevas…")
    res = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", req], capture_output=True, text=True, errors="replace")
    if res.returncode != 0:
        log((res.stderr or res.stdout or "")[-400:])
    return res.returncode == 0


def apply_update(log=print) -> dict[str, Any]:
    if getattr(sys, "frozen", False):
        return {"ok": False, "message": "Esta versión empaquetada no se puede actualizar sola: descarga la nueva desde GitHub."}
    before_req = _hash(os.path.join(BASE_DIR, "requirements.txt"))
    before_ver = local_version()

    git_dir = os.path.join(BASE_DIR, ".git")
    if os.path.isdir(git_dir) and shutil.which("git"):
        log("Actualizando con git pull…")
        res = subprocess.run(["git", "-C", BASE_DIR, "pull", "--ff-only"], capture_output=True, encoding="utf-8", errors="replace")
        if res.returncode != 0:
            detail = (res.stderr or res.stdout).strip().splitlines()[-1:] or [""]
            return {"ok": False, "message": "No se pudo actualizar con git (¿has modificado archivos del código?): " + detail[0]}
    else:
        log("Descargando la nueva versión…")
        try:
            data = _get(ZIP_URL, timeout=60)
        except Exception as exc:
            return {"ok": False, "message": f"No se pudo descargar la actualización: {exc}"}
        sys.path.insert(0, BASE_DIR)
        try:
            import instalar_jarvis  # reutiliza la copia que conserva los datos del usuario
            from pathlib import Path

            instalar_jarvis.install_files(data, Path(BASE_DIR))
        except SystemExit:
            return {"ok": False, "message": "El archivo descargado no es válido."}
        except Exception as exc:
            return {"ok": False, "message": f"No se pudo instalar la actualización: {exc}"}

    if _hash(os.path.join(BASE_DIR, "requirements.txt")) != before_req:
        if not _pip_install(log):
            return {"ok": False, "message": "Código actualizado, pero falló la instalación de dependencias. Ejecuta install.sh / install.ps1."}
    after = local_version()
    return {"ok": True, "message": f"Actualizado de {before_ver} a {after}. Reiniciando JARVIS…", "version": after, "restart": True}


def restart_app() -> None:
    """Reinicia el proceso actual con la versión nueva."""
    os.chdir(BASE_DIR)
    cmd = [sys.executable, os.path.join(BASE_DIR, "jarvis.py"), *sys.argv[1:]]
    if sys.platform == "win32":
        # En Windows os.execv no entrecomilla los argumentos: una carpeta con espacios
        # (C:\Users\Ana López\JARVIS) llegaría partida y JARVIS no volvería a abrirse.
        subprocess.Popen(cmd, cwd=BASE_DIR)
        os._exit(0)
    os.execv(sys.executable, cmd)
