import os

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import asyncio
import datetime
import glob
import json
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import webbrowser
from collections import deque
from typing import Any
from urllib.parse import quote_plus
from urllib.request import Request, urlopen

import numpy as np

import agenda_bridge as agb
import ai_providers as aip
import comms_hub as chub
import document_engine as doceng
import games_norton as gnor
import hud_extras as hx
import multi_agent as magent
import ollama_boot
import outlook_bridge as outlk
import conversation_memory as cmem
import moodle_account as macc
import system_optimizer as sysopt
import updater
import voice_engine as vox

edge_tts = vox.edge_tts          # carga perezosa (ver voice_engine)
HAS_EDGE_TTS = vox.HAS_EDGE_TTS

try:
    import pygame
    HAS_PYGAME = True
except (ImportError, OSError):
    pygame = None  # type: ignore[assignment]
    HAS_PYGAME = False

try:
    import sounddevice as sd
    HAS_SOUNDDEVICE = True
except Exception:  # ImportError, OSError o PortAudioError (sin servidor de audio): seguir sin micrófono nativo
    sd = None  # type: ignore[assignment]
    HAS_SOUNDDEVICE = False

try:
    import webview
    HAS_WEBVIEW = True
except (ImportError, OSError):
    webview = None  # type: ignore[assignment]
    HAS_WEBVIEW = False

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

# --------------------------------------------------------------------------- #
# Configuración general (JARVIS + variables de entorno .env)
# --------------------------------------------------------------------------- #
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
EXTERNAL_AGENDA_DIR = (os.environ.get("JARVIS_EXTERNAL_AGENDA_DIR") or "").strip()

ASSISTANT_NAME = os.environ.get("JARVIS_ASSISTANT_NAME", "JARVIS").strip() or "JARVIS"
WAKE_PHRASE = os.environ.get("JARVIS_WAKE_PHRASE", "Hey Jarvis").strip() or "Hey Jarvis"
WAKE_MODEL = "hey_jarvis"
WAKE_THRESHOLD = 0.16
WAKE_COOLDOWN = 1.4

MIC_NAME = os.environ.get("JARVIS_MIC_NAME", "").strip()
SAMPLE_RATE = 16000
FRAME_SEC = 0.08
FRAME = int(SAMPLE_RATE * FRAME_SEC)
INPUT_GAIN = 2.2
IDLE_DB_THRESHOLD = -58.0
PRE_ROLL_SEC = 0.88

VAD_THRESHOLD = 0.22
SILENCE_END = 1.15
ACTIVE_SILENCE_TIMEOUT = max(3.0, float(os.environ.get("JARVIS_SILENCE_TIMEOUT_SEC", "10.0") or 10.0))
WAIT_FOR_COMMAND = ACTIVE_SILENCE_TIMEOUT
MAX_UTTERANCE = 18.0
POST_SPEAK_PAUSE = 0.60

WHISPER_GPU = "large-v3-turbo"
WHISPER_CPU = "small"
WHISPER_CPU_FALLBACK = "base"
BEAM_GPU = 4
BEAM_CPU = 2
MIN_CONFIDENCE = -1.65
TARGET_RMS = 0.18
MAX_GAIN = 18.0
MIN_SPEECH_RMS = 0.003

WHISPER_INITIAL_PROMPT = (
    "Jarvis, hey Jarvis, dime, qué hora es, qué tiempo hace en {city}, "
    "qué temperatura hace, apúntame en la agenda, {subjects}qué tengo hoy, qué tengo mañana, "
    "qué tengo pendiente esta semana, qué avisos tengo en Moodle, abre el correo, lee el último correo, "
    "cuál es el teléfono de, abre Steam, abre Epic Games, optimiza el sistema, "
    "sube el volumen, baja el volumen, ponme YouTube."
)


def _norm_txt_city() -> str:
    return agb._norm_txt(WEATHER_CITY_LABEL.split(",")[0]) or "\x00"


def whisper_prompt() -> str:
    """Pista de vocabulario para Whisper con la ciudad y las asignaturas del usuario."""
    subj = ", ".join(agb.ASIGNATURAS_OFICIALES[:12])
    return WHISPER_INITIAL_PROMPT.format(city=WEATHER_CITY_LABEL, subjects=f"examen de {subj}, " if subj else "")


OLLAMA_MODEL = os.environ.get("JARVIS_OLLAMA_MODEL", "qwen2.5:3b").strip() or "qwen2.5:3b"
KEEP_ALIVE = "30m"
MAX_TOKENS = 180
HISTORY_LIMIT = 10             # mensajes recientes enviados literalmente (el resto va resumido)
MEMORY_IDLE_MIN = 30           # minutos sin hablar tras los que empieza una conversación nueva
LLM_TEMPERATURE = 0.4
SOUND_CUES = True              # pitidos al empezar/terminar de escuchar
AUTO_UPDATE_CHECK = True       # buscar versiones nuevas en GitHub al arrancar
MAX_EMPTY_TURNS = 3            # turnos seguidos de ruido sin texto que cierran la sesión
REPLY_STYLE = "breve"          # breve | normal | detallado
USER_NAME = ""
CUSTOM_INSTRUCTIONS = ""
EDGE_VOICE = os.environ.get("JARVIS_EDGE_VOICE", "es-ES-AlvaroNeural").strip() or "es-ES-AlvaroNeural"

WEATHER_CITY_LABEL = "Madrid"     # se cambia en ⚙ Ajustes › Sistema
WEATHER_LAT = 40.4168
WEATHER_LON = -3.7038
WEATHER_CACHE_TTL_SEC = 600
MOODLE_CACHE_TTL_SEC = 300

SHORTCUTS_DIR = os.path.join(BASE_DIR, "accesos")
HUD_HTML_FILE = os.path.join(BASE_DIR, "hud.html")
MEMORY_FILE = os.path.join(BASE_DIR, "memory.json")
USER_CONFIG_FILE = os.path.join(BASE_DIR, "config_jarvis.json")
BACKUP_DIR = os.path.join(BASE_DIR, "_backup_jarvis")
MAX_MEMORY_ITEMS = 60

STARTUP_SUMMARY = True
KEEP_GAME_FOCUS = True
SELECTED_AI_PROVIDER = "auto"
HUD_BRIGHTNESS = 1.0
HUD_ANIM_SPEED = 1.0
HUD_THEME = "cyan"
UI_CUSTOMIZATION: dict[str, Any] | None = None

CHROME_PATHS = (
    os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
    os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
    os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
)

AI_WEB_URLS = {
    "chatgpt": "https://chatgpt.com/",
    "gemini": "https://gemini.google.com/app",
    "claude": "https://claude.ai/new",
}

SKIP_BINARY_WORDS = ("unins", "setup", "install", "update", "updater", "crash", "helper", "redist")

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_PLAY_PAUSE = 0xB3

_REPLY_STYLE_TEXT = {
    "breve": "responde en 1 o 2 frases muy cortas, claras y naturales, sin asteriscos ni listas. ",
    "normal": "responde en 3 o 4 frases claras y naturales, sin asteriscos ni listas. ",
    "detallado": "responde con detalle y orden, en un párrafo o dos, sin asteriscos ni listas con símbolos. ",
}


def build_system_prompt() -> str:
    """Prompt del sistema construido con los ajustes actuales (nombre, estilo, instrucciones propias)."""
    parts = [
        f"Eres {ASSISTANT_NAME}, un asistente de voz inteligente en español de España (Andalucía). "
        "El usuario habla con acento andaluz natural; "
        + _REPLY_STYLE_TEXT.get(REPLY_STYLE, _REPLY_STYLE_TEXT["breve"])
    ]
    if USER_NAME:
        parts.append(f"El usuario se llama {USER_NAME}; dirígete a él por su nombre cuando sea natural. ")
    parts.append(
        "Si el usuario pide abrir una aplicación, llama a launch_app con el nombre de la app. "
        "Si pide abrir una web, hacer una búsqueda en Chrome o poner algo en YouTube, llama a chrome_browser."
    )
    if CUSTOM_INSTRUCTIONS:
        parts.append(" Instrucciones adicionales del usuario: " + CUSTOM_INSTRUCTIONS)
    return "".join(parts)

OLLAMA_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "launch_app",
            "description": "Abre una aplicación desde los accesos configurados en el PC del usuario.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {"type": "string", "description": "Nombre de la aplicación a abrir."}
                },
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "chrome_browser",
            "description": "Abre Google Chrome, navega a una URL, busca en Google o reproduce un vídeo en YouTube.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["open", "search", "youtube"]},
                    "target": {"type": "string"},
                },
                "required": ["action", "target"],
            },
        },
    },
]

# --------------------------------------------------------------------------- #
# Estado global y sincronización anti-bucles de audio
# --------------------------------------------------------------------------- #
whisper_model = None
vad = None
oww = None
torch_mod = None
MIC_IDX = None
DEVICE = "cpu"
history_lock = threading.Lock()  # compatibilidad


def _llm_summarize(previous: str, batch: list[dict[str, str]]) -> str:
    """Resumen progresivo con el modelo local (se ejecuta en segundo plano)."""
    convo = "\n".join(("Usuario: " if m["role"] == "user" else "Asistente: ") + m["content"] for m in batch)
    prompt = (
        "Actualiza el resumen de una conversación entre un usuario y su asistente de voz. "
        "Conserva nombres, fechas, cifras, decisiones, preferencias y temas abiertos. "
        "Escribe en español, en prosa, como máximo 130 palabras. Devuelve SOLO el resumen.\n\n"
        f"Resumen anterior:\n{previous or '(vacío)'}\n\nNuevos mensajes:\n{convo}"
    )
    resp = ollama_boot.safe_chat(
        model=OLLAMA_MODEL,
        messages=[{"role": "user", "content": prompt}],
        think=False,
        keep_alive=KEEP_ALIVE,
        options={"num_predict": 260, "temperature": 0.2},
    )
    msg = resp.get("message") if isinstance(resp, dict) else getattr(resp, "message", None)
    raw = msg.get("content", "") if isinstance(msg, dict) else getattr(msg, "content", "")
    return clean_model_text(raw)


history_mem = cmem.ConversationMemory(summarize_fn=_llm_summarize, window_messages=10)
tts_lock = threading.Lock()
playback_lock = threading.Lock()
state_lock = threading.Lock()
shutdown = threading.Event()
muted = threading.Event()
is_speaking = threading.Event()
_manual_wake_event = threading.Event()
_mic_reload_event = threading.Event()
_backend_mic_running = False
_agc_gain = 1.0
_speak_cooldown_until = 0.0

ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue(maxsize=600)
_rt_lock = threading.Lock()
_latest_rt: dict[str, Any] = {"level": None, "spec": None, "score": None}

hud_window = None
_log_history: deque[str] = deque(maxlen=150)
_announced_reminders: set[str] = set()
_announced_mail_keys: deque[str] = deque(maxlen=200)
_last_mail_summary = ""
_mobile_token = ""
_boot_ts = time.time()

_weather_cache: dict[str, Any] = {"ts": 0.0, "temp_c": None, "feels_c": None, "desc": "Sin datos"}
_moodle_last_sync = 0.0

HALLUCINATIONS = (
    "subtitulos realizados por",
    "amara.org",
    "gracias por ver",
    "suscribete",
    "subtitulado por",
    "transcripcion",
    "muchas gracias por ver",
)

SESSION_EXIT_PHRASES = (
    "nada mas",
    "eso es todo",
    "descansa",
    "hasta luego",
    "adios",
    "cierra sesion",
    "para de escuchar",
    "deja de escuchar",
    "gracias jarvis",
    "gracias eso es todo",
    "para jarvis",
    "vale gracias",
)

BLOCKED_INTENT_WORDS = (
    "apaga",
    "reinicia",
    "formatea",
    "borra todo",
    "elimina carpeta",
    "regedit",
    "diskpart",
    "format ",
    "shutdown",
    "del /",
    "rmdir",
)

WAKE_GREETINGS = ("hey", "ey", "oye", "eh", "hola", "buenas", "escucha", "dime", "por", "favor")
WAKE_NAMES = ("jarvis", "yarvis", "harvis", "llarvis", "charvis", "jarvi", "yarvi", "harvi", "arvis", "garvis")

PUNCT = ".,;:!?¿¡()[]\"'-"
CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
URL_RE = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+(/.*)?$")
DIAS_SEMANA = {"lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3, "viernes": 4, "sabado": 5, "domingo": 6}


# --------------------------------------------------------------------------- #
# Utilidades de texto, cola UI acotada y seguridad
# --------------------------------------------------------------------------- #
def norm(s: Any) -> str:
    s_norm = unicodedata.normalize("NFD", str(s or "").lower())
    return "".join(c for c in s_norm if unicodedata.category(c) != "Mn")


def _exit_norm(s: Any) -> str:
    """Normaliza para detectar despedidas: «Gracias, Jarvis.» → «gracias jarvis»."""
    return " ".join(re.sub(r"[^\w\s]", " ", norm(s)).split())


def _channel_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", norm(s)).strip()


def clean_ui_text(s: Any) -> str:
    return "".join(c for c in str(s) if c in ("\n", "\t") or ord(c) >= 32)


def is_safe_request(text: str) -> bool:
    t = norm(text)
    return not any(bad in t for bad in BLOCKED_INTENT_WORDS)


def strip_wake(text: str) -> str:
    words = (text or "").strip().split()
    wake_tokens = WAKE_GREETINGS + WAKE_NAMES
    while words and norm(words[0]).strip(PUNCT) in wake_tokens:
        words.pop(0)
    return " ".join(words).strip()


def extract_wake_command(text: str) -> tuple[bool, str]:
    """
    Comprueba si una frase transcrita invoca a JARVIS al inicio (ej. 'Jarvis qué hora es',
    'Oye Jarvis', 'Hey Jarvi dime el tiempo') y devuelve (fue_invocado, comando_limpio).
    """
    words = (text or "").strip().split()
    if not words:
        return False, ""
    norm_words = [norm(w).strip(PUNCT) for w in words[:4]]
    has_jarvis_name = any(nw in WAKE_NAMES or any(nw.startswith(wn) for wn in WAKE_NAMES) for nw in norm_words)
    if not has_jarvis_name:
        return False, ""
    return True, strip_wake(text)


def _enqueue_ui(kind: str, payload: Any) -> None:
    if shutdown.is_set():
        return
    if kind in ("level", "spec", "score"):
        with _rt_lock:
            _latest_rt[kind] = payload
        return
    try:
        ui_queue.put_nowait((kind, payload))
    except queue.Full:
        try:
            ui_queue.get_nowait()
            ui_queue.put_nowait((kind, payload))
        except Exception:
            pass


def ui_log(msg: Any) -> None:
    if shutdown.is_set():
        return
    clean = clean_ui_text(msg)
    print(clean, flush=True)
    line = f"[{time.strftime('%H:%M:%S')}] {clean}"
    _log_history.append(line)
    _enqueue_ui("log", line)


def ui_status(msg: Any) -> None:
    if not shutdown.is_set():
        _enqueue_ui("status", clean_ui_text(msg))


def set_step(key: str, status: str, detail: str = "") -> None:
    if not shutdown.is_set():
        _enqueue_ui("step", (key, status, clean_ui_text(detail)))


def set_boot_stage(comp: str, status: str, label: str) -> None:
    if not shutdown.is_set():
        _enqueue_ui("boot_stage", {"comp": comp, "status": status, "label": clean_ui_text(label)})


def _is_audio_guarded() -> bool:
    """Devuelve True si JARVIS está hablando o en ventana anti-eco post-locución."""
    return is_speaking.is_set() or (time.time() < _speak_cooldown_until)


_session_active = threading.Event()
_models_ready = threading.Event()


def set_voice_state(state: str) -> None:
    """Estados visibles: idle (En espera), listening (Escuchando), processing (Procesando), speaking (Hablando)."""
    if state in ("idle", "listening", "processing", "speaking"):
        _enqueue_ui("voice_state", state)


def play_earcon(kind: str) -> None:
    """Pitido corto de inicio/fin de escucha. Se reproduce con la guarda anti-eco activa."""
    global _speak_cooldown_until
    if not SOUND_CUES or muted.is_set() or shutdown.is_set():
        return
    try:
        path = vox.earcon_path(kind)
    except Exception:
        return
    is_speaking.set()
    try:
        _play_audio_file(path)
    except Exception:
        pass
    finally:
        _speak_cooldown_until = max(_speak_cooldown_until, time.time() + 0.25)
        is_speaking.clear()


def set_muted_state(is_muted: bool) -> None:
    if is_muted:
        muted.set()
        if HAS_PYGAME and pygame.mixer.get_init():
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass
        ui_status("EMERGENCY STOP · MICRÓFONO SILENCIADO")
    else:
        muted.clear()
        ui_status(f'STANDBY · DI "{WAKE_PHRASE.upper()}"')
    _enqueue_ui("mute_sync", is_muted)


def notify_agenda_refresh() -> None:
    _enqueue_ui("agenda_refresh", None)


def notify_channels_refresh() -> None:
    _enqueue_ui("channels_refresh", None)


_js_tls = threading.local()


def eval_js(code: str) -> None:
    """Ejecuta JS en el HUD. Dentro de un lote (js_batch) se acumula y se envía de una vez."""
    if hud_window is None or shutdown.is_set():
        return
    batch = getattr(_js_tls, "batch", None)
    if batch is not None:
        batch.append(code)
        return
    try:
        hud_window.evaluate_js(code)
    except Exception:
        pass


def call_js_fn(fn_name: str, *args: Any) -> None:
    encoded_args = ", ".join(json.dumps(arg, ensure_ascii=False) for arg in args)
    eval_js(f"if(typeof {fn_name}==='function') {fn_name}({encoded_args});")


class js_batch:
    """Agrupa muchas actualizaciones de la interfaz en UNA sola llamada a evaluate_js.
    Cada llamada al webview cuesta varios milisegundos; agruparlas hace la interfaz mucho más fluida."""

    def __enter__(self):
        _js_tls.batch = []
        return self

    def __exit__(self, *exc):
        batch = getattr(_js_tls, "batch", None) or []
        _js_tls.batch = None
        if batch and hud_window is not None and not shutdown.is_set():
            script = "".join(f"try{{{code}}}catch(e){{console.error(e)}}\n" for code in batch)
            try:
                hud_window.evaluate_js(script)
            except Exception:
                pass
        return False


def ensure_shortcuts_dir() -> None:
    try:
        os.makedirs(SHORTCUTS_DIR, exist_ok=True)
    except OSError:
        pass


def create_safety_backups() -> None:
    try:
        day_dir = os.path.join(BACKUP_DIR, datetime.date.today().isoformat())
        os.makedirs(day_dir, exist_ok=True)
        for src in (MEMORY_FILE, USER_CONFIG_FILE, str(agb.AGENDA_FILE)):
            if os.path.isfile(src):
                dst = os.path.join(day_dir, os.path.basename(src))
                if not os.path.exists(dst):
                    shutil.copy2(src, dst)
    except Exception:
        pass


def _open_os_file(path: str) -> None:
    if os.name == "nt" and hasattr(os, "startfile"):
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def launch_external_agenda_app() -> tuple[bool, str]:
    folder = EXTERNAL_AGENDA_DIR if os.path.isdir(EXTERNAL_AGENDA_DIR) else str(agb.AGENDA_DIR)
    if not os.path.isdir(folder):
        return False, f"No se encontró la carpeta {EXTERNAL_AGENDA_DIR}."
    for cand_name in ("mi_agenda.py", "agenda.py", "main.py", "app.py"):
        cand = os.path.join(folder, cand_name)
        if os.path.isfile(cand):
            subprocess.Popen([sys.executable, cand], cwd=folder)
            return True, f"Abriendo {cand_name} desde {folder}."
    for ext in ("*.exe", "*.pyw", "*.py", "*.bat"):
        for fpath in sorted(glob.glob(os.path.join(folder, ext))):
            base = os.path.basename(fpath).lower()
            if not base.startswith("_") and "bridge" not in base:
                if fpath.lower().endswith((".py", ".pyw")):
                    subprocess.Popen([sys.executable, fpath], cwd=folder)
                else:
                    _open_os_file(fpath)
                return True, f"Abriendo {os.path.basename(fpath)}."
    try:
        _open_os_file(folder)
        return True, f"Abriendo carpeta {folder}."
    except Exception as exc:
        return False, f"No se pudo abrir la carpeta de agenda: {exc}"


# --------------------------------------------------------------------------- #
# Atajo global en Windows: Ctrl + Shift + M
# --------------------------------------------------------------------------- #
def _global_hotkey_loop() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 7711, 0x0002 | 0x0004 | 0x4000, 0x4D):
            return
        msg = wintypes.MSG()
        while not shutdown.is_set():
            if user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1) > 0:
                if msg.message == 0x0312 and msg.wParam == 7711:
                    set_muted_state(not muted.is_set())
            else:
                time.sleep(0.08)
        user32.UnregisterHotKey(None, 7711)
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# Configuración persistente: Moodle, Correo, Teléfono y HUD
# --------------------------------------------------------------------------- #
_moodle_sync_state: dict[str, Any] = {"ok": None, "message": "", "ts": 0.0}


