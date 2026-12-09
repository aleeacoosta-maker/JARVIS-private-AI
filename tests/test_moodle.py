"""Moodle contra un servidor Moodle falso local: cada tipo de error debe dar un mensaje claro
y apuntar al campo correcto; una cuenta correcta se guarda, sincroniza y se puede leer por voz."""
import datetime
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import sandbox  # noqa: F401  (debe ir primero)
import agenda_bridge as agb
import jarvis

STATE = {"ws": True, "sso": False}
DUE = int(time.time()) + 2 * 86400

LOGIN_PAGE = """<html><head><script>M.cfg = {"wwwroot":"x"};</script></head><body class="moodle">
<form action="/login/index.php" method="post"><input type="hidden" name="logintoken" value="tok123">
<input name="username"><input type="password" name="password"></form></body></html>"""
SSO_PAGE = '<html><body class="moodle"><a href="/auth/oauth2/login.php">Entrar con Microsoft</a></body></html>'


class FakeMoodle(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, ctype="text/html", code=200, location=None):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if location:
            self.send_header("Location", location)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/login/index.php":
            return self._send(SSO_PAGE if STATE["sso"] else LOGIN_PAGE)
        if path == "/my/":
            return self._send("<html><body class='moodle'>Área personal</body></html>")
        if path == "/calendar/view.php":
            return self._send("<html><body class='moodle'>Sin eventos</body></html>")
        if path in ("/web/", "/web/login/index.php"):
            return self._send("<html><body>Bienvenido a mi blog</body></html>")
        if path.endswith(".ics"):
            return self._send("BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:Entrega práctica 3\nDTSTART:20991231T235900Z\nUID:1\nEND:VEVENT\nEND:VCALENDAR", "text/calendar")
        return self._send("no", code=404)

    def do_POST(self):
        path = urlparse(self.path).path
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()).items()}
        if path == "/login/token.php":
            if not STATE["ws"]:
                return self._send(json.dumps({"error": "Web services disabled", "errorcode": "enablewsdescription"}), "application/json")
            if form.get("username") == "alumno" and form.get("password") == "Correcta1":
                return self._send(json.dumps({"token": "T0KEN"}), "application/json")
            return self._send(json.dumps({"error": "Datos erróneos", "errorcode": "invalidlogin"}), "application/json")
        if path == "/login/index.php":
            if form.get("username") == "alumno" and form.get("password") == "Correcta1":
                return self._send("", code=303, location="/my/")
            return self._send(LOGIN_PAGE.replace("<form", '<div id="loginerrormessage">Datos erróneos</div><form'))
        if path == "/webservice/rest/server.php":
            fn = form.get("wsfunction")
            data = {
                "core_webservice_get_site_info": {"userid": 7},
                "core_enrol_get_users_courses": [{"id": 3, "shortname": "MAT"}],
                "mod_assign_get_assignments": {"courses": [{"id": 3, "shortname": "MAT", "assignments": [
                    {"id": 11, "cmid": 99, "name": "Ejercicios tema 3", "duedate": DUE, "intro": "<p>Resuelve los ejercicios 1 a 10.</p>"}]}]},
                "core_calendar_get_action_events_by_timesort": {"events": []},
                "mod_forum_get_forums_by_courses": [{"id": 5, "course": 3, "type": "news", "name": "Avisos"}],
                "mod_forum_get_forum_discussions": {"discussions": [
                    {"id": 1, "discussion": 1, "subject": "Cambio de aula", "message": "<p>El examen será en el aula 2.</p>",
                     "userfullname": "Profe", "timemodified": int(time.time())}]},
            }.get(fn, {"exception": "x", "message": "función no disponible"})
            return self._send(json.dumps(data), "application/json")
        return self._send("no", code=404)


srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeMoodle)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}"
api = jarvis.HudApi()


def check(name, res, ok, field=None, contains=None):
    good = res["ok"] == ok and (field is None or res.get("field") == field) and (contains is None or contains.lower() in res["message"].lower())
    print(("OK   " if good else "FALLO"), name, "->", res.get("field") or "-", "|", res["message"])
    assert good, res


def test_errores_claros():
    check("URL vacía", api.test_moodle_account("", "alumno", "x"), False, "url")
    check("URL con espacios", api.test_moodle_account("campus de mi cole", "alumno", "x"), False, "url")
    check("Servidor inexistente", api.test_moodle_account("https://campus.no-existe-jarvis.invalid", "a", "b"), False, "url", "no se encuentra")
    check("Conexión rechazada", api.test_moodle_account("http://127.0.0.1:9", "a", "b"), False, "url", "rechaza")
    check("No es un Moodle", api.test_moodle_account(BASE + "/web/", "a", "b"), False, "url", "no parece un moodle")
    check("Usuario vacío", api.test_moodle_account(BASE, "", "x"), False, "user")
    check("Contraseña vacía", api.test_moodle_account(BASE, "alumno", ""), False, "password")
    check("Contraseña incorrecta", api.test_moodle_account(BASE, "alumno", "mala"), False, "password", "incorrectos")


def test_guardar_sincronizar_y_leer():
    r = api.save_moodle_account(BASE + "/login/index.php", "alumno", "Correcta1")
    check("Cuenta correcta", r, True)
    assert r["sync_ok"], r["sync_message"]
    titles = [t["title"] for t in r["overview"]["tasks"]]
    assert "Ejercicios tema 3" in titles, titles
    assert r["overview"]["tasks"][0]["days_left"] in (1, 2), r["overview"]["tasks"][0]
    assert any(n["title"] == "Cambio de aula" for n in r["overview"]["notices"])
    cfg_text = agb.CONFIG_FILE.read_text()
    assert "Correcta1" not in cfg_text, "la contraseña no debe estar en config_jarvis.json"
    assert "Correcta1" not in json.dumps(jarvis.get_accounts_config()), "la contraseña no debe enviarse a la interfaz"
    assert agb.get_moodle_credentials()["url"] == BASE
    resumen = jarvis.moodle_spoken_summary()
    print("     Voz:", resumen)
    assert "Ejercicios tema 3" in resumen and "aviso" in resumen.lower() and "1 tarea pendiente" in resumen
    assert "Ejercicios tema 3" in jarvis.execute_command_sync("resúmeme moodle", speak_out=False)


def test_contrasena_vacia_conserva_la_guardada():
    r = api.save_moodle_account(BASE, "alumno", "")
    check("Guardar sin reescribir la contraseña", r, True)
    assert agb.get_secret("moodle_password") == "Correcta1"


def test_servicio_movil_desactivado_usa_login_web():
    STATE["ws"] = False
    try:
        check("API móvil desactivada + contraseña buena", api.test_moodle_account(BASE, "alumno", "Correcta1"), True, contains="web")
        check("API móvil desactivada + contraseña mala", api.test_moodle_account(BASE, "alumno", "nop"), False, "password")
        STATE["sso"] = True
        check("Moodle con Microsoft/Google (SSO)", api.test_moodle_account(BASE, "alumno", "Correcta1"), False, "server", "ical")
    finally:
        STATE.update(ws=True, sso=False)


def test_enlace_ical():
    check("Enlace iCal", api.test_moodle_account(BASE + "/calendar/export.ics", "", ""), True, contains="ical")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("Todas las pruebas de Moodle OK")
