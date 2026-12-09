import datetime
import threading
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import Any

try:
    import pythoncom
    import win32com.client
    HAS_OUTLOOK_COM = True
except ImportError:
    pythoncom = None  # type: ignore[assignment]
    win32com = None  # type: ignore[assignment]
    HAS_OUTLOOK_COM = False

OL_FOLDER_INBOX = 6
OL_MAIL_CLASS = 43
OL_MAIL_ITEM = 0


@contextmanager
def _outlook_namespace():
    if not HAS_OUTLOOK_COM:
        raise RuntimeError("Outlook Desktop (COM) no disponible en este entorno. Usa conexión IMAP/SMTP.")
    pythoncom.CoInitialize()
    try:
        outlook = win32com.client.Dispatch("Outlook.Application")
        yield outlook.GetNamespace("MAPI")
    finally:
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def _format_received_time(rec_time: Any) -> str:
    try:
        if hasattr(rec_time, "year"):
            return datetime.datetime(
                rec_time.year,
                rec_time.month,
                rec_time.day,
                rec_time.hour,
                rec_time.minute,
            ).strftime("%d/%m/%Y %H:%M")
    except Exception:
        pass
    return str(rec_time or "")


def list_recent_outlook_mails(limit: int = 20) -> dict[str, Any]:
    """Lee los correos más recientes de la bandeja de entrada de Outlook."""
    if not HAS_OUTLOOK_COM:
        return {
            "ok": False,
            "error": "Outlook Desktop no está disponible. Configura IMAP/SMTP o instala pywin32 en Windows.",
            "messages": [],
            "source": "outlook",
        }

    try:
        with _outlook_namespace() as ns:
            inbox = ns.GetDefaultFolder(OL_FOLDER_INBOX)
            try:
                items = inbox.Items.Restrict("[MessageClass] = 'IPM.Note'")
            except Exception:
                items = inbox.Items
            items.Sort("[ReceivedTime]", True)

            msgs: list[dict[str, str]] = []
            for item in items:
                if getattr(item, "Class", None) != OL_MAIL_CLASS:
                    continue
                sender = str(
                    getattr(item, "SenderName", "")
                    or getattr(item, "SenderEmailAddress", "")
                    or "Desconocido"
                )
                msgs.append({
                    "id": "outlook:" + str(getattr(item, "EntryID", "")),
                    "from": sender,
                    "subject": str(getattr(item, "Subject", "") or "(Sin asunto)"),
                    "date": _format_received_time(getattr(item, "ReceivedTime", "")),
                    "source": "outlook",
                })
                if len(msgs) >= limit:
                    break

            return {"ok": True, "error": "", "messages": msgs, "source": "outlook"}
    except Exception as exc:
        return {"ok": False, "error": f"Error leyendo Outlook: {exc}", "messages": [], "source": "outlook"}


def read_outlook_message(entry_id: str) -> dict[str, Any]:
    """Obtiene el cuerpo completo de un mensaje de Outlook por su EntryID."""
    clean_id = entry_id[8:] if str(entry_id).startswith("outlook:") else str(entry_id)
    if not HAS_OUTLOOK_COM or not clean_id:
        return {
            "ok": False,
            "id": entry_id,
            "from": "",
            "subject": "Outlook no disponible",
            "date": "",
            "body": "Outlook Desktop no está disponible en este sistema.",
        }

    try:
        with _outlook_namespace() as ns:
            item = ns.GetItemFromID(clean_id)
            sender = str(
                getattr(item, "SenderName", "")
                or getattr(item, "SenderEmailAddress", "")
                or ""
            )
            body = str(getattr(item, "Body", "") or "").strip() or "(Sin contenido de texto)"
            return {
                "ok": True,
                "id": "outlook:" + clean_id,
                "from": sender,
                "subject": str(getattr(item, "Subject", "") or "(Sin asunto)"),
                "date": _format_received_time(getattr(item, "ReceivedTime", "")),
                "body": body[:8000],
            }
    except Exception as exc:
        return {
            "ok": False,
            "id": entry_id,
            "from": "",
            "subject": "Error al abrir mensaje",
            "date": "",
            "body": str(exc),
        }


def send_outlook_mail_confirmed(
    to_list: list[str],
    subject: str,
    body: str,
    attachments: list[str] | None = None,
) -> tuple[bool, str]:
    """Envía un correo mediante Outlook tras confirmación explícita del usuario."""
    if not HAS_OUTLOOK_COM:
        return False, "Outlook Desktop no está disponible en este equipo."

    recipients = [str(r).strip() for r in (to_list or []) if str(r).strip()]
    if not recipients:
        return False, "Indica al menos un destinatario."

    resolved_attachments: list[Path] = []
    for fpath in (attachments or []):
        p = Path(fpath)
        if not p.is_file():
            return False, f"El archivo adjunto no existe: {fpath}"
        resolved_attachments.append(p.resolve())

    try:
        with _outlook_namespace() as ns:
            _ = ns.Folders.Count
            mail = ns.Application.CreateItem(OL_MAIL_ITEM)
            mail.To = "; ".join(recipients)
            mail.Subject = (subject or "(Sin asunto)").strip()
            mail.Body = body or ""
            for p in resolved_attachments:
                mail.Attachments.Add(str(p))
            mail.Send()
        return True, f"Correo enviado desde Outlook a {', '.join(recipients)}."
    except Exception as exc:
        return False, f"No se pudo enviar desde Outlook: {exc}"


class OutlookMailWatcher:
    """Comprueba periódicamente si llegan correos nuevos a Outlook y avisa una sola vez."""

    def __init__(
        self,
        on_new_mail_cb: Callable[[dict[str, str]], None],
        shutdown_event: threading.Event,
        poll_seconds: int = 30,
    ) -> None:
        self.on_new_mail_cb = on_new_mail_cb
        self.shutdown_event = shutdown_event
        self.poll_seconds = max(10, int(poll_seconds))
        self.seen_ids: set[str] = set()
        self._initialized = False

    def start(self) -> None:
        if not HAS_OUTLOOK_COM:
            return
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        while not self.shutdown_event.is_set():
            try:
                if HAS_OUTLOOK_COM:
                    res = list_recent_outlook_mails(limit=15)
                    if res.get("ok"):
                        msgs = res.get("messages") or []
                        ids = [m["id"] for m in msgs if m.get("id")]
                        if not self._initialized:
                            self.seen_ids.update(ids)
                            self._initialized = True
                        else:
                            for m in reversed(msgs):
                                mid = m.get("id")
                                if mid and mid not in self.seen_ids:
                                    self.seen_ids.add(mid)
                                    self.on_new_mail_cb(m)
            except Exception:
                pass

            if self.shutdown_event.wait(self.poll_seconds):
                return