def get_mail_config() -> dict[str, Any]:
    """Configuración de correo SIN contraseñas (solo indica si hay una guardada)."""
    cfg = agb.read_config()
    mail = cfg.get("mail") if isinstance(cfg.get("mail"), dict) else {}
    email_val = str(mail.get("email") or os.environ.get("JARVIS_MAIL_ADDRESS", "")).strip()
    mail_mode = str(mail.get("mail_mode") or os.environ.get("JARVIS_MAIL_MODE", "imap")).strip().lower()
    if mail_mode not in ("auto", "outlook", "imap"):
        mail_mode = "imap"
    out = {
        "email": email_val,
        "outlook_address": str(mail.get("outlook_address") or email_val).strip(),
        "mail_mode": mail_mode,
        "preset": str(mail.get("preset") or "custom"),
        "imap_host": str(mail.get("imap_host") or os.environ.get("JARVIS_IMAP_HOST", "")).strip(),
        "imap_port": int(mail.get("imap_port") or os.environ.get("JARVIS_IMAP_PORT", "993") or 993),
        "smtp_host": str(mail.get("smtp_host") or os.environ.get("JARVIS_SMTP_HOST", "")).strip(),
        "smtp_port": int(mail.get("smtp_port") or os.environ.get("JARVIS_SMTP_PORT", "465") or 465),
    }
    _sender, pwd = chub._resolve_mail_sender_and_pass(out)
    out["has_password"] = bool(pwd)
    out["has_own_password"] = agb.has_secret("mail_password")
    out["presets"] = chub.MAIL_PRESETS
    out["outlook_available"] = bool(outlk.HAS_OUTLOOK_COM)
    out["secret_backend"] = agb.secret_backend_name()
    return out


def get_moodle_config() -> dict[str, Any]:
    creds = agb.get_moodle_credentials()
    return {
        "moodle_url": creds["url"],
        "moodle_user": creds["username"],
        "has_moodle_password": creds["has_password"],
        "last_sync": dict(_moodle_sync_state),
        "secret_backend": agb.secret_backend_name(),
    }


def get_accounts_config() -> dict[str, Any]:
    """Estado combinado para la interfaz. Nunca incluye contraseñas."""
    return {**get_mail_config(), **get_moodle_config()}


def save_mail_config(
    email: str,
    mail_mode: str = "imap",
    imap_host: str = "",
    imap_port: int = 993,
    smtp_host: str = "",
    smtp_port: int = 465,
    password: str | None = None,
    preset: str = "custom",
) -> dict[str, Any]:
    """Guarda la cuenta de correo. `password` vacío o None = conservar la guardada."""
    clean_mode = (mail_mode or "imap").strip().lower()
    if clean_mode not in ("auto", "outlook", "imap"):
        clean_mode = "imap"

    def _port(v: Any, d: int) -> int:
        try:
            return max(1, min(65535, int(v)))
        except (TypeError, ValueError):
            return d

    clean_email = (email or "").strip()
    agb.update_config({
        "mail": {
            "email": clean_email,
            "outlook_address": clean_email,
            "mail_mode": clean_mode,
            "preset": preset if preset in chub.MAIL_PRESETS else "custom",
            "imap_host": (imap_host or "").strip(),
            "imap_port": _port(imap_port, 993),
            "smtp_host": (smtp_host or "").strip(),
            "smtp_port": _port(smtp_port, 465),
        }
    })
    if password:
        agb.set_secret("mail_password", password)
    return get_mail_config()


def save_accounts_config(
    email: str,
    imap_host: str,
    imap_port: int,
    smtp_host: str,
    smtp_port: int,
    password: str | None = None,
    moodle_url: str = "",
    mail_mode: str = "auto",
    outlook_address: str = "",
    moodle_user: str | None = None,
    moodle_password: str | None = None,
) -> dict[str, Any]:
    """Compatibilidad con la API antigua. Las contraseñas vacías ya NO borran las guardadas."""
    agb.save_moodle_credentials(
        url=(moodle_url or "").strip(),
        username=(moodle_user if moodle_user is not None else email or "").strip(),
        password=moodle_password or None,
    )
    save_mail_config(outlook_address or email, mail_mode, imap_host, imap_port, smtp_host, smtp_port, password or None)
    ui_log("Configuración de Moodle y Correo guardada correctamente.")
    return get_accounts_config()


# --------------------------------------------------------------------------- #
# Registro de ajustes configurables desde el panel ⚙
#   clave en config_jarvis.json -> (variable global, tipo, mínimo/opciones, máximo/longitud, valor por defecto)
# --------------------------------------------------------------------------- #
SETTINGS_SPEC: dict[str, tuple[str, str, Any, Any, Any]] = {
    # Asistente
    "assistant_name": ("ASSISTANT_NAME", "str", None, 24, "JARVIS"),
    "user_name": ("USER_NAME", "str", None, 40, ""),
    "reply_style": ("REPLY_STYLE", "choice", ("breve", "normal", "detallado"), None, "breve"),
    "custom_instructions": ("CUSTOM_INSTRUCTIONS", "str", None, 600, ""),
    "llm_temperature": ("LLM_TEMPERATURE", "float", 0.0, 1.2, 0.4),
    "max_tokens": ("MAX_TOKENS", "int", 40, 1000, 180),
    "history_limit": ("HISTORY_LIMIT", "int", 2, 30, 10),
    "memory_idle_min": ("MEMORY_IDLE_MIN", "int", 5, 180, 30),
    # Escucha
    "wake_threshold": ("WAKE_THRESHOLD", "float", 0.08, 0.85, 0.16),
    "input_gain": ("INPUT_GAIN", "float", 0.8, 8.0, 2.2),
    "vad_threshold": ("VAD_THRESHOLD", "float", 0.10, 0.80, 0.22),
    "silence_end": ("SILENCE_END", "float", 0.4, 3.0, 1.15),
    "active_silence_timeout": ("ACTIVE_SILENCE_TIMEOUT", "float", 3.0, 60.0, 10.0),
    "max_utterance": ("MAX_UTTERANCE", "float", 5.0, 60.0, 18.0),
    "post_speak_pause": ("POST_SPEAK_PAUSE", "float", 0.0, 3.0, 0.6),
    "wake_cooldown": ("WAKE_COOLDOWN", "float", 0.5, 6.0, 1.4),
    "sound_cues": ("SOUND_CUES", "bool", None, None, True),
    "auto_update_check": ("AUTO_UPDATE_CHECK", "bool", None, None, True),
    # Tiempo y sincronización
    "weather_city": ("WEATHER_CITY_LABEL", "str", None, 60, "Madrid"),
    "weather_lat": ("WEATHER_LAT", "float", -90.0, 90.0, 40.4168),
    "weather_lon": ("WEATHER_LON", "float", -180.0, 180.0, -3.7038),
    "weather_cache_sec": ("WEATHER_CACHE_TTL_SEC", "int", 60, 7200, 600),
    "moodle_cache_sec": ("MOODLE_CACHE_TTL_SEC", "int", 60, 3600, 300),
    # Comportamiento general
    "ollama_model": ("OLLAMA_MODEL", "str", None, 80, "qwen2.5:3b"),
    "startup_summary": ("STARTUP_SUMMARY", "bool", None, None, True),
    "keep_game_focus": ("KEEP_GAME_FOCUS", "bool", None, None, True),
    "ai_provider": ("SELECTED_AI_PROVIDER", "choice", ("auto", "local", "api", "chatgpt", "gemini", "claude"), None, "auto"),
    # Interfaz (los colores/tipografía los gestiona ThemeCustomizer)
    "hud_brightness": ("HUD_BRIGHTNESS", "float", 0.65, 1.25, 1.0),
    "hud_anim_speed": ("HUD_ANIM_SPEED", "float", 0.3, 2.5, 1.0),
    # Reconocimiento de voz (se aplican al reiniciar JARVIS)
    "whisper_gpu": ("WHISPER_GPU", "choice", ("large-v3-turbo", "large-v3", "medium", "small"), None, "large-v3-turbo"),
    "whisper_cpu": ("WHISPER_CPU", "choice", ("tiny", "base", "small", "medium"), None, "small"),
}
RESTART_SETTINGS = {"whisper_gpu", "whisper_cpu"}


def _coerce_setting(key: str, value: Any) -> Any:
    _var, kind, lo, hi, default = SETTINGS_SPEC[key]
    if kind == "bool":
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "si", "sí", "on", "yes")
        return bool(value)
    if kind == "int":
        try:
            return int(max(lo, min(hi, round(max(-1e12, min(1e12, float(value)))))))
        except (TypeError, ValueError, OverflowError):
            return default
    if kind == "float":
        try:
            return float(max(lo, min(hi, float(value))))
        except (TypeError, ValueError):
            return default
    if kind == "choice":
        v = str(value or "").strip().lower()
        return next((opt for opt in lo if opt.lower() == v), default)
    text = re.sub(r"\s+", " ", str(value if value is not None else "")).strip()
    return text[:hi] if hi else text


def apply_setting(key: str, value: Any, live: bool = True) -> Any:
    """Valida y aplica un ajuste en caliente. Devuelve el valor definitivo."""
    if key not in SETTINGS_SPEC:
        raise KeyError(key)
    final = _coerce_setting(key, value)
    if key in ("assistant_name", "ollama_model", "weather_city") and not final:
        final = SETTINGS_SPEC[key][4]
    globals()[SETTINGS_SPEC[key][0]] = final
    if key == "active_silence_timeout":
        globals()["WAIT_FOR_COMMAND"] = final
    if live and key in ("weather_city", "weather_lat", "weather_lon"):
        _weather_cache["ts"] = 0.0
        threading.Thread(target=lambda: refresh_weather(force=True), daemon=True).start()
    return final


def settings_snapshot() -> dict[str, Any]:
    values = {key: globals()[spec[0]] for key, spec in SETTINGS_SPEC.items()}
    defaults = {key: spec[4] for key, spec in SETTINGS_SPEC.items()}
    return {
        "values": values,
        "defaults": defaults,
        "restart": sorted(RESTART_SETTINGS),
        "mic_name": MIC_NAME,
        "voice": vox.snapshot(),
        "ui_customization": UI_CUSTOMIZATION,
        "subjects": list(agb.ASIGNATURAS_OFICIALES),
    }


def load_user_config() -> None:
    global WAKE_THRESHOLD, INPUT_GAIN, EDGE_VOICE, OLLAMA_MODEL, MIC_NAME
    global STARTUP_SUMMARY, KEEP_GAME_FOCUS, SELECTED_AI_PROVIDER
    global HUD_BRIGHTNESS, HUD_ANIM_SPEED, HUD_THEME, UI_CUSTOMIZATION
    cfg = agb.read_config()
    try:
        vox.load_state(cfg.get("voice_settings") if cfg else None, str(cfg.get("edge_voice") or "") if cfg else "")
        EDGE_VOICE = vox.edge_voice_name()
    except Exception as exc:
        print(f"Aviso: no se pudieron cargar los ajustes de voz ({exc})", flush=True)
    if not cfg:
        return
    for _key in SETTINGS_SPEC:
        if _key in cfg:
            try:
                apply_setting(_key, cfg[_key], live=False)
            except Exception:
                pass
    try:
        if "wake_threshold" in cfg:
            WAKE_THRESHOLD = max(0.08, min(0.85, float(cfg["wake_threshold"])))
        if "input_gain" in cfg:
            INPUT_GAIN = max(0.8, min(8.0, float(cfg["input_gain"])))
        if "mic_name" in cfg:
            MIC_NAME = str(cfg.get("mic_name") or "").strip()
        if cfg.get("edge_voice"):
            EDGE_VOICE = str(cfg["edge_voice"]).strip()
        if cfg.get("ollama_model"):
            OLLAMA_MODEL = str(cfg["ollama_model"]).strip()
        if "startup_summary" in cfg:
            STARTUP_SUMMARY = bool(cfg["startup_summary"])
        if "keep_game_focus" in cfg:
            KEEP_GAME_FOCUS = bool(cfg["keep_game_focus"])
        if cfg.get("ai_provider"):
            SELECTED_AI_PROVIDER = str(cfg["ai_provider"]).strip().lower()
        if "hud_brightness" in cfg:
            HUD_BRIGHTNESS = max(0.65, min(1.25, float(cfg["hud_brightness"])))
        if "hud_anim_speed" in cfg:
            HUD_ANIM_SPEED = max(0.3, min(2.5, float(cfg["hud_anim_speed"])))
        if cfg.get("hud_theme") in ("cyan", "gold"):
            HUD_THEME = str(cfg["hud_theme"])
        if isinstance(cfg.get("ui_customization"), dict):
            UI_CUSTOMIZATION = dict(cfg["ui_customization"])
    except Exception:
        pass


def save_user_config() -> None:
    try:
        patch: dict[str, Any] = {
            "wake_threshold": WAKE_THRESHOLD,
            "input_gain": INPUT_GAIN,
            "mic_name": MIC_NAME,
            "edge_voice": vox.edge_voice_name(),
            "voice_settings": vox.to_config(),
            "hud_theme": HUD_THEME,
        }
        for _key, _spec in SETTINGS_SPEC.items():
            patch[_key] = globals()[_spec[0]]
        if isinstance(UI_CUSTOMIZATION, dict):
            patch["ui_customization"] = UI_CUSTOMIZATION
        agb.update_config(patch)
    except OSError as exc:
        ui_log(f"Error guardando configuración: {exc}")


# --------------------------------------------------------------------------- #
# Correo unificado (IMAP/SMTP + Outlook Desktop)
# --------------------------------------------------------------------------- #
def fetch_unified_inbox(limit: int = 20) -> dict[str, Any]:
    cfg = get_accounts_config()
    mode = cfg.get("mail_mode", "auto")

    if mode == "imap":
        return chub.list_recent_imap_mails(cfg, limit=limit)
    if mode == "outlook":
        return outlk.list_recent_outlook_mails(limit=limit)

    # Modo auto: probar IMAP si hay cuenta y contraseña, y combinar/caer en Outlook si está disponible
    has_imap_creds = bool((cfg.get("email") or cfg.get("outlook_address")) and cfg.get("has_password"))
    imap_res = chub.list_recent_imap_mails(cfg, limit=limit) if has_imap_creds else None
    out_res = outlk.list_recent_outlook_mails(limit=limit) if outlk.HAS_OUTLOOK_COM else None

    if imap_res and imap_res.get("ok") and out_res and out_res.get("ok"):
        combined = (imap_res.get("messages") or []) + (out_res.get("messages") or [])
        return {"ok": True, "error": "", "messages": combined[:limit], "source": "auto"}
    if imap_res and imap_res.get("ok"):
        return imap_res
    if out_res and out_res.get("ok"):
        return out_res
    if imap_res:
        return imap_res
    if out_res:
        return out_res
    return {
        "ok": False,
        "error": "Configura tu cuenta y contraseña en 'Moodle / Correo' para conectar tu bandeja de entrada.",
        "messages": [],
    }


def fetch_unified_mail_detail(msg_id: str) -> dict[str, Any]:
    cfg = get_accounts_config()
    sid = str(msg_id or "")
    if sid.startswith("imap:"):
        msg = chub.read_imap_message(cfg, sid)
    elif sid.startswith("outlook:"):
        msg = outlk.read_outlook_message(sid)
    elif cfg.get("mail_mode") == "imap" or not outlk.HAS_OUTLOOK_COM:
        msg = chub.read_imap_message(cfg, sid)
    else:
        msg = outlk.read_outlook_message(sid)

    msg["agenda_proposal"] = chub.detect_academic_proposal_in_mail(
        str(msg.get("subject") or ""),
        str(msg.get("body") or ""),
    )
    return msg


def send_unified_email(to_list: list[str], subject: str, body: str, attachments: list[str] | None = None) -> tuple[bool, str]:
    cfg = get_accounts_config()
    mode = cfg.get("mail_mode", "auto")
    if mode == "outlook":
        return outlk.send_outlook_mail_confirmed(to_list, subject, body, attachments)
    if mode == "imap":
        return chub.send_smtp_confirmed(cfg, to_list, subject, body, attachments)

    if (cfg.get("email") or cfg.get("outlook_address")) and cfg.get("has_password"):
        ok, msg = chub.send_smtp_confirmed(cfg, to_list, subject, body, attachments)
        if ok or not outlk.HAS_OUTLOOK_COM:
            return ok, msg
    if outlk.HAS_OUTLOOK_COM:
        return outlk.send_outlook_mail_confirmed(to_list, subject, body, attachments)
    return False, "Configura tu correo y contraseña SMTP en 'Moodle / Correo' antes de enviar mensajes."


# --------------------------------------------------------------------------- #
# Clima real de la ciudad configurada
# --------------------------------------------------------------------------- #
def _weather_code_desc(code: Any) -> str:
    try:
        c = int(code)
    except Exception:
        return "Variable"
    if c == 0:
        return "Despejado"
    if c in (1, 2):
        return "Poco nuboso"
    if c == 3:
        return "Nublado"
    if c in (45, 48):
        return "Niebla"
    if c in (51, 53, 55, 56, 57, 61, 63, 65, 80, 81, 82):
        return "Lluvia"
    if c in (95, 96, 99):
        return "Tormenta"
    return "Variable"


def refresh_weather(force: bool = False) -> dict[str, Any]:
    now_ts = time.time()
    if not force and _weather_cache["temp_c"] is not None and (now_ts - _weather_cache["ts"]) < WEATHER_CACHE_TTL_SEC:
        return dict(_weather_cache)
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={WEATHER_LAT}&longitude={WEATHER_LON}"
        "&current=temperature_2m,apparent_temperature,weather_code&timezone=Europe%2FMadrid"
    )
    try:
        with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=5) as resp:
            cur = (json.loads(resp.read().decode("utf-8", errors="ignore")).get("current")) or {}
        if cur.get("temperature_2m") is not None:
            _weather_cache["ts"] = now_ts
            _weather_cache["temp_c"] = round(float(cur["temperature_2m"]), 1)
            _weather_cache["feels_c"] = round(float(cur.get("apparent_temperature", cur["temperature_2m"])), 1)
            _weather_cache["desc"] = _weather_code_desc(cur.get("weather_code"))
            _enqueue_ui("weather", dict(_weather_cache))
    except Exception:
        pass
    return dict(_weather_cache)


def weather_spoken_answer() -> str:
    w = refresh_weather(force=False)
    if w.get("temp_c") is None:
        return f"Ahora mismo no he podido consultar la temperatura de {WEATHER_CITY_LABEL}."
    return f"En {WEATHER_CITY_LABEL} hay {str(w['temp_c']).replace('.', ',')} grados y está {w['desc'].lower()}."


