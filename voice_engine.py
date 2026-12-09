"""Motor de voz de JARVIS.

* Tres voces integradas: Mujer, Hombre y Robot.
* Voces importadas por el usuario:
    - modelos Piper (.onnx + .onnx.json), 100 % offline
    - cualquier voz neuronal de Edge TTS por su nombre (es-MX-DaliaNeural, en-GB-RyanNeural...)
* Ajustes de velocidad, tono, volumen e intensidad del efecto robot.
* El efecto robot se aplica con numpy (modulación en anillo + peine metálico + bitcrusher),
  así que funciona con cualquier voz base y no necesita ningún programa externo.

Este módulo no toca la interfaz: solo genera un fichero de audio listo para reproducir.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unicodedata
import wave
from typing import Any

import numpy as np

import importlib
import importlib.util


class _LazyModule:
    def __init__(self, name: str) -> None:
        self._name = name
        self._mod = None

    def __getattr__(self, attr: str):
        if self._mod is None:
            self._mod = importlib.import_module(self._name)
        return getattr(self._mod, attr)


# edge_tts (y aiohttp) tardan ~0,1-0,3 s en importarse: se cargan al hablar por primera vez.
HAS_EDGE_TTS = importlib.util.find_spec("edge_tts") is not None
edge_tts = _LazyModule("edge_tts") if HAS_EDGE_TTS else None  # type: ignore[assignment]

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
try:
    import pygame

    HAS_PYGAME = True
except (ImportError, OSError):
    pygame = None  # type: ignore[assignment]
    HAS_PYGAME = False

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VOICES_DIR = os.path.join(BASE_DIR, "voces")

# --------------------------------------------------------------------------- #
# Catálogo de voces integradas
# --------------------------------------------------------------------------- #
BUILTIN_VOICES: list[dict[str, Any]] = [
    {
        "id": "female",
        "name": "Mujer",
        "desc": "Elvira · español de España, natural y cálida",
        "engine": "edge",
        "voice": "es-ES-ElviraNeural",
        "fx": "none",
        "gender": "female",
        "mac_voice": "Monica",
        "builtin": True,
    },
    {
        "id": "male",
        "name": "Hombre",
        "desc": "Álvaro · español de España, grave y sereno",
        "engine": "edge",
        "voice": "es-ES-AlvaroNeural",
        "fx": "none",
        "gender": "male",
        "mac_voice": "Jorge",
        "builtin": True,
    },
    {
        "id": "robot",
        "name": "Robot",
        "desc": "Voz sintética metálica (efecto aplicado en tiempo real)",
        "engine": "edge",
        "voice": "es-ES-AlvaroNeural",
        "fx": "robot",
        "pitch_offset": -6,
        "rate_offset": -4,
        "gender": "robot",
        "mac_voice": "Zarvox",
        "builtin": True,
    },
]

DEFAULTS: dict[str, Any] = {
    "enabled": True,        # JARVIS habla en voz alta
    "active": "male",       # id del perfil activo
    "rate": 0,              # % de velocidad (-50 .. +100)
    "pitch": 0,             # Hz de tono (-60 .. +60)
    "volume": 100,          # % de volumen de reproducción (0 .. 100)
    "robot_intensity": 70,  # 0 .. 100
    "custom": [],           # voces importadas
}

_lock = threading.RLock()
_state: dict[str, Any] = json.loads(json.dumps(DEFAULTS))
_piper_cache: dict[str, Any] = {}
_edge_voices_cache: list[dict[str, str]] | None = None


# --------------------------------------------------------------------------- #
# Estado / persistencia
# --------------------------------------------------------------------------- #
def _clamp(v: Any, lo: float, hi: float, default: float) -> float:
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def _slug(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", norm).strip("-").lower()
    return slug[:40] or "voz"


def load_state(data: dict[str, Any] | None, legacy_edge_voice: str = "") -> None:
    """Carga el estado desde config_jarvis.json (clave 'voice_settings')."""
    with _lock:
        _state.clear()
        _state.update(json.loads(json.dumps(DEFAULTS)))
        if isinstance(data, dict):
            _state["enabled"] = bool(data.get("enabled", True))
            _state["active"] = str(data.get("active") or "male")
            _state["rate"] = int(_clamp(data.get("rate"), -50, 100, 0))
            _state["pitch"] = int(_clamp(data.get("pitch"), -60, 60, 0))
            _state["volume"] = int(_clamp(data.get("volume"), 0, 100, 100))
            _state["robot_intensity"] = int(_clamp(data.get("robot_intensity"), 0, 100, 70))
            custom = data.get("custom")
            if isinstance(custom, list):
                _state["custom"] = [c for c in custom if _valid_custom(c)]
        elif legacy_edge_voice:
            # Migración: antes solo existía el campo "edge_voice".
            match = next((b for b in BUILTIN_VOICES if b["voice"] == legacy_edge_voice and b["fx"] == "none"), None)
            if match:
                _state["active"] = match["id"]
            else:
                prof = {
                    "id": "custom-" + _slug(legacy_edge_voice),
                    "name": legacy_edge_voice.replace("Neural", ""),
                    "desc": "Voz Edge TTS importada",
                    "engine": "edge",
                    "voice": legacy_edge_voice,
                    "fx": "none",
                    "builtin": False,
                }
                _state["custom"].append(prof)
                _state["active"] = prof["id"]
        if get_profile(_state["active"]) is None:
            _state["active"] = "male"


def merge_state(data: dict[str, Any]) -> None:
    """Fusiona ajustes importados desde un archivo: sin borrar las voces locales (Piper)."""
    if not isinstance(data, dict):
        return
    with _lock:
        patch = {k: data[k] for k in ("enabled", "rate", "pitch", "volume", "robot_intensity") if k in data}
        update_settings(patch)
        for c in data.get("custom") or []:
            if isinstance(c, dict) and c.get("engine") == "edge" and _valid_custom(c):
                if not any(x.get("engine") == "edge" and x.get("voice") == c.get("voice") for x in _state["custom"]):
                    item = dict(c)
                    item["id"] = _unique_id(str(item["id"]))
                    _state["custom"].append(item)
        if data.get("active") and get_profile(str(data["active"])):
            _state["active"] = str(data["active"])


def reset_settings() -> None:
    """Vuelve a los valores de fábrica conservando las voces importadas."""
    with _lock:
        custom = list(_state["custom"])
        _state.clear()
        _state.update(json.loads(json.dumps(DEFAULTS)))
        _state["custom"] = custom


def _valid_custom(c: Any) -> bool:
    if not isinstance(c, dict) or not c.get("id") or not c.get("name"):
        return False
    if c.get("engine") == "edge":
        return bool(c.get("voice"))
    if c.get("engine") == "piper":
        return bool(c.get("model")) and os.path.isfile(_abs(c["model"]))
    return False


def _abs(path: str) -> str:
    return path if os.path.isabs(path) else os.path.join(BASE_DIR, path)


def to_config() -> dict[str, Any]:
    with _lock:
        return json.loads(json.dumps(_state))


def snapshot() -> dict[str, Any]:
    """Estado completo para la interfaz (perfiles + ajustes)."""
    with _lock:
        out = to_config()
        out["profiles"] = list_profiles()
        out["capabilities"] = {
            "edge": HAS_EDGE_TTS,
            "pygame": HAS_PYGAME,
            "piper": piper_available(),
            "mac_say": sys.platform == "darwin" and bool(shutil.which("say")),
        }
        return out


def list_profiles() -> list[dict[str, Any]]:
    with _lock:
        profiles = [dict(b) for b in BUILTIN_VOICES]
        for c in _state["custom"]:
            item = dict(c)
            item["builtin"] = False
            profiles.append(item)
        return profiles


def get_profile(profile_id: str) -> dict[str, Any] | None:
    for p in list_profiles():
        if p["id"] == profile_id:
            return p
    return None


def active_profile() -> dict[str, Any]:
    with _lock:
        return get_profile(_state["active"]) or dict(BUILTIN_VOICES[1])


def update_settings(patch: dict[str, Any]) -> dict[str, Any]:
    with _lock:
        if "enabled" in patch:
            _state["enabled"] = bool(patch["enabled"])
        if "active" in patch and get_profile(str(patch["active"])):
            _state["active"] = str(patch["active"])
        if "rate" in patch:
            _state["rate"] = int(_clamp(patch["rate"], -50, 100, 0))
        if "pitch" in patch:
            _state["pitch"] = int(_clamp(patch["pitch"], -60, 60, 0))
        if "volume" in patch:
            _state["volume"] = int(_clamp(patch["volume"], 0, 100, 100))
        if "robot_intensity" in patch:
            _state["robot_intensity"] = int(_clamp(patch["robot_intensity"], 0, 100, 70))
        return to_config()


def is_enabled() -> bool:
    return bool(_state.get("enabled", True))


def volume_fraction() -> float:
    return max(0.0, min(1.0, _state.get("volume", 100) / 100.0))


def edge_voice_name() -> str:
    """Nombre Edge de la voz activa (compatibilidad con el campo antiguo 'edge_voice')."""
    p = active_profile()
    return str(p.get("voice") or "es-ES-AlvaroNeural") if p.get("engine") == "edge" else "es-ES-AlvaroNeural"


# --------------------------------------------------------------------------- #
# Importación de voces
# --------------------------------------------------------------------------- #
def piper_available() -> bool:
    try:
        _import_piper()
        return True
    except ImportError:
        return shutil.which("piper") is not None


def _import_piper():
    try:
        import piper_tts as pm  # piper-tts >= 1.9 (nuevo nombre)
        return pm
    except ImportError:
        import piper as pm  # type: ignore[no-redef]
        return pm


def _unique_id(base: str) -> str:
    ids = {p["id"] for p in list_profiles()}
    cand, n = base, 2
    while cand in ids:
        cand = f"{base}-{n}"
        n += 1
    return cand


def import_edge_voice(voice_name: str, display_name: str = "") -> dict[str, Any]:
    """Añade una voz de Edge TTS por su nombre corto (p. ej. es-MX-DaliaNeural)."""
    name = (voice_name or "").strip()
    if not re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]+){1,3}", name):
        return {"ok": False, "error": "Nombre de voz no válido. Formato esperado: es-ES-ElviraNeural"}
    label = (display_name or "").strip() or re.sub(r"Neural$", "", name.split("-", 2)[-1])
    with _lock:
        for c in _state["custom"]:
            if c.get("engine") == "edge" and c.get("voice") == name:
                return {"ok": False, "error": f"La voz {name} ya está importada."}
        prof = {
            "id": _unique_id("edge-" + _slug(name)),
            "name": label[:40],
            "desc": f"Edge TTS · {name}",
            "engine": "edge",
            "voice": name,
            "fx": "none",
            "builtin": False,
        }
        _state["custom"].append(prof)
        _state["active"] = prof["id"]
    return {"ok": True, "profile": prof}


def import_piper_voice(onnx_path: str, json_path: str = "", display_name: str = "") -> dict[str, Any]:
    """Copia un modelo Piper (.onnx + .onnx.json) a la carpeta 'voces' y lo registra."""
    onnx_path = (onnx_path or "").strip().strip('"')
    if not onnx_path.lower().endswith(".onnx") or not os.path.isfile(onnx_path):
        return {"ok": False, "error": "Selecciona un archivo .onnx de Piper."}
    cfg_src = (json_path or "").strip().strip('"')
    if not cfg_src:
        for cand in (onnx_path + ".json", os.path.splitext(onnx_path)[0] + ".json"):
            if os.path.isfile(cand):
                cfg_src = cand
                break
    if not cfg_src or not os.path.isfile(cfg_src):
        return {
            "ok": False,
            "error": "Falta el archivo de configuración (.onnx.json) junto al modelo. "
            "Selecciona los dos archivos a la vez.",
        }
    try:
        with open(cfg_src, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
        sample_rate = int((cfg.get("audio") or {}).get("sample_rate") or 22050)
    except Exception:
        return {"ok": False, "error": "El archivo .json de la voz no es válido."}

    stem = os.path.basename(onnx_path)[: -len(".onnx")]
    label = (display_name or "").strip() or stem.replace("_", " ").replace("-", " ")
    with _lock:
        pid = _unique_id("piper-" + _slug(stem))
        dest_dir = os.path.join(VOICES_DIR, pid)
        try:
            os.makedirs(dest_dir, exist_ok=True)
            dest_onnx = os.path.join(dest_dir, stem + ".onnx")
            shutil.copyfile(onnx_path, dest_onnx)
            shutil.copyfile(cfg_src, dest_onnx + ".json")
        except OSError as exc:
            return {"ok": False, "error": f"No se pudo copiar la voz: {exc}"}
        prof = {
            "id": pid,
            "name": label[:40],
            "desc": f"Piper offline · {stem} · {sample_rate // 1000} kHz",
            "engine": "piper",
            "model": os.path.relpath(dest_onnx, BASE_DIR),
            "fx": "none",
            "builtin": False,
        }
        _state["custom"].append(prof)
        ready = piper_available()
        if ready:
            _state["active"] = pid
    warn = "" if ready else (
        "Para poder usarla falta el motor Piper: ejecuta «pip install piper-tts» y reinicia JARVIS"
    )
    return {"ok": True, "profile": prof, "warning": warn}


def remove_custom(profile_id: str) -> bool:
    with _lock:
        for i, c in enumerate(_state["custom"]):
            if c["id"] == profile_id:
                _state["custom"].pop(i)
                if c.get("engine") == "piper":
                    model_abs = _abs(c["model"])
                    _piper_cache.pop(model_abs, None)
                    folder = os.path.dirname(model_abs)
                    if os.path.abspath(folder).startswith(os.path.abspath(VOICES_DIR) + os.sep):
                        shutil.rmtree(folder, ignore_errors=True)
                if _state["active"] == profile_id:
                    _state["active"] = "male"
                return True
    return False


def rename_custom(profile_id: str, new_name: str) -> bool:
    new_name = (new_name or "").strip()[:40]
    if not new_name:
        return False
    with _lock:
        for c in _state["custom"]:
            if c["id"] == profile_id:
                c["name"] = new_name
                return True
    return False


def list_edge_voices(only_spanish: bool = True) -> list[dict[str, str]]:
    """Catálogo de voces de Edge TTS (requiere internet; se cachea en memoria)."""
    global _edge_voices_cache
    if not HAS_EDGE_TTS:
        return []
    if _edge_voices_cache is None:
        try:
            raw = asyncio.run(edge_tts.list_voices())
            _edge_voices_cache = [
                {
                    "name": v["ShortName"],
                    "gender": v.get("Gender", ""),
                    "locale": v.get("Locale", ""),
                    "label": v.get("FriendlyName", v["ShortName"]),
                }
                for v in raw
            ]
        except Exception:
            return []
    voices = _edge_voices_cache
    if only_spanish:
        voices = [v for v in voices if v["locale"].lower().startswith("es")]
    return sorted(voices, key=lambda v: (v["locale"], v["name"]))


# --------------------------------------------------------------------------- #
# Efecto robot (numpy puro)
# --------------------------------------------------------------------------- #
def robot_fx(x: np.ndarray, sr: int, intensity: float = 0.7) -> np.ndarray:
    """Convierte una señal mono float32 [-1, 1] en una voz robótica.

    1) Modulación en anillo: multiplica la voz por una portadora grave -> timbre metálico.
    2) Filtro en peine: ecos muy cortos que añaden resonancia de "lata".
    3) Bitcrusher: reduce frecuencia de muestreo y resolución -> aspecto digital.
    La intensidad (0..1) controla cuánto de cada efecto se aplica.
    """
    intensity = float(max(0.0, min(1.0, intensity)))
    x = np.asarray(x, dtype=np.float32)
    n = x.shape[0]
    if n == 0 or intensity <= 0.0:
        return x
    t = np.arange(n, dtype=np.float32) / float(sr)

    carrier_hz = 48.0 + 52.0 * intensity           # 48..100 Hz
    ring = x * np.sin(2.0 * np.pi * carrier_hz * t).astype(np.float32)
    wet = 0.25 + 0.55 * intensity
    y = (1.0 - wet) * x + wet * ring

    delay = max(1, int(sr * (0.0065 + 0.0035 * intensity)))
    gain = 0.35 + 0.30 * intensity
    comb = y.copy()
    for k in (1, 2, 3):
        if delay * k < n:
            comb[delay * k:] += (gain ** k) * y[: n - delay * k]
    y = comb

    hold = 1 + int(round(2.0 * intensity))          # 1..3 muestras repetidas
    if hold > 1:
        y = np.repeat(y[::hold], hold)[:n]
    bits = 10 - int(round(4 * intensity))           # 10..6 bits
    levels = float(2 ** bits)
    peak = float(np.max(np.abs(y))) or 1.0
    y = np.round(y / peak * levels) / levels * peak

    peak = float(np.max(np.abs(y))) or 1.0
    y = np.tanh(1.6 * y / peak) / np.tanh(1.6)
    return (y * 0.92).astype(np.float32)


def _write_wav(path: str, mono: np.ndarray, sr: int) -> None:
    pcm = (np.clip(mono, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def _read_wav_mono(path: str) -> tuple[np.ndarray, int]:
    with wave.open(path, "rb") as wf:
        ch, sw, sr, n = wf.getnchannels(), wf.getsampwidth(), wf.getframerate(), wf.getnframes()
        raw = wf.readframes(n)
    if sw != 2:
        raise ValueError("WAV no soportado (se esperaba 16 bits)")
    data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    return data, sr


def _decode_mp3_to_mono(mp3_path: str) -> tuple[np.ndarray, int] | None:
    """Decodifica un mp3 a mono float32. Usa ffmpeg si existe; si no, pygame."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        fd, tmp = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            subprocess.run(
                [ffmpeg, "-y", "-loglevel", "error", "-i", mp3_path, "-ac", "1", "-ar", "24000", tmp],
                check=True,
                timeout=30,
            )
            return _read_wav_mono(tmp)
        except Exception:
            pass
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    if HAS_PYGAME:
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            freq, fmt, channels = pygame.mixer.get_init()
            if fmt != -16:
                return None
            snd = pygame.mixer.Sound(mp3_path)
            arr = np.frombuffer(snd.get_raw(), dtype=np.int16).astype(np.float32) / 32768.0
            if channels > 1:
                arr = arr.reshape(-1, channels).mean(axis=1)
            return arr, int(freq)
        except Exception:
            return None
    return None


