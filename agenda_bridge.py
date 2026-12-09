import base64
import datetime
import hashlib
import html
import http.cookiejar
import json
import os
import re
import tempfile
import threading
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urljoin, urlparse
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen

import document_engine as doceng

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
AGENDA_DIR = BASE_DIR / "AGENDA"
AGENDA_FILE = AGENDA_DIR / "agenda_unificada.json"
LEGACY_AGENDA_FILE = AGENDA_DIR / "agenda.json"
MOODLE_NOTICES_FILE = AGENDA_DIR / "moodle_notices.json"
CONFIG_FILE = BASE_DIR / "config_jarvis.json"
SECRETS_FILE = BASE_DIR / ".secrets_store.json"

# Asignaturas del usuario: se configuran en ⚙ Ajustes › Asistente (clave "subjects" de
# config_jarvis.json) o con la variable JARVIS_SUBJECTS="Matemáticas, Historia, ...".
# "subject_aliases" permite mapear nombres largos de Moodle a nombres cortos.
ASIGNATURAS_OFICIALES: list[str] = []
SUBJECT_ALIASES: dict[str, str] = {}


def reload_subjects() -> list[str]:
    """Recarga la lista de asignaturas desde la configuración (se modifica en sitio)."""
    cfg = read_config() if "read_config" in globals() else {}
    subjects = cfg.get("subjects") if isinstance(cfg.get("subjects"), list) else None
    if subjects is None:
        env = os.environ.get("JARVIS_SUBJECTS", "")
        subjects = [x.strip() for x in env.split(",") if x.strip()]
    ASIGNATURAS_OFICIALES[:] = [str(x).strip() for x in subjects if str(x).strip()][:40]
    aliases = cfg.get("subject_aliases") if isinstance(cfg.get("subject_aliases"), dict) else {}
    SUBJECT_ALIASES.clear()
    SUBJECT_ALIASES.update({_norm_txt(str(k)): str(v) for k, v in aliases.items() if str(k).strip()})
    return list(ASIGNATURAS_OFICIALES)


PRIORITY_RANK = {
    "alta": 0,
    "media": 1,
    "baja": 2,
}

_LOCK = threading.RLock()
_CONFIG_LOCK = threading.RLock()


# --------------------------------------------------------------------------- #
# Carga de variables de entorno (.env) y configuración atómica
# --------------------------------------------------------------------------- #
def load_env_variables() -> None:
    """Carga variables desde .env sin sobrescribir variables ya definidas en el entorno."""
    if not ENV_FILE.is_file():
        return
    try:
        from dotenv import load_dotenv

        load_dotenv(dotenv_path=str(ENV_FILE), override=False)
        return
    except ImportError:
        pass

    try:
        for raw_line in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
    except OSError:
        pass


load_env_variables()


def _atomic_write_json(target: Path, payload: Any) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
    fd, tmp_path = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(serialized)
        os.replace(tmp_path, str(target))
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        target.write_text(serialized, encoding="utf-8")


def read_config() -> dict[str, Any]:
    with _CONFIG_LOCK:
        if not CONFIG_FILE.exists():
            return {}
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}


def update_config(patch: dict[str, Any]) -> dict[str, Any]:
    with _CONFIG_LOCK:
        cfg = read_config()
        cfg.update(patch)
        _atomic_write_json(CONFIG_FILE, cfg)
        return cfg


# --------------------------------------------------------------------------- #
# Normalización académica
# --------------------------------------------------------------------------- #
def _norm_txt(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def normalizar_prioridad(p: str) -> str:
    low = _norm_txt(p)
    if low in ("alta", "high", "urgente"):
        return "alta"
    if low in ("baja", "low"):
        return "baja"
    return "media"


def normalizar_tipo_agenda(raw_type: str) -> str:
    low = _norm_txt(raw_type)
    if any(w in low for w in ("examen", "parcial", "prueba", "test", "quiz", "cuestionario")):
        return "examen"
    if any(w in low for w in ("entrega", "entregar", "subida", "envio", "envío", "vencimiento")):
        return "entrega"
    if any(w in low for w in ("recordatorio", "recordar", "aviso", "anuncio", "novedad")):
        return "recordatorio"
    if any(w in low for w in ("reunion", "reunión", "tutoria", "tutoría")):
        return "reunion"
    if any(w in low for w in ("evento", "jornada", "charla")):
        return "evento"
    if any(w in low for w in ("tarea", "practica", "práctica", "ejercicio", "actividad", "foro")):
        return "tarea"
    return "anotación"


def normalizar_asignatura(subj: str) -> str:
    low = _norm_txt(subj)
    if not low:
        return ""
    for a in ASIGNATURAS_OFICIALES:
        a_low = _norm_txt(a)
        if re.search(rf"\b{re.escape(a_low)}\b", low) or low == a_low:
            return a
    mappings = SUBJECT_ALIASES
    for k, v in mappings.items():
        if k in low:
            return v
    return subj.strip()


def _limpiar_titulo_moodle(raw_title: str) -> tuple[str, str]:
    """Quita prefijos de calendario Moodle ('Se abre:', 'Vencimiento de', 'Se vence:', etc.)."""
    txt = (raw_title or "").strip()
    phase = ""
    open_re = r"^(?:se\s+abre|abre|apertura(?:\s+de)?)\s*:?\s*"
    due_re = r"^(?:se\s+vence|vencimiento(?:\s+de)?|vence|se\s+cierra|cierra|fecha\s+l[ií]mite(?:\s+de)?|l[ií]mite|pendiente)\s*:?\s*"
    if re.match(open_re, txt, flags=re.IGNORECASE):
        phase = "open"
        txt = re.sub(open_re, "", txt, flags=re.IGNORECASE).strip()
    elif re.match(due_re, txt, flags=re.IGNORECASE):
        phase = "due"
        txt = re.sub(due_re, "", txt, flags=re.IGNORECASE).strip()
    return txt or (raw_title or "Actividad Moodle").strip(), phase


class _HTMLStripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in ("br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4"):
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        self._parts.append(data)

    def get_text(self) -> str:
        joined = html.unescape("".join(self._parts))
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in joined.splitlines()]
        clean_lines: list[str] = []
        for ln in lines:
            if ln or (clean_lines and clean_lines[-1] != ""):
                clean_lines.append(ln)
        return "\n".join(clean_lines).strip()


