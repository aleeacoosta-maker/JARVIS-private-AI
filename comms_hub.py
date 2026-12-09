import asyncio
import datetime
import email as pyemail
import imaplib
import json
import mimetypes
import os
import re
import secrets
import smtplib
import socket
import ssl
import subprocess
import threading
import time
import unicodedata
import webbrowser
from email.header import decode_header
from email.message import EmailMessage, Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import quote

import agenda_bridge as agb

BASE_DIR = Path(__file__).resolve().parent
CONTACTS_FILE = BASE_DIR / "contacts.json"
MOBILE_TOKEN_FILE = BASE_DIR / "mobile_token.txt"

_CONTACTS_LOCK = threading.RLock()
_SERVER_LOCK = threading.Lock()
_mobile_http_server: ThreadingHTTPServer | None = None


def _norm_plain(text: str) -> str:
    s_norm = unicodedata.normalize("NFD", str(text or "").lower())
    return "".join(c for c in s_norm if unicodedata.category(c) != "Mn").strip()


def _decode_hdr(hdr: str) -> str:
    if not hdr:
        return ""
    out: list[str] = []
    try:
        for b, enc in decode_header(hdr):
            if isinstance(b, bytes):
                charset = enc or "utf-8"
                try:
                    out.append(b.decode(charset, errors="replace"))
                except LookupError:
                    out.append(b.decode("utf-8", errors="replace"))
            else:
                out.append(str(b))
    except Exception:
        return str(hdr)
    return "".join(out).strip()


def _extract_email_body(msg: Message) -> str:
    plain_parts: list[str] = []
    html_parts: list[str] = []

    if msg.is_multipart():
        for part in msg.walk():
            disp = str(part.get("Content-Disposition") or "").lower()
            if "attachment" in disp:
                continue
            ctype = part.get_content_type()
            payload = part.get_payload(decode=True)
            if payload is None:
                continue
            charset = part.get_content_charset() or "utf-8"
            try:
                decoded = payload.decode(charset, errors="replace")
            except LookupError:
                decoded = payload.decode("utf-8", errors="replace")
            if ctype == "text/plain" and decoded.strip():
                plain_parts.append(decoded.strip())
            elif ctype == "text/html" and decoded.strip():
                html_parts.append(decoded.strip())
    else:
        payload = msg.get_payload(decode=True)
        if payload is not None:
            charset = msg.get_content_charset() or "utf-8"
            try:
                decoded = payload.decode(charset, errors="replace")
            except LookupError:
                decoded = payload.decode("utf-8", errors="replace")
            if msg.get_content_type() == "text/html":
                html_parts.append(decoded.strip())
            else:
                plain_parts.append(decoded.strip())

    if plain_parts:
        return "\n\n".join(plain_parts)[:8000]
    if html_parts:
        return agb.html_to_plain_text("\n".join(html_parts))[:8000]
    return "(Sin contenido de texto)"


# --------------------------------------------------------------------------- #
# Contactos y Teléfono del usuario
# --------------------------------------------------------------------------- #
def normalize_phone_number(raw_phone: str) -> str:
    cleaned = re.sub(r"[^\d+]", "", (raw_phone or "").strip())
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    return cleaned


