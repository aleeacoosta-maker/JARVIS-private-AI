"""Verificación de cuentas de Moodle con mensajes de error claros.

Comprueba, en este orden, y devuelve en qué campo está el problema:
  1. URL      -> formato, servidor que no existe, sin conexión, SSL, no es un Moodle
  2. Usuario  -> vacío
  3. Contraseña -> vacía o rechazada por Moodle
  4. Servidor -> servicio móvil desactivado, mantenimiento, inicio de sesión externo (SSO)

No guarda nada: solo valida. El guardado lo hace jarvis.py si la verificación es correcta.
"""
from __future__ import annotations

import http.cookiejar
import json
import re
import socket
import ssl
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen

import agenda_bridge as agb

UA = {"User-Agent": "Mozilla/5.0 JARVIS-MoodleBridge/3.0"}
TIMEOUT = 10


def _result(ok: bool, field: str, code: str, message: str, **extra: Any) -> dict[str, Any]:
    out = {"ok": ok, "field": field, "code": code, "message": message}
    out.update(extra)
    return out


def classify_network_error(exc: BaseException, host: str) -> tuple[str, str]:
    """Traduce una excepción de red a (código, mensaje en español)."""
    reason = getattr(exc, "reason", exc)
    if isinstance(exc, HTTPError):
        if exc.code == 404:
            return "not_found", f"El servidor {host} responde, pero esa dirección no existe (404). Revisa la URL de Moodle."
        if exc.code in (401, 403):
            return "forbidden", f"El servidor {host} ha bloqueado el acceso ({exc.code})."
        if exc.code >= 500:
            return "server_error", f"El servidor de Moodle tiene un problema interno ({exc.code}). Prueba más tarde."
        return "http_error", f"El servidor respondió con un error HTTP {exc.code}."
    if isinstance(reason, socket.gaierror):
        return "dns", f"No se encuentra el servidor «{host}». Revisa que la URL esté bien escrita y que tengas internet."
    if isinstance(reason, (ssl.SSLCertVerificationError, ssl.SSLError)):
        return "ssl", f"El certificado de seguridad de {host} no es válido o no se puede verificar."
    if isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in str(reason).lower():
        return "timeout", f"El servidor {host} no responde (tiempo de espera agotado)."
    if isinstance(reason, ConnectionRefusedError) or "refused" in str(reason).lower():
        return "refused", f"El servidor {host} rechaza la conexión. ¿Es correcto el puerto o la dirección?"
    return "network", f"No se pudo conectar con {host}: {reason}"


def normalize_url(raw: str) -> tuple[str, str]:
    """Devuelve (url_limpia, error). Admite el campus o un enlace iCal."""
    url = (raw or "").strip()
    if not url:
        return "", "Escribe la dirección de tu Moodle (por ejemplo https://campus.tucentro.es)."
    if " " in url:
        return "", "La URL no puede contener espacios."
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    parsed = urlparse(url)
    host = parsed.hostname or ""
    if not host or "." not in host and host != "localhost":
        return "", "La URL no es válida. Ejemplo: https://campus.tucentro.es"
    return url, ""


def _probe(url: str) -> tuple[int, str, str]:
    """GET simple. Devuelve (status, url_final, html)."""
    with urlopen(Request(url, headers=UA), timeout=TIMEOUT) as resp:
        body = resp.read(400_000).decode("utf-8", errors="replace")
        return resp.status, resp.geturl(), body


_TOKEN_ERRORS = {
    "invalidlogin": ("password", "Usuario o contraseña de Moodle incorrectos."),
    "usernotfullysetup": ("user", "Tu perfil de Moodle está incompleto: entra una vez en la web y complétalo."),
    "forcepasswordchangenotice": ("password", "Moodle te obliga a cambiar la contraseña: hazlo en la web y vuelve a intentarlo."),
    "restoredaccountresetpassword": ("password", "Tu cuenta fue restaurada: restablece la contraseña desde la web de Moodle."),
    "sitemaintenance": ("server", "Moodle está en mantenimiento ahora mismo. Prueba más tarde."),
    "suspended": ("user", "Tu cuenta de Moodle está suspendida."),
}