# --------------------------------------------------------------------------- #
# Memoria y Canales guardados
# --------------------------------------------------------------------------- #
def load_memory() -> dict[str, Any]:
    default: dict[str, Any] = {"artist_channels": {}, "youtuber_channels": {}, "notes": []}
    if not os.path.exists(MEMORY_FILE):
        return default
    try:
        with open(MEMORY_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return default
        data.setdefault("artist_channels", {})
        data.setdefault("youtuber_channels", {})
        data.setdefault("notes", [])
        return data
    except Exception:
        return default


def save_memory(data: dict[str, Any]) -> None:
    data["notes"] = list(data.get("notes", []))[-MAX_MEMORY_ITEMS:]
    try:
        agb._atomic_write_json(agb.BASE_DIR / "memory.json", data)
    except OSError:
        pass


def list_saved_channels() -> list[dict[str, str]]:
    mem = load_memory()
    out: list[dict[str, str]] = []
    for kind, sec in (("youtuber", "youtuber_channels"), ("artista", "artist_channels")):
        block = mem.get(sec) or {}
        if isinstance(block, dict):
            for name, url in block.items():
                if name and url:
                    out.append({"name": str(name).strip(), "kind": kind, "url": str(url).strip()})
    return out


def add_saved_channel(name: str, kind: str, url: str) -> None:
    clean_name = (name or "").strip()
    clean_url = (url or "").strip()
    if not clean_name or not clean_url:
        return
    if clean_url.startswith("www."):
        clean_url = "https://" + clean_url
    sec = "artist_channels" if norm(kind) == "artista" else "youtuber_channels"
    mem = load_memory()
    mem.setdefault(sec, {})[clean_name] = clean_url
    save_memory(mem)
    notify_channels_refresh()


def delete_saved_channel(kind: str, name: str) -> None:
    sec = "artist_channels" if norm(kind) == "artista" else "youtuber_channels"
    mem = load_memory()
    if isinstance(mem.get(sec), dict) and name in mem[sec]:
        del mem[sec][name]
        save_memory(mem)
        notify_channels_refresh()


# --------------------------------------------------------------------------- #
# 1. Micrófono universal de PC / MacBook (Remuestreo + AGC + Selección real)
# --------------------------------------------------------------------------- #
LOOPBACK_BLACKLIST = ("stereo mix", "mezcla estereo", "what u hear", "loopback", "sound mapper", "asignador de sonido")


def list_input_microphones() -> list[dict[str, Any]]:
    """Devuelve la lista limpia de micrófonos físicos/reales conectados al PC o MacBook."""
    if not HAS_SOUNDDEVICE:
        return []
    try:
        devices = sd.query_devices()
        default_in = sd.default.device[0]
    except Exception:
        return []

    out: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for idx, d in enumerate(devices):
        max_ch = int(d.get("max_input_channels") or 0)
        if max_ch <= 0:
            continue
        raw_name = clean_ui_text(d.get("name") or f"Micrófono #{idx}").strip()
        n_low = norm(raw_name)
        if any(bad in n_low for bad in LOOPBACK_BLACKLIST):
            continue
        is_def = default_in is not None and int(default_in) == idx
        dedup_k = n_low
        if dedup_k in seen_names and not is_def:
            continue
        seen_names.add(dedup_k)
        out.append({
            "index": idx,
            "name": raw_name,
            "samplerate": int(d.get("default_samplerate") or 48000),
            "channels": max_ch,
            "is_default": is_def,
        })
    return out


def find_mic(name_substr: str = "") -> int:
    if not HAS_SOUNDDEVICE:
        raise RuntimeError("Librería sounddevice / PortAudio no disponible.")
    devices = sd.query_devices()
    all_inputs = [(i, d) for i, d in enumerate(devices) if int(d.get("max_input_channels") or 0) > 0]
    if not all_inputs:
        raise RuntimeError("No se ha detectado ningún micrófono conectado en este equipo.")

    pref = (name_substr or "").strip()
    if pref and pref.lower() != "auto":
        pref_norm = norm(pref)
        for i, d in all_inputs:
            if pref_norm in norm(d.get("name", "")):
                return i

    # Modo automático: priorizar el micrófono predeterminado del sistema operativo si no es Stereo Mix
    default_in = sd.default.device[0]
    if default_in is not None and int(default_in) >= 0:
        d_idx = int(default_in)
        if d_idx < len(devices) and int(devices[d_idx].get("max_input_channels") or 0) > 0:
            d_name = norm(devices[d_idx].get("name", ""))
            if not any(bad in d_name for bad in LOOPBACK_BLACKLIST):
                return d_idx

    # Buscar micrófonos integrados reales de portátil / PC / auriculares
    preferred_keywords = ("microphone", "microfono", "macbook", "built-in", "integrado", "realtek", "array", "usb", "headset", "auricular")
    for i, d in all_inputs:
        d_name = norm(d.get("name", ""))
        if not any(bad in d_name for bad in LOOPBACK_BLACKLIST) and any(k in d_name for k in preferred_keywords):
            return i

    for i, d in all_inputs:
        if not any(bad in norm(d.get("name", "")) for bad in LOOPBACK_BLACKLIST):
            return i
    return all_inputs[0][0]


class ResamplingMicStream:
    """
    Envuelve sd.InputStream aceptando cualquier frecuencia nativa del micrófono del PC/Mac
    (48000 Hz, 44100 Hz, 16000 Hz, mono o estéreo) y entrega bloques limpios a 16000 Hz.
    """

    def __init__(self, device_idx: int) -> None:
        self.device_idx = device_idx
        self.stream = None
        self.native_sr = SAMPLE_RATE
        self.channels = 1
        self._buf_16k = np.zeros(0, dtype=np.float32)

    def __enter__(self):
        dev = sd.query_devices(self.device_idx)
        native_sr = round(float(dev.get("default_samplerate") or 48000))
        max_ch = max(1, min(2, int(dev.get("max_input_channels") or 1)))

        candidates = [
            (SAMPLE_RATE, 1),
            (native_sr, 1),
            (48000, 1),
            (44100, 1),
            (native_sr, max_ch),
            (48000, max_ch),
            (44100, max_ch),
        ]
        seen_cands = set()
        last_err = None
        for sr, ch in candidates:
            if sr <= 0 or (sr, ch) in seen_cands:
                continue
            seen_cands.add((sr, ch))
            try:
                hw_block = max(256, round(sr * FRAME_SEC))
                st = sd.InputStream(
                    samplerate=sr,
                    channels=ch,
                    dtype="float32",
                    blocksize=hw_block,
                    device=self.device_idx,
                )
                st.start()
                self.stream = st
                self.native_sr = sr
                self.channels = ch
                return self
            except Exception as exc:
                last_err = exc
        raise RuntimeError(f"No se pudo abrir el micrófono #{self.device_idx}: {last_err}")

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    @property
    def read_available(self) -> int:
        if self.stream is None:
            return 0
        avail_hw = int(getattr(self.stream, "read_available", 0))
        est_16k = int(avail_hw * SAMPLE_RATE / max(1, self.native_sr))
        return len(self._buf_16k) + est_16k

    def _pull_chunk_16k(self) -> np.ndarray:
        hw_frames = max(256, round(self.native_sr * FRAME_SEC))
        raw, _ = self.stream.read(hw_frames)
        arr = np.asarray(raw, dtype=np.float32)
        mono = arr.mean(axis=1) if (arr.ndim == 2 and arr.shape[1] > 1) else arr.reshape(-1)
        if len(mono) > 16:
            mono = mono - float(np.mean(mono))
        if self.native_sr == SAMPLE_RATE or len(mono) == 0:
            return mono.astype(np.float32)
        out_len = max(1, round(len(mono) * SAMPLE_RATE / self.native_sr))
        x_old = np.linspace(0.0, 1.0, num=len(mono), endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=out_len, endpoint=False)
        return np.interp(x_new, x_old, mono).astype(np.float32)

    def read(self, n_frames: int) -> tuple[np.ndarray, bool]:
        while len(self._buf_16k) < n_frames:
            chunk = self._pull_chunk_16k()
            if len(chunk) == 0:
                break
            self._buf_16k = np.concatenate([self._buf_16k, chunk])
        out = self._buf_16k[:n_frames]
        self._buf_16k = self._buf_16k[n_frames:]
        if len(out) < n_frames:
            out = np.pad(out, (0, n_frames - len(out)))
        return out.reshape(-1, 1), False


def _apply_smart_gain(mono_float: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """
    Aplica la ganancia del usuario + Control Automático de Ganancia (AGC) suave con
    limitador hiperbólico (tanh) para que voces bajas se escuchen claro y voces altas jamás saturen.
    """
    global _agc_gain
    rms = float(np.sqrt(np.mean(mono_float * mono_float))) + 1e-9
    if rms > 0.0025:
        desired = np.clip(0.11 / max(rms * INPUT_GAIN, 1e-6), 0.65, 4.2)
        _agc_gain = 0.85 * _agc_gain + 0.15 * float(desired)
    boosted = mono_float * (INPUT_GAIN * _agc_gain)
    # Soft-clipping continuo sin recorte cuadrado
    clean_float = np.tanh(boosted).astype(np.float32)
    pcm_int16 = np.clip(clean_float * 32767.0, -32768, 32767).astype(np.int16)
    return pcm_int16, clean_float


def read_block(stream) -> tuple[np.ndarray, float]:
    data, _ = stream.read(FRAME)
    col = np.asarray(data[:, 0] if getattr(data, "ndim", 1) == 2 else data)
    if np.issubdtype(col.dtype, np.floating):
        pcm, x = _apply_smart_gain(col.astype(np.float32))
    else:
        raw_f = col.astype(np.float32) / 32768.0
        pcm, x = _apply_smart_gain(raw_f)
    db = 20.0 * np.log10(float(np.sqrt(np.mean(x * x))) + 1e-9)
    if not shutdown.is_set() and not _is_audio_guarded():
        _enqueue_ui("level", float(db))
        _enqueue_ui("spec", hx.spectrum(x))
    return pcm, float(db)


def to_float(pcm: np.ndarray) -> np.ndarray:
    return pcm.astype(np.float32) / 32768.0


def drain(stream) -> None:
    try:
        while stream.read_available >= FRAME:
            stream.read(FRAME)
    except Exception:
        pass


def test_microphone_capture(duration_sec: float = 2.6) -> dict[str, Any]:
    """Prueba real de 2.6s sobre el micrófono seleccionado para diagnosticar volumen y voz."""
    if not HAS_SOUNDDEVICE:
        return {
            "ok": False,
            "message": "En vista previa remota usa el botón '🎙️ Hablar' de la barra inferior (Micrófono Web del navegador). En tu PC/Mac ejecuta jarvis.py para usar el driver nativo.",
        }
    try:
        idx = find_mic(MIC_NAME)
        dev_name = clean_ui_text(sd.query_devices(idx).get("name", f"#{idx}"))
        blocks: list[np.ndarray] = []
        peak_db = -90.0
        n_steps = max(5, round(duration_sec / FRAME_SEC))
        with ResamplingMicStream(idx) as st:
            for _ in range(n_steps):
                pcm, db = read_block(st)
                peak_db = max(peak_db, db)
                blocks.append(pcm)
        audio = to_float(np.concatenate(blocks))
        heard_txt = ""
        if whisper_model is not None and peak_db > -52.0:
            heard_txt, _ = transcribe(audio)
        if peak_db < -54.0:
            return {
                "ok": False,
                "message": f"Micrófono '{dev_name}' abierto, pero entra señal muy baja ({peak_db:.1f} dB). Revisa permisos de micrófono del sistema o sube la ganancia.",
            }
        extra = f' · Transcrito: "{heard_txt}"' if heard_txt else " · Señal clara recibida"
        return {
            "ok": True,
            "message": f"Micrófono '{dev_name}' funcionando perfecto (pico {peak_db:.1f} dB){extra}.",
        }
    except Exception as exc:
        return {"ok": False, "message": f"Error probando micrófono: {exc}"}


class SpeechDetector:
    def __init__(self, model) -> None:
        self.model = model
        self.carry = np.zeros(0, dtype=np.float32)

    def reset(self) -> None:
        self.model.reset_states()
        self.carry = np.zeros(0, dtype=np.float32)

    def prob(self, x: np.ndarray) -> float:
        buf = np.concatenate([self.carry, x])
        n = len(buf) // 512
        best = 0.0
        for i in range(n):
            part = torch_mod.from_numpy(np.ascontiguousarray(buf[i * 512:(i + 1) * 512]))
            best = max(best, float(self.model(part, SAMPLE_RATE).item()))
        self.carry = buf[n * 512:]
        return best


# --------------------------------------------------------------------------- #
# 2. Carga progresiva de modelos + Watchers (Moodle, Correo, Social, Móvil)
# --------------------------------------------------------------------------- #
def warmup(model) -> None:
    segments, _ = model.transcribe(
        np.zeros(16000, dtype=np.float32),
        language="es",
        beam_size=1,
        vad_filter=False,
    )
    list(segments)


def sync_moodle_into_agenda(force: bool = False) -> tuple[bool, str]:
    global _moodle_last_sync
    now_ts = time.time()
    if not force and (now_ts - _moodle_last_sync) < MOODLE_CACHE_TTL_SEC:
        return True, "Caché Moodle reciente"
    try:
        ok, msg = agb.sync_moodle_incremental(log_fn=ui_log)
    except Exception as exc:  # nunca dejar morir el hilo
        ok, msg = False, f"Error inesperado sincronizando Moodle: {exc}"
    _moodle_sync_state.update({"ok": ok, "message": msg, "ts": time.time()})
    push_modules_status()
    notices = agb.load_moodle_notices()
    _enqueue_ui("moodle_notices", notices)
    if ok:
        _moodle_last_sync = now_ts
        for it in get_sorted_agenda_items(include_done=False, source_filter="moodle")[:15]:
            ws_data = doceng.list_activity_files(it)
            if ws_data.get("attachments") and not it.get("attachments"):
                it["attachments"] = ws_data["attachments"]
        notify_agenda_refresh()
        set_boot_stage("moodle", "ok", msg)
    else:
        notify_agenda_refresh()
        set_boot_stage("moodle", "warn", msg)
    return ok, msg


def _on_incoming_mail(mail_info: dict[str, str]) -> None:
    global _last_mail_summary
    sender = mail_info.get("from", "Remitente desconocido")
    subj = mail_info.get("subject", "Sin asunto")
    dedup_key = f"{sender.lower()}|{subj.lower()}"
    with state_lock:
        if dedup_key in _announced_mail_keys:
            return
        _announced_mail_keys.append(dedup_key)
        summary = f"Nuevo correo de {sender} con asunto: {subj}."
        _last_mail_summary = summary

    ui_log(summary)
    _enqueue_ui("alert", {"tag": "CORREO", "title": subj, "sub": sender})
    if not muted.is_set() and not shutdown.is_set():
        threading.Thread(target=speak, args=(summary,), daemon=True).start()


def _social_notifications_loop() -> None:
    seen: set[str] = set()
    while not shutdown.is_set():
        if len(seen) > 1000:
            seen.clear()
        for ev in chub.poll_windows_social_notifications(seen):
            msg = f"Mensaje nuevo en {ev['app']} de {ev['sender']}."
            ui_log(f"{msg} {ev['text']}")
            _enqueue_ui("alert", {"tag": ev["app"].upper(), "title": ev["sender"], "sub": ev["text"][:80]})
            if not muted.is_set():
                threading.Thread(target=speak, args=(msg,), daemon=True).start()
        if shutdown.wait(12):
            return


def _periodic_maintenance_loop() -> None:
    """Mantenimiento automático para estabilidad en sesiones largas."""
    while not shutdown.is_set():
        if shutdown.wait(1800):
            return
        try:
            sysopt.cleanup_stale_tts_temp_files(max_age_sec=600)
            today_iso = datetime.date.today().isoformat()
            stale_rem = [r for r in _announced_reminders if today_iso not in r]
            for r in stale_rem:
                _announced_reminders.discard(r)
            sync_moodle_into_agenda(force=False)
            refresh_weather(force=False)
        except Exception:
            pass


def build_startup_summary() -> str:
    parts = [f"Sistemas en línea. {time_answer()}"]
    w = refresh_weather(force=False)
    if w.get("temp_c") is not None:
        parts.append(f"En {WEATHER_CITY_LABEL} estamos a {str(w['temp_c']).replace('.', ',')} grados.")
    today_items = get_agenda_items_for_date(datetime.date.today())
    if today_items:
        parts.append(f"Hoy tienes {len(today_items)} actividades pendientes.")
    return " ".join(parts)


def _init_openwakeword_safe():
    """Carga openWakeWord descargando el modelo 'hey_jarvis' automáticamente si falta en la primera ejecución."""
    from openwakeword.model import Model

    for kwargs in (
        {"wakeword_models": [WAKE_MODEL], "inference_framework": "onnx"},
        {"wakeword_models": [WAKE_MODEL]},
    ):
        try:
            return Model(**kwargs)
        except Exception:
            pass

    try:
        from openwakeword import utils as oww_utils

        oww_utils.download_models([WAKE_MODEL])
        return Model(wakeword_models=[WAKE_MODEL], inference_framework="onnx")
    except Exception:
        return Model()


def _prepare_ollama() -> None:
    """Arranca/comprueba Ollama y precarga el modelo (en paralelo con Whisper)."""
    set_boot_stage("ollama", "loading", f"Verificando {OLLAMA_MODEL}...")
    try:
        ok_ollama = ollama_boot.ensure(OLLAMA_MODEL, ui_log, ui_status, allow_pull=False)
    except Exception as exc:
        ok_ollama = False
        ui_log(f"Aviso de Ollama: {exc}")
    if ok_ollama:
        try:
            ollama_boot.safe_chat(
                model=OLLAMA_MODEL,
                messages=[{"role": "user", "content": "ok"}],
                think=False,
                options={"num_predict": 1},
                keep_alive=KEEP_ALIVE,
            )
            set_boot_stage("ollama", "ok", f"{OLLAMA_MODEL} activo")
        except Exception as exc:
            set_boot_stage("ollama", "warn", f"Ollama abierto ({exc})")
    else:
        set_boot_stage("ollama", "warn", "Modo órdenes locales / Web IA")


def load_models() -> None:
    global whisper_model, vad, oww, torch_mod, MIC_IDX, DEVICE, _mobile_token, _backend_mic_running

    load_user_config()
    ensure_shortcuts_dir()
    agb.load_agenda_unified()
    notify_agenda_refresh()
    notify_channels_refresh()
    _enqueue_ui("moodle_notices", agb.load_moodle_notices())

    threading.Thread(target=sync_moodle_into_agenda, kwargs={"force": True}, daemon=True).start()
    threading.Thread(target=refresh_weather, kwargs={"force": True}, daemon=True).start()

    outlk.OutlookMailWatcher(_on_incoming_mail, shutdown, poll_seconds=30).start()
    chub.MailWatcher(get_accounts_config, _on_incoming_mail, shutdown).start()

    def _modules_loop() -> None:
        while not shutdown.wait(60):
            push_modules_status()

    threading.Thread(target=_modules_loop, daemon=True).start()
    threading.Thread(target=_social_notifications_loop, daemon=True).start()
    threading.Thread(target=_periodic_maintenance_loop, daemon=True).start()

    _mobile_token = chub.start_mobile_bridge_server(
        command_fn=lambda cmd: execute_command_sync(cmd, speak_out=not muted.is_set()),
        status_fn=lambda: {
            "status": "muted" if muted.is_set() else "online",
            "pending_tasks": len(get_sorted_agenda_items(include_done=False)),
            "moodle_notices": len(agb.load_moodle_notices()),
            "weather": dict(_weather_cache),
        },
        shutdown_event=shutdown,
    )

    mic_hw_ok = False
    set_boot_stage("mic", "loading", "Detectando micrófono...")
    try:
        MIC_IDX = find_mic(MIC_NAME)
        dev_info = sd.query_devices(MIC_IDX)
        mic_label = clean_ui_text(dev_info["name"])
        mic_sr = int(dev_info.get("default_samplerate") or 48000)
        set_boot_stage("mic", "ok", f"#{MIC_IDX} {mic_label[:24]} ({mic_sr // 1000}kHz)")
        ui_log(f"Micrófono activo #{MIC_IDX}: {mic_label} ({mic_sr} Hz -> 16000 Hz)")
        mic_hw_ok = True
    except Exception as exc:
        set_boot_stage("mic", "warn", "Usando Micrófono Web / HUD")
        ui_log(f"Aviso de micrófono local: {exc}")

    # 1. Cargar Torch + Silero VAD de forma independiente
    set_boot_stage("vad", "loading", "Cargando VAD y palabra clave...")
    try:
        import torch
        from silero_vad import load_silero_vad

        torch_mod = torch
        if torch.cuda.is_available():
            DEVICE = "cuda"
            ui_log(f"GPU CUDA activa: {torch.cuda.get_device_name(0)}")
        else:
            DEVICE = "cpu"
        vad = SpeechDetector(load_silero_vad())
    except Exception as exc:
        ui_log(f"Aviso cargando Silero VAD: {exc}")

    # 2. Cargar openWakeWord de forma independiente (si falla, VAD+Whisper siguen activos)
    try:
        oww = _init_openwakeword_safe()
        set_boot_stage("vad", "ok", f"VAD + '{WAKE_PHRASE}' activos")
    except Exception as exc:
        oww = None
        if vad is not None:
            set_boot_stage("vad", "ok", "Detección por voz VAD activa")
            ui_log(f"openWakeWord en modo respaldo VAD ({exc})")
        else:
            set_boot_stage("vad", "warn", "Modo Micrófono Web / Texto")

    # 3. Cargar Faster-Whisper de forma independiente (GPU -> CPU small -> CPU base)
    ollama_thread = threading.Thread(target=_prepare_ollama, daemon=True)
    ollama_thread.start()  # en paralelo con Whisper

    set_boot_stage("whisper", "loading", "Cargando Whisper...")
    try:
        from faster_whisper import WhisperModel

        if DEVICE == "cuda":
            try:
                whisper_model = WhisperModel(WHISPER_GPU, device="cuda", compute_type="float16")
                warmup(whisper_model)
                set_boot_stage("whisper", "ok", f"{WHISPER_GPU} (CUDA)")
            except Exception as gpu_exc:
                DEVICE = "cpu"
                ui_log(f"CUDA fallback a CPU ({gpu_exc})")

        if whisper_model is None:
            try:
                whisper_model = WhisperModel(WHISPER_CPU, device="cpu", compute_type="int8")
                warmup(whisper_model)
                set_boot_stage("whisper", "ok", f"{WHISPER_CPU} (CPU alta precisión)")
            except Exception:
                whisper_model = WhisperModel(WHISPER_CPU_FALLBACK, device="cpu", compute_type="int8")
                warmup(whisper_model)
                set_boot_stage("whisper", "ok", f"{WHISPER_CPU_FALLBACK} (CPU)")
    except Exception as exc:
        whisper_model = None
        set_boot_stage("whisper", "warn", "Voz Web / Texto activo")
        ui_log(f"Aviso cargando Whisper local: {exc}")

    if HAS_PYGAME:
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init()
        except Exception as exc:
            ui_log(f"Aviso de salida de audio (mixer): {exc}")

    ollama_thread.join(timeout=90)

    _backend_mic_running = bool(mic_hw_ok and vad is not None and whisper_model is not None)
    _enqueue_ui(
        "mic_list",
        {
            "devices": list_input_microphones(),
            "selected": MIC_NAME,
            "active_backend": _backend_mic_running,
        },
    )
    _models_ready.set()
    _enqueue_ui("boot_ready", True)
    push_modules_status()

    if _backend_mic_running:
        ui_status(f'STANDBY · DI "{WAKE_PHRASE.upper()}" O PULSA 🎙️')
        ui_log(f'Micrófono listo. Di "{WAKE_PHRASE}" / "Jarvis" o pulsa el botón 🎙️ Hablar.')
    else:
        ui_status("ONLINE · PULSA 🎙️ HABLAR O ESCRIBE TU ORDEN")
        ui_log("HUD operativo. Puedes usar el botón '🎙️ Hablar' con el micrófono del navegador o escribir órdenes.")

    if STARTUP_SUMMARY and not muted.is_set() and not shutdown.is_set():
        threading.Thread(target=lambda: speak(build_startup_summary()), daemon=True).start()


# --------------------------------------------------------------------------- #
# 3. Transcripción, captura sin repetir wake-word y silencio de 10s
# --------------------------------------------------------------------------- #
def normalize_for_whisper(x: np.ndarray) -> np.ndarray:
    rms = float(np.sqrt(np.mean(x * x))) + 1e-9
    gain = min(TARGET_RMS / rms, MAX_GAIN)
    return np.clip(x * gain, -1.0, 1.0).astype(np.float32)


def transcribe(audio: np.ndarray) -> tuple[str, float]:
    if whisper_model is None:
        return "", -9.0
    raw_rms = float(np.sqrt(np.mean(audio * audio)))
    if raw_rms < MIN_SPEECH_RMS:
        return "", -9.0
    x = normalize_for_whisper(audio)
    beam = BEAM_GPU if DEVICE == "cuda" else BEAM_CPU
    segments, _ = whisper_model.transcribe(
        x,
        language="es",
        task="transcribe",
        beam_size=beam,
        temperature=(0.0, 0.2),
        initial_prompt=whisper_prompt(),
        vad_filter=False,
        condition_on_previous_text=False,
        no_speech_threshold=0.72,
        log_prob_threshold=-1.65,
        compression_ratio_threshold=2.2,
    )
    kept, logps = [], []
    for s in segments:
        txt = s.text.strip()
        if txt and not CJK_RE.search(txt) and s.compression_ratio <= 2.2 and getattr(s, "no_speech_prob", 0.0) < 0.68:
            kept.append(txt)
            logps.append(s.avg_logprob)
    text = " ".join(kept).strip()
    conf = float(np.mean(logps)) if logps else -9.0
    low = norm(text).strip(PUNCT)
    if len(low) < 2 or low in HALLUCINATIONS or any(h in low for h in HALLUCINATIONS if len(h) > 8):
        return "", conf
    return text, conf


def transcribe_step(audio: np.ndarray) -> tuple[str, float]:
    set_step("transcribe", "active", "")
    try:
        text, conf = transcribe(audio)
    except Exception as exc:
        set_step("transcribe", "error", f"Error: {exc}")
        return "", -9.0
    if not text:
        set_step("transcribe", "idle", "Silencio")
        return "", conf
    set_step("transcribe", "done", f'"{text}"')
    ui_log(f'Oído: "{text}" (confianza {conf:.2f})')
    _enqueue_ui("heard", clean_ui_text(text))
    return text, conf


def _wait_until_not_speaking(stream) -> None:
    """Drena el micrófono mientras JARVIS está reproduciendo audio para evitar bucles de retroalimentación."""
    guard_triggered = False
    while not shutdown.is_set() and _is_audio_guarded():
        guard_triggered = True
        drain(stream)
        time.sleep(0.05)
    if guard_triggered:
        drain(stream)
        if vad is not None:
            vad.reset()
        if oww is not None:
            oww.reset()


def capture(
    stream,
    pre_blocks: list[np.ndarray],
    speaking: bool,
    wait_silence_sec: float = ACTIVE_SILENCE_TIMEOUT,
) -> tuple[np.ndarray | None, bool]:
    """
    Captura una frase del usuario.
    Devuelve (audio_float, timed_out_by_silence):
    - Si el usuario no habla durante `wait_silence_sec` (10 s por defecto), devuelve (None, True).
    - Si habla y termina la frase tras `SILENCE_END` segundos de pausa, devuelve (audio, False).
    """
    vad.reset()
    frames = list(pre_blocks)
    started = speaking
    silent = 0.0
    elapsed = 0.0
    silence_waited = 0.0
    voice_frames = 2 if speaking else 0

    while elapsed < MAX_UTTERANCE and not shutdown.is_set() and not muted.is_set():
        if _is_audio_guarded():
            _wait_until_not_speaking(stream)
            if not started:
                frames.clear()
                silence_waited = 0.0
                elapsed = 0.0
            continue

        pcm, db = read_block(stream)
        voice_prob = vad.prob(to_float(pcm)) if db > IDLE_DB_THRESHOLD else 0.0

        if voice_prob >= VAD_THRESHOLD:
            if not started:
                frames = frames[-int(PRE_ROLL_SEC / FRAME_SEC):]
            started = True
            silent = 0.0
            silence_waited = 0.0
            voice_frames += 1
            frames.append(pcm)
            elapsed += FRAME_SEC
        elif started:
            frames.append(pcm)
            elapsed += FRAME_SEC
            silent += FRAME_SEC
            if silent >= SILENCE_END:
                break
        else:
            frames.append(pcm)
            if len(frames) > int(PRE_ROLL_SEC / FRAME_SEC):
                frames.pop(0)
            silence_waited += FRAME_SEC
            if silence_waited >= wait_silence_sec:
                return None, True

    if not started or voice_frames < 3 or muted.is_set() or not frames:
        return None, False
    return to_float(np.concatenate(frames)), False


def _probe_immediate_continuation(stream, pre_blocks: list[np.ndarray]) -> tuple[list[np.ndarray], bool]:
    """
    Comprueba si el usuario sigue hablando inmediatamente tras decir 'Hey Jarvis'
    (ej. 'Hey Jarvis qué tengo hoy'), evitando pisarle la voz con 'Dime' ni obligarle a repetir.
    """
    vad.reset()
    collected = list(pre_blocks)
    speech_hits = 0
    for _ in range(4):  # ~0.32 s
        if shutdown.is_set() or muted.is_set() or _is_audio_guarded():
            return collected, False
        pcm, db = read_block(stream)
        collected.append(pcm)
        if db > IDLE_DB_THRESHOLD and vad.prob(to_float(pcm)) >= VAD_THRESHOLD:
            speech_hits += 1
    return collected, (speech_hits >= 2)


def handle_wake(
    stream,
    pre_blocks: list[np.ndarray],
    manual_trigger: bool = False,
    prefetched_cmd: str | None = None,
) -> None:
    """
    Gestiona la activación (por wake-word, detección fonética en español o botón 🎙️) y mantiene
    una sesión activa sin repetir 'Hey Jarvis' hasta detectar ACTIVE_SILENCE_TIMEOUT (10 s) de silencio.
    """
    _session_active.set()
    set_voice_state("listening")
    if manual_trigger or prefetched_cmd is not None:
        play_earcon("start")
    try:
        _run_voice_session(stream, pre_blocks, manual_trigger, prefetched_cmd)
    except Exception as exc:  # una excepción nunca debe tumbar la escucha
        ui_log(f"Error en la sesión de voz: {exc}")
    finally:
        _session_active.clear()
        if not muted.is_set() and not shutdown.is_set():
            play_earcon("end")
        set_voice_state("idle")
        history_mem.mark_session_end()


def _run_voice_session(
    stream,
    pre_blocks: list[np.ndarray],
    manual_trigger: bool,
    prefetched_cmd: str | None,
) -> None:
    first_turn = True
    empty_turns = 0

    if prefetched_cmd is not None:
        if prefetched_cmd:
            if any(p in _exit_norm(prefetched_cmd) for p in SESSION_EXIT_PHRASES):
                speak("De acuerdo, quedo a la espera.")
                return
            handle_command(prefetched_cmd)
            first_turn = False
        else:
            set_step("capture", "active", 'Diciendo "Dime"...')
            ui_status("LISTENING · DIME...")
            speak("Dime")
            if muted.is_set() or shutdown.is_set():
                return
            _wait_until_not_speaking(stream)
    elif manual_trigger:
        ui_log("Escucha activada manualmente desde el HUD.")
    else:
        initial_blocks, user_still_speaking = _probe_immediate_continuation(stream, pre_blocks)
        if user_still_speaking:
            set_step("capture", "active", "Capturando orden directa...")
            ui_status("LISTENING · ESCUCHANDO ORDEN...")
            audio, _ = capture(stream, initial_blocks, speaking=True, wait_silence_sec=ACTIVE_SILENCE_TIMEOUT)
            if audio is not None and not muted.is_set():
                text, conf = transcribe_step(audio)
                direct_cmd = strip_wake(text) if text else ""
                if direct_cmd and conf >= MIN_CONFIDENCE:
                    if any(p in _exit_norm(direct_cmd) for p in SESSION_EXIT_PHRASES):
                        speak("De acuerdo, quedo a la espera.")
                        return
                    handle_command(direct_cmd)
                    first_turn = False
                elif text and not direct_cmd:
                    user_still_speaking = False

        if not user_still_speaking and first_turn:
            set_step("capture", "active", 'Diciendo "Dime"...')
            ui_status("LISTENING · DIME...")
            speak("Dime")
            if muted.is_set() or shutdown.is_set():
                return
            _wait_until_not_speaking(stream)

    # Bucle de sesión conversacional activa: no exige repetir "Hey Jarvis" hasta 10s de silencio
    while not shutdown.is_set() and not muted.is_set():
        _wait_until_not_speaking(stream)
        set_voice_state("listening")
        set_step("capture", "active", f"Escuchando ({int(ACTIVE_SILENCE_TIMEOUT)}s silencio para cerrar)...")
        ui_status(f"LISTENING · ACTIVO ({int(ACTIVE_SILENCE_TIMEOUT)}S SILENCIO)")

        audio, timed_out = capture(stream, [], speaking=False, wait_silence_sec=ACTIVE_SILENCE_TIMEOUT)
        if muted.is_set() or shutdown.is_set():
            return
        if timed_out or audio is None:
            ui_log(f"Sesión de voz en reposo tras {int(ACTIVE_SILENCE_TIMEOUT)}s de silencio.")
            set_step("capture", "idle", "En espera")
            return

        set_step("capture", "done", "Capturado")
        set_voice_state("processing")
        text, conf = transcribe_step(audio)
        command = strip_wake(text) if text else ""
        if not command and text and _exit_norm(text):
            # Solo un saludo («Hola», «Oye, Jarvis»): se contesta en vez de ignorarlo.
            empty_turns = 0
            speak("Dime.")
            continue
        if not command:
            empty_turns += 1
            set_voice_state("listening")
            if empty_turns >= MAX_EMPTY_TURNS:
                ui_log("Sesión de voz cerrada: solo se detecta ruido, sin palabras.")
                return
            continue
        empty_turns = 0
        if conf < MIN_CONFIDENCE:
            if first_turn:
                speak("No te he entendido bien, ¿me lo repites?")
                first_turn = False
            continue

        norm_cmd = _exit_norm(command)
        if any(norm_cmd == p or norm_cmd.startswith(p + " ") for p in SESSION_EXIT_PHRASES):
            speak("Perfecto, avísame cuando necesites algo.")
            return

        handle_command(command)
        first_turn = False


def listen_forever() -> None:
    global MIC_IDX, _backend_mic_running
    if not HAS_SOUNDDEVICE or vad is None or whisper_model is None:
        _backend_mic_running = False
        ui_log("Escucha nativa en espera (usa el botón '🎙️ Hablar' del HUD si estás en navegador).")
        return

    pre: deque[np.ndarray] = deque(maxlen=int(PRE_ROLL_SEC / FRAME_SEC))
    phonetic_buf: list[np.ndarray] = []
    phonetic_silence = 0.0
    last_wake = 0.0

    while not shutdown.is_set():
        _mic_reload_event.clear()
        try:
            MIC_IDX = find_mic(MIC_NAME)
            dev_name = clean_ui_text(sd.query_devices(MIC_IDX).get("name", f"#{MIC_IDX}"))
            set_boot_stage("mic", "ok", f"#{MIC_IDX} {dev_name[:26]}")
            _backend_mic_running = True
            _enqueue_ui(
                "mic_list",
                {
                    "devices": list_input_microphones(),
                    "selected": MIC_NAME,
                    "active_backend": True,
                },
            )
            ui_status(f'STANDBY · DI "{WAKE_PHRASE.upper()}" O PULSA 🎙️')
            set_step("wake", "active", "Esperando...")

            with ResamplingMicStream(MIC_IDX) as stream:
                while not shutdown.is_set() and not _mic_reload_event.is_set():
                    if muted.is_set():
                        drain(stream)
                        pre.clear()
                        phonetic_buf.clear()
                        phonetic_silence = 0.0
                        if oww is not None:
                            oww.reset()
                        vad.reset()
                        time.sleep(0.12)
                        continue

                    if _is_audio_guarded():
                        _wait_until_not_speaking(stream)
                        pre.clear()
                        phonetic_buf.clear()
                        phonetic_silence = 0.0
                        continue

                    # 1. Activación inmediata desde el botón 🎙️ Hablar del HUD
                    if _manual_wake_event.is_set():
                        _manual_wake_event.clear()
                        if oww is not None:
                            oww.reset()
                        _enqueue_ui("wake", None)
                        handle_wake(stream, [], manual_trigger=True)
                        pre.clear()
                        phonetic_buf.clear()
                        vad.reset()
                        drain(stream)
                        if not muted.is_set():
                            ui_status(f'STANDBY · DI "{WAKE_PHRASE.upper()}" O PULSA 🎙️')
                            set_step("wake", "active", "Esperando...")
                        continue

                    pcm, db = read_block(stream)
                    pre.append(pcm)
                    if db < IDLE_DB_THRESHOLD and not phonetic_buf:
                        time.sleep(0.004)
                        continue

                    # 2. Capa rápida openWakeWord ('Hey Jarvis')
                    best = 0.0
                    if oww is not None and db >= IDLE_DB_THRESHOLD:
                        scores = oww.predict(pcm)
                        best = max(scores.values()) if scores else 0.0
                        _enqueue_ui("score", float(best))

                    if best >= WAKE_THRESHOLD and (time.time() - last_wake) >= WAKE_COOLDOWN:
                        last_wake = time.time()
                        if oww is not None:
                            oww.reset()
                        phonetic_buf.clear()
                        phonetic_silence = 0.0
                        ui_log(f"Palabra clave detectada ({best:.2f})")
                        _enqueue_ui("wake", None)
                        try:
                            handle_wake(stream, list(pre))
                        except Exception as exc:
                            ui_log(f"Error al procesar sesión de voz: {exc}")
                        pre.clear()
                        vad.reset()
                        _wait_until_not_speaking(stream)
                        drain(stream)
                        if oww is not None:
                            oww.reset()
                        last_wake = time.time()
                        if not muted.is_set() and not shutdown.is_set():
                            ui_status(f'STANDBY · DI "{WAKE_PHRASE.upper()}" O PULSA 🎙️')
                            set_step("wake", "active", "Esperando...")
                        continue

                    # 3. Capa fonética española (VAD + Whisper): detecta 'Jarvis' / 'Oye Jarvis' / 'Hey Jarvi'
                    v_prob = vad.prob(to_float(pcm)) if db >= IDLE_DB_THRESHOLD else 0.0
                    if v_prob >= VAD_THRESHOLD:
                        if not phonetic_buf:
                            phonetic_buf.extend(list(pre)[-4:])
                        phonetic_buf.append(pcm)
                        phonetic_silence = 0.0
                        if len(phonetic_buf) > int(6.5 / FRAME_SEC):
                            # Frase demasiado larga sin pausa -> descartar para no bloquear standby
                            phonetic_buf.clear()
                    elif phonetic_buf:
                        phonetic_buf.append(pcm)
                        phonetic_silence += FRAME_SEC
                        if phonetic_silence >= 0.80:
                            utter = phonetic_buf[:]
                            phonetic_buf.clear()
                            phonetic_silence = 0.0
                            vad.reset()
                            if len(utter) >= 6 and (time.time() - last_wake) >= WAKE_COOLDOWN:
                                cand_txt, cand_conf = transcribe(to_float(np.concatenate(utter)))
                                invoked, clean_cmd = extract_wake_command(cand_txt)
                                if invoked and cand_conf >= MIN_CONFIDENCE:
                                    last_wake = time.time()
                                    if oww is not None:
                                        oww.reset()
                                    ui_log(f'Activación fonética detectada: "{cand_txt}"')
                                    _enqueue_ui("heard", clean_ui_text(cand_txt))
                                    _enqueue_ui("wake", None)
                                    try:
                                        handle_wake(stream, [], prefetched_cmd=clean_cmd)
                                    except Exception as exc:
                                        ui_log(f"Error en sesión fonética: {exc}")
                                    pre.clear()
                                    vad.reset()
                                    _wait_until_not_speaking(stream)
                                    drain(stream)
                                    last_wake = time.time()
                                    if not muted.is_set() and not shutdown.is_set():
                                        ui_status(f'STANDBY · DI "{WAKE_PHRASE.upper()}" O PULSA 🎙️')
                                        set_step("wake", "active", "Esperando...")

        except Exception as stream_exc:
            _backend_mic_running = False
            if shutdown.is_set():
                break
            ui_log(f"Aviso de micrófono ({stream_exc}). Reintentando conexión en 2.5s...")
            set_boot_stage("mic", "warn", "Reconectando micrófono...")
            pre.clear()
            phonetic_buf.clear()
            if shutdown.wait(2.5):
                break


# --------------------------------------------------------------------------- #
# 4. Accesos, YouTube, Chrome y Agenda
# --------------------------------------------------------------------------- #
def _is_helper_or_updater(name_norm: str) -> bool:
    return any(w in name_norm for w in SKIP_BINARY_WORDS)


def _open_target_path(target: str, no_activate: bool = False) -> bool:
    if os.name == "nt" and no_activate and KEEP_GAME_FOCUS:
        try:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 7
            if target.lower().endswith(".exe"):
                subprocess.Popen([target], startupinfo=si)
                return True
            subprocess.Popen(["cmd", "/c", "start", "", "/min", target], startupinfo=si)
            return True
        except Exception:
            pass
    if target.lower().endswith(".exe"):
        subprocess.Popen([target])
    else:
        _open_os_file(target)
    return True


def _find_in_shortcuts_folder(q: str) -> str | None:
    ensure_shortcuts_dir()
    if not os.path.isdir(SHORTCUTS_DIR):
        return None
    matches: list[tuple[int, int, str]] = []
    for ext in ("*.lnk", "*.url", "*.exe"):
        for path in glob.glob(os.path.join(SHORTCUTS_DIR, "**", ext), recursive=True):
            stem = norm(os.path.splitext(os.path.basename(path))[0])
            if not is_safe_request(stem) or _is_helper_or_updater(stem):
                continue
            if q == stem:
                matches.append((0, len(stem), path))
            elif q in stem or all(w in stem for w in q.split() if len(w) > 1):
                matches.append((1, len(stem), path))
    if not matches:
        return None
    matches.sort(key=lambda item: (item[0], item[1]))
    return matches[0][2]


def find_and_launch_app(app_query: str, no_activate: bool = True) -> str:
    q = norm(app_query).strip()
    if not q or not is_safe_request(q):
        return "No se ha podido abrir la aplicación."
    if "youtube" in q:
        return chrome_browser_action("youtube", "")
    if "steam" in q:
        return gnor.open_platform_or_search("steam")
    if "epic" in q:
        return gnor.open_platform_or_search("epic")
    if "discord" in q:
        return chub.open_discord_app()
    if "norton" in q:
        return gnor.open_or_scan_norton(quick_scan=False)
    if "agenda" in q:
        _, msg = launch_external_agenda_app()
        return msg

    custom_shortcut = _find_in_shortcuts_folder(q)
    if custom_shortcut:
        try:
            _open_target_path(custom_shortcut, no_activate=no_activate)
            friendly = os.path.splitext(os.path.basename(custom_shortcut))[0]
            return f"Abriendo {friendly}."
        except Exception:
            return f"No se ha podido abrir {app_query}."
    return f"{app_query} no está en la carpeta de accesos."


def _channel_match_score(query: str, channel_name: str) -> int:
    q_key = _channel_key(query)
    c_key = _channel_key(channel_name)
    if not q_key or not c_key:
        return 0
    if c_key == q_key:
        return 100
    if re.search(rf"\b{re.escape(c_key)}\b", q_key):
        return 85 + len(c_key)
    if re.search(rf"\b{re.escape(q_key)}\b", c_key):
        return 60 + len(q_key)
    return 0


def _match_saved_channel(query: str) -> tuple[str, str, str] | None:
    best_tuple: tuple[str, str, str] | None = None
    best_score = 0
    for ch in list_saved_channels():
        sc = _channel_match_score(query, ch["name"])
        if sc > best_score:
            best_score = sc
            best_tuple = (ch["name"], ch["url"], ch["kind"])
    return best_tuple


def _extract_non_short_video_id(html_or_xml: str) -> str | None:
    short_ids = set(re.findall(r"/shorts/([A-Za-z0-9_-]{11})", html_or_xml))
    for pattern in (r"<yt:videoId>([A-Za-z0-9_-]{11})</yt:videoId>", r'"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"'):
        for vid in re.findall(pattern, html_or_xml):
            if vid not in short_ids:
                return vid
    return None


def _latest_video_from_channel_url(channel_url: str) -> str:
    target_url = channel_url.strip()
    if target_url.startswith("www."):
        target_url = "https://" + target_url
    headers = {"User-Agent": "Mozilla/5.0", "Accept-Language": "es-ES,es;q=0.9"}
    ch_match = re.search(r"/channel/(UC[A-Za-z0-9_-]+)", target_url)
    if ch_match:
        try:
            feed_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={ch_match.group(1)}"
            with urlopen(Request(feed_url, headers=headers), timeout=4) as resp:
                vid = _extract_non_short_video_id(resp.read().decode("utf-8", errors="ignore"))
            if vid:
                return f"https://www.youtube.com/watch?v={vid}"
        except Exception:
            pass
    videos_url = target_url if target_url.rstrip("/").endswith("/videos") else target_url.rstrip("/") + "/videos"
    for page_url in (videos_url, target_url):
        try:
            with urlopen(Request(page_url, headers=headers), timeout=4) as resp:
                vid = _extract_non_short_video_id(resp.read().decode("utf-8", errors="ignore"))
            if vid:
                return f"https://www.youtube.com/watch?v={vid}"
        except Exception:
            continue
    return target_url


def _resolve_youtube_watch_url(search_query: str, newest: bool = False) -> str:
    suffix = "&sp=CAI%253D" if newest else ""
    url_query = f"https://www.youtube.com/results?search_query={quote_plus(search_query)}{suffix}"
    try:
        with urlopen(Request(url_query, headers={"User-Agent": "Mozilla/5.0"}), timeout=4) as resp:
            match = re.search(r'"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"', resp.read().decode("utf-8", errors="ignore"))
        if match:
            return f"https://www.youtube.com/watch?v={match.group(1)}"
    except Exception:
        pass
    return f"https://www.youtube.com/results?search_query={quote_plus(search_query)}"


def _open_url_in_chrome(url: str, keep_focus: bool = True) -> None:
    for chrome_exe in CHROME_PATHS:
        if os.path.exists(chrome_exe):
            try:
                if os.name == "nt" and keep_focus and KEEP_GAME_FOCUS:
                    si = subprocess.STARTUPINFO()
                    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                    si.wShowWindow = 7
                    subprocess.Popen([chrome_exe, url], startupinfo=si)
                else:
                    subprocess.Popen([chrome_exe, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            except Exception:
                pass
    try:
        webbrowser.open(url)
    except Exception:
        pass


def _looks_like_url(text: str) -> bool:
    s = (text or "").strip().lower()
    return bool(s and " " not in s and (s.startswith(("http://", "https://", "www.")) or URL_RE.match(s)))


def chrome_browser_action(action: str, target: str) -> str:
    mode = norm(action or "").strip()
    query = (target or "").strip()
    if query and not is_safe_request(query):
        return "No se ha podido abrir en el navegador."

    if mode == "youtube" or norm(query) in ("youtube", "en youtube"):
        clean_q = re.sub(r"^(?:en\s+)?youtube(?:\s+de)?\s*", "", query, flags=re.IGNORECASE).strip()
        if not clean_q or norm(clean_q) in ("youtube", "en youtube"):
            _open_url_in_chrome("https://www.youtube.com", keep_focus=True)
            return "Abriendo YouTube."
        matched = _match_saved_channel(clean_q)
        if matched:
            name, ch_url, kind = matched
            url = (
                _resolve_youtube_watch_url(f"{name} cancion oficial")
                if kind == "artista"
                else _latest_video_from_channel_url(ch_url)
            )
            _open_url_in_chrome(url, keep_focus=True)
            return f"Reproduciendo lo más reciente de {name}."
        url = _resolve_youtube_watch_url(clean_q)
        _open_url_in_chrome(url, keep_focus=True)
        return f"Reproduciendo {clean_q} en YouTube."

    if mode == "search":
        _open_url_in_chrome(f"https://www.google.com/search?q={quote_plus(query)}", keep_focus=True)
        return f"Buscando {query} en Chrome."

    if not query or query.lower() in ("chrome", "google chrome"):
        _open_url_in_chrome("https://www.google.com", keep_focus=True)
        return "Abriendo Chrome."

    url = (
        query
        if query.startswith(("http://", "https://"))
        else ("https://" + query if _looks_like_url(query) else f"https://www.google.com/search?q={quote_plus(query)}")
    )
    _open_url_in_chrome(url, keep_focus=True)
    return "Abriendo en Chrome."


# --------------------------------------------------------------------------- #
# Agenda, Moodle, Correo y Teléfono (Consultas reales de JARVIS)
# --------------------------------------------------------------------------- #
def _format_remaining_days(item_date_str: str, today: datetime.date, is_exam: bool = False) -> str:
    try:
        target = datetime.date.fromisoformat(str(item_date_str))
    except Exception:
        return "sin fecha"
    diff = (target - today).days
    phrase = "el examen" if is_exam else "la entrega"
    if diff == 0:
        return "es hoy"
    if diff == 1:
        return f"queda 1 día para {phrase}"
    if diff > 1:
        return f"quedan {diff} días para {phrase}"
    return f"{phrase} venció hace {abs(diff)} días"


def get_sorted_agenda_items(include_done: bool = False, source_filter: str | None = None) -> list[dict[str, Any]]:
    items = agb.load_agenda_unified().get("items") or []
    out: list[dict[str, Any]] = []
    for it in items:
        if not include_done and it.get("done"):
            continue
        src = str(it.get("source") or "agenda").lower()
        if source_filter == "moodle" and src != "moodle":
            continue
        if source_filter == "agenda" and src == "moodle":
            continue
        out.append(it)
    return sorted(
        out,
        key=lambda x: (
            agb.fecha_efectiva_item(x) or "9999-99-99",
            agb.PRIORITY_RANK.get(agb.normalizar_prioridad(str(x.get("priority") or "media")), 1),
        ),
    )


def get_agenda_items_for_date(target_date: datetime.date) -> list[dict[str, Any]]:
    iso = target_date.isoformat()
    return [it for it in get_sorted_agenda_items(include_done=False) if agb.fecha_efectiva_item(it) == iso]


def get_agenda_items_for_week(start_date: datetime.date) -> list[dict[str, Any]]:
    end_week = start_date + datetime.timedelta(days=(6 - start_date.weekday()))
    s_iso, e_iso = start_date.isoformat(), end_week.isoformat()
    return [it for it in get_sorted_agenda_items(include_done=False) if s_iso <= agb.fecha_efectiva_item(it) <= e_iso]


def _describe_agenda_item(it: dict[str, Any], today: datetime.date) -> str:
    title = str(it.get("title") or it.get("text") or "").strip()
    subj = str(it.get("subject") or "").strip()
    kind = agb.normalizar_tipo_agenda(str(it.get("kind") or "anotación"))
    is_exam = (kind == "examen") or bool(re.search(r"\b(?:examen|parcial|prueba)\b", norm(title)))
    prefix = f"[{subj}] " if subj else ""
    return f"{prefix}{title}, {_format_remaining_days(agb.fecha_efectiva_item(it), today, is_exam=is_exam)}"


def format_day_combined_answer(target_date: datetime.date, label: str) -> str:
    items = get_agenda_items_for_date(target_date)
    if not items:
        return f"No tienes nada pendiente para {label}."
    today = datetime.date.today()
    summary = "; ".join(_describe_agenda_item(it, today) for it in items[:8])
    return f"Para {label} tienes {len(items)} actividades: {summary}."


def format_week_and_pending_answer(
    only_exams: bool = False,
    subject_filter: str = "",
    source_filter: str | None = None,
) -> str:
    today = datetime.date.today()
    items = (
        get_sorted_agenda_items(include_done=False, source_filter=source_filter)
        if (only_exams or source_filter or subject_filter)
        else get_agenda_items_for_week(today)
    )
    if not items and not only_exams and not subject_filter and not source_filter:
        items = get_sorted_agenda_items(include_done=False)
    if only_exams:
        items = [
            it for it in items
            if agb.normalizar_tipo_agenda(it.get("kind", "")) == "examen" or "examen" in norm(it.get("title", ""))
        ]
    if subject_filter:
        sf = agb.normalizar_asignatura(subject_filter)
        items = [it for it in items if agb.normalizar_asignatura(it.get("subject", "")) == sf]
    if not items:
        return "No tienes actividades pendientes con ese filtro."
    summary = "; ".join(_describe_agenda_item(it, today) for it in items[:8])
    n_items = len(items)
    return f"Tienes {n_items} {'pendiente' if n_items == 1 else 'pendientes'}: {summary}."


def format_moodle_notices_answer() -> str:
    notices = agb.load_moodle_notices()
    if not notices:
        ok, msg = sync_moodle_into_agenda(force=True)
        notices = agb.load_moodle_notices()
        if not notices:
            if not ok:
                return f"No he podido cargar los avisos de Moodle: {msg}."
            return "No hay avisos nuevos publicados en tus cursos de Moodle."
    top = notices[:4]
    parts = [f"{n.get('subject', 'Campus')}: {n.get('title', 'Aviso')}" for n in top]
    return f"Tienes {len(notices)} avisos en Moodle. Los más recientes son: " + "; ".join(parts) + "."


def format_live_mail_answer(only_latest: bool = False) -> str:
    _enqueue_ui("switch_view", "comms")
    res = fetch_unified_inbox(limit=10)
    _enqueue_ui("mail_list", res)
    if not res.get("ok"):
        with state_lock:
            cached = _last_mail_summary
        return cached or str(res.get("error") or "No se pudo conectar al servidor de correo.")

    msgs = res.get("messages") or []
    if not msgs:
        return "Tu bandeja de entrada está conectada y no tienes mensajes recientes."
    if only_latest:
        m0 = msgs[0]
        detail = fetch_unified_mail_detail(m0["id"])
        _enqueue_ui("mail_detail", detail)
        snippet = re.sub(r"\s+", " ", str(detail.get("body") or ""))[:180].strip()
        return f"Último correo de {m0.get('from', 'desconocido')}, asunto {m0.get('subject', 'sin asunto')}. Dice: {snippet}."
    top_desc = "; ".join(f"de {m.get('from', '?')} sobre {m.get('subject', 'sin asunto')}" for m in msgs[:3])
    return f"Tienes {len(msgs)} correos recientes en bandeja. Los últimos son: {top_desc}."


def format_phone_lookup_answer(text_norm: str) -> str:
    if any(p in text_norm for p in ("mi correo", "mi email", "mi e-mail", "mi direccion de correo")):
        mc = get_mail_config()
        if mc.get("email"):
            estado = "conectada" if mc.get("has_password") or mc.get("mail_mode") == "outlook" else "sin contraseña guardada"
            return f"Tu correo configurado es {mc['email']}, cuenta {estado}."
        return "Aún no has configurado tu correo. Hazlo en la pestaña Correo y Teléfono."
    if any(p in text_norm for p in ("mi telefono", "mi numero", "puente movil", "mi movil")):
        ph = chub.get_phone_settings()
        if ph.get("user_phone"):
            return (
                f"Tu teléfono guardado es {ph['user_phone']} ({ph['user_alias']}). "
                f"El puente móvil está activo en {ph['bridge_url']}."
            )
        return (
            f"Aún no has guardado tu número personal en la pestaña Correo y Teléfono. "
            f"El puente móvil está activo en {ph['bridge_url']}."
        )

    m_who = re.search(r"(?:telefono|numero|movil|celular)\s+de\s+(.+)$", text_norm)
    if m_who:
        query_name = m_who.group(1).strip(PUNCT + " ")
        c = chub.find_contact(query_name)
        if not c:
            return f"No tengo ningún contacto llamado {query_name} en tu agenda de teléfonos."
        if c.get("phone"):
            extra_mail = f" y su correo es {c['email']}" if c.get("email") else ""
            return f"El teléfono de {c['name']} es {c['phone']}{extra_mail}."
        return f"Tengo a {c['name']} en contactos, pero sin número de teléfono guardado."

    contacts = chub.load_contacts()
    if not contacts:
        _enqueue_ui("switch_view", "comms")
        return "Abriendo la sección de Correo y Teléfono. Aún no tienes contactos guardados."
    with_phone = [f"{c['name']} ({c['phone']})" for c in contacts if c.get("phone")]
    _enqueue_ui("switch_view", "comms")
    if with_phone:
        return f"Tienes {len(contacts)} contactos. Con teléfono: " + ", ".join(with_phone[:5]) + "."
    return f"Tienes {len(contacts)} contactos guardados en Correo y Teléfono."


def _parse_spanish_relative_date(text: str) -> datetime.date:
    t = norm(text)
    today = datetime.date.today()
    if "pasado manana" in t:
        return today + datetime.timedelta(days=2)
    if "manana" in t:
        return today + datetime.timedelta(days=1)
    for nombre, wd in DIAS_SEMANA.items():
        if re.search(rf"\b{nombre}\b", t):
            delta = (wd - today.weekday()) % 7 or 7
            return today + datetime.timedelta(days=delta)
    return today


def _reminders_loop() -> None:
    while not shutdown.is_set():
        try:
            now = datetime.datetime.now()
            today_iso = now.date().isoformat()
            cur_hhmm = now.strftime("%H:%M")
            for idx, it in enumerate(get_sorted_agenda_items(include_done=False)):
                if agb.fecha_efectiva_item(it) == today_iso and str(it.get("start_time") or "").strip() == cur_hhmm:
                    rid = f"{agb._ensure_item_id(it, str(idx))}_{today_iso}_{cur_hhmm}"
                    if rid not in _announced_reminders:
                        _announced_reminders.add(rid)
                        msg = f"Recordatorio de las {cur_hhmm}: {it.get('title') or it.get('text')}."
                        ui_log(msg)
                        _enqueue_ui("answer", clean_ui_text(msg))
                        if not muted.is_set():
                            threading.Thread(target=speak, args=(msg,), daemon=True).start()
        except Exception:
            pass
        if shutdown.wait(30):
            return


def _copy_text_to_clipboard(text: str) -> None:
    if not text:
        return
    if os.name == "nt":
        try:
            subprocess.run(["clip"], input=text.encode("utf-16le"), check=True, timeout=3)
        except Exception:
            pass
    elif sys.platform == "darwin":
        try:
            subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True, timeout=3)
        except Exception:
            pass


def send_task_to_ai(ai_name: str, task_hint: str = "") -> str:
    ai_key = "gemini" if "gemini" in norm(ai_name) else ("claude" if "claude" in norm(ai_name) else "chatgpt")
    items = get_sorted_agenda_items(include_done=False)
    chosen = items[0] if items else None
    if chosen:
        task_text = chosen.get("title") or chosen.get("text") or ""
        subj = chosen.get("subject") or ""
        detail = chosen.get("detail") or ""
        payload = f"Ayúdame con esta actividad{f' de {subj}' if subj else ''}:\n{task_text}\n{detail}".strip()
    else:
        payload = task_hint or "Ayúdame con mis tareas pendientes."
    _copy_text_to_clipboard(payload)
    shortcut = _find_in_shortcuts_folder(ai_key)
    if shortcut:
        _open_target_path(shortcut, no_activate=True)
        return f"Copiado al portapapeles y abierto {ai_key}."
    _open_url_in_chrome(AI_WEB_URLS.get(ai_key, "https://chatgpt.com/"), keep_focus=True)
    return f"Copiado al portapapeles y abierto {ai_key} en el navegador."


def _send_windows_key(vk_code: int, times: int = 1) -> None:
    if os.name == "nt":
        import ctypes

        for _ in range(times):
            ctypes.windll.user32.keybd_event(vk_code, 0, 0, 0)
            time.sleep(0.02)
            ctypes.windll.user32.keybd_event(vk_code, 0, 2, 0)
    elif sys.platform == "darwin":
        try:
            if vk_code == VK_VOLUME_UP:
                subprocess.Popen(
                    ["osascript", "-e", "set volume output volume ((output volume of (get volume settings)) + 12)"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            elif vk_code == VK_VOLUME_DOWN:
                subprocess.Popen(
                    ["osascript", "-e", "set volume output volume ((output volume of (get volume settings)) - 12)"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            elif vk_code == VK_VOLUME_MUTE:
                subprocess.Popen(
                    ["osascript", "-e", "set volume output muted (not (output muted of (get volume settings)))"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        except Exception:
            pass


def time_answer() -> str:
    now = time.localtime()
    return f"Son las {now.tm_hour} en punto." if now.tm_min == 0 else f"Son las {now.tm_hour} y {now.tm_min}."


_DIAS_ES = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MESES_ES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
             "septiembre", "octubre", "noviembre", "diciembre")


def date_answer() -> str:
    d = datetime.date.today()
    return f"Hoy es {_DIAS_ES[d.weekday()]}, {d.day} de {_MESES_ES[d.month - 1]} de {d.year}."


_NOTE_VERB_RE = re.compile(
    r"^\s*(?:ap[uú]nta(?:me)?|an[oó]ta(?:me)?|recu[eé]rda(?:me)?|a[nñ]ade)\s+(?:que\s+|una\s+|un\s+)?", re.I)
_NOTE_TIME_RE = re.compile(
    r"\s*\b(?:a\s+)?(?:las|la)\s+(\d{1,2})(?:[:.h](\d{2}))?"
    r"(?:\s+y\s+(media|cuarto)|\s+menos\s+(cuarto))?"
    r"(?:\s+(?:de\s+la\s+|por\s+la\s+)?(ma[nñ]ana|tarde|noche|madrugada)|\s*(?:h|horas)\b)?", re.I)
_NOTE_DATE_RE = re.compile(
    r"\s*\b(?:para\s+)?(?:el\s+|este\s+|pr[oó]ximo\s+|el\s+pr[oó]ximo\s+)?"
    r"(?:pasado\s+ma[nñ]ana|ma[nñ]ana|hoy|lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo)\b", re.I)


def parse_note_command(text: str) -> dict[str, Any] | None:
    """«Apúntame estudiar física el jueves a las 6» →
    {title: 'Estudiar física', date: jueves, start_time: '18:00'}. None si no es una nota."""
    m = _NOTE_VERB_RE.match(text or "")
    if not m:
        return None
    rest = text[m.end():].strip()
    start_time = ""
    tm = _NOTE_TIME_RE.search(rest)
    if tm and 0 <= int(tm.group(1)) <= 23:
        h, mi = int(tm.group(1)), int(tm.group(2) or 0)
        if tm.group(3):
            mi = 30 if tm.group(3).lower() == "media" else 15
        part = norm(tm.group(5) or "")
        if part in ("tarde", "noche") and h < 12:
            h += 12
        elif not part and 1 <= h <= 7:
            h += 12  # «a las 6» sin más: por la tarde
        if tm.group(4):  # «a la 1 menos cuarto» → 12:45
            h, mi = (h - 1) % 24, 45
        if mi < 60:
            start_time = f"{h:02d}:{mi:02d}"
            rest = (rest[:tm.start()] + " " + rest[tm.end():]).strip()
    target_date = _parse_spanish_relative_date(rest)
    title = _NOTE_DATE_RE.sub(" ", rest)
    title = re.sub(r"\s+", " ", title).strip(" ,.;:-")
    title = re.sub(r"\s+(?:para|el|a|de)$", "", title, flags=re.I).strip()
    if not title:
        return None
    return {"title": title[:1].upper() + title[1:], "date": target_date, "start_time": start_time}


# --------------------------------------------------------------------------- #
# 5. Clasificador de órdenes locales (Voz + Texto + Puente Móvil)
# --------------------------------------------------------------------------- #
def local_action(text: str) -> str | None:
    t = norm(text).strip()
    if not t or t in ("nada", "nada."):
        return "De acuerdo."
    if not is_safe_request(t):
        return "Por seguridad, esa operación del sistema está bloqueada."

    # Norton / Optimización
    if "norton" in t:
        return gnor.open_or_scan_norton(quick_scan=("analisis" in t or "escanea" in t))
    if "optimiza" in t and ("jarvis" in t or "sistema" in t):
        diag = sysopt.run_jarvis_diagnostics(ollama_own_proc=ollama_boot.is_owned_by_jarvis())
        _enqueue_ui("optimizer_report", diag)
        return diag["spoken_summary"]

    # Videojuegos (Steam / Epic Games)
    if "steam" in t:
        if "biblioteca" in t or "instalados" in t:
            return gnor.open_platform_or_search("steam", open_library=True)
        m_s = re.search(r"\bbusca\s+(.+?)(?:\s+en\s+steam)?$", t)
        if m_s:
            return gnor.open_platform_or_search("steam", query=m_s.group(1))
        return gnor.open_platform_or_search("steam")
    if "epic" in t:
        if "biblioteca" in t:
            return gnor.open_platform_or_search("epic", open_library=True)
        m_e = re.search(r"\bbusca\s+(.+?)(?:\s+en\s+epic)?$", t)
        if m_e:
            return gnor.open_platform_or_search("epic", query=m_e.group(1))
        return gnor.open_platform_or_search("epic")
    if "juegos instalados" in t or "que juegos tengo" in t:
        games = gnor.list_installed_games()
        if not games:
            return "No he detectado juegos instalados en Steam ni Epic."
        names = ", ".join(g["name"] for g in games[:8])
        return f"Tienes {len(games)} juegos detectados, entre ellos: {names}."
    if "espacio" in t and ("disco" in t or "necesito" in t or "libre" in t):
        drives = gnor.get_drives_free_space()
        return "Espacio libre: " + ", ".join(f"disco {d['drive']} con {d['free_gb']} gigas" for d in drives) + "."
    if "instala" in t and "juego" in t:
        _enqueue_ui("switch_view", "games")
        return "Abriendo el gestor de videojuegos para que confirmes la instalación y unidad de destino."

    # WhatsApp / Teléfono / Contactos
    wa_m = re.search(
        r"\b(?:manda|envia|escribe|prepara)\s+(?:un\s+)?whatsapp\s+a\s+(.+?)\s+(?:diciendo|que\s+diga|:)\s*(.+)$",
        t,
    )
    if wa_m:
        res_wa = chub.prepare_whatsapp_message(wa_m.group(1).strip(), wa_m.group(2).strip())
        return res_wa.get("message") or res_wa.get("error") or "No se pudo preparar WhatsApp."

    if any(k in t for k in ("telefono", "numero de", "mi numero", "contactos", "puente movil", "mi movil",
                            "cual es mi correo", "mi direccion de correo", "mi email")):
        return format_phone_lookup_answer(t)

    # Correo electrónico real (IMAP / Outlook)
    if any(
        k in t
        for k in (
            "lee el ultimo correo",
            "ultimo correo",
            "quien me ha escrito",
            "correos nuevos",
            "lee mis correos",
            "que correos tengo",
            "revisa el correo",
            "mirame el correo",
        )
    ):
        return format_live_mail_answer(only_latest=("ultimo" in t))

    if "correo" in t or "outlook" in t:
        _enqueue_ui("switch_view", "comms")
        res = fetch_unified_inbox(limit=15)
        _enqueue_ui("mail_list", res)
        if res.get("ok"):
            return f"Abriendo tu correo. Tienes {len(res.get('messages') or [])} mensajes recientes cargados."
        return "Abriendo el centro de correo y teléfono."

    # Clima y Hora
    if re.search(r"\b(?:temperatura|clima|tiempo|calor|frio)\b", t) and ("hace" in t or "temperatura" in t or _norm_txt_city() in t):
        return weather_spoken_answer()
    if re.search(r"\bhora\b", t):
        return time_answer()
    if re.search(r"\b(?:que dia es|que fecha es|a que (?:dia )?estamos|en que dia estamos|dime la fecha|fecha de hoy)\b", t):
        return date_answer()

    # Volumen / Multimedia
    if re.search(r"\b(?:sube|aumenta)\s+(?:el\s+)?volumen\b", t):
        _send_windows_key(VK_VOLUME_UP, 4)
        return "Subiendo el volumen."
    if re.search(r"\b(?:baja|reduce)\s+(?:el\s+)?volumen\b", t):
        _send_windows_key(VK_VOLUME_DOWN, 4)
        return "Bajando el volumen."
    if re.search(r"\b(?:silencia|mutea)\b", t):
        _send_windows_key(VK_VOLUME_MUTE, 1)
        return "Silenciando."
    if re.search(r"\b(?:pausa|reanuda|play)\b", t):
        _send_windows_key(VK_MEDIA_PLAY_PAUSE, 1)
        return "Listo."

    # Enviar a IA externa
    ai_m = re.search(r"\b(?:manda(?:le|selo)?|envia(?:le|selo)?|pasale)\s+(?:a\s+|al\s+)?(chatgpt|gemini|claude)\b(.*)$", t)
    if ai_m:
        return send_task_to_ai(ai_m.group(1), ai_m.group(2).strip())

    # Avisos y Sincronización Moodle
    if ("aviso" in t or "avisos" in t or "anuncio" in t or "anuncios" in t or "foro" in t) and ("moodle" in t or "campus" in t or "tengo" in t):
        return format_moodle_notices_answer()
    if ("sincroniza" in t or "actualiza" in t) and "moodle" in t:
        ok, msg = sync_moodle_into_agenda(force=True)
        return msg if ok else f"No se pudo sincronizar Moodle: {msg}."
    if ("resume" in t or "resumen" in t or "resumeme" in t) and ("moodle" in t or "campus" in t):
        return moodle_spoken_summary()
    if "moodle" in t and ("tarea" in t or "tareas" in t or "pendiente" in t or "que tengo" in t or "entrega" in t):
        return moodle_spoken_summary()

    # Agenda general
    note = parse_note_command(text)
    if note:
        raw_note = norm(note["title"])
        kind = agb.normalizar_tipo_agenda(raw_note)
        subj = next((a for a in agb.ASIGNATURAS_OFICIALES if norm(a) in raw_note), "")
        entry = agb.add_agenda_item_unified(title=note["title"], target_date=note["date"], kind=kind,
                                            subject=subj, start_time=note["start_time"])
        notify_agenda_refresh()
        when = note["date"].strftime("%d/%m/%Y") + (f" a las {note['start_time']}" if note["start_time"] else "")
        return f"Apuntado para el {when}: {entry['title']}."

    if "examen" in t or "examenes" in t:
        return format_week_and_pending_answer(only_exams=True)
    for asig in agb.ASIGNATURAS_OFICIALES:
        if re.search(rf"\b{re.escape(norm(asig))}\b", t) and ("que tengo" in t or "tarea" in t or "pendiente" in t):
            return format_week_and_pending_answer(subject_filter=asig)
    if "pendiente" in t or "esta semana" in t:
        return format_week_and_pending_answer()
    if "manana" in t and ("que tengo" in t or "tarea" in t or "agenda" in t):
        return format_day_combined_answer(datetime.date.today() + datetime.timedelta(days=1), "mañana")
    if ("abre" in t or "abreme" in t) and "agenda" in t:
        _, msg = launch_external_agenda_app()
        return msg
    if "hoy" in t or "agenda" in t or "moodle" in t:
        return format_day_combined_answer(datetime.date.today(), "hoy")

    # Navegación directa (Chrome, YouTube y accesos rápidos)
    chrome_m = re.search(r"^(?:abre(?:me)?|pon(?:me)?|busca(?:me)?|ve\s+a)?\s*(.+?)\s+en\s+(?:el\s+)?chrome$", t)
    if chrome_m:
        obj = chrome_m.group(1).strip()
        return chrome_browser_action("search", obj[6:].strip()) if obj.startswith("busca ") else chrome_browser_action("open", obj)

    matched = _match_saved_channel(t)
    if matched and ("video" in t or "youtube" in t or re.match(r"^(?:pon(?:me)?|abre(?:me)?|reproduce)\b", t)):
        return chrome_browser_action("youtube", matched[0])

    if "youtube" in t:
        yt_s = re.search(r"\b(?:pon(?:me)?|reproduce|busca(?:me)?|abre(?:me)?)\s+(.+?)\s+en\s+youtube\b", t)
        return chrome_browser_action("youtube", yt_s.group(1).strip() if yt_s else "")

    app_m = re.match(r"^(?:abre(?:me)?|ejecuta|lanza|inicia|arranca)\s+(?:el\s+|la\s+)?(.+)$", t)
    if app_m and "chrome" not in t and "youtube" not in t:
        return find_and_launch_app(app_m.group(1).strip(), no_activate=True)

    return None


# --------------------------------------------------------------------------- #
# 6. Preguntas libres + Multi-IA
# --------------------------------------------------------------------------- #
def clean_model_text(raw: str) -> str:
    raw = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.DOTALL)
    raw = re.sub(r'[*_#`>|"\u201c\u201d]', " ", raw)
    return re.sub(r"\s+", " ", raw).strip()


def execute_tool_call(tool_call: Any) -> str:
    fn = getattr(tool_call, "function", None) or (tool_call.get("function") if isinstance(tool_call, dict) else {}) or {}
    name = fn.get("name") if isinstance(fn, dict) else getattr(fn, "name", "")
    args = fn.get("arguments") if isinstance(fn, dict) else getattr(fn, "arguments", {})
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except Exception:
            args = {}
    if name == "launch_app":
        return find_and_launch_app(str((args or {}).get("app_name", "")), no_activate=True)
    if name == "chrome_browser":
        return chrome_browser_action(str((args or {}).get("action", "open")), str((args or {}).get("target", "")))
    return "No se ha podido completar la acción."


# --------------------------------------------------------------------------- #
# APIs de IA propias (pestaña General › Modelo de IA)
# --------------------------------------------------------------------------- #
def ai_api_profiles() -> list[dict[str, Any]]:
    cfg = agb.read_config()
    items = cfg.get("ai_apis") if isinstance(cfg.get("ai_apis"), list) else []
    return [aip.normalize_profile(x) for x in items if isinstance(x, dict)]


def ai_api_active() -> dict[str, Any] | None:
    active = str(agb.read_config().get("ai_api_active") or "")
    profiles = ai_api_profiles()
    return next((p for p in profiles if p["id"] == active), profiles[0] if profiles else None)


def ai_api_state() -> dict[str, Any]:
    active = ai_api_active()
    return {
        "provider": SELECTED_AI_PROVIDER,
        "local_model": OLLAMA_MODEL,
        "active": active["id"] if active else "",
        "profiles": [{**p, "has_key": agb.has_secret("api_key_" + p["id"])} for p in ai_api_profiles()],
        "presets": {k: {kk: v[kk] for kk in ("label", "base_url", "key_url", "needs_key")} for k, v in aip.PRESETS.items()},
    }


def _ask_api(user_text: str) -> str | None:
    """Respuesta con la API activa. None si no hay API o falla (se usa la IA local)."""
    prof = ai_api_active()
    if prof is None:
        return None
    key = agb.get_secret("api_key_" + prof["id"], "")
    try:
        history_mem.window_messages = HISTORY_LIMIT
        history_mem.idle_reset_sec = MEMORY_IDLE_MIN * 60
        answer = aip.chat(prof, key, history_mem.build_messages(build_system_prompt(), user_text),
                          max_tokens=MAX_TOKENS, temperature=LLM_TEMPERATURE)
    except aip.ProviderError as exc:
        ui_log(f"API {prof['name']}: {exc}")
        return None
    except Exception as exc:
        ui_log(f"API {prof['name']}: error inesperado ({exc})")
        return None
    answer = clean_model_text(answer) or "No he podido responder a eso."
    history_mem.add_turn(user_text, answer)
    return answer


def ask_llm(user_text: str) -> str:
    if SELECTED_AI_PROVIDER == "api":
        answer = _ask_api(user_text)
        if answer is not None:
            return answer
        ui_log("La API no ha respondido: uso la IA local.")
    route = magent.classify_task_route(user_text, "local" if SELECTED_AI_PROVIDER == "api" else SELECTED_AI_PROVIDER)
    if route["provider"] in ("chatgpt", "gemini", "claude") and SELECTED_AI_PROVIDER != "local":
        _copy_text_to_clipboard(user_text)
        _open_url_in_chrome(AI_WEB_URLS[route["provider"]], keep_focus=True)
        return f"He copiado tu petición y abierto {route['provider'].upper()} ({route['reason']})."

    if route["multi_agent"]:
        res = magent.run_local_multiagent(
            user_prompt=user_text,
            context_text="",
            model_name=OLLAMA_MODEL,
            step_cb=lambda st, msg: ui_status(f"{st} · {msg}"),
            cancel_event=shutdown,
        )
        return clean_model_text(res["final"])

    history_mem.window_messages = HISTORY_LIMIT
    history_mem.idle_reset_sec = MEMORY_IDLE_MIN * 60
    resp = ollama_boot.safe_chat(
        model=OLLAMA_MODEL,
        messages=history_mem.build_messages(build_system_prompt(), user_text),
        tools=OLLAMA_TOOLS,
        think=False,
        keep_alive=KEEP_ALIVE,
        options={"num_predict": MAX_TOKENS, "temperature": LLM_TEMPERATURE, "num_ctx": 4096},
    )
    msg = resp.get("message") if isinstance(resp, dict) else getattr(resp, "message", None)
    tool_calls = (msg.get("tool_calls") if isinstance(msg, dict) else getattr(msg, "tool_calls", None)) or []
    if tool_calls:
        answer = " ".join(execute_tool_call(tc) for tc in tool_calls).strip() or "Listo."
    else:
        raw_content = msg.get("content", "") if isinstance(msg, dict) else getattr(msg, "content", "")
        answer = clean_model_text(raw_content) or "No he podido responder a eso."

    history_mem.add_turn(user_text, answer)
    return answer


# --------------------------------------------------------------------------- #
# 7. Voz (Edge TTS sin bucles de audio) y procesamiento de órdenes
# --------------------------------------------------------------------------- #
def clean_for_speech(text: str) -> str:
    text = re.sub(r"https?://\S+|www\.\S+|[A-Za-z]:\\[^\s]+|[*_#`>|]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _play_audio_file(path: str) -> bool:
    """Reproduce un mp3/wav con el volumen configurado en Ajustes > Voz."""
    volume = vox.volume_fraction()
    if HAS_PYGAME:
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            with playback_lock:
                if muted.is_set() or shutdown.is_set():
                    return True
                pygame.mixer.music.load(path)
                pygame.mixer.music.set_volume(volume)
                pygame.mixer.music.play()
                while pygame.mixer.music.get_busy():
                    if shutdown.is_set() or muted.is_set():
                        pygame.mixer.music.stop()
                        break
                    time.sleep(0.05)
                try:
                    pygame.mixer.music.unload()
                except Exception:
                    pass
                return True
        except Exception:
            pass

    if sys.platform == "darwin" and shutil.which("afplay"):
        with playback_lock:
            if muted.is_set() or shutdown.is_set():
                return True
            proc = subprocess.Popen(
                ["afplay", "-v", f"{volume:.2f}", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            while proc.poll() is None:
                if shutdown.is_set() or muted.is_set():
                    proc.terminate()
                    break
                time.sleep(0.05)
            return True
    return False


def _mac_say(text: str) -> None:
    """Voz del sistema de macOS (último recurso). Usa una voz acorde al perfil activo."""
    voice = vox.mac_voice()
    base_rate = int(175 * (1 + vox.to_config()["rate"] / 100.0))
    attempts = [["say", "-v", voice, "-r", str(base_rate), text]] if voice else []
    attempts.append(["say", "-r", str(base_rate), text])
    for cmd in attempts:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while proc.poll() is None:
            if shutdown.is_set() or muted.is_set():
                proc.terminate()
                return
            time.sleep(0.05)
        if proc.returncode == 0:
            return


def speak(text: str, force: bool = False) -> None:
    """Sintetiza y reproduce voz con bloqueo de micrófono activo para evitar cualquier bucle de audio.

    `force=True` ignora el interruptor "JARVIS habla en voz alta" (lo usa el botón Probar voz).
    """
    global _speak_cooldown_until
    clean = clean_for_speech(text)
    can_mac_tts = sys.platform == "darwin" and bool(shutil.which("say"))
    if not clean or muted.is_set() or shutdown.is_set():
        return
    if not force and not vox.is_enabled():
        return
    if not ((vox.can_synthesize() and (HAS_PYGAME or sys.platform == "darwin")) or can_mac_tts):
        return

    with tts_lock:
        if muted.is_set() or shutdown.is_set():
            return
        is_speaking.set()
        set_voice_state("speaking")
        set_step("speak", "active", "Hablando...")
        audio_path: str | None = None
        played = False
        try:
            if vox.can_synthesize():
                audio_path = vox.synthesize(clean)
                if audio_path and not muted.is_set() and not shutdown.is_set():
                    played = _play_audio_file(audio_path)
        except Exception:
            played = False
        finally:
            if not played and can_mac_tts and not muted.is_set() and not shutdown.is_set():
                try:
                    _mac_say(clean)
                except Exception:
                    pass
            _speak_cooldown_until = time.time() + POST_SPEAK_PAUSE
            is_speaking.clear()
            set_voice_state("listening" if _session_active.is_set() else "idle")
            set_step("speak", "done", "")
            if audio_path and os.path.exists(audio_path):
                try:
                    os.remove(audio_path)
                except OSError:
                    pass


def execute_command_sync(text: str, speak_out: bool = True) -> str:
    clean_txt = (text or "").strip()
    if not clean_txt:
        return ""
    ui_log(f'Orden: "{clean_txt}"')
    answer = local_action(clean_txt)
    if answer is None:
        ui_status(f"THINKING · CONSULTANDO {OLLAMA_MODEL}...")
        set_step("think", "active", "Consultando IA...")
        try:
            answer = ask_llm(clean_txt)
            set_step("think", "done", "")
        except Exception as exc:
            set_step("think", "error", "Ollama no disponible")
            ui_log(f"Error de IA local: {exc}")
            answer = "El motor local Ollama no está disponible ahora mismo. Revisa que Ollama esté activo o cambia el router IA a ChatGPT, Gemini o Claude."

    final_answer = (str(answer).strip() if answer is not None else "") or "Listo."
    ui_log(f"Jarvis: {final_answer}")
    _enqueue_ui("answer", clean_ui_text(final_answer))
    if speak_out and not muted.is_set():
        ui_status("EXECUTING · RESPONDIENDO...")
        speak(final_answer)
    if not muted.is_set() and not shutdown.is_set():
        ui_status(f'STANDBY · DI "{WAKE_PHRASE.upper()}" O PULSA 🎙️')
    return final_answer


def handle_command(text: str) -> None:
    execute_command_sync(text, speak_out=True)


# --------------------------------------------------------------------------- #
# 8. API completa para el HUD y Orb
# --------------------------------------------------------------------------- #
def modules_status() -> list[dict[str, Any]]:
    """Estado REAL de cada módulo para el panel «Módulos conectados».
    state: on (activo), warn (configurado con error), off (sin configurar / no detectado)."""
    out: list[dict[str, Any]] = []
    # Moodle
    mc = agb.get_moodle_credentials()
    if not mc["url"]:
        out.append({"id": "moodle", "label": "Moodle", "state": "off", "detail": "Sin configurar"})
    elif _moodle_sync_state.get("ok") is False:
        out.append({"id": "moodle", "label": "Moodle", "state": "warn", "detail": "Error al sincronizar"})
    else:
        out.append({"id": "moodle", "label": "Moodle", "state": "on", "detail": "Activo"})
    # Correo
    try:
        mail = get_mail_config()
        mail_ok = bool(mail["email"] and (mail["has_password"] or (mail["mail_mode"] == "outlook" and mail["outlook_available"])))
    except Exception:
        mail_ok = False
    out.append({"id": "mail", "label": "Correo", "state": "on" if mail_ok else "off", "detail": "Activo" if mail_ok else "Sin configurar"})
    # Teléfono / puente móvil
    try:
        ph = chub.get_phone_settings()
        running = bool(ph.get("server_running"))
        has_phone = bool(ph.get("user_phone"))
    except Exception:
        running, has_phone = False, False
    if running and has_phone:
        out.append({"id": "phone", "label": "Teléfono y puente móvil", "state": "on", "detail": "Activo"})
    elif running:
        out.append({"id": "phone", "label": "Teléfono y puente móvil", "state": "warn", "detail": "Falta tu número"})
    else:
        out.append({"id": "phone", "label": "Teléfono y puente móvil", "state": "off", "detail": "Apagado"})
    # Agenda (local)
    try:
        n = len(get_sorted_agenda_items(include_done=False))
    except Exception:
        n = 0
    out.append({"id": "agenda", "label": "Agenda", "state": "on", "detail": f"{n} pendiente" + ("" if n == 1 else "s")})
    # IA local
    try:
        ai_ok = bool(ollama_boot.is_running())
    except Exception:
        ai_ok = False
    prof = ai_api_active() if SELECTED_AI_PROVIDER == "api" else None
    if prof is not None:
        out.append({"id": "ai", "label": "IA", "state": "on", "detail": f"API · {prof['name']}"})
    else:
        out.append({"id": "ai", "label": "IA local (Ollama)", "state": "on" if ai_ok else "off", "detail": "Activa" if ai_ok else "Apagada"})
    # Juegos
    try:
        g = gnor.detect_game_platforms()
        names = [n for n, k in (("Steam", "steam_installed"), ("Epic", "epic_installed")) if g.get(k)]
    except Exception:
        names = []
    out.append({"id": "games", "label": "Steam / Epic Games", "state": "on" if names else "off",
                "detail": " + ".join(names) if names else "No detectados"})
    return out


def push_modules_status() -> None:
    try:
        _enqueue_ui("modules_state", modules_status())
    except Exception:
        pass


def _startup_update_check() -> None:
    if shutdown.wait(8) or not AUTO_UPDATE_CHECK:
        return
    info = updater.check_for_update()
    if info.get("available"):
        ui_log(f"Hay una versión nueva de JARVIS: {info['latest']} (tienes {info['current']}).")
        _enqueue_ui("update_available", info)


def moodle_overview(limit: int = 40) -> dict[str, Any]:
    """Tareas de Moodle pendientes (ordenadas por fecha de entrega) y avisos, para el panel y la voz."""
    today = datetime.date.today()
    tasks = []
    for it in get_sorted_agenda_items(include_done=False, source_filter="moodle")[:limit]:
        due = agb.fecha_efectiva_item(it) or ""
        try:
            days = (datetime.date.fromisoformat(due) - today).days if due else None
        except ValueError:
            days = None
        tasks.append({
            "id": it.get("id"), "title": it.get("title", ""), "subject": it.get("subject", ""),
            "due": due, "time": it.get("start_time", ""), "kind": it.get("kind", ""),
            "url": it.get("url", ""), "days_left": days,
        })
    notices = [
        {k: n.get(k, "") for k in ("id", "subject", "title", "author", "date", "body", "url")}
        for n in agb.load_moodle_notices()[:20]
    ]
    return {"tasks": tasks, "notices": notices, "last_sync": dict(_moodle_sync_state),
            "configured": bool(agb.get_moodle_credentials()["url"])}


def moodle_spoken_summary() -> str:
    ov = moodle_overview()
    if not ov["configured"]:
        return "Aún no has vinculado tu cuenta de Moodle. Ábrela desde el botón Moodle del panel."
    tasks = ov["tasks"]
    parts = []
    overdue = [t for t in tasks if t["days_left"] is not None and t["days_left"] < 0]
    soon = [t for t in tasks if t["days_left"] is not None and 0 <= t["days_left"] <= 7]
    if not tasks:
        parts.append("No tienes tareas pendientes en Moodle.")
    else:
        n = len(tasks)
        parts.append(f"Tienes {n} tarea pendiente en Moodle." if n == 1 else f"Tienes {n} tareas pendientes en Moodle.")
        if overdue:
            parts.append(f"{overdue[0]['title']} ya ha vencido." if len(overdue) == 1 else f"{len(overdue)} ya han vencido, por ejemplo {overdue[0]['title']}.")
        for t in soon[:3]:
            when = "hoy" if t["days_left"] == 0 else "mañana" if t["days_left"] == 1 else f"en {t['days_left']} días"
            subj = f" de {t['subject']}" if t["subject"] else ""
            parts.append(f"{t['title']}{subj} vence {when}.")
    if ov["notices"]:
        n0 = ov["notices"][0]
        nn = len(ov["notices"])
        parts.append(f"Hay un aviso: {n0['title']}." if nn == 1 else f"Hay {nn} avisos; el último es {n0['title']}.")
    return " ".join(parts)


def _file_dialog(kind: str, file_types: tuple[str, ...] = (), allow_multiple: bool = False, save_name: str = "") -> list[str]:
    """Abre el selector de archivos nativo de pywebview (compatible con 4.x y 5.x)."""
    if hud_window is None or not HAS_WEBVIEW:
        return []
    fd_enum = getattr(webview, "FileDialog", None)
    if fd_enum is not None:
        mode = fd_enum.SAVE if kind == "save" else fd_enum.OPEN
    else:
        mode = webview.SAVE_DIALOG if kind == "save" else webview.OPEN_DIALOG
    try:
        res = hud_window.create_file_dialog(
            mode, allow_multiple=allow_multiple, file_types=file_types, save_filename=save_name
        )
    except Exception as exc:
        ui_log(f"No se pudo abrir el selector de archivos: {exc}")
        return []
    if not res:
        return []
    if isinstance(res, str):
        return [res]
    return [str(p) for p in res]


class HudApi:
    def set_wake_threshold(self, val: float) -> None:
        global WAKE_THRESHOLD
        WAKE_THRESHOLD = max(0.08, min(0.85, float(val)))
        save_user_config()

    def set_input_gain(self, val: float) -> None:
        global INPUT_GAIN
        INPUT_GAIN = max(0.8, min(8.0, float(val)))
        save_user_config()

    # ------------------------------------------------------------------ #
    # Panel de ajustes ⚙
    # ------------------------------------------------------------------ #
    def get_settings(self) -> dict[str, Any]:
        payload = settings_snapshot()
        _enqueue_ui("settings_state", payload)
        return payload

    def set_setting(self, key: str, value: Any) -> dict[str, Any]:
        try:
            final = apply_setting(str(key), value)
        except KeyError:
            return {"ok": False, "error": f"Ajuste desconocido: {key}"}
        save_user_config()
        return {"ok": True, "value": final, "restart": key in RESTART_SETTINGS}

    def set_subjects(self, text: str) -> dict[str, Any]:
        """Guarda la lista de asignaturas ("Matemáticas, Historia, ...")."""
        items = [x.strip() for x in re.split(r"[,\n;]", text or "") if x.strip()]
        seen: list[str] = []
        for it in items:
            if it.lower() not in [x.lower() for x in seen]:
                seen.append(it[:40])
        agb.update_config({"subjects": seen[:40]})
        agb.reload_subjects()
        return {"ok": True, "subjects": list(agb.ASIGNATURAS_OFICIALES)}

    def set_voice_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        global EDGE_VOICE
        vox.update_settings(patch if isinstance(patch, dict) else {})
        EDGE_VOICE = vox.edge_voice_name()
        save_user_config()
        return vox.snapshot()

    def test_voice(self, text: str = "") -> dict[str, Any]:
        if muted.is_set():
            ui_log("JARVIS está silenciado: pulsa REACTIVATE para probar la voz.")
            return {"ok": False, "error": "muted"}
        sample = (text or "").strip() or f"Hola, soy {ASSISTANT_NAME}. Así sueno con esta configuración."
        threading.Thread(target=lambda: speak(sample, force=True), daemon=True).start()
        return {"ok": True}

    def import_voice_dialog(self) -> dict[str, Any]:
        """Selector de archivos para importar un modelo Piper (.onnx + .onnx.json)."""
        paths = _file_dialog("open", ("Voces Piper (*.onnx;*.json)",), allow_multiple=True)
        if not paths:
            return {"ok": False, "cancelled": True}
        onnx = next((p for p in paths if p.lower().endswith(".onnx")), "")
        cfg = next((p for p in paths if p.lower().endswith(".json")), "")
        return self._finish_voice_import(vox.import_piper_voice(onnx, cfg))

    def import_edge_voice(self, voice_name: str, label: str = "") -> dict[str, Any]:
        return self._finish_voice_import(vox.import_edge_voice(voice_name, label))

    def _finish_voice_import(self, res: dict[str, Any]) -> dict[str, Any]:
        global EDGE_VOICE
        if res.get("ok"):
            EDGE_VOICE = vox.edge_voice_name()
            save_user_config()
            ui_log(f"Voz importada: {res['profile']['name']}")
            res["state"] = vox.snapshot()
        return res

    def list_edge_voices(self, only_spanish: bool = True) -> list[dict[str, str]]:
        return vox.list_edge_voices(bool(only_spanish))

    def remove_voice(self, profile_id: str) -> dict[str, Any]:
        global EDGE_VOICE
        ok = vox.remove_custom(str(profile_id))
        if ok:
            EDGE_VOICE = vox.edge_voice_name()
            save_user_config()
        return {"ok": ok, "state": vox.snapshot()}

    def rename_voice(self, profile_id: str, new_name: str) -> dict[str, Any]:
        ok = vox.rename_custom(str(profile_id), new_name)
        if ok:
            save_user_config()
        return {"ok": ok, "state": vox.snapshot()}

    def search_city(self, query: str) -> list[dict[str, Any]]:
        q = (query or "").strip()
        if len(q) < 2:
            return []
        url = f"https://geocoding-api.open-meteo.com/v1/search?name={quote_plus(q)}&count=6&language=es&format=json"
        try:
            with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=6) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        except Exception:
            return []
        return [
            {
                "name": r.get("name", ""),
                "region": r.get("admin1", ""),
                "country": r.get("country", ""),
                "lat": r.get("latitude"),
                "lon": r.get("longitude"),
            }
            for r in (data.get("results") or [])
            if r.get("latitude") is not None and r.get("longitude") is not None
        ]

    def export_settings(self) -> dict[str, Any]:
        paths = _file_dialog("save", ("Ajustes de JARVIS (*.json)",), save_name="jarvis_ajustes.json")
        if not paths:
            return {"ok": False, "cancelled": True}
        data: dict[str, Any] = {"_jarvis_settings": 1}
        for key, spec in SETTINGS_SPEC.items():
            data[key] = globals()[spec[0]]
        data["voice_settings"] = vox.to_config()
        if isinstance(UI_CUSTOMIZATION, dict):
            data["ui_customization"] = UI_CUSTOMIZATION
        try:
            with open(paths[0], "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
        except OSError as exc:
            return {"ok": False, "error": str(exc)}
        ui_log(f"Ajustes exportados a {paths[0]}")
        return {"ok": True, "path": paths[0]}

    def import_settings(self) -> dict[str, Any]:
        global UI_CUSTOMIZATION, EDGE_VOICE
        paths = _file_dialog("open", ("Ajustes de JARVIS (*.json)",))
        if not paths:
            return {"ok": False, "cancelled": True}
        try:
            with open(paths[0], "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict) or "_jarvis_settings" not in data:
                return {"ok": False, "error": "Ese archivo no es una exportación de ajustes de JARVIS."}
        except Exception as exc:
            return {"ok": False, "error": f"No se pudo leer el archivo: {exc}"}
        for key in SETTINGS_SPEC:
            if key in data:
                apply_setting(key, data[key])
        vox.merge_state(data.get("voice_settings") or {})
        EDGE_VOICE = vox.edge_voice_name()
        if isinstance(data.get("ui_customization"), dict):
            UI_CUSTOMIZATION = dict(data["ui_customization"])
        save_user_config()
        ui_log("Ajustes importados correctamente.")
        payload = settings_snapshot()
        _enqueue_ui("settings_state", payload)
        return {"ok": True, "state": payload}

    def reset_settings(self) -> dict[str, Any]:
        global EDGE_VOICE
        for key, spec in SETTINGS_SPEC.items():
            if key not in ("ollama_model",):
                apply_setting(key, spec[4])
        vox.reset_settings()
        EDGE_VOICE = vox.edge_voice_name()
        save_user_config()
        ui_log("Ajustes restaurados a los valores de fábrica (voces importadas conservadas).")
        payload = settings_snapshot()
        _enqueue_ui("settings_state", payload)
        return {"ok": True, "state": payload}

    def list_microphones(self) -> dict[str, Any]:
        payload = {
            "devices": list_input_microphones(),
            "selected": MIC_NAME,
            "active_backend": _backend_mic_running,
        }
        _enqueue_ui("mic_list", payload)
        return payload

    def set_microphone(self, mic_name: str) -> None:
        global MIC_NAME
        MIC_NAME = "" if (not mic_name or str(mic_name).strip().lower() == "auto") else str(mic_name).strip()
        save_user_config()
        _mic_reload_event.set()
        label = MIC_NAME or "Automático (predeterminado del sistema)"
        ui_log(f"Micrófono seleccionado: {label}")
        _enqueue_ui(
            "mic_list",
            {
                "devices": list_input_microphones(),
                "selected": MIC_NAME,
                "active_backend": _backend_mic_running,
            },
        )

    def test_microphone(self) -> None:
        def _run() -> None:
            res = test_microphone_capture()
            _enqueue_ui("mic_test_result", res)
            if res.get("message"):
                ui_log(res["message"])

        threading.Thread(target=_run, daemon=True).start()

    def trigger_push_to_talk(self) -> dict[str, Any]:
        if muted.is_set():
            set_muted_state(False)
        if _backend_mic_running:
            _manual_wake_event.set()
        return {"backend_mic": _backend_mic_running}

    def run_command_web_voice(self, text: str) -> str:
        clean = (text or "").strip()
        if not clean:
            return ""
        _enqueue_ui("heard", clean_ui_text(clean))
        return execute_command_sync(clean, speak_out=False)

    def set_muted(self, flag: bool) -> None:
        set_muted_state(bool(flag))

    def set_ai_provider(self, provider: str) -> None:
        global SELECTED_AI_PROVIDER
        SELECTED_AI_PROVIDER = (provider or "auto").lower().strip()
        save_user_config()
        ui_log(f"Proveedor de IA activo: {SELECTED_AI_PROVIDER.upper()}")

    def run_command(self, text: str) -> None:
        clean = (text or "").strip()
        if clean:
            threading.Thread(target=handle_command, args=(clean,), daemon=True).start()

    def play_youtube_search(self, query: str) -> None:
        clean = (query or "").strip()
        if clean:
            threading.Thread(
                target=lambda: _enqueue_ui("answer", clean_ui_text(chrome_browser_action("youtube", clean))),
                daemon=True,
            ).start()

    def send_to_ai(self, ai_name: str) -> None:
        threading.Thread(
            target=lambda: _enqueue_ui("answer", clean_ui_text(send_task_to_ai(ai_name))),
            daemon=True,
        ).start()

    def refresh_agenda(self) -> None:
        threading.Thread(
            target=lambda: (sync_moodle_into_agenda(force=True), notify_agenda_refresh()),
            daemon=True,
        ).start()

    def sync_moodle_full(self, item_id: str = "") -> None:
        def _run() -> None:
            ui_status("PLANNING · SINCRONIZANDO MOODLE...")
            _ok, msg = sync_moodle_into_agenda(force=True)
            _enqueue_ui("answer", clean_ui_text(msg))
            if item_id:
                items = get_sorted_agenda_items(include_done=True)
                chosen = next((it for it in items if str(it.get("id")) == str(item_id)), None)
                if chosen:
                    info = doceng.list_activity_files(chosen)
                    _enqueue_ui("workspace_state", {"activity": chosen, **info})
            if not muted.is_set():
                ui_status(f'STANDBY · DI "{WAKE_PHRASE.upper()}"')

        threading.Thread(target=_run, daemon=True).start()

    def add_agenda_item(
        self,
        title: str,
        date_str: str,
        kind: str,
        prio: str,
        detail: str,
        subject: str = "",
        start_time: str = "",
    ) -> None:
        try:
            d_obj = datetime.date.fromisoformat((date_str or "").strip())
        except ValueError:
            d_obj = datetime.date.today()
        it = agb.add_agenda_item_unified(
            title=title,
            target_date=d_obj,
            kind=kind,
            subject=subject,
            detail=detail,
            priority=prio,
            start_time=start_time,
        )
        doceng.ensure_activity_workspace(it)
        notify_agenda_refresh()
        ui_log(f"Actividad añadida: {it['title']}")

    def update_agenda_item(
        self,
        item_id: str,
        title: str,
        date_str: str,
        kind: str,
        prio: str,
        detail: str,
        subject: str = "",
        start_time: str = "",
    ) -> None:
        if agb.update_agenda_item_unified(
            item_id=str(item_id),
            title=title,
            date_str=date_str,
            prio=prio,
            detail=detail,
            subject=subject,
            start_time=start_time if start_time else None,
            kind=kind,
        ):
            notify_agenda_refresh()
            ui_log(f"Actividad actualizada: {title}")

    def toggle_agenda_done(self, item_id: str, done_flag: bool) -> None:
        if agb.set_item_done_unified(str(item_id), bool(done_flag)):
            notify_agenda_refresh()

    def delete_agenda_item(self, item_id: str, title: str = "") -> None:
        if agb.delete_agenda_item_unified(str(item_id)):
            notify_agenda_refresh()
            ui_log(f"Actividad eliminada: {title or item_id}")

    def open_desktop_agenda(self) -> None:
        _, msg = launch_external_agenda_app()
        ui_log(msg)

    def prepare_activity_workspace(self, item_id: str) -> None:
        items = get_sorted_agenda_items(include_done=True)
        chosen = next((it for it in items if str(it.get("id")) == str(item_id)), items[0] if items else None)
        if not chosen:
            return
        info = doceng.list_activity_files(chosen)
        _enqueue_ui("workspace_state", {"activity": chosen, **info})
        try:
            _open_os_file(info["workspace"]["root"])
        except Exception:
            pass

    def open_task_attachment(self, target: str, name: str = "", item_id: str = "") -> None:
        clean_t = (target or "").strip()
        if not clean_t:
            return
        if os.path.isfile(clean_t):
            try:
                _open_os_file(clean_t)
            except Exception:
                pass
            self.extract_activity_document(clean_t)
        elif clean_t.startswith(("http://", "https://")):
            _open_url_in_chrome(clean_t, keep_focus=True)

    def extract_activity_document(self, file_path: str) -> None:
        def _run() -> None:
            res = doceng.extract_text_from_file(file_path)
            _enqueue_ui("doc_extracted", res)

        threading.Thread(target=_run, daemon=True).start()

    def generate_activity_work(self, item_id: str, fmt: str, prompt_extra: str) -> None:
        def _run() -> None:
            items = get_sorted_agenda_items(include_done=True)
            chosen = next(
                (it for it in items if str(it.get("id")) == str(item_id)),
                items[0] if items else {"title": "Trabajo", "subject": "General"},
            )
            ws_info = doceng.list_activity_files(chosen)
            enun_txt = ""
            try:
                with open(ws_info["workspace"]["enunciado_txt"], encoding="utf-8") as f:
                    enun_txt = f.read()
            except Exception:
                pass
            ui_status("PLANNING · GENERANDO ENTREGABLE MULTIAGENTE...")
            ma = magent.run_local_multiagent(
                user_prompt=prompt_extra or f"Resuelve y desarrolla el trabajo: {chosen.get('title')}",
                context_text=enun_txt,
                model_name=OLLAMA_MODEL,
                step_cb=lambda st, m: ui_status(f"{st} · {m}"),
                cancel_event=shutdown,
            )
            out = doceng.generate_deliverable(chosen, fmt, ma["final"])
            _enqueue_ui("work_generated", out)
            if out.get("ok"):
                ui_log(f"Entregable guardado en: {out['path']}")
                try:
                    _open_os_file(os.path.dirname(out["path"]))
                except Exception:
                    pass
            if not muted.is_set():
                ui_status(f'STANDBY · DI "{WAKE_PHRASE.upper()}"')

        threading.Thread(target=_run, daemon=True).start()

    def add_channel(self, name: str, kind: str, url: str) -> None:
        add_saved_channel(name, kind, url)

    def delete_channel(self, kind: str, name: str) -> None:
        delete_saved_channel(kind, name)

    def open_channel(self, url: str) -> None:
        if url:
            _open_url_in_chrome(_latest_video_from_channel_url(url), keep_focus=True)

    # ------------------------------------------------------------------ #
    # Moodle: verificación, guardado y resumen
    # ------------------------------------------------------------------ #
    def get_moodle_account(self) -> dict[str, Any]:
        return get_moodle_config()

    def test_moodle_account(self, url: str, user: str, password: str = "") -> dict[str, Any]:
        stored = agb.get_moodle_credentials()
        pwd = password or (stored["password"] if (user or "").strip() == stored["username"] else "")
        return macc.verify_account(url, user, pwd)

    def save_moodle_account(self, url: str, user: str, password: str = "", force: bool = False) -> dict[str, Any]:
        """Verifica, guarda y sincroniza. Contraseña vacía = conservar la guardada."""
        stored = agb.get_moodle_credentials()
        clean_user = (user or "").strip()
        same_user = clean_user == stored["username"]
        pwd = password or (stored["password"] if same_user else "")
        res = macc.verify_account(url, clean_user, pwd)
        network_only = res.get("field") in ("url", "server") and res.get("code") in (
            "dns", "timeout", "refused", "network", "server_error")
        if not res["ok"] and not (force and network_only):
            res["state"] = get_moodle_config()
            res["can_force"] = network_only
            return res
        clean_url, _err = macc.normalize_url(url)
        agb.save_moodle_credentials(res.get("url") or clean_url or url, clean_user, password or None)
        ui_log(f"Cuenta de Moodle guardada ({res.get('method') or 'sin verificar'}).")
        s_ok, s_msg = sync_moodle_into_agenda(force=True)
        out = {
            "ok": True,
            "field": "",
            "code": res.get("code", "ok"),
            "message": ("Cuenta guardada. " + res["message"]) if res["ok"] else "Cuenta guardada sin verificar (servidor no disponible).",
            "sync_ok": s_ok,
            "sync_message": s_msg,
            "state": get_moodle_config(),
            "overview": moodle_overview(),
        }
        return out

    def forget_moodle_password(self) -> dict[str, Any]:
        agb.delete_secret("moodle_password")
        ui_log("Contraseña de Moodle eliminada del llavero.")
        return get_moodle_config()

    def check_update(self) -> dict[str, Any]:
        info = updater.check_for_update()
        if info.get("available"):
            _enqueue_ui("update_available", info)
        return info

    def apply_update(self) -> dict[str, Any]:
        res = updater.apply_update(log=ui_log)
        ui_log(res["message"])
        if res.get("ok") and res.get("restart"):
            def _restart() -> None:
                time.sleep(2.0)
                shutdown.set()
                updater.restart_app()

            threading.Thread(target=_restart, daemon=True).start()
        return res

    def app_version(self) -> str:
        return updater.local_version()

    # ------------------------------------------------------------------ #
    # APIs de IA
    # ------------------------------------------------------------------ #
    def get_ai_state(self) -> dict[str, Any]:
        return ai_api_state()

    def list_api_models(self, data: dict[str, Any], api_key: str = "") -> dict[str, Any]:
        prof = aip.normalize_profile(data or {})
        key = api_key or agb.get_secret("api_key_" + prof["id"], "")
        try:
            return {"ok": True, "models": aip.list_models(prof, key)}
        except aip.ProviderError as exc:
            return {"ok": False, "field": exc.field, "message": str(exc)}

    def save_ai_api(self, data: dict[str, Any], api_key: str = "", verify: bool = True) -> dict[str, Any]:
        prof = aip.normalize_profile(data or {})
        key = api_key or agb.get_secret("api_key_" + prof["id"], "")
        try:
            aip.validate_profile(prof, key)
            reply = aip.test(prof, key) if verify else ""
        except aip.ProviderError as exc:
            return {"ok": False, "field": exc.field, "message": str(exc), "state": ai_api_state()}
        profiles = [p for p in ai_api_profiles() if p["id"] != prof["id"]] + [prof]
        agb.update_config({"ai_apis": profiles, "ai_api_active": prof["id"]})
        if api_key:
            agb.set_secret("api_key_" + prof["id"], api_key)
        apply_setting("ai_provider", "api")
        save_user_config()
        ui_log(f"API de IA activa: {prof['name']} · {prof['model']}")
        push_modules_status()
        msg = f"Conectado con {prof['name']} ({prof['model']})." + (
            f" Respuesta de prueba: «{reply[:40]}»" if reply else
            (" Aviso: el modelo ha respondido vacío; si no contesta bien, prueba otro modelo." if verify else ""))
        return {"ok": True, "message": msg, "state": ai_api_state()}

    def set_active_ai_api(self, api_id: str) -> dict[str, Any]:
        if any(p["id"] == api_id for p in ai_api_profiles()):
            agb.update_config({"ai_api_active": api_id})
            apply_setting("ai_provider", "api")
            save_user_config()
            push_modules_status()
        return ai_api_state()

    def delete_ai_api(self, api_id: str) -> dict[str, Any]:
        profiles = [p for p in ai_api_profiles() if p["id"] != api_id]
        agb.update_config({"ai_apis": profiles})
        agb.delete_secret("api_key_" + api_id)
        if SELECTED_AI_PROVIDER == "api" and not profiles:
            apply_setting("ai_provider", "local")
            save_user_config()
        push_modules_status()
        return ai_api_state()

    def set_ai_provider_mode(self, provider: str) -> dict[str, Any]:
        apply_setting("ai_provider", provider)
        save_user_config()
        push_modules_status()
        return ai_api_state()

    def get_modules_status(self) -> list[dict[str, Any]]:
        return modules_status()

    def get_moodle_overview(self) -> dict[str, Any]:
        return moodle_overview()

    def clear_conversation(self) -> dict[str, Any]:
        history_mem.clear()
        ui_log("Memoria de la conversación borrada.")
        return history_mem.stats()

    def conversation_stats(self) -> dict[str, Any]:
        return history_mem.stats()

    def speak_moodle_summary(self) -> str:
        text = moodle_spoken_summary()
        _enqueue_ui("answer", clean_ui_text(text))
        threading.Thread(target=lambda: speak(text, force=True), daemon=True).start()
        return text

    def sync_moodle_now(self) -> dict[str, Any]:
        ok, msg = sync_moodle_into_agenda(force=True)
        return {"ok": ok, "message": msg, "overview": moodle_overview(), "state": get_moodle_config()}

    # ------------------------------------------------------------------ #
    # Correo y Teléfono
    # ------------------------------------------------------------------ #
    def get_mail_account(self) -> dict[str, Any]:
        return get_mail_config()

    def save_mail_account(
        self,
        email: str,
        mode: str = "imap",
        preset: str = "custom",
        imap_host: str = "",
        imap_port: int = 993,
        smtp_host: str = "",
        smtp_port: int = 465,
        password: str = "",
        verify: bool = True,
    ) -> dict[str, Any]:
        clean_email = (email or "").strip()
        mode = (mode or "imap").lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", clean_email):
            return {"ok": False, "field": "email", "code": "email_invalid", "message": "La dirección de correo no es válida."}
        if mode == "outlook":
            if not outlk.HAS_OUTLOOK_COM:
                return {"ok": False, "field": "mode", "code": "outlook_unavailable",
                        "message": "El modo «Outlook de escritorio» solo funciona en Windows con Outlook instalado. Usa IMAP/SMTP."}
            st = save_mail_config(clean_email, mode, imap_host, imap_port, smtp_host, smtp_port, password or None, preset)
            return {"ok": True, "field": "", "code": "ok", "message": "Usando Outlook de escritorio.", "state": st}
        cfg_try = {"email": clean_email, "imap_host": (imap_host or "").strip(), "imap_port": imap_port,
                   "smtp_host": (smtp_host or "").strip(), "smtp_port": smtp_port}
        if verify:
            res = chub.test_mail_account(cfg_try, check_smtp=True, password=password or None)
            if not res["ok"]:
                res["state"] = get_mail_config()
                return res
            msg = res["message"]
        else:
            msg = "Cuenta de correo guardada (sin probar)."
        st = save_mail_config(clean_email, mode, imap_host, imap_port, smtp_host, smtp_port, password or None, preset)
        ui_log(f"Cuenta de correo guardada: {clean_email}")
        push_modules_status()
        threading.Thread(target=lambda: _enqueue_ui("mail_list", fetch_unified_inbox(limit=20)), daemon=True).start()
        return {"ok": True, "field": "", "code": "ok", "message": msg, "state": st}

    def test_mail_account(self) -> dict[str, Any]:
        cfg = get_mail_config()
        if cfg["mail_mode"] == "outlook":
            return {"ok": bool(outlk.HAS_OUTLOOK_COM), "message": "Outlook de escritorio disponible." if outlk.HAS_OUTLOOK_COM else "Outlook de escritorio no disponible en este equipo."}
        return chub.test_mail_account(cfg)

    def forget_mail_password(self) -> dict[str, Any]:
        agb.delete_secret("mail_password")
        ui_log("Contraseña de correo eliminada del llavero.")
        return get_mail_config()

    def save_phone_account(self, user_phone: str, user_alias: str = "Propietario", mobile_port: int = 8765) -> dict[str, Any]:
        ok, msg, st = chub.save_phone_settings(user_phone, user_alias, mobile_port)
        ui_log(msg)
        push_modules_status()
        return {"ok": ok, "message": msg, "state": {k: v for k, v in st.items() if k != "token"}}

    def get_accounts_state(self) -> None:
        _enqueue_ui("accounts_config", get_accounts_config())
        _enqueue_ui("contacts_list", chub.load_contacts())
        _enqueue_ui("phone_state", chub.get_phone_settings())
        _enqueue_ui("moodle_notices", agb.load_moodle_notices())

    def save_accounts_settings(
        self,
        email: str,
        imap_host: str,
        imap_port: int,
        smtp_host: str,
        smtp_port: int,
        password: str,
        moodle_url: str,
    ) -> None:
        self.save_accounts_settings_v2(
            moodle_user=email,
            imap_host=imap_host,
            imap_port=imap_port,
            smtp_host=smtp_host,
            smtp_port=smtp_port,
            moodle_password=password,
            moodle_url=moodle_url,
            mail_mode="auto",
            outlook_address=email,
            mail_password=password,
        )

    def save_accounts_settings_v2(
        self,
        moodle_user: str,
        imap_host: str,
        imap_port: int,
        smtp_host: str,
        smtp_port: int,
        moodle_password: str,
        moodle_url: str,
        mail_mode: str = "auto",
        outlook_address: str = "",
        mail_password: str | None = None,
    ) -> None:
        effective_mail_pass = mail_password if mail_password is not None else moodle_password
        cfg = save_accounts_config(
            email=outlook_address or moodle_user,
            imap_host=imap_host,
            imap_port=imap_port,
            smtp_host=smtp_host,
            smtp_port=smtp_port,
            password=effective_mail_pass,
            moodle_url=moodle_url,
            mail_mode=mail_mode,
            outlook_address=outlook_address or moodle_user,
            moodle_user=moodle_user,
            moodle_password=moodle_password,
        )
        _enqueue_ui("accounts_config", cfg)

        def _sync_and_report() -> None:
            if moodle_url and moodle_url.strip():
                ok, msg = sync_moodle_into_agenda(force=True)
                _enqueue_ui("connection_test_result", {"ok": ok, "message": ("Moodle: " if ok else "Error de Moodle: ") + msg})
            else:
                _enqueue_ui("connection_test_result", {"ok": True, "message": "Datos guardados."})

        threading.Thread(target=_sync_and_report, daemon=True).start()

    def test_moodle_and_outlook(
        self,
        moodle_url: str = "",
        moodle_user: str = "",
        moodle_pass: str = "",
        mail_mode: str = "auto",
        mail_addr: str = "",
        mail_pass: str = "",
        imap_host: str = "",
        imap_port: int = 993,
        smtp_host: str = "",
        smtp_port: int = 465,
    ) -> None:
        def _run() -> None:
            # Guardar primero para que la prueba valide exactamente lo escrito en pantalla
            save_accounts_config(
                email=mail_addr or moodle_user,
                imap_host=imap_host,
                imap_port=imap_port,
                smtp_host=smtp_host,
                smtp_port=smtp_port,
                password=mail_pass,
                moodle_url=moodle_url,
                mail_mode=mail_mode,
                outlook_address=mail_addr or moodle_user,
                moodle_user=moodle_user,
                moodle_password=moodle_pass,
            )
            _enqueue_ui("accounts_config", get_accounts_config())

            parts: list[str] = []
            ok_all = True
            if moodle_url.strip():
                m_ok, m_msg = sync_moodle_into_agenda(force=True)
                parts.append(f"Moodle: {m_msg}")
                ok_all = ok_all and m_ok
            else:
                parts.append("Moodle: sin URL configurada")

            mail_res = fetch_unified_inbox(limit=5)
            _enqueue_ui("mail_list", mail_res)
            if mail_res.get("ok"):
                parts.append(f"Correo: conectado ({len(mail_res.get('messages') or [])} mensajes recientes)")
            else:
                parts.append(f"Correo: {mail_res.get('error')}")
                ok_all = False

            _enqueue_ui("connection_test_result", {"ok": ok_all, "message": " | ".join(parts)})

        threading.Thread(target=_run, daemon=True).start()

    def get_phone_state(self) -> None:
        _enqueue_ui("phone_state", chub.get_phone_settings())

    def save_phone_config(self, user_phone: str, user_alias: str = "Propietario", mobile_port: int = 8765) -> None:
        ok, msg, st = chub.save_phone_settings(user_phone, user_alias, mobile_port)
        ui_log(msg)
        _enqueue_ui("phone_state", {**st, "feedback": msg, "ok": ok})

    def rotate_mobile_token(self) -> None:
        tok = chub.regenerate_mobile_token()
        global _mobile_token
        _mobile_token = tok
        st = chub.get_phone_settings()
        _enqueue_ui("phone_state", {**st, "feedback": "Token móvil regenerado correctamente.", "ok": True})
        _enqueue_ui("mobile_info", {"token": tok, "port": st["mobile_port"], "url": st["bridge_url"]})

    def save_contact(self, name: str, email_addr: str, category: str, notes: str, phone: str) -> None:
        ok, msg, items = chub.upsert_contact(name, email_addr, category, notes, phone)
        ui_log(msg)
        _enqueue_ui("contacts_list", items)
        _enqueue_ui("contact_feedback", {"ok": ok, "message": msg})

    def remove_contact(self, name: str) -> None:
        items = chub.delete_contact(name)
        ui_log(f"Contacto '{name}' eliminado.")
        _enqueue_ui("contacts_list", items)
        _enqueue_ui("contact_feedback", {"ok": True, "message": f"Contacto '{name}' eliminado."})

    def send_email_confirmed(self, to_csv: str, subject: str, body: str, attachment_path: str = "") -> None:
        def _run() -> None:
            recipients = [x.strip() for x in (to_csv or "").split(",") if x.strip()]
            atts = [attachment_path.strip()] if attachment_path and attachment_path.strip() else []
            ok, msg = send_unified_email(recipients, subject, body, atts)
            ui_log(msg)
            _enqueue_ui("mail_sent_result", {"ok": ok, "message": msg})

        threading.Thread(target=_run, daemon=True).start()

    def refresh_mail_inbox(self) -> None:
        def _run() -> None:
            res = fetch_unified_inbox(limit=20)
            _enqueue_ui("mail_list", res)

        threading.Thread(target=_run, daemon=True).start()

    def read_mail_message(self, msg_id: str) -> None:
        def _run() -> None:
            msg = fetch_unified_mail_detail(str(msg_id))
            _enqueue_ui("mail_detail", msg)

        threading.Thread(target=_run, daemon=True).start()

    def send_whatsapp_confirmed(self, contact_or_phone: str, message: str) -> None:
        res = chub.prepare_whatsapp_message(contact_or_phone, message)
        msg = res.get("message") or res.get("error") or ""
        ui_log(msg)
        _enqueue_ui("contact_feedback", {"ok": bool(res.get("ok")), "message": msg})

    def open_discord(self) -> None:
        ui_log(chub.open_discord_app())

    def get_mobile_bridge_info(self) -> None:
        st = chub.get_phone_settings()
        _enqueue_ui("mobile_info", {"token": st["token"], "port": st["mobile_port"], "url": st["bridge_url"]})

    def get_games_and_norton_state(self) -> None:
        def _run() -> None:
            _enqueue_ui(
                "games_state",
                {
                    "platforms": gnor.detect_game_platforms(),
                    "games": gnor.list_installed_games(),
                    "drives": gnor.get_drives_free_space(),
                    "norton": gnor.get_norton_status(),
                },
            )

        threading.Thread(target=_run, daemon=True).start()

    def game_action(self, action: str, platform: str, query_or_id: str = "") -> None:
        if action == "open":
            ui_log(gnor.open_platform_or_search(platform))
        elif action == "library":
            ui_log(gnor.open_platform_or_search(platform, open_library=True))
        elif action == "search":
            ui_log(gnor.open_platform_or_search(platform, query=query_or_id))
        elif action == "install":
            _, msg = gnor.trigger_official_install(platform, query_or_id)
            ui_log(msg)

    def norton_action(self, quick_scan: bool = False) -> None:
        ui_log(gnor.open_or_scan_norton(quick_scan=bool(quick_scan)))

    def run_optimizer(self) -> None:
        def _run() -> None:
            diag = sysopt.run_jarvis_diagnostics(ollama_own_proc=ollama_boot.is_owned_by_jarvis())
            _enqueue_ui("optimizer_report", diag)

        threading.Thread(target=_run, daemon=True).start()

    def open_shortcuts_dir(self) -> None:
        ensure_shortcuts_dir()
        try:
            _open_os_file(SHORTCUTS_DIR)
        except Exception:
            pass

    def save_config(
        self,
        model_name: str,
        voice_name: str,
        startup_flag: bool,
        focus_flag: bool,
        brightness: float = 1.0,
        anim_speed: float = 1.0,
        theme: str = "cyan",
    ) -> None:
        global OLLAMA_MODEL, EDGE_VOICE, STARTUP_SUMMARY, KEEP_GAME_FOCUS
        global HUD_BRIGHTNESS, HUD_ANIM_SPEED, HUD_THEME
        if model_name and model_name.strip():
            OLLAMA_MODEL = model_name.strip()
        STARTUP_SUMMARY = bool(startup_flag)
        KEEP_GAME_FOCUS = bool(focus_flag)
        HUD_BRIGHTNESS = max(0.65, min(1.25, float(brightness or 1.0)))
        HUD_ANIM_SPEED = max(0.3, min(2.5, float(anim_speed or 1.0)))
        HUD_THEME = "gold" if str(theme).lower() == "gold" else "cyan"
        save_user_config()
        ui_log("Configuración general del HUD guardada.")

    def save_ui_customization(self, custom_cfg: dict[str, Any]) -> None:
        global UI_CUSTOMIZATION
        if isinstance(custom_cfg, dict):
            UI_CUSTOMIZATION = dict(custom_cfg)
            save_user_config()

    def minimize_to_orb(self) -> None:
        hx.minimize()

    def restore_from_orb(self) -> None:
        hx.restore()

    def launch_shortcut(self, name: str) -> None:
        if not hx.launch(name):
            ui_log(f"Aviso: el acceso '{name}' tiene una ruta rota o inaccesible.")

    def get_extras(self) -> None:
        hx.resend()


def _agenda_payload() -> dict[str, list[dict[str, Any]]]:
    return {
        "calendar": get_sorted_agenda_items(include_done=False, source_filter="moodle"),
        "agenda": get_sorted_agenda_items(include_done=False, source_filter="agenda"),
    }


def _format_uptime(sec: float) -> str:
    mins = int(sec // 60)
    hrs, rem_m = divmod(mins, 60)
    return f"{hrs}h {rem_m}m"


_UI_DISPATCH: dict[str, str] = {
    "status": "setCoreStatus",
    "log": "appendLogLine",
    "boot_stage": "updateBootStage",
    "heard": "addVoiceCommandHistory",
    "answer": "setAssistantAnswer",
    "optimizer_report": "renderOptimizer",
    "accounts_config": "renderAccountsConfig",
    "connection_test_result": "renderConnectionTestResult",
    "contacts_list": "renderContacts",
    "contact_feedback": "renderContactFeedback",
    "phone_state": "renderPhoneState",
    "moodle_notices": "renderMoodleNotices",
    "mail_list": "renderMailList",
    "mail_detail": "renderMailDetail",
    "mail_sent_result": "onMailSentResult",
    "games_state": "renderGamesAndNorton",
    "workspace_state": "renderWorkspaceState",
    "doc_extracted": "renderDocExtracted",
    "work_generated": "renderWorkGenerated",
    "mobile_info": "renderMobileInfo",
    "mic_list": "renderMicList",
    "mic_test_result": "renderMicTestResult",
    "alert": "pushAlert",
    "switch_view": "switchMainView",
    "settings_state": "renderSettingsState",
    "voice_state": "setVoiceState",
    "modules_state": "renderModules",
    "update_available": "showUpdateBanner",
}


def _ui_pump_loop() -> None:
    last_sys = 0.0
    last_rt = 0.0
    while not shutdown.is_set():
        tick_start = time.time()
        with js_batch():
            last_sys, last_rt = _ui_pump_tick(last_sys, last_rt)
        # ~20 ciclos por segundo como máximo, sin acumular retraso.
        time.sleep(max(0.01, 0.05 - (time.time() - tick_start)))


def _ui_pump_tick(last_sys: float, last_rt: float) -> tuple[float, float]:
    now_ts = time.time()
    if now_ts - last_sys >= 1.5:
        last_sys = now_ts
        cpu_p, ram_p = 0, 0
        if HAS_PSUTIL:
            try:
                cpu_p = int(psutil.cpu_percent(interval=None))
                ram_p = int(psutil.virtual_memory().percent)
            except Exception:
                pass
        call_js_fn(
            "updateTelemetry",
            {
                "cpu": cpu_p,
                "ram": ram_p,
                "uptime": _format_uptime(now_ts - _boot_ts),
                "device": DEVICE.upper(),
                "model": OLLAMA_MODEL,
                "provider": SELECTED_AI_PROVIDER.upper(),
            },
        )

    hud_hidden = hx.orb_visible() if hasattr(hx, "orb_visible") else False
    rt_due = (now_ts - last_rt) >= 0.066  # ~15 fps para nivel, espectro y arco
    if rt_due:
        last_rt = now_ts
    with _rt_lock:
        if not rt_due:
            lvl = spc = scr = None
        else:
            lvl = _latest_rt["level"]
            spc = _latest_rt["spec"]
            scr = _latest_rt["score"]
            _latest_rt["level"] = None
            _latest_rt["spec"] = None
            _latest_rt["score"] = None
    if hud_hidden:
        # HUD minimizado: solo el orbe recibe la animación.
        if lvl is not None:
            hx.send_orb_fn("setLevel", float(lvl))
        if spc is not None:
            hx.send_orb_fn("setSpec", spc)
        lvl = spc = None

    if lvl is not None:
        call_js_fn("setLevel", float(lvl))
        hx.send_orb_fn("setLevel", float(lvl))
    if spc is not None:
        call_js_fn("setSpec", spc)
        hx.send_orb_fn("setSpec", spc)
    if scr is not None:
        call_js_fn("setScore", float(scr))
        hx.send_orb_fn("setScore", float(scr))

    processed = 0
    while not ui_queue.empty() and not shutdown.is_set() and processed < 40:
        try:
            kind, payload = ui_queue.get_nowait()
        except queue.Empty:
            break
        processed += 1

        if kind in _UI_DISPATCH:
            call_js_fn(_UI_DISPATCH[kind], payload)
        elif kind == "step":
            step_k, step_s, step_d = payload
            call_js_fn("updatePipelineStep", step_k, step_s, step_d)
            hx.send_orb_fn("updateStep", step_k, step_s)
        elif kind == "wake":
            call_js_fn("onWakeDetected")
            hx.send_orb_fn("onWake")
        elif kind == "boot_ready":
            eval_js("if(typeof finishBootSequence==='function') finishBootSequence();")
            call_js_fn("setVoiceState", "idle")
        elif kind == "mute_sync":
            call_js_fn("applyMuteState", bool(payload))
            hx.send_orb_fn("applyMuteState", bool(payload))
        elif kind == "weather":
            t_val = payload.get("temp_c")
            if t_val is not None:
                call_js_fn(
                    "setWeather",
                    {
                        "temp": f"{t_val:.1f}".replace(".", ",") + "°C",
                        "desc": payload.get("desc", ""),
                        "city": WEATHER_CITY_LABEL.split(",")[0].split(" de ")[0].strip() or WEATHER_CITY_LABEL,
                    },
                )
        elif kind == "agenda_refresh":
            call_js_fn("renderAgenda", _agenda_payload())
        elif kind == "channels_refresh":
            call_js_fn("renderChannels", list_saved_channels())
        elif kind in hx.JS_KINDS:
            call_js_fn(hx.JS_KINDS[kind], payload)

    return last_sys, last_rt


def background_start() -> None:
    try:
        load_models()
    except Exception as exc:
        ui_log(f"Error en secuencia de arranque: {exc}")
        _enqueue_ui("boot_ready", True)
        return
    try:
        listen_forever()
    except Exception as exc:
        ui_log(f"Error de audio: {exc}")


def _on_hud_loaded() -> None:
    with js_batch():
        _on_hud_loaded_inner()
    threading.Thread(target=_push_hud_secondary, daemon=True).start()


def _push_hud_secondary() -> None:
    """Datos que tardan más (micrófonos, módulos, actualizaciones): después de mostrar la interfaz."""
    with js_batch():
        call_js_fn(
            "renderMicList",
            {"devices": list_input_microphones(), "selected": MIC_NAME, "active_backend": _backend_mic_running},
        )
        call_js_fn("renderModules", modules_status())
    threading.Thread(target=_startup_update_check, daemon=True).start()


def _on_hud_loaded_inner() -> None:
    # La interfaz se muestra YA; la voz termina de cargar en segundo plano.
    eval_js("if(typeof finishBootSequence==='function') finishBootSequence();")
    if not _models_ready.is_set():
        call_js_fn("setVoiceState", "loading")
    call_js_fn(
        "initHudState",
        {
            "wake": WAKE_THRESHOLD,
            "gain": INPUT_GAIN,
            "mic_name": MIC_NAME,
            "backend_mic": _backend_mic_running,
            "model": OLLAMA_MODEL,
            "voice": EDGE_VOICE,
            "startup": STARTUP_SUMMARY,
            "focus": KEEP_GAME_FOCUS,
            "provider": SELECTED_AI_PROVIDER,
            "brightness": HUD_BRIGHTNESS,
            "anim_speed": HUD_ANIM_SPEED,
            "theme": HUD_THEME,
            "ui_customization": UI_CUSTOMIZATION,
        },
    )
    call_js_fn("renderSettingsState", settings_snapshot())
    call_js_fn("renderAgenda", _agenda_payload())
    call_js_fn("renderChannels", list_saved_channels())
    call_js_fn("renderAccountsConfig", get_accounts_config())
    call_js_fn("renderContacts", chub.load_contacts())
    call_js_fn("renderPhoneState", chub.get_phone_settings())
    call_js_fn("renderMoodleNotices", agb.load_moodle_notices())
    for line in list(_log_history):
        call_js_fn("appendLogLine", line)


_cleaned_up = False


def _cleanup_resources() -> None:
    global whisper_model, torch_mod, _cleaned_up
    if _cleaned_up:
        return
    _cleaned_up = True
    shutdown.set()
    time.sleep(0.15)
    chub.stop_mobile_bridge_server()
    if HAS_PYGAME and pygame.mixer.get_init():
        try:
            pygame.mixer.music.stop()
            pygame.mixer.quit()
        except Exception:
            pass
    try:
        hx.close()
    except Exception:
        pass
    try:
        ollama_boot.stop(OLLAMA_MODEL)
    except Exception:
        pass
    whisper_model = None
    if torch_mod is not None and torch_mod.cuda.is_available():
        try:
            torch_mod.cuda.empty_cache()
        except Exception:
            pass


def main() -> None:
    global hud_window
    threading.Thread(target=create_safety_backups, daemon=True).start()
    load_user_config()
    ensure_shortcuts_dir()
    agb.load_agenda_unified()

    if not HAS_WEBVIEW:
        raise RuntimeError("Falta la librería 'pywebview'. Instálala con: pip install pywebview")

    api = HudApi()
    hud_window = webview.create_window(
        title=clean_ui_text(f"{ASSISTANT_NAME} COMMAND CENTER"),
        url=HUD_HTML_FILE,
        js_api=api,
        width=1280,
        height=820,
        min_size=(960, 680),
        background_color="#020813",
    )
    hud_window.events.loaded += _on_hud_loaded
    hud_window.events.closed += lambda: threading.Thread(target=_cleanup_resources, daemon=True).start()

    ox, oy = hx.corner()
    orb_window = webview.create_window(
        title="Jarvis Orb",
        url=os.path.join(BASE_DIR, "orb.html"),
        js_api=api,
        width=hx.ORB,
        height=hx.ORB,
        resizable=False,
        x=ox,
        y=oy,
        frameless=True,
        transparent=True,
        easy_drag=True,
        on_top=True,
        hidden=True,
    )
    hx.setup(ui_queue, hud_window, orb_window, SHORTCUTS_DIR, shutdown_event=shutdown)
    try:
        orb_window.hide()
    except Exception:
        pass

    threading.Thread(target=_global_hotkey_loop, daemon=True).start()
    threading.Thread(target=_reminders_loop, daemon=True).start()
    threading.Thread(target=_ui_pump_loop, daemon=True).start()
    threading.Thread(target=background_start, daemon=True).start()

    try:
        webview.start()
    finally:
        _cleanup_resources()


if __name__ == "__main__":
    main()
