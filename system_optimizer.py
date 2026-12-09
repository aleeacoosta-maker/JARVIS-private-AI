import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.request import urlopen

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

OLLAMA_HOST = os.environ.get("JARVIS_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")


def _hidden_startupinfo():
    if os.name != "nt":
        return None
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return si


def get_gpu_telemetry() -> dict[str, Any]:
    """Consulta uso, VRAM y temperatura de GPU NVIDIA mediante nvidia-smi sin abrir consola."""
    info: dict[str, Any] = {
        "available": False,
        "name": "No detectada",
        "util_pct": 0,
        "vram_used_mb": 0,
        "vram_total_mb": 0,
        "temp_c": 0,
    }
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            stderr=subprocess.DEVNULL,
            timeout=2.0,
            startupinfo=_hidden_startupinfo(),
        ).decode("utf-8", errors="ignore").strip()
        if out:
            parts = [p.strip() for p in out.splitlines()[0].split(",")]
            if len(parts) >= 5:
                info.update({
                    "available": True,
                    "name": parts[0],
                    "util_pct": int(float(parts[1])),
                    "vram_used_mb": int(float(parts[2])),
                    "vram_total_mb": int(float(parts[3])),
                    "temp_c": int(float(parts[4])),
                })
    except Exception:
        pass
    return info


def get_ollama_loaded_models() -> list[dict[str, Any]]:
    models: list[dict[str, Any]] = []
    try:
        with urlopen(f"{OLLAMA_HOST}/api/ps", timeout=1.5) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        for m in data.get("models") or []:
            vram_mb = int((m.get("size_vram") or 0) / (1024 * 1024))
            models.append({"name": m.get("name", "?"), "vram_mb": vram_mb})
    except Exception:
        pass
    return models


def cleanup_stale_tts_temp_files(max_age_sec: int = 600) -> tuple[int, int]:
    """Elimina archivos temporales MP3 huérfanos de TTS con más de `max_age_sec` segundos."""
    tmp_dir = Path(tempfile.gettempdir())
    now = time.time()
    removed_files = 0
    reclaimed_bytes = 0

    for f in tmp_dir.glob("tmp*.mp3"):
        try:
            st = f.stat()
            if (now - st.st_mtime) >= max_age_sec:
                size = st.st_size
                f.unlink()
                removed_files += 1
                reclaimed_bytes += size
        except Exception:
            pass

    return removed_files, reclaimed_bytes


def _resolve_disk_target() -> tuple[str, str]:
    p = Path(__file__).resolve()
    if os.name == "nt":
        drv = p.drive or "C:"
        return drv, drv + "\\"
    anchor = p.anchor or "/"
    return anchor, anchor


def run_jarvis_diagnostics(ollama_own_proc: bool = False) -> dict[str, Any]:
    cpu_pct = 0.0
    ram_pct = 0.0
    ram_used_gb = 0.0
    ram_total_gb = 0.0
    if HAS_PSUTIL:
        try:
            cpu_pct = float(psutil.cpu_percent(interval=0.2))
            vm = psutil.virtual_memory()
            ram_pct = float(vm.percent)
            ram_used_gb = round(vm.used / (1024 ** 3), 1)
            ram_total_gb = round(vm.total / (1024 ** 3), 1)
        except Exception:
            pass

    drive_label, disk_path = _resolve_disk_target()
    disk_pct = 0.0
    disk_free_gb = 0.0
    if HAS_PSUTIL:
        try:
            du = psutil.disk_usage(disk_path)
            disk_pct = float(du.percent)
            disk_free_gb = round(du.free / (1024 ** 3), 1)
        except Exception:
            pass

    gpu = get_gpu_telemetry()
    ollama_models = get_ollama_loaded_models()

    jarvis_procs: list[dict[str, Any]] = []
    if HAS_PSUTIL:
        for p in psutil.process_iter(["pid", "name", "cmdline", "memory_info"]):
            try:
                cmd = " ".join(p.info.get("cmdline") or []).lower()
                if "jarvis" in cmd or "mi_agenda.py" in cmd:
                    rss_mb = round(
                        (p.info["memory_info"].rss if p.info.get("memory_info") else 0) / (1024 * 1024),
                        1,
                    )
                    jarvis_procs.append({"pid": p.info["pid"], "name": p.info["name"], "ram_mb": rss_mb})
            except Exception:
                pass

    cleaned_count, cleaned_bytes = cleanup_stale_tts_temp_files(max_age_sec=600)

    tmp_dir = Path(tempfile.gettempdir())
    temp_bytes = 0
    for f in tmp_dir.glob("tmp*.mp3"):
        try:
            temp_bytes += f.stat().st_size
        except Exception:
            pass

    recs: list[str] = []
    if cleaned_count > 0:
        recs.append(f"Se limpiaron {cleaned_count} audios temporales antiguos ({round(cleaned_bytes / 1024, 1)} KB).")
    if gpu["available"] and gpu["vram_total_mb"] > 0:
        vram_ratio = gpu["vram_used_mb"] / gpu["vram_total_mb"]
        if vram_ratio > 0.85:
            recs.append("La VRAM supera el 85%: conviene descargar modelos inactivos de Ollama.")
        else:
            recs.append(f"VRAM saludable ({gpu['vram_used_mb']} / {gpu['vram_total_mb']} MB en {gpu['name']}).")
    if len(ollama_models) > 1:
        recs.append("Hay varios modelos cargados simultáneamente en Ollama; puedes dejar solo el activo.")
    if HAS_PSUTIL and disk_free_gb > 0 and disk_free_gb < 15:
        recs.append(f"Poco espacio libre en {drive_label} ({disk_free_gb} GB).")
    if not recs:
        recs.append("Todos los subsistemas de JARVIS operan dentro de parámetros óptimos.")

    spoken = (
        f"Diagnóstico completado. CPU al {cpu_pct:.0f} por ciento, RAM al {ram_pct:.0f} por ciento. "
        + (
            f"GPU {gpu['name'].replace('NVIDIA GeForce ', '')} usando {gpu['vram_used_mb']} megas "
            f"de {gpu['vram_total_mb']} de VRAM. "
            if gpu["available"]
            else ""
        )
        + recs[0]
    )

    return {
        "ts": time.strftime("%H:%M:%S"),
        "cpu_pct": round(cpu_pct, 1),
        "ram_pct": round(ram_pct, 1),
        "ram_used_gb": ram_used_gb,
        "ram_total_gb": ram_total_gb,
        "drive": drive_label,
        "disk_pct": round(disk_pct, 1),
        "disk_free_gb": disk_free_gb,
        "gpu": gpu,
        "ollama_models": ollama_models,
        "ollama_owned": ollama_own_proc,
        "jarvis_procs": jarvis_procs,
        "temp_size_kb": round(temp_bytes / 1024, 1),
        "recommendations": recs,
        "spoken_summary": spoken,
    }