def html_to_plain_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    parser = _HTMLStripper()
    try:
        parser.feed(raw_html)
        return parser.get_text()
    except Exception:
        return re.sub(r"<[^>]+>", " ", html.unescape(raw_html)).strip()


def _ensure_item_id(item: dict[str, Any], fallback_seed: str = "") -> str:
    if item.get("id"):
        return str(item["id"])
    seed = f"{item.get('title') or item.get('text') or ''}|{item.get('date') or ''}|{item.get('source') or ''}|{fallback_seed}"
    new_id = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]
    item["id"] = new_id
    return new_id


def fecha_efectiva_item(item: dict[str, Any]) -> str:
    return str(
        item.get("due_date")
        or item.get("delivery_date")
        or item.get("exam_date")
        or item.get("date")
        or item.get("open_date")
        or "9999-99-99"
    )


def _normalize_loaded_item(it: dict[str, Any], idx: int) -> dict[str, Any]:
    _ensure_item_id(it, str(idx))
    raw_title = str(it.get("title") or it.get("text") or "Actividad").strip()
    clean_title, _ = _limpiar_titulo_moodle(raw_title) if it.get("source") == "moodle" else (raw_title, "")
    it["title"] = clean_title
    it.setdefault("text", clean_title)
    due = str(it.get("due_date") or it.get("delivery_date") or it.get("exam_date") or it.get("date") or "").strip()
    it["due_date"] = due
    it["date"] = due or str(it.get("open_date") or "")
    it.setdefault("open_date", "")
    it.setdefault("source", "agenda")
    it["done"] = bool(it.get("done", False))
    it["kind"] = normalizar_tipo_agenda(str(it.get("kind") or clean_title))
    it["priority"] = normalizar_prioridad(str(it.get("priority") or "media"))
    raw_subj = str(it.get("subject") or "")
    it["subject"] = normalizar_asignatura(raw_subj or clean_title) if not raw_subj else normalizar_asignatura(raw_subj)
    if it["subject"] == clean_title and clean_title not in ASIGNATURAS_OFICIALES:
        it["subject"] = raw_subj
    it.setdefault("detail", "")
    it.setdefault("start_time", "")
    it.setdefault("url", "")
    if not isinstance(it.get("attachments"), list):
        it["attachments"] = []
    return it


def _migrate_legacy_agenda_if_needed(data: dict[str, Any]) -> dict[str, Any]:
    """Si agenda_unificada.json está vacía pero existe AGENDA/agenda.json con tareas previas, las importa."""
    if data.get("items") or not LEGACY_AGENDA_FILE.is_file():
        return data
    try:
        legacy = json.loads(LEGACY_AGENDA_FILE.read_text(encoding="utf-8"))
        legacy_items = legacy.get("items") if isinstance(legacy, dict) else None
        if isinstance(legacy_items, list) and legacy_items:
            migrated: list[dict[str, Any]] = []
            seen_keys: set[str] = set()
            for idx, raw in enumerate(legacy_items):
                if not isinstance(raw, dict):
                    continue
                norm_it = _normalize_loaded_item(dict(raw), idx)
                dedup_k = f"{_norm_txt(norm_it['title'])}|{norm_it['due_date']}|{norm_it['source']}"
                if dedup_k in seen_keys:
                    continue
                seen_keys.add(dedup_k)
                migrated.append(norm_it)
            if migrated:
                data["items"] = migrated
                _atomic_write_json(AGENDA_FILE, data)
    except Exception:
        pass
    return data