# --------------------------------------------------------------------------- #
# Síntesis
# --------------------------------------------------------------------------- #
async def _edge_save(text: str, voice: str, rate: int, pitch: int, out_path: str) -> None:
    await edge_tts.Communicate(
        text, voice, rate=f"{rate:+d}%", pitch=f"{pitch:+d}Hz"
    ).save(out_path)


def _get_piper_voice(model_abs: str):
    voice = _piper_cache.get(model_abs)
    if voice is None:
        pm = _import_piper()
        voice = pm.PiperVoice.load(model_abs)
        _piper_cache[model_abs] = voice
    return voice


def _synth_piper(text: str, model_abs: str, rate: int, out_wav: str) -> None:
    # rate +100 % -> la mitad de duración (length_scale 0.5); -50 % -> el doble.
    length_scale = max(0.4, min(2.5, 1.0 / (1.0 + rate / 100.0)))
    try:
        pm = _import_piper()
        voice = _get_piper_voice(model_abs)
        with wave.open(out_wav, "wb") as wf:
            if hasattr(voice, "synthesize_wav"):
                cfg = pm.SynthesisConfig(length_scale=length_scale)
                voice.synthesize_wav(text, wf, syn_config=cfg)
            else:  # piper-tts 1.2.x
                voice.synthesize(text, wf, length_scale=length_scale)
        return
    except ImportError:
        pass
    exe = shutil.which("piper")
    if not exe:
        raise RuntimeError("Falta el paquete 'piper-tts' (pip install piper-tts).")
    subprocess.run(
        [exe, "-m", model_abs, "-f", out_wav, "--length_scale", f"{length_scale:.3f}"],
        input=text.encode("utf-8"),
        check=True,
        timeout=60,
    )


