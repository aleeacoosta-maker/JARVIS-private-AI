import os
import shutil
import subprocess
import threading
import time
from urllib.request import urlopen

import importlib.util


class _LazyModule:
    """Importa el paquete la primera vez que se usa (acelera el arranque)."""

    def __init__(self, name: str) -> None:
        self._name = name
        self._mod = None

    def __getattr__(self, attr: str):
        if self._mod is None:
            self._mod = importlib.import_module(self._name)
        return getattr(self._mod, attr)


HAS_OLLAMA_PKG = importlib.util.find_spec("ollama") is not None
ollama = _LazyModule("ollama") if HAS_OLLAMA_PKG else None  # type: ignore[assignment]

OLLAMA_HOST = os.environ.get("JARVIS_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_URL = f"{OLLAMA_HOST}/api/tags"
WIN_CANDIDATES = [
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe"),
    os.path.expandvars(r"%ProgramFiles%\Ollama\ollama.exe"),
    "/Applications/Ollama.app/Contents/Resources/ollama",
    "/opt/homebrew/bin/ollama",
    "/usr/local/bin/ollama",
]

_LOCK = threading.Lock()
_proc = None
_started_by_us = False


def find_exe() -> str | None:
    exe = shutil.which("ollama")
    if exe:
        return exe
    for path in WIN_CANDIDATES:
        if path and os.path.isfile(path):
            return path
    return None


def is_running() -> bool:
    try:
        with urlopen(OLLAMA_URL, timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


def is_owned_by_jarvis() -> bool:
    return _started_by_us


def start_daemon(log) -> bool:
    global _proc, _started_by_us
    if is_running():
        return True

    with _LOCK:
        if is_running():
            return True
        exe = find_exe()
        if not exe:
            log("Aviso: no se encontró el ejecutable de Ollama en el sistema.")
            return False

        log("Iniciando servidor de Ollama en segundo plano...")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            _proc = subprocess.Popen(
                [exe, "serve"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
            _started_by_us = True
        except Exception as exc:
            log(f"Error iniciando proceso de Ollama: {exc}")
            return False

    for _ in range(40):
        if is_running():
            log("Servidor de Ollama activo.")
            return True
        time.sleep(0.25)

    log("Error: Ollama tardó demasiado en responder.")
    return False


def _model_names() -> list[str]:
    if not HAS_OLLAMA_PKG:
        return []
    resp = ollama.list()
    models = resp.get("models") if isinstance(resp, dict) else getattr(resp, "models", [])
    names: list[str] = []
    for m in models or []:
        name = (
            m.get("model") or m.get("name")
            if isinstance(m, dict)
            else getattr(m, "model", None) or getattr(m, "name", None)
        )
        if name:
            names.append(str(name))
    return names


def has_model(model: str) -> bool:
    names = _model_names()
    return model in names or f"{model}:latest" in names


def safe_chat(**kwargs):
    """Ejecuta ollama.chat con fallback automático si la versión/modelo no admite 'think' o 'tools'."""
    if not HAS_OLLAMA_PKG:
        raise RuntimeError("La librería 'ollama' no está instalada.")
    try:
        return ollama.chat(**kwargs)
    except TypeError:
        clean_kwargs = {k: v for k, v in kwargs.items() if k != "think"}
        return ollama.chat(**clean_kwargs)
    except Exception as exc:
        err_low = str(exc).lower()
        if "think" in err_low and "think" in kwargs:
            clean_kwargs = {k: v for k, v in kwargs.items() if k != "think"}
            return ollama.chat(**clean_kwargs)
        if ("does not support tools" in err_low or "tools" in err_low) and "tools" in kwargs:
            clean_kwargs = {k: v for k, v in kwargs.items() if k not in ("tools", "think")}
            return ollama.chat(**clean_kwargs)
        raise


def ensure(model: str, log, status, allow_pull: bool = False) -> bool:
    if not HAS_OLLAMA_PKG:
        log("Aviso: paquete Python 'ollama' no instalado.")
        return False

    status("Arrancando Ollama...")
    if not start_daemon(log):
        return False

    try:
        if has_model(model):
            return True
    except Exception as e:
        log(f"Error consultando modelos en Ollama: {e}")
        return False

    if not allow_pull:
        log(f"Aviso: el modelo '{model}' no está instalado en Ollama (no se descarga automáticamente).")
        return False

    status(f"Descargando {model}...")
    log(f"Descargando modelo {model} (solo la primera vez)...")
    try:
        last_pct = -1
        for chunk in ollama.pull(model, stream=True):
            total = chunk.get("total") if isinstance(chunk, dict) else getattr(chunk, "total", 0)
            done = chunk.get("completed") if isinstance(chunk, dict) else getattr(chunk, "completed", 0)
            if total and done:
                pct = int(done * 100 / total)
                if pct >= last_pct + 10:
                    last_pct = pct
                    status(f"Descargando {model}... {pct}%")
        log(f"Modelo {model} listo.")
        return True
    except Exception as e:
        log(f"Error descargando {model}: {e}")
        return False


def stop(model: str | None = None) -> None:
    global _proc, _started_by_us
    if model and HAS_OLLAMA_PKG:
        try:
            ollama.generate(model=model, prompt="", keep_alive=0)
        except Exception:
            pass
    with _LOCK:
        if _started_by_us and _proc and _proc.poll() is None:
            _proc.terminate()
            try:
                _proc.wait(timeout=3)
            except Exception:
                try:
                    _proc.kill()
                except Exception:
                    pass
        _proc = None
        _started_by_us = False