def load_agenda_unified() -> dict[str, Any]:
    with _LOCK:
        AGENDA_DIR.mkdir(parents=True, exist_ok=True)
        if not AGENDA_FILE.exists():
            data: dict[str, Any] = {"items": []}
            data = _migrate_legacy_agenda_if_needed(data)
            _atomic_write_json(AGENDA_FILE, data)
            return data
        try:
            data = json.loads(AGENDA_FILE.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                data = {"items": []}
        except Exception:
            data = {"items": []}

        data = _migrate_legacy_agenda_if_needed(data)
        data["items"] = [_normalize_loaded_item(it, idx) for idx, it in enumerate(data["items"]) if isinstance(it, dict)]
        return data


def save_agenda_unified(data: dict[str, Any]) -> None:
    with _LOCK:
        AGENDA_DIR.mkdir(parents=True, exist_ok=True)
        _atomic_write_json(AGENDA_FILE, data)


def add_agenda_item_unified(
    title: str,
    target_date: datetime.date | str,
    kind: str = "tarea",
    subject: str = "",
    detail: str = "",
    priority: str = "media",
    start_time: str = "",
    source: str = "agenda",
    moodle_uid: str = "",
    url: str = "",
    attachments: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    with _LOCK:
        data = load_agenda_unified()
        iso = target_date.isoformat() if isinstance(target_date, (datetime.date, datetime.datetime)) else str(target_date or "").strip()
        if not iso:
            iso = datetime.date.today().isoformat()
        now_iso = datetime.datetime.now().isoformat(timespec="seconds")
        clean_t = (title or "Actividad").strip()
        entry: dict[str, Any] = {
            "id": hashlib.sha1(f"{clean_t}|{iso}|{now_iso}".encode()).hexdigest()[:12],
            "title": clean_t,
            "text": clean_t,
            "detail": (detail or "").strip(),
            "subject": normalizar_asignatura(subject),
            "created_at": now_iso,
            "open_date": iso if source == "moodle" else "",
            "due_date": iso,
            "date": iso,
            "start_time": (start_time or "").strip(),
            "kind": normalizar_tipo_agenda(kind),
            "priority": normalizar_prioridad(priority),
            "done": False,
            "source": source,
            "moodle_uid": moodle_uid or "",
            "url": url or "",
            "attachments": list(attachments or []),
        }
        data["items"].append(entry)
        save_agenda_unified(data)
        return entry


def update_agenda_item_unified(
    item_id: str,
    title: str | None = None,
    date_str: str | None = None,
    prio: str | None = None,
    detail: str | None = None,
    subject: str | None = None,
    start_time: str | None = None,
    kind: str | None = None,
) -> bool:
    with _LOCK:
        data = load_agenda_unified()
        for idx, it in enumerate(data["items"]):
            if _ensure_item_id(it, str(idx)) == str(item_id):
                if title is not None and title.strip():
                    it["title"] = title.strip()
                    it["text"] = title.strip()
                if date_str is not None and date_str.strip():
                    it["due_date"] = date_str.strip()
                    it["date"] = date_str.strip()
                if kind is not None and kind.strip():
                    it["kind"] = normalizar_tipo_agenda(kind)
                if prio is not None and prio.strip():
                    it["priority"] = normalizar_prioridad(prio)
                if detail is not None:
                    it["detail"] = detail.strip()
                if subject is not None:
                    it["subject"] = normalizar_asignatura(subject)
                if start_time is not None:
                    it["start_time"] = start_time.strip()
                it["personal_edited"] = True
                save_agenda_unified(data)
                return True
        return False


def set_item_done_unified(item_id: str, done_flag: bool) -> bool:
    with _LOCK:
        data = load_agenda_unified()
        for idx, it in enumerate(data["items"]):
            if _ensure_item_id(it, str(idx)) == str(item_id):
                it["done"] = bool(done_flag)
                save_agenda_unified(data)
                return True
        return False


def delete_agenda_item_unified(item_id: str) -> bool:
    with _LOCK:
        data = load_agenda_unified()
        before = len(data["items"])
        data["items"] = [
            it for idx, it in enumerate(data["items"])
            if _ensure_item_id(it, str(idx)) != str(item_id)
        ]
        if len(data["items"]) < before:
            save_agenda_unified(data)
            return True
        return False


# --------------------------------------------------------------------------- #
# Avisos de Moodle persistentes
# --------------------------------------------------------------------------- #
def load_moodle_notices() -> list[dict[str, Any]]:
    with _LOCK:
        if not MOODLE_NOTICES_FILE.is_file():
            return []
        try:
            raw = json.loads(MOODLE_NOTICES_FILE.read_text(encoding="utf-8"))
            return raw if isinstance(raw, list) else []
        except Exception:
            return []


def save_moodle_notices(notices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    with _LOCK:
        AGENDA_DIR.mkdir(parents=True, exist_ok=True)
        existing = {str(n.get("id")): n for n in load_moodle_notices() if isinstance(n, dict) and n.get("id")}
        for n in notices:
            nid = str(n.get("id") or hashlib.sha1(f"{n.get('title')}|{n.get('date')}".encode()).hexdigest()[:12])
            n["id"] = nid
            existing[nid] = n
        merged = sorted(existing.values(), key=lambda x: str(x.get("date") or ""), reverse=True)[:50]
        _atomic_write_json(MOODLE_NOTICES_FILE, merged)
        return merged


# --------------------------------------------------------------------------- #
# Secretos cifrados en Windows (DPAPI) o almacenamiento codificado local
# --------------------------------------------------------------------------- #
def _dpapi_protect(plain_bytes: bytes) -> str:
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class DATA_BLOB(ctypes.Structure):
                _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]

            in_buf = ctypes.create_string_buffer(plain_bytes, len(plain_bytes))
            in_blob = DATA_BLOB(len(plain_bytes), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_byte)))
            out_blob = DATA_BLOB()
            if ctypes.windll.crypt32.CryptProtectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
                try:
                    enc = ctypes.string_at(out_blob.pbData, out_blob.cbData)
                    return "dpapi:" + base64.b64encode(enc).decode("ascii")
                finally:
                    ctypes.windll.LocalFree(out_blob.pbData)
        except Exception:
            pass
    return "b64:" + base64.b64encode(plain_bytes).decode("ascii")


def _dpapi_unprotect(stored: str) -> str:
    if not stored:
        return ""
    try:
        if stored.startswith("dpapi:") and os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class DATA_BLOB(ctypes.Structure):
                _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]

            raw_enc = base64.b64decode(stored[6:].encode("ascii"))
            in_buf = ctypes.create_string_buffer(raw_enc, len(raw_enc))
            in_blob = DATA_BLOB(len(raw_enc), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_byte)))
            out_blob = DATA_BLOB()
            if ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
                try:
                    return ctypes.string_at(out_blob.pbData, out_blob.cbData).decode("utf-8", errors="replace")
                finally:
                    ctypes.windll.LocalFree(out_blob.pbData)
        if stored.startswith("b64:"):
            return base64.b64decode(stored[4:].encode("ascii")).decode("utf-8", errors="replace")
    except Exception:
        pass
    return ""


# Claves antiguas -> nuevas (compatibilidad con instalaciones previas)
_SECRET_ALIASES: dict[str, str] = {}
KEYRING_SERVICE = "JARVIS-Assistant"
_ENV_SECRET_MAP = {
    "moodle_password": "JARVIS_MOODLE_PASS",
    "mail_password": "JARVIS_MAIL_PASS",
}


def _keyring():
    """Devuelve el módulo keyring si hay un almacén seguro del sistema operativo disponible
    (Llavero de macOS, Administrador de credenciales de Windows, Secret Service en Linux)."""
    try:
        import keyring
        from keyring.backends import fail

        if isinstance(keyring.get_keyring(), fail.Keyring):
            return None
        return keyring
    except Exception:
        return None