def synthesize(text: str, profile_id: str | None = None) -> str | None:
    """Genera un fichero de audio (mp3 o wav) con la voz activa. Devuelve su ruta o None."""
    with _lock:
        prof = get_profile(profile_id) if profile_id else None
        prof = prof or active_profile()
        rate = int(_state["rate"]) + int(prof.get("rate_offset", 0))
        pitch = int(_state["pitch"]) + int(prof.get("pitch_offset", 0))
        intensity = _state["robot_intensity"] / 100.0
    rate = max(-60, min(120, rate))
    pitch = max(-80, min(80, pitch))
    use_fx = prof.get("fx") == "robot" and intensity > 0

    engine = prof.get("engine")
    if engine == "piper":
        fd, wav_path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            _synth_piper(text, _abs(prof["model"]), rate, wav_path)
            if use_fx:
                mono, sr = _read_wav_mono(wav_path)
                _write_wav(wav_path, robot_fx(mono, sr, intensity), sr)
            return wav_path
        except Exception:
            _safe_remove(wav_path)
            # Si la voz Piper falla (motor no instalado, modelo dañado...), JARVIS no se queda mudo:
            # habla con la voz integrada de hombre.
            prof = dict(BUILTIN_VOICES[1])
            use_fx = False

    if not HAS_EDGE_TTS:
        return None
    fd, mp3_path = tempfile.mkstemp(suffix=".mp3")
    os.close(fd)
    try:
        asyncio.run(_edge_save(text, str(prof.get("voice") or "es-ES-AlvaroNeural"), rate, pitch, mp3_path))
    except Exception:
        _safe_remove(mp3_path)
        return None
    if not use_fx:
        return mp3_path
    decoded = _decode_mp3_to_mono(mp3_path)
    if decoded is None:
        # Sin decodificador: se reproduce la voz base (grave) sin efecto.
        return mp3_path
    mono, sr = decoded
    fd, wav_path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        _write_wav(wav_path, robot_fx(mono, sr, intensity), sr)
    except Exception:
        _safe_remove(wav_path)
        return mp3_path
    _safe_remove(mp3_path)
    return wav_path