def _token_login(base: str, user: str, password: str) -> dict[str, Any]:
    last = ""
    for service in ("moodle_mobile_app", "local_mobile"):
        body = urlencode({"username": user, "password": password, "service": service}).encode()
        req = Request(f"{base}/login/token.php", data=body,
                      headers={**UA, "Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urlopen(req, timeout=TIMEOUT) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
        except (HTTPError, URLError, OSError, ValueError) as exc:
            last = str(exc)
            continue
        if data.get("token"):
            return {"ok": True, "token": data["token"]}
        code = str(data.get("errorcode") or "").lower()
        err = str(data.get("error") or "")
        if code in _TOKEN_ERRORS or "invalidlogin" in err.lower():
            field, msg = _TOKEN_ERRORS.get(code, _TOKEN_ERRORS["invalidlogin"])
            return {"ok": False, "auth": True, "field": field, "code": code or "invalidlogin", "message": msg}
        last = code or err
    return {"ok": False, "auth": False, "code": "ws_disabled", "message": last}


def _web_login(base: str, user: str, password: str) -> dict[str, Any]:
    opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
    with opener.open(Request(f"{base}/login/index.php", headers=UA), timeout=TIMEOUT) as r0:
        page = r0.read().decode("utf-8", errors="replace")
    if 'name="password"' not in page and "name='password'" not in page:
        return {"ok": False, "sso": True}
    m = re.search(r'name=["\']logintoken["\']\s+value=["\']([^"\']+)["\']', page)
    form = {"username": user, "password": password}
    if m:
        form["logintoken"] = m.group(1)
    req = Request(f"{base}/login/index.php", data=urlencode(form).encode(),
                  headers={**UA, "Content-Type": "application/x-www-form-urlencoded"})
    with opener.open(req, timeout=TIMEOUT) as r1:
        final, html = r1.geturl(), r1.read().decode("utf-8", errors="replace")
    if "/login/index.php" in final or "loginerrormessage" in html or "loginerrors" in html:
        return {"ok": False, "auth": True}
    return {"ok": True}


def verify_account(url: str, user: str, password: str) -> dict[str, Any]:
    """Valida la cuenta sin guardar nada. Ver docstring del módulo."""
    clean, err = normalize_url(url)
    if err:
        return _result(False, "url", "url_invalid", err)
    host = urlparse(clean).hostname or clean

    # Enlace iCal: no hace falta usuario ni contraseña.
    if agb._looks_like_ical_url(clean):
        try:
            _status, _final, body = _probe(clean)
        except Exception as exc:
            code, msg = classify_network_error(exc, host)
            return _result(False, "url", code, msg)
        if "BEGIN:VCALENDAR" not in body:
            return _result(False, "url", "ical_invalid",
                           "Ese enlace no devuelve un calendario iCal. Cópialo de Calendario › Exportar calendario.")
        n = body.count("BEGIN:VEVENT")
        return _result(True, "", "ok", f"Calendario iCal válido ({n} eventos).", url=clean, method="iCal")

    base = agb._extract_base_moodle_url(clean)
    try:
        _status, final_url, page = _probe(f"{base}/login/index.php")
    except Exception as exc:
        code, msg = classify_network_error(exc, host)
        return _result(False, "url", code, msg)
    low = page.lower()
    if "moodle" not in low and "logintoken" not in low and "m.cfg" not in low:
        return _result(False, "url", "not_moodle",
                       f"{host} responde, pero no parece un Moodle. Usa la dirección principal del campus.")

    if not (user or "").strip():
        return _result(False, "user", "user_empty", "Escribe tu usuario o correo de Moodle.")
    if not password:
        return _result(False, "password", "password_empty", "Escribe tu contraseña de Moodle.")

    tok = _token_login(base, user.strip(), password)
    if tok.get("ok"):
        return _result(True, "", "ok", "Cuenta verificada con la API oficial de Moodle.", url=base, method="API REST")
    if tok.get("auth"):
        return _result(False, tok["field"], tok["code"], tok["message"])

    # API móvil desactivada: probar la web normal.
    try:
        web = _web_login(base, user.strip(), password)
    except Exception as exc:
        code, msg = classify_network_error(exc, host)
        return _result(False, "server", code, msg)
    if web.get("sso"):
        return _result(False, "server", "sso",
                       "Tu Moodle usa inicio de sesión externo (Microsoft/Google), así que no acepta usuario y "
                       "contraseña directos. Pega el enlace iCal de Calendario › Exportar calendario.")
    if web.get("auth"):
        return _result(False, "password", "invalidlogin", "Usuario o contraseña de Moodle incorrectos.")
    if web.get("ok"):
        return _result(True, "", "ok", "Cuenta verificada (inicio de sesión web; la app móvil está desactivada en tu centro).",
                       url=base, method="Web")
    return _result(False, "server", "unknown", "No se pudo verificar la cuenta de Moodle.")