def _read_store() -> dict[str, Any]:
    if SECRETS_FILE.exists():
        try:
            loaded = json.loads(SECRETS_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                return loaded
        except Exception:
            pass
    return {}


def _write_store(store: dict[str, Any]) -> None:
    _atomic_write_json(SECRETS_FILE, store)
    try:
        os.chmod(SECRETS_FILE, 0o600)
    except OSError:
        pass


def secret_backend_name() -> str:
    kr = _keyring()
    if kr is not None:
        return "Llavero del sistema"
    if os.name == "nt":
        return "Windows DPAPI"
    return "archivo local protegido (no hay llavero del sistema disponible)"


def set_secret(key: str, value: str) -> None:
    """Guarda un secreto en el almacén seguro del sistema. Una cadena vacía lo borra."""
    key = _SECRET_ALIASES.get(key, key)
    with _LOCK:
        store = _read_store()
        kr = _keyring()
        if value == "" or value is None:
            store.pop(key, None)
            if kr is not None:
                try:
                    kr.delete_password(KEYRING_SERVICE, key)
                except Exception:
                    pass
            _write_store(store)
            return
        if kr is not None:
            try:
                kr.set_password(KEYRING_SERVICE, key, value)
                store[key] = "keyring:"
                _write_store(store)
                return
            except Exception:
                pass
        store[key] = _dpapi_protect(value.encode("utf-8"))
        _write_store(store)


def delete_secret(key: str) -> None:
    set_secret(key, "")


def get_secret(key: str, default: str = "") -> str:
    key = _SECRET_ALIASES.get(key, key)
    legacy = [old for old, new in _SECRET_ALIASES.items() if new == key]
    with _LOCK:
        store = _read_store()
        for k in [key, *legacy]:
            if k not in store:
                continue
            raw = str(store[k])
            if raw == "keyring:":
                kr = _keyring()
                if kr is not None:
                    try:
                        val = kr.get_password(KEYRING_SERVICE, k) or ""
                        if val:
                            return val
                    except Exception:
                        pass
                continue
            val = _dpapi_unprotect(raw)
            if val:
                # Migración automática: de Base64 o clave antigua al almacén seguro.
                if k != key or (raw.startswith("b64:") and _keyring() is not None):
                    try:
                        store.pop(k, None)
                        _write_store(store)
                        set_secret(key, val)
                    except Exception:
                        pass
                return val
    env_key = _ENV_SECRET_MAP.get(key)
    if env_key and os.environ.get(env_key):
        return os.environ[env_key]
    return default


def has_secret(key: str) -> bool:
    return bool(get_secret(key, ""))


def get_moodle_ical_url() -> str:
    cfg = read_config()
    url = str(cfg.get("moodle_url") or cfg.get("moodle_ical_url") or os.environ.get("JARVIS_MOODLE_URL", "")).strip()
    return url


def set_moodle_ical_url(url: str) -> None:
    clean = (url or "").strip()
    update_config({"moodle_url": clean, "moodle_ical_url": clean})


def get_moodle_credentials() -> dict[str, Any]:
    cfg = read_config()
    moodle_block = cfg.get("moodle") if isinstance(cfg.get("moodle"), dict) else {}
    mail_block = cfg.get("mail") if isinstance(cfg.get("mail"), dict) else {}
    url = str(
        moodle_block.get("url")
        or cfg.get("moodle_url")
        or cfg.get("moodle_ical_url")
        or os.environ.get("JARVIS_MOODLE_URL", "")
    ).strip()
    user = str(moodle_block.get("username") or os.environ.get("JARVIS_MOODLE_USER", "")).strip()
    pwd = get_secret("moodle_password", "")
    return {
        "url": url,
        "username": user,
        "password": pwd,
        "has_password": bool(pwd),
    }


def save_moodle_credentials(url: str, username: str, password: str | None = None) -> None:
    clean_url = (url or "").strip()
    clean_user = (username or "").strip()
    cfg = read_config()
    moodle_block = cfg.get("moodle") if isinstance(cfg.get("moodle"), dict) else {}
    moodle_block["url"] = clean_url
    moodle_block["username"] = clean_user
    update_config({
        "moodle": moodle_block,
        "moodle_url": clean_url,
        "moodle_ical_url": clean_url,
    })
    if password is not None:
        set_secret("moodle_password", password)


# --------------------------------------------------------------------------- #
# Cliente real de Moodle: iCal + API REST Oficial + Login Web (Tareas y Avisos)
# --------------------------------------------------------------------------- #
def _unfold_ical(ics_text: str) -> list[dict[str, str]]:
    unfolded = re.sub(r"\r?\n[ \t]", "", ics_text or "")
    events: list[dict[str, str]] = []
    cur: dict[str, str] | None = None
    for line in unfolded.splitlines():
        s = line.strip()
        if s == "BEGIN:VEVENT":
            cur = {}
        elif s == "END:VEVENT":
            if cur:
                events.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            prop_part, val = line.split(":", 1)
            prop_name = prop_part.split(";", 1)[0].strip().upper()
            cur[prop_name] = (
                val.replace("\\n", "\n")
                .replace("\\N", "\n")
                .replace("\\,", ",")
                .replace("\\;", ";")
                .strip()
            )
    return events


def _ical_dt_to_iso_and_time(raw_dt: str) -> tuple[str, str]:
    m = re.search(r"(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2}))?", raw_dt or "")
    if not m:
        return "", ""
    iso_date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    hhmm = f"{m.group(4)}:{m.group(5)}" if m.group(4) and m.group(5) else ""
    if hhmm == "00:00":
        hhmm = ""
    return iso_date, hhmm


def _extract_base_moodle_url(raw_url: str) -> str:
    clean = (raw_url or "").strip()
    if not clean:
        return ""
    if not clean.startswith(("http://", "https://")):
        clean = "https://" + clean
    parsed = urlparse(clean)
    base_origin = f"{parsed.scheme}://{parsed.netloc}"
    path = parsed.path or ""
    for marker in ("/login/", "/my/", "/course/", "/calendar/", "/mod/", "/user/", "/webservice/"):
        idx = path.find(marker)
        if idx >= 0:
            return base_origin + path[:idx]
    return base_origin + path.rstrip("/")


def _looks_like_ical_url(url: str) -> bool:
    low = (url or "").lower()
    return "export_execute.php" in low or low.endswith(".ics") or "ical" in low


def _ts_to_iso_date(ts: Any) -> str:
    try:
        iv = int(ts or 0)
        if iv <= 0:
            return ""
        return datetime.datetime.fromtimestamp(iv).date().isoformat()
    except Exception:
        return ""


def _ts_to_hhmm(ts: Any) -> str:
    try:
        iv = int(ts or 0)
        if iv <= 0:
            return ""
        hm = datetime.datetime.fromtimestamp(iv).strftime("%H:%M")
        return "" if hm == "00:00" else hm
    except Exception:
        return ""


def _moodle_ws_call(base_url: str, token: str, wsfunction: str, extra_params: dict[str, Any] | None = None) -> Any:
    params: dict[str, Any] = {
        "wstoken": token,
        "wsfunction": wsfunction,
        "moodlewsrestformat": "json",
    }
    if extra_params:
        params.update(extra_params)
    endpoint = f"{base_url}/webservice/rest/server.php"
    body = urlencode(params, doseq=True).encode("utf-8")
    req = Request(
        endpoint,
        data=body,
        headers={
            "User-Agent": "Mozilla/5.0 JARVIS-MoodleBridge/2.0",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    with urlopen(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    if isinstance(data, dict) and data.get("exception"):
        raise RuntimeError(str(data.get("message") or data.get("errorcode") or "Error en Moodle WS"))
    return data


def _fetch_via_moodle_rest_api(
    base_url: str,
    username: str,
    password: str,
    download_attachments: bool = True,
) -> dict[str, Any]:
    """Autentica contra /login/token.php y obtiene tareas, eventos de calendario y avisos de foros."""
    token_url = f"{base_url}/login/token.php"
    last_err = ""
    token = ""
    for service_slug in ("moodle_mobile_app", "local_mobile"):
        form = urlencode({"username": username, "password": password, "service": service_slug}).encode("utf-8")
        req = Request(
            token_url,
            data=form,
            headers={
                "User-Agent": "Mozilla/5.0 JARVIS-MoodleBridge/2.0",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        try:
            with urlopen(req, timeout=10) as resp:
                tok_data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as exc:
            last_err = str(exc)
            continue

        if isinstance(tok_data, dict):
            if tok_data.get("token"):
                token = str(tok_data["token"])
                break
            err_code = str(tok_data.get("errorcode") or "").lower()
            err_msg = str(tok_data.get("error") or "")
            if err_code == "invalidlogin" or "invalidlogin" in err_msg.lower() or "datos erróneos" in err_msg.lower():
                return {
                    "ok": False,
                    "auth_failed": True,
                    "error": "Usuario o contraseña de Moodle incorrectos.",
                    "tasks": [],
                    "notices": [],
                }
            last_err = err_msg or err_code

    if not token:
        return {
            "ok": False,
            "auth_failed": False,
            "error": last_err or "Servicio móvil REST no habilitado en este servidor Moodle.",
            "tasks": [],
            "notices": [],
        }

    info = _moodle_ws_call(base_url, token, "core_webservice_get_site_info")
    userid = info.get("userid")
    courses_raw = _moodle_ws_call(base_url, token, "core_enrol_get_users_courses", {"userid": userid}) or []
    course_map: dict[int, str] = {}
    for c in courses_raw:
        if isinstance(c, dict) and c.get("id"):
            cid = int(c["id"])
            cname = str(c.get("shortname") or c.get("fullname") or "")
            course_map[cid] = normalizar_asignatura(cname) or cname

    tasks: list[dict[str, Any]] = []
    notices: list[dict[str, Any]] = []

    # 1. Tareas detalladas (mod_assign_get_assignments)
    try:
        assign_resp = _moodle_ws_call(base_url, token, "mod_assign_get_assignments")
        for course_entry in (assign_resp.get("courses") or []) if isinstance(assign_resp, dict) else []:
            cid = int(course_entry.get("id") or 0)
            subj = course_map.get(cid) or normalizar_asignatura(str(course_entry.get("shortname") or course_entry.get("fullname") or ""))
            for a in course_entry.get("assignments") or []:
                title = str(a.get("name") or "Tarea Moodle").strip()
                open_dt = _ts_to_iso_date(a.get("allowsubmissionsfromdate"))
                due_dt = _ts_to_iso_date(a.get("duedate") or a.get("cutoffdate"))
                due_tm = _ts_to_hhmm(a.get("duedate"))
                intro_txt = html_to_plain_text(str(a.get("intro") or ""))
                cmid = a.get("cmid")
                act_url = f"{base_url}/mod/assign/view.php?id={cmid}" if cmid else base_url
                att_list: list[dict[str, str]] = []

                raw_atts = list(a.get("introattachments") or []) + list(a.get("introfiles") or [])
                seen_fnames: set[str] = set()
                temp_act = {
                    "title": title,
                    "subject": subj,
                    "kind": normalizar_tipo_agenda(title),
                    "open_date": open_dt,
                    "due_date": due_dt,
                    "detail": intro_txt,
                    "url": act_url,
                }
                for att in raw_atts[:8]:
                    fname = str(att.get("filename") or "").strip()
                    furl = str(att.get("fileurl") or "").strip()
                    if not fname or fname in seen_fnames or not furl:
                        continue
                    seen_fnames.add(fname)
                    sep = "&" if "?" in furl else "?"
                    auth_furl = f"{furl}{sep}token={token}"
                    local_saved = ""
                    if download_attachments:
                        try:
                            with urlopen(Request(auth_furl, headers={"User-Agent": "Mozilla/5.0"}), timeout=10) as fresp:
                                fbytes = fresp.read()
                            if fbytes:
                                local_saved = doceng.save_activity_attachment(temp_act, fname, fbytes)
                        except Exception:
                            pass
                    att_list.append({"name": fname, "local_path": local_saved, "url": furl})

                tasks.append({
                    "title": title,
                    "subject": subj,
                    "open_date": open_dt,
                    "due_date": due_dt or open_dt or datetime.date.today().isoformat(),
                    "start_time": due_tm,
                    "detail": intro_txt,
                    "url": act_url,
                    "moodle_uid": f"assign_{a.get('id', cmid)}",
                    "kind": normalizar_tipo_agenda(title),
                    "attachments": att_list,
                })
    except Exception:
        pass

    # 2. Eventos próximos del calendario (exámenes, cuestionarios, entregas de otros módulos)
    try:
        now_epoch = int(datetime.datetime.now().timestamp()) - 7 * 86400
        cal_resp = _moodle_ws_call(
            base_url,
            token,
            "core_calendar_get_action_events_by_timesort",
            {"timesortfrom": now_epoch, "limitnum": 40},
        )
        for ev in (cal_resp.get("events") or []) if isinstance(cal_resp, dict) else []:
            raw_name = str(ev.get("name") or "Evento Moodle")
            clean_title, phase = _limpiar_titulo_moodle(raw_name)
            course_obj = ev.get("course") or {}
            subj = normalizar_asignatura(str(course_obj.get("shortname") or course_obj.get("fullname") or clean_title))
            dt_iso = _ts_to_iso_date(ev.get("timestart"))
            dt_tm = _ts_to_hhmm(ev.get("timestart"))
            desc = html_to_plain_text(str(ev.get("description") or ""))
            ev_url = str(ev.get("url") or "")
            tasks.append({
                "title": clean_title,
                "subject": subj,
                "open_date": dt_iso if phase == "open" else "",
                "due_date": dt_iso if phase != "open" else "",
                "start_time": dt_tm,
                "detail": desc,
                "url": ev_url,
                "moodle_uid": f"calev_{ev.get('id', '')}",
                "kind": normalizar_tipo_agenda(clean_title),
                "attachments": [],
            })
    except Exception:
        pass

    # 3. Avisos y anuncios reales de los foros de curso (mod_forum)
    try:
        course_ids = list(course_map.keys())[:15]
        forum_params: dict[str, Any] = {f"courseids[{i}]": cid for i, cid in enumerate(course_ids)}
        forums = _moodle_ws_call(base_url, token, "mod_forum_get_forums_by_courses", forum_params) or []
        news_forums = [
            f for f in forums
            if isinstance(f, dict) and (
                str(f.get("type")) == "news"
                or any(k in _norm_txt(str(f.get("name") or "")) for k in ("aviso", "anuncio", "novedad", "general"))
            )
        ]
        for nf in news_forums[:10]:
            fid = nf.get("id")
            cid = int(nf.get("course") or 0)
            subj = course_map.get(cid, "Campus")
            try:
                disc_resp = _moodle_ws_call(
                    base_url,
                    token,
                    "mod_forum_get_forum_discussions",
                    {"forumid": fid, "perpage": 5},
                )
                for d in (disc_resp.get("discussions") or []) if isinstance(disc_resp, dict) else []:
                    d_title = str(d.get("subject") or d.get("name") or "Aviso").strip()
                    d_msg = html_to_plain_text(str(d.get("message") or ""))
                    d_author = str(d.get("userfullname") or "Profesorado")
                    d_date = _ts_to_iso_date(d.get("timemodified") or d.get("created"))
                    disc_id = d.get("discussion") or d.get("id")
                    notices.append({
                        "id": f"forum_{disc_id}",
                        "subject": subj,
                        "title": d_title,
                        "author": d_author,
                        "date": d_date or datetime.date.today().isoformat(),
                        "body": d_msg[:1200],
                        "url": f"{base_url}/mod/forum/discuss.php?d={disc_id}" if disc_id else base_url,
                    })
            except Exception:
                continue
    except Exception:
        pass

    return {
        "ok": True,
        "auth_failed": False,
        "error": "",
        "tasks": tasks,
        "notices": notices,
        "method": "Moodle REST API",
    }


def _fetch_via_moodle_web_session(base_url: str, username: str, password: str) -> dict[str, Any]:
    """Fallback mediante sesión web estándar (/login/index.php con cookies + CSRF logintoken)."""
    cj = http.cookiejar.CookieJar()
    opener = build_opener(HTTPCookieProcessor(cj))
    headers = {"User-Agent": "Mozilla/5.0 JARVIS-MoodleBridge/2.0"}

    login_url = f"{base_url}/login/index.php"
    try:
        with opener.open(Request(login_url, headers=headers), timeout=10) as r0:
            login_html = r0.read().decode("utf-8", errors="replace")
    except Exception as exc:
        return {"ok": False, "auth_failed": False, "error": f"No se pudo conectar con {base_url}: {exc}", "tasks": [], "notices": []}

    tok_m = re.search(r'name=["\']logintoken["\']\s+value=["\']([^"\']+)["\']', login_html)
    form_data = {"username": username, "password": password}
    if tok_m:
        form_data["logintoken"] = tok_m.group(1)

    try:
        post_req = Request(
            login_url,
            data=urlencode(form_data).encode("utf-8"),
            headers={**headers, "Content-Type": "application/x-www-form-urlencoded"},
        )
        with opener.open(post_req, timeout=12) as r1:
            final_url = r1.geturl()
            dash_html = r1.read().decode("utf-8", errors="replace")
    except Exception as exc:
        return {"ok": False, "auth_failed": False, "error": f"Error autenticando en Moodle Web: {exc}", "tasks": [], "notices": []}

    if "/login/index.php" in final_url or 'id="loginerrormessage"' in dash_html or "loginerrors" in dash_html:
        return {
            "ok": False,
            "auth_failed": True,
            "error": "Usuario o contraseña de Moodle incorrectos.",
            "tasks": [],
            "notices": [],
        }

    tasks: list[dict[str, Any]] = []
    notices: list[dict[str, Any]] = []

    # 1. Extraer eventos próximos de /calendar/view.php?view=upcoming
    try:
        cal_url = f"{base_url}/calendar/view.php?view=upcoming"
        with opener.open(Request(cal_url, headers=headers), timeout=10) as r_cal:
            cal_html = r_cal.read().decode("utf-8", errors="replace")

        # Si hay enlace directo de exportación iCal en la página, aprovecharlo también
        ical_m = re.search(r'href=["\']([^"\']*calendar/export_execute\.php[^"\']+)["\']', cal_html)
        if ical_m:
            ical_href = html.unescape(ical_m.group(1))
            full_ical = urljoin(base_url + "/", ical_href)
            with opener.open(Request(full_ical, headers=headers), timeout=10) as r_ics:
                ics_txt = r_ics.read().decode("utf-8", errors="replace")
            for ev in _unfold_ical(ics_txt):
                raw_sum = ev.get("SUMMARY", "Actividad Moodle")
                clean_t, phase = _limpiar_titulo_moodle(raw_sum)
                dt_iso, dt_tm = _ical_dt_to_iso_and_time(ev.get("DTSTART", ""))
                subj = normalizar_asignatura(ev.get("CATEGORIES", "") or clean_t)
                tasks.append({
                    "title": clean_t,
                    "subject": subj,
                    "open_date": dt_iso if phase == "open" else "",
                    "due_date": dt_iso if phase != "open" else "",
                    "start_time": dt_tm,
                    "detail": ev.get("DESCRIPTION", ""),
                    "url": ev.get("URL", ""),
                    "moodle_uid": ev.get("UID", ""),
                    "kind": normalizar_tipo_agenda(clean_t),
                    "attachments": [],
                })

        # Tarjetas HTML de eventos en Moodle 3.x / 4.x (data-type="event")
        card_blocks = re.findall(
            r'<div[^>]+data-type=["\']event["\'][^>]*>(.*?)</div>\s*</div>\s*</div>',
            cal_html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        for blk in card_blocks:
            t_m = re.search(r'<h3[^>]*class=["\'][^"\']*name[^"\']*["\'][^>]*>(.*?)</h3>', blk, flags=re.DOTALL | re.IGNORECASE)
            raw_t = html_to_plain_text(t_m.group(1)) if t_m else ""
            if not raw_t:
                continue
            clean_t, phase = _limpiar_titulo_moodle(raw_t)
            ts_m = re.search(r"time=(\d{9,11})", blk)
            dt_iso = _ts_to_iso_date(ts_m.group(1)) if ts_m else datetime.date.today().isoformat()
            c_m = re.search(r"/course/view\.php\?id=\d+[^>]*>(.*?)</a>", blk, flags=re.DOTALL | re.IGNORECASE)
            subj = normalizar_asignatura(html_to_plain_text(c_m.group(1)) if c_m else clean_t)
            desc_m = re.search(r'<div[^>]*class=["\'][^"\']*description-content[^"\']*["\'][^>]*>(.*?)</div>', blk, flags=re.DOTALL)
            desc = html_to_plain_text(desc_m.group(1)) if desc_m else ""
            link_m = re.search(r'href=["\']([^"\']+/mod/[a-z]+/view\.php\?id=\d+)["\']', blk)
            act_url = html.unescape(link_m.group(1)) if link_m else ""
            tasks.append({
                "title": clean_t,
                "subject": subj,
                "open_date": dt_iso if phase == "open" else "",
                "due_date": dt_iso if phase != "open" else "",
                "start_time": "",
                "detail": desc,
                "url": act_url,
                "moodle_uid": hashlib.sha1(f"web|{clean_t}|{dt_iso}".encode()).hexdigest()[:12],
                "kind": normalizar_tipo_agenda(clean_t),
                "attachments": [],
            })
    except Exception:
        pass

    # 2. Extraer avisos recientes (foros de avisos / discuss.php) en panel personal
    for d_m in re.finditer(
        r'<a[^>]+href=["\']([^"\']*mod/forum/discuss\.php\?d=(\d+)[^"\']*)["\'][^>]*>(.*?)</a>',
        dash_html,
        flags=re.DOTALL | re.IGNORECASE,
    ):
        d_url = urljoin(base_url + "/", html.unescape(d_m.group(1)))
        d_id = d_m.group(2)
        d_title = html_to_plain_text(d_m.group(3)).strip()
        if d_title:
            notices.append({
                "id": f"webforum_{d_id}",
                "subject": "Campus",
                "title": d_title,
                "author": "Moodle",
                "date": datetime.date.today().isoformat(),
                "body": d_title,
                "url": d_url,
            })

    return {
        "ok": True,
        "auth_failed": False,
        "error": "",
        "tasks": tasks,
        "notices": notices,
        "method": "Moodle Web Session",
    }


def _merge_moodle_tasks_into_agenda(raw_tasks: list[dict[str, Any]]) -> tuple[int, int]:
    grouped: dict[str, dict[str, Any]] = {}
    for t in raw_tasks:
        clean_title, phase = _limpiar_titulo_moodle(str(t.get("title") or "Actividad Moodle"))
        subj = normalizar_asignatura(str(t.get("subject") or ""))
        key = f"{_norm_txt(clean_title)}|{_norm_txt(subj)}"
        entry = grouped.setdefault(key, {
            "title": clean_title,
            "subject": subj,
            "open_date": "",
            "due_date": "",
            "start_time": "",
            "detail": "",
            "url": "",
            "moodle_uid": str(t.get("moodle_uid") or ""),
            "kind": normalizar_tipo_agenda(str(t.get("kind") or clean_title)),
            "attachments": [],
        })
        if t.get("open_date"):
            entry["open_date"] = str(t["open_date"])
        if t.get("due_date"):
            entry["due_date"] = str(t["due_date"])
        elif phase == "open" and t.get("date"):
            entry["open_date"] = str(t["date"])
        elif t.get("date"):
            entry["due_date"] = entry["due_date"] or str(t["date"])

        if t.get("start_time") and not entry["start_time"]:
            entry["start_time"] = str(t["start_time"])
        if t.get("detail") and len(str(t["detail"])) > len(entry["detail"]):
            entry["detail"] = str(t["detail"])
        if t.get("url") and not entry["url"]:
            entry["url"] = str(t["url"])
        for att in t.get("attachments") or []:
            if att not in entry["attachments"]:
                entry["attachments"].append(att)

    with _LOCK:
        data = load_agenda_unified()
        existing_by_key: dict[str, dict[str, Any]] = {}
        for it in data["items"]:
            if str(it.get("source") or "").lower() == "moodle":
                k = f"{_norm_txt(it.get('title', ''))}|{_norm_txt(it.get('subject', ''))}"
                existing_by_key[k] = it

        added = 0
        updated = 0
        for key, g in grouped.items():
            eff_date = g["due_date"] or g["open_date"]
            if not eff_date:
                continue
            if key in existing_by_key:
                ex = existing_by_key[key]
                if not ex.get("personal_edited"):
                    ex["open_date"] = g["open_date"] or ex.get("open_date", "")
                    ex["due_date"] = g["due_date"] or ex.get("due_date", "")
                    ex["date"] = ex["due_date"] or ex["open_date"] or eff_date
                    if g["start_time"] and not ex.get("start_time"):
                        ex["start_time"] = g["start_time"]
                    if g["detail"] and len(g["detail"]) > len(str(ex.get("detail") or "")):
                        ex["detail"] = g["detail"]
                    if g["url"]:
                        ex["url"] = g["url"]
                    if g["attachments"]:
                        ex["attachments"] = g["attachments"]
                    updated += 1
            else:
                new_it = {
                    "id": hashlib.sha1(f"moodle|{key}|{eff_date}".encode()).hexdigest()[:12],
                    "title": g["title"],
                    "text": g["title"],
                    "detail": g["detail"],
                    "subject": g["subject"],
                    "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
                    "open_date": g["open_date"],
                    "due_date": g["due_date"] or eff_date,
                    "date": eff_date,
                    "start_time": g["start_time"],
                    "kind": g["kind"],
                    "priority": "media",
                    "done": False,
                    "source": "moodle",
                    "moodle_uid": g["moodle_uid"],
                    "url": g["url"],
                    "attachments": g["attachments"],
                }
                data["items"].append(new_it)
                existing_by_key[key] = new_it
                added += 1

        save_agenda_unified(data)
    return added, updated


def sync_moodle_incremental(log_fn=None) -> tuple[bool, str]:
    """
    Sincroniza tareas, entregas, exámenes y avisos desde Moodle.
    Soporta tanto enlaces iCal (.ics / export_execute.php) como autenticación real con cuenta y contraseña
    mediante API REST oficial de Moodle o sesión web de Moodle.
    """
    creds = get_moodle_credentials()
    raw_url = creds["url"]
    username = creds["username"]
    password = creds["password"]

    if not raw_url:
        return False, "Sin URL de Moodle configurada"

    raw_tasks: list[dict[str, Any]] = []
    raw_notices: list[dict[str, Any]] = []
    used_method = ""

    # 1. Si es URL iCal directa o devuelve contenido VCALENDAR directamente
    if _looks_like_ical_url(raw_url):
        try:
            with urlopen(Request(raw_url, headers={"User-Agent": "Mozilla/5.0"}), timeout=10) as resp:
                ics_txt = resp.read().decode("utf-8", errors="replace")
            if "BEGIN:VCALENDAR" in ics_txt:
                used_method = "iCal"
                for ev in _unfold_ical(ics_txt):
                    raw_sum = ev.get("SUMMARY", "Actividad Moodle")
                    clean_title, phase = _limpiar_titulo_moodle(raw_sum)
                    subj = normalizar_asignatura(ev.get("CATEGORIES", "") or raw_sum)
                    dt_iso, dt_tm = _ical_dt_to_iso_and_time(ev.get("DTSTART", ""))
                    desc = ev.get("DESCRIPTION", "")
                    ev_url = ev.get("URL", "")
                    uid = ev.get("UID", "")

                    if any(w in _norm_txt(raw_sum) for w in ("aviso", "anuncio", "novedades")):
                        raw_notices.append({
                            "id": f"ical_notice_{hashlib.sha1((uid or raw_sum).encode('utf-8')).hexdigest()[:10]}",
                            "subject": subj or "Campus",
                            "title": clean_title,
                            "author": "Moodle",
                            "date": dt_iso or datetime.date.today().isoformat(),
                            "body": desc or clean_title,
                            "url": ev_url,
                        })
                    else:
                        raw_tasks.append({
                            "title": clean_title,
                            "subject": subj,
                            "open_date": dt_iso if phase == "open" else "",
                            "due_date": dt_iso if phase != "open" else "",
                            "start_time": dt_tm,
                            "detail": desc,
                            "url": ev_url,
                            "moodle_uid": uid,
                            "kind": normalizar_tipo_agenda(clean_title),
                            "attachments": [],
                        })
        except Exception as exc:
            if not (username and password):
                if callable(log_fn):
                    log_fn(f"Aviso sincronizando Moodle iCal: {exc}")
                return False, f"Error descargando iCal ({exc})"

    # 2. Si hay cuenta y contraseña configuradas (o la URL es del Campus Moodle), autenticar para traer tareas, enunciados, adjuntos y avisos
    base_url = _extract_base_moodle_url(raw_url)
    if base_url and username and password:
        try:
            rest_res = _fetch_via_moodle_rest_api(base_url, username, password, download_attachments=True)
        except Exception as exc:  # p. ej. una función WS deshabilitada tras obtener el token
            rest_res = {"ok": False, "auth_failed": False, "error": f"API de Moodle: {exc}", "tasks": [], "notices": []}
        if rest_res["auth_failed"]:
            if callable(log_fn):
                log_fn(f"Error Moodle: {rest_res['error']}")
            return False, rest_res["error"]

        if rest_res["ok"]:
            raw_tasks.extend(rest_res["tasks"])
            raw_notices.extend(rest_res["notices"])
            used_method = rest_res["method"]
        else:
            try:
                web_res = _fetch_via_moodle_web_session(base_url, username, password)
            except Exception as exc:
                web_res = {"ok": False, "auth_failed": False, "error": f"Sesión web de Moodle: {exc}", "tasks": [], "notices": []}
            if web_res["auth_failed"]:
                if callable(log_fn):
                    log_fn(f"Error Moodle: {web_res['error']}")
                return False, web_res["error"]
            if web_res["ok"]:
                raw_tasks.extend(web_res["tasks"])
                raw_notices.extend(web_res["notices"])
                used_method = web_res["method"]
            elif not used_method:
                err = web_res["error"] or rest_res["error"]
                if callable(log_fn):
                    log_fn(f"Aviso Moodle: {err}")
                return False, err

    # 3. Si pusieron URL del campus (no iCal) pero falta usuario o contraseña
    if not used_method and not raw_tasks:
        # Probar por si la URL que pegaron sin "ical" en el nombre resulta ser igualmente un .ics
        try:
            with urlopen(Request(raw_url, headers={"User-Agent": "Mozilla/5.0"}), timeout=8) as resp:
                body_probe = resp.read().decode("utf-8", errors="replace")
            if "BEGIN:VCALENDAR" in body_probe:
                used_method = "iCal"
                for ev in _unfold_ical(body_probe):
                    raw_sum = ev.get("SUMMARY", "Actividad Moodle")
                    clean_title, phase = _limpiar_titulo_moodle(raw_sum)
                    subj = normalizar_asignatura(ev.get("CATEGORIES", "") or raw_sum)
                    dt_iso, dt_tm = _ical_dt_to_iso_and_time(ev.get("DTSTART", ""))
                    raw_tasks.append({
                        "title": clean_title,
                        "subject": subj,
                        "open_date": dt_iso if phase == "open" else "",
                        "due_date": dt_iso if phase != "open" else "",
                        "start_time": dt_tm,
                        "detail": ev.get("DESCRIPTION", ""),
                        "url": ev.get("URL", ""),
                        "moodle_uid": ev.get("UID", ""),
                        "kind": normalizar_tipo_agenda(clean_title),
                        "attachments": [],
                    })
            else:
                if not username or not password:
                    return (
                        False,
                        "Indica también tu usuario y contraseña de Moodle (o pega el enlace de exportación iCal).",
                    )
                return False, "No se encontraron eventos en la URL de Moodle indicada."
        except Exception as exc:
            return False, f"No se pudo conectar con Moodle: {exc}"

    added, updated = _merge_moodle_tasks_into_agenda(raw_tasks)
    saved_notices = save_moodle_notices(raw_notices) if raw_notices else load_moodle_notices()
    summary = f"Moodle ({used_method}): +{added} tareas nuevas, {updated} actualizadas, {len(saved_notices)} avisos"
    if callable(log_fn):
        log_fn(summary)
    return True, summary


try:
    reload_subjects()
except Exception:  # una configuración corrupta no debe impedir arrancar
    pass