def load_contacts() -> list[dict[str, str]]:
    with _CONTACTS_LOCK:
        if not CONTACTS_FILE.exists():
            return []
        try:
            data = json.loads(CONTACTS_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []


def save_contacts(items: list[dict[str, str]]) -> None:
    with _CONTACTS_LOCK:
        agb._atomic_write_json(CONTACTS_FILE, items)


def upsert_contact(
    name: str,
    email_addr: str = "",
    category: str = "General",
    notes: str = "",
    phone: str = "",
) -> tuple[bool, str, list[dict[str, str]]]:
    clean_name = (name or "").strip()
    clean_email = (email_addr or "").strip()
    clean_phone = normalize_phone_number(phone)
    if not clean_name:
        return False, "Indica el nombre del contacto.", load_contacts()
    if clean_email and "@" not in clean_email:
        return False, f"El correo '{clean_email}' no tiene un formato válido.", load_contacts()
    if phone and phone.strip() and len(re.sub(r"\D", "", clean_phone)) < 6:
        return False, f"El teléfono '{phone}' es demasiado corto.", load_contacts()

    with _CONTACTS_LOCK:
        items = load_contacts()
        updated = False
        for c in items:
            if c.get("name", "").lower() == clean_name.lower():
                if clean_email or not c.get("email"):
                    c["email"] = clean_email
                c["category"] = (category or c.get("category") or "General").strip()
                if notes or not c.get("notes"):
                    c["notes"] = (notes or "").strip()
                if clean_phone or not phone:
                    c["phone"] = clean_phone
                updated = True
                break
        if not updated:
            items.append({
                "name": clean_name,
                "email": clean_email,
                "category": (category or "General").strip(),
                "notes": (notes or "").strip(),
                "phone": clean_phone,
            })
        save_contacts(items)
        action_lbl = "actualizado" if updated else "guardado"
        return True, f"Contacto '{clean_name}' {action_lbl} correctamente.", items


def delete_contact(name: str) -> list[dict[str, str]]:
    target = (name or "").strip().lower()
    with _CONTACTS_LOCK:
        items = [c for c in load_contacts() if c.get("name", "").strip().lower() != target]
        save_contacts(items)
        return items


def find_contact(query: str) -> dict[str, str] | None:
    q = _norm_plain(query)
    if not q:
        return None
    contacts = load_contacts()
    for c in contacts:
        if _norm_plain(c.get("name", "")) == q:
            return c
    for c in contacts:
        cname = _norm_plain(c.get("name", ""))
        if cname and (q in cname or cname in q):
            return c
    return None


def get_local_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"


def get_or_create_mobile_token() -> str:
    if MOBILE_TOKEN_FILE.exists():
        try:
            tok = MOBILE_TOKEN_FILE.read_text(encoding="utf-8").strip()
            if len(tok) >= 24:
                return tok
        except OSError:
            pass
    tok = secrets.token_urlsafe(24)
    try:
        MOBILE_TOKEN_FILE.write_text(tok, encoding="utf-8")
    except OSError:
        pass
    return tok


def regenerate_mobile_token() -> str:
    tok = secrets.token_urlsafe(24)
    try:
        MOBILE_TOKEN_FILE.write_text(tok, encoding="utf-8")
    except OSError:
        pass
    return tok


def get_phone_settings() -> dict[str, Any]:
    cfg = agb.read_config()
    ph = cfg.get("phone") if isinstance(cfg.get("phone"), dict) else {}
    default_port = int(os.environ.get("JARVIS_MOBILE_BRIDGE_PORT", "8765") or 8765)
    port = int(ph.get("mobile_port") or default_port)
    user_phone = str(ph.get("user_phone") or os.environ.get("JARVIS_USER_PHONE", "")).strip()
    user_alias = str(ph.get("user_alias") or "Propietario").strip()
    local_ip = get_local_lan_ip()
    token = get_or_create_mobile_token()
    return {
        "user_phone": user_phone,
        "user_alias": user_alias,
        "mobile_port": port,
        "local_ip": local_ip,
        "token": token,
        "bridge_url": f"http://{local_ip}:{port}",
        "server_running": _mobile_http_server is not None,
    }


def save_phone_settings(user_phone: str, user_alias: str = "Propietario", mobile_port: int = 8765) -> tuple[bool, str, dict[str, Any]]:
    clean_phone = normalize_phone_number(user_phone)
    if user_phone and user_phone.strip() and len(re.sub(r"\D", "", clean_phone)) < 6:
        return False, "El número de teléfono indicado no es válido.", get_phone_settings()
    try:
        port_num = max(1024, min(65535, int(mobile_port or 8765)))
    except (TypeError, ValueError):
        port_num = 8765

    agb.update_config({
        "phone": {
            "user_phone": clean_phone,
            "user_alias": (user_alias or "Propietario").strip(),
            "mobile_port": port_num,
        }
    })
    return True, "Configuración de teléfono guardada correctamente.", get_phone_settings()


# --------------------------------------------------------------------------- #
# Lectura IMAP, envío SMTP y pruebas de conexión de correo
# --------------------------------------------------------------------------- #
MAIL_PRESETS: dict[str, dict[str, Any]] = {
    "gmail": {
        "label": "Gmail", "imap_host": "imap.gmail.com", "imap_port": 993,
        "smtp_host": "smtp.gmail.com", "smtp_port": 465,
        "note": "Gmail exige una contraseña de aplicación: Cuenta de Google › Seguridad › Verificación en dos pasos › Contraseñas de aplicaciones.",
    },
    "icloud": {
        "label": "iCloud", "imap_host": "imap.mail.me.com", "imap_port": 993,
        "smtp_host": "smtp.mail.me.com", "smtp_port": 587,
        "note": "iCloud exige una contraseña específica de app: account.apple.com › Inicio de sesión y seguridad › Contraseñas específicas de app.",
    },
    "yahoo": {
        "label": "Yahoo", "imap_host": "imap.mail.yahoo.com", "imap_port": 993,
        "smtp_host": "smtp.mail.yahoo.com", "smtp_port": 465,
        "note": "Yahoo exige una contraseña de aplicación (Seguridad de la cuenta › Generar contraseña de app).",
    },
    "outlook": {
        "label": "Outlook / Hotmail / Microsoft 365", "imap_host": "outlook.office365.com", "imap_port": 993,
        "smtp_host": "smtp.office365.com", "smtp_port": 587,
        "note": "Microsoft ha desactivado el acceso con contraseña normal en muchas cuentas. Si falla, en Windows usa el modo «Outlook de escritorio».",
    },
    "custom": {"label": "Otro servidor (IMAP/SMTP)", "imap_host": "", "imap_port": 993, "smtp_host": "", "smtp_port": 465, "note": ""},
}


def _resolve_mail_sender_and_pass(mail_cfg: dict[str, Any]) -> tuple[str, str]:
    sender = str(mail_cfg.get("email") or mail_cfg.get("outlook_address") or os.environ.get("JARVIS_MAIL_ADDRESS", "")).strip()
    pwd = agb.get_secret("mail_password", "")
    if not pwd:
        # Compatibilidad: cuentas de centro donde correo y Moodle comparten usuario y contraseña.
        moodle_user = agb.get_moodle_credentials().get("username", "")
        if sender and moodle_user and sender.lower() == str(moodle_user).lower():
            pwd = agb.get_secret("moodle_password", "")
    return sender, pwd


def classify_mail_error(exc: BaseException, host: str, port: int, proto: str) -> tuple[str, str, str]:
    """(campo, código, mensaje) para un fallo de IMAP/SMTP."""
    text = str(exc)
    low = text.lower()
    if isinstance(exc, (imaplib.IMAP4.error, smtplib.SMTPAuthenticationError)) or "authenticat" in low or "invalid credentials" in low or "login" in low and "fail" in low:
        return ("password", "auth",
                f"El servidor {proto} ha rechazado el correo o la contraseña. Si usas Gmail, iCloud, Yahoo o Outlook "
                "necesitas una contraseña de aplicación, no la normal.")
    if isinstance(exc, socket.gaierror):
        return "host", "dns", f"No se encuentra el servidor {proto} «{host}». Revisa el nombre del servidor."
    if isinstance(exc, (ssl.SSLError, ssl.SSLCertVerificationError)):
        return "port", "ssl", f"Error de seguridad SSL con {host}:{port}. Comprueba el puerto (IMAP 993, SMTP 465 o 587)."
    if isinstance(exc, (socket.timeout, TimeoutError)) or "timed out" in low:
        return "host", "timeout", f"{host}:{port} no responde. Revisa el puerto o tu conexión a internet."
    if isinstance(exc, ConnectionRefusedError) or "refused" in low:
        return "port", "refused", f"{host} rechaza la conexión en el puerto {port}."
    return "host", "network", f"No se pudo conectar con {proto} {host}:{port} ({text})."


def test_mail_account(mail_cfg: dict[str, Any], check_smtp: bool = True, password: str | None = None) -> dict[str, Any]:
    """Prueba el inicio de sesión IMAP (y SMTP) sin leer ni enviar nada.
    `password` permite probar una contraseña aún no guardada."""
    sender, pwd = _resolve_mail_sender_and_pass(mail_cfg)
    if password:
        pwd = password
    if not sender or "@" not in sender:
        return {"ok": False, "field": "email", "code": "email_invalid", "message": "Escribe una dirección de correo válida."}
    if not pwd:
        return {"ok": False, "field": "password", "code": "password_empty", "message": "Escribe la contraseña (o contraseña de aplicación) del correo."}
    ihost = str(mail_cfg.get("imap_host") or "").strip()
    iport = int(mail_cfg.get("imap_port") or 993)
    if not ihost:
        return {"ok": False, "field": "host", "code": "host_empty", "message": "Falta el servidor IMAP (elige tu proveedor o escríbelo)."}
    imap = None
    try:
        imap = _open_imap_connection(ihost, iport)
        imap.login(sender, pwd)
        _, data = imap.select("INBOX", readonly=True)
        total = int((data or [b"0"])[0] or 0)
    except Exception as exc:
        field, code, msg = classify_mail_error(exc, ihost, iport, "IMAP")
        return {"ok": False, "field": field, "code": code, "message": msg}
    finally:
        if imap is not None:
            try:
                imap.logout()
            except Exception:
                pass
    if check_smtp:
        shost = str(mail_cfg.get("smtp_host") or "").strip()
        sport = int(mail_cfg.get("smtp_port") or 465)
        if shost:
            try:
                if sport == 465:
                    server = smtplib.SMTP_SSL(shost, sport, timeout=12)
                else:
                    server = smtplib.SMTP(shost, sport, timeout=12)
                    server.ehlo()
                    server.starttls()
                    server.ehlo()
                server.login(sender, pwd)
                server.quit()
            except Exception as exc:
                field, code, msg = classify_mail_error(exc, shost, sport, "SMTP")
                return {"ok": False, "field": "smtp_" + field if field in ("host", "port") else field, "code": code,
                        "message": "Lectura OK, pero el envío falla: " + msg}
    return {"ok": True, "field": "", "code": "ok", "message": f"Correo conectado: {total} mensajes en la bandeja de entrada."}


def _open_imap_connection(host: str, port: int) -> imaplib.IMAP4:
    if int(port) == 143:
        conn = imaplib.IMAP4(host, int(port), timeout=12)
        conn.starttls()
        return conn
    return imaplib.IMAP4_SSL(host, int(port), timeout=12)


def list_recent_imap_mails(mail_cfg: dict[str, Any], limit: int = 20) -> dict[str, Any]:
    sender, pwd = _resolve_mail_sender_and_pass(mail_cfg)
    host = str(mail_cfg.get("imap_host") or "").strip()
    port = int(mail_cfg.get("imap_port") or 993)

    if not sender or not pwd or not host:
        return {
            "ok": False,
            "error": "Configura tu cuenta en la pestaña Correo y Teléfono › Cuenta de correo.",
            "messages": [],
            "source": "imap",
        }

    imap = None
    try:
        imap = _open_imap_connection(host, port)
        imap.login(sender, pwd)
        imap.select("INBOX", readonly=True)
        _, data = imap.uid("search", None, "ALL")
        uids = (data[0] or b"").split()
        recent_uids = list(reversed(uids[-limit:]))
        messages: list[dict[str, str]] = []
        for u in recent_uids:
            _, msg_data = imap.uid("fetch", u, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            if msg_data and isinstance(msg_data[0], tuple):
                parsed = pyemail.message_from_bytes(msg_data[0][1])
                messages.append({
                    "id": "imap:" + u.decode("ascii", errors="ignore"),
                    "from": _decode_hdr(parsed.get("From", "")) or "Desconocido",
                    "subject": _decode_hdr(parsed.get("Subject", "")) or "(Sin asunto)",
                    "date": _decode_hdr(parsed.get("Date", "")),
                    "source": "imap",
                })
        return {"ok": True, "error": "", "messages": messages, "source": "imap"}
    except Exception as exc:
        _f, _c, msg = classify_mail_error(exc, host, port, "IMAP")
        return {"ok": False, "error": msg, "messages": [], "source": "imap"}
    finally:
        if imap is not None:
            try:
                imap.logout()
            except Exception:
                pass


def read_imap_message(mail_cfg: dict[str, Any], msg_id: str) -> dict[str, Any]:
    raw_uid = msg_id[5:] if str(msg_id).startswith("imap:") else str(msg_id)
    sender, pwd = _resolve_mail_sender_and_pass(mail_cfg)
    host = str(mail_cfg.get("imap_host") or "").strip()
    port = int(mail_cfg.get("imap_port") or 993)

    if not sender or not pwd or not raw_uid:
        return {
            "ok": False,
            "id": msg_id,
            "from": "",
            "subject": "Credenciales incompletas",
            "date": "",
            "body": "Faltan credenciales IMAP para abrir este mensaje.",
        }

    imap = None
    try:
        imap = _open_imap_connection(host, port)
        imap.login(sender, pwd)
        imap.select("INBOX", readonly=True)
        _, msg_data = imap.uid("fetch", raw_uid.encode("ascii"), "(BODY.PEEK[])")
        if not msg_data or not isinstance(msg_data[0], tuple):
            return {
                "ok": False,
                "id": msg_id,
                "from": "",
                "subject": "Mensaje no encontrado",
                "date": "",
                "body": "El mensaje ya no está disponible en el servidor IMAP.",
            }
        parsed = pyemail.message_from_bytes(msg_data[0][1])
        return {
            "ok": True,
            "id": "imap:" + raw_uid,
            "from": _decode_hdr(parsed.get("From", "")),
            "subject": _decode_hdr(parsed.get("Subject", "(Sin asunto)")),
            "date": _decode_hdr(parsed.get("Date", "")),
            "body": _extract_email_body(parsed),
        }
    except Exception as exc:
        return {
            "ok": False,
            "id": msg_id,
            "from": "",
            "subject": "Error leyendo mensaje IMAP",
            "date": "",
            "body": str(exc),
        }
    finally:
        if imap is not None:
            try:
                imap.logout()
            except Exception:
                pass


def send_smtp_confirmed(
    mail_cfg: dict[str, Any],
    to_list: list[str],
    subject: str,
    body: str,
    attachments: list[str] | None = None,
) -> tuple[bool, str]:
    sender, pwd = _resolve_mail_sender_and_pass(mail_cfg)
    if not sender or not pwd:
        return False, "Faltan credenciales de correo (usuario o contraseña SMTP)."
    recipients = [r.strip() for r in (to_list or []) if "@" in str(r)]
    if not recipients:
        return False, "No hay ningún destinatario con correo válido."

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = (subject or "(Sin asunto)").strip()
    msg.set_content(body or "")

    for fpath in (attachments or []):
        p = Path(fpath)
        if not p.is_file():
            return False, f"El archivo adjunto no existe: {fpath}"
        mime_type, _ = mimetypes.guess_type(str(p))
        maintype, subtype = (mime_type or "application/octet-stream").split("/", 1)
        msg.add_attachment(p.read_bytes(), maintype=maintype, subtype=subtype, filename=p.name)

    host = str(mail_cfg.get("smtp_host") or "").strip()
    port = int(mail_cfg.get("smtp_port") or 465)
    if not host:
        return False, "Falta el servidor SMTP: configúralo en Correo y Teléfono › Cuenta de correo."

    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=12) as server:
                server.login(sender, pwd)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=12) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()
                server.login(sender, pwd)
                server.send_message(msg)
        return True, f"Correo enviado correctamente por SMTP a {', '.join(recipients)}."
    except Exception as e:
        _f, _c, msg = classify_mail_error(e, host, port, "SMTP")
        return False, msg