def _safe_remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def can_synthesize() -> bool:
    p = active_profile()
    if p.get("engine") == "piper":
        return piper_available() or HAS_EDGE_TTS
    return HAS_EDGE_TTS


def mac_voice() -> str:
    return str(active_profile().get("mac_voice") or "")


# --------------------------------------------------------------------------- #
# Sonidos de estado (inicio y fin de la escucha)
# --------------------------------------------------------------------------- #
_earcon_cache: dict[str, str] = {}


def earcon_path(kind: str) -> str:
    """Genera (una vez) un WAV corto: 'start' = dos tonos ascendentes, 'end' = descendentes."""
    if kind in _earcon_cache and os.path.isfile(_earcon_cache[kind]):
        return _earcon_cache[kind]
    sr = 24000
    freqs = (660.0, 880.0) if kind == "start" else (880.0, 523.25)
    parts = []
    for f in freqs:
        n = int(sr * 0.085)
        t = np.arange(n, dtype=np.float32) / sr
        env = np.minimum(1.0, np.minimum(t / 0.008, (t[-1] - t) / 0.03 + 1e-6)).astype(np.float32)
        parts.append(0.35 * np.sin(2 * np.pi * f * t).astype(np.float32) * env)
        parts.append(np.zeros(int(sr * 0.02), dtype=np.float32))
    fd, path = tempfile.mkstemp(prefix=f"jarvis_{kind}_", suffix=".wav")
    os.close(fd)
    _write_wav(path, np.concatenate(parts), sr)
    _earcon_cache[kind] = path
    return path