def detect_academic_proposal_in_mail(subject: str, body: str) -> dict[str, str] | None:
    """Detecta posibles entregas/exámenes en un correo validando que la fecha exista en el calendario."""
    full = f"{subject}\n{body}"
    low = full.lower()
    if not re.search(r"\b(?:examen|entrega|practica|práctica|tarea|plazo|convocatoria|parcial)\b", low):
        return None
    date_m = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](20\d{2}))?\b", full)
    if not date_m:
        return None
    day = int(date_m.group(1))
    month = int(date_m.group(2))
    year = int(date_m.group(3) or time.localtime().tm_year)
    try:
        valid_date = datetime.date(year, month, day)
        iso = valid_date.isoformat()
    except ValueError:
        return None
    kind = "examen" if ("examen" in low or "parcial" in low) else "entrega"
    return {
        "title": (subject or "Actividad por correo").strip()[:90],
        "date": iso,
        "kind": kind,
    }


# --------------------------------------------------------------------------- #
# Monitor de correo IMAP en segundo plano
# --------------------------------------------------------------------------- #
class MailWatcher:
    def __init__(self, get_cfg_fn, on_new_mail_cb, shutdown_event: threading.Event):
        self.get_cfg_fn = get_cfg_fn
        self.on_new_mail_cb = on_new_mail_cb
        self.shutdown_event = shutdown_event
        self.seen_uids: set[bytes] = set()
        self._initialized = False
        self._last_account = ""

    def start(self) -> None:
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        while not self.shutdown_event.is_set():
            imap = None
            try:
                cfg = self.get_cfg_fn()
                mode = str(cfg.get("mail_mode") or "auto").lower()
                sender, pwd = _resolve_mail_sender_and_pass(cfg)
                if mode != "outlook" and sender and pwd and cfg.get("imap_host"):
                    if sender != self._last_account:
                        self.seen_uids.clear()
                        self._initialized = False
                        self._last_account = sender
                    imap = _open_imap_connection(str(cfg.get("imap_host") or ""), int(cfg.get("imap_port") or 993))
                    imap.login(sender, pwd)
                    imap.select("INBOX", readonly=True)
                    _, data = imap.uid("search", None, "ALL")
                    uids = (data[0] or b"").split()
                    if not self._initialized:
                        self.seen_uids.update(uids)
                        self._initialized = True
                    else:
                        new_uids = [u for u in uids if u not in self.seen_uids]
                        for u in new_uids[-5:]:
                            self.seen_uids.add(u)
                            _, msg_data = imap.uid("fetch", u, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
                            if msg_data and isinstance(msg_data[0], tuple):
                                parsed = pyemail.message_from_bytes(msg_data[0][1])
                                self.on_new_mail_cb({
                                    "id": "imap:" + u.decode("ascii", errors="ignore"),
                                    "from": _decode_hdr(parsed.get("From", "")),
                                    "subject": _decode_hdr(parsed.get("Subject", "(Sin asunto)")),
                                    "date": _decode_hdr(parsed.get("Date", "")),
                                })
            except Exception:
                pass
            finally:
                if imap is not None:
                    try:
                        imap.logout()
                    except Exception:
                        pass

            if self.shutdown_event.wait(45):
                return


# --------------------------------------------------------------------------- #
# WhatsApp y Discord seguros
# --------------------------------------------------------------------------- #
def prepare_whatsapp_message(phone_or_name: str, text: str) -> dict[str, Any]:
    """Busca el teléfono en contactos y abre el esquema oficial whatsapp:// o wa.me con prefijo internacional."""
    target = (phone_or_name or "").strip()
    if not target:
        return {"ok": False, "error": "Indica un contacto o número de teléfono."}

    phone = normalize_phone_number(target)
    digits_only = re.sub(r"\D", "", phone)
    if len(digits_only) < 7:
        matched = find_contact(target)
        if matched and matched.get("phone"):
            phone = normalize_phone_number(matched["phone"])
            digits_only = re.sub(r"\D", "", phone)
            target = matched["name"]

    if len(digits_only) < 7:
        return {"ok": False, "error": f"No tengo el teléfono de '{phone_or_name}' guardado en contactos."}

    clean_phone = digits_only
    if len(clean_phone) == 9 and clean_phone[0] in ("6", "7", "8", "9"):
        clean_phone = "34" + clean_phone

    uri = f"whatsapp://send?phone={clean_phone}&text={quote(text or '')}"
    if os.name == "nt" and hasattr(os, "startfile"):
        try:
            os.startfile(uri)
            return {"ok": True, "message": f"Borrador abierto en WhatsApp para {target} (+{clean_phone})."}
        except Exception:
            pass
    elif os.path.isdir("/Applications/WhatsApp.app"):
        try:
            subprocess.Popen(["open", uri])
            return {"ok": True, "message": f"Borrador abierto en WhatsApp para Mac hacia {target} (+{clean_phone})."}
        except OSError:
            pass
    webbrowser.open(f"https://wa.me/{clean_phone}?text={quote(text or '')}")
    return {"ok": True, "message": f"Borrador abierto en WhatsApp Web para {target} (+{clean_phone})."}


def open_discord_app() -> str:
    local_app = os.path.expandvars(r"%LocalAppData%\Discord\Update.exe")
    if os.path.isfile(local_app):
        try:
            subprocess.Popen([local_app, "--processStart", "Discord.exe"])
            return "Abriendo Discord."
        except OSError:
            pass
    if os.path.isdir("/Applications/Discord.app"):
        try:
            subprocess.Popen(["open", "-a", "Discord"])
            return "Abriendo Discord en macOS."
        except OSError:
            pass
    webbrowser.open("https://discord.com/app")
    return "Abriendo Discord Web."


def poll_windows_social_notifications(seen_ids: set[str]) -> list[dict[str, str]]:
    """Lee notificaciones del Centro de Actividades de Windows (WhatsApp / Discord) si WinRT está disponible."""
    if os.name != "nt":
        return []
    found: list[dict[str, str]] = []
    try:
        from winsdk.windows.ui.notifications import NotificationKinds
        from winsdk.windows.ui.notifications.management import UserNotificationListener

        async def _read():
            listener = UserNotificationListener.get_current()
            notifs = await listener.get_notifications_async(NotificationKinds.TOAST)
            out = []
            for n in notifs:
                nid = str(n.id)
                if nid in seen_ids:
                    continue
                app_name = ""
                try:
                    app_name = n.app_info.display_info.display_name or ""
                except Exception:
                    pass
                if any(k in app_name.lower() for k in ("whatsapp", "discord")):
                    seen_ids.add(nid)
                    texts = []
                    try:
                        binding = n.notification.visual.bindings[0]
                        for el in binding.get_text_elements():
                            if el.text:
                                texts.append(el.text)
                    except Exception:
                        pass
                    out.append({
                        "app": app_name,
                        "sender": texts[0] if texts else app_name,
                        "text": " ".join(texts[1:]) if len(texts) > 1 else "",
                    })
            return out

        found = asyncio.run(_read())
    except Exception:
        pass
    return found


# --------------------------------------------------------------------------- #
# Servidor Puente Teléfono Móvil (Web UI + API REST autenticada por Token)
# --------------------------------------------------------------------------- #
_MOBILE_WEB_HTML = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>JARVIS · Control Móvil</title>
<style>
  body { background:#020813; color:#e2e8f0; font-family:system-ui,sans-serif; margin:0; padding:16px; }
  .box { max-width:480px; margin:0 auto; background:#07162c; border:1px solid rgba(34,211,238,0.4); border-radius:12px; padding:16px; }
  h1 { font-size:18px; color:#22d3ee; margin:0 0 12px; letter-spacing:2px; }
  input, button { width:100%; box-sizing:border-box; padding:10px 12px; border-radius:8px; border:1px solid rgba(34,211,238,0.35); background:#020813; color:#fff; margin-bottom:10px; font-size:14px; }
  button { background:#22d3ee; color:#020813; font-weight:700; cursor:pointer; border:none; }
  .ans { background:#020813; border-left:3px solid #22d3ee; padding:10px; border-radius:6px; font-size:13px; white-space:pre-wrap; min-height:38px; }
  .meta { font-size:12px; color:#7dd3fc; margin-bottom:10px; }
</style>
</head>
<body>
<div class="box">
  <h1>J.A.R.V.I.S. TELÉFONO REMOTO</h1>
  <div id="st" class="meta">Introduce tu token móvil para conectar con JARVIS.</div>
  <input id="tok" type="password" placeholder="Token de acceso móvil...">
  <input id="cmd" type="text" placeholder="Orden para JARVIS (ej. qué tengo hoy, lee correos)..." onkeydown="if(event.key==='Enter')send()">
  <button onclick="send()">Enviar Orden a JARVIS</button>
  <button style="background:#0f294a;color:#7dd3fc" onclick="checkStatus()">Actualizar Estado</button>
  <div id="ans" class="ans">Esperando orden...</div>
</div>
<script>
const saved = localStorage.getItem('jarvis_mob_tok') || new URLSearchParams(location.search).get('token') || '';
if (saved) document.getElementById('tok').value = saved;
async function checkStatus() {
  const t = document.getElementById('tok').value.trim();
  localStorage.setItem('jarvis_mob_tok', t);
  const r = await fetch('/api/status', { headers: { 'Authorization': 'Bearer ' + t } });
  const j = await r.json();
  if (!r.ok) { document.getElementById('st').textContent = j.detail || 'Token inválido'; return; }
  document.getElementById('st').textContent = `Estado: ${j.status.toUpperCase()} · Tareas pendientes: ${j.pending_tasks}`;
}
async function send() {
  const t = document.getElementById('tok').value.trim();
  const c = document.getElementById('cmd').value.trim();
  if (!c) return;
  localStorage.setItem('jarvis_mob_tok', t);
  document.getElementById('ans').textContent = 'Procesando en JARVIS...';
  const r = await fetch('/api/command', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + t },
    body: JSON.stringify({ command: c })
  });
  const j = await r.json();
  document.getElementById('ans').textContent = r.ok ? (j.answer || 'Orden ejecutada.') : (j.detail || 'Error de autorización');
  if (r.ok) { document.getElementById('cmd').value = ''; checkStatus(); }
}
if (saved) checkStatus();
</script>
</body>
</html>
"""


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def start_mobile_bridge_server(
    command_fn,
    status_fn,
    port: int | None = None,
    shutdown_event: threading.Event | None = None,
) -> str:
    """Levanta el servidor HTTP local autenticado con Bearer Token y panel móvil para teléfono."""
    global _mobile_http_server
    cfg_phone = get_phone_settings()
    listen_port = int(port or cfg_phone["mobile_port"] or 8765)
    token = get_or_create_mobile_token()

    with _SERVER_LOCK:
        if _mobile_http_server is not None:
            return token

        class _BridgeHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _authorized(self) -> bool:
                current_tok = get_or_create_mobile_token()
                auth_hdr = (self.headers.get("Authorization") or "").strip()
                return bool(auth_hdr and secrets.compare_digest(auth_hdr, f"Bearer {current_tok}"))

            def do_GET(self) -> None:
                path_only = self.path.split("?", 1)[0]
                if path_only in ("/", "/index.html"):
                    raw_html = _MOBILE_WEB_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw_html)))
                    self.end_headers()
                    self.wfile.write(raw_html)
                    return
                if path_only == "/api/status":
                    if not self._authorized():
                        self._send_json(401, {"ok": False, "detail": "Token inválido"})
                        return
                    try:
                        st = status_fn() if callable(status_fn) else {"status": "online"}
                        self._send_json(200, {"ok": True, **st})
                    except Exception as exc:
                        self._send_json(500, {"ok": False, "detail": str(exc)})
                    return
                self._send_json(404, {"ok": False, "detail": "Ruta no encontrada"})

            def do_POST(self) -> None:
                path_only = self.path.split("?", 1)[0]
                if path_only != "/api/command":
                    self._send_json(404, {"ok": False, "detail": "Ruta no encontrada"})
                    return
                if not self._authorized():
                    self._send_json(401, {"ok": False, "detail": "Token inválido"})
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    raw_body = self.rfile.read(min(length, 65536)).decode("utf-8", errors="replace")
                    body = json.loads(raw_body) if raw_body else {}
                    cmd_txt = str(body.get("command") or "").strip()
                except Exception:
                    self._send_json(400, {"ok": False, "detail": "JSON inválido"})
                    return

                if not cmd_txt:
                    self._send_json(400, {"ok": False, "detail": "Comando vacío"})
                    return

                try:
                    ans = command_fn(cmd_txt)
                    self._send_json(200, {"ok": True, "queued": cmd_txt, "answer": str(ans or "Orden procesada.")})
                except Exception as exc:
                    self._send_json(500, {"ok": False, "detail": f"Error ejecutando orden: {exc}"})

        try:
            srv = _ReusableThreadingHTTPServer(("0.0.0.0", listen_port), _BridgeHandler)
            _mobile_http_server = srv
        except OSError:
            return token

        threading.Thread(target=srv.serve_forever, daemon=True).start()

        if shutdown_event is not None:
            def _watch_shutdown() -> None:
                global _mobile_http_server
                shutdown_event.wait()
                with _SERVER_LOCK:
                    if _mobile_http_server is not None:
                        try:
                            _mobile_http_server.shutdown()
                            _mobile_http_server.server_close()
                        except Exception:
                            pass
                        _mobile_http_server = None

            threading.Thread(target=_watch_shutdown, daemon=True).start()

    return token


def stop_mobile_bridge_server() -> None:
    global _mobile_http_server
    with _SERVER_LOCK:
        if _mobile_http_server is not None:
            try:
                _mobile_http_server.shutdown()
                _mobile_http_server.server_close()
            except Exception:
                pass
            _mobile_http_server = None
