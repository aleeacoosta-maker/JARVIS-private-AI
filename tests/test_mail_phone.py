"""Correo y Teléfono: validación, errores concretos, contraseñas fuera de la configuración y consultas por voz."""
import imaplib
import json
import smtplib

import sandbox  # noqa: F401
import agenda_bridge as agb
import comms_hub as chub
import jarvis

api = jarvis.HudApi()
GOOD = "app-pass-1234"


class FakeIMAP:
    def __init__(self, host, port):
        if "no-existe" in host:
            import socket
            raise socket.gaierror(8, "nodename nor servname provided")
    def login(self, user, pwd):
        if pwd != GOOD:
            raise imaplib.IMAP4.error(b"[AUTHENTICATIONFAILED] Invalid credentials")
    def select(self, box, readonly=True):
        return "OK", [b"42"]
    def uid(self, *a):
        return "OK", [b""]
    def logout(self):
        pass


class FakeSMTP:
    def __init__(self, host, port, timeout=12):
        pass
    def ehlo(self): pass
    def starttls(self): pass
    def login(self, u, p):
        if p != GOOD:
            raise smtplib.SMTPAuthenticationError(535, b"bad")
    def quit(self): pass


chub._open_imap_connection = lambda host, port: FakeIMAP(host, port)
chub.smtplib.SMTP = FakeSMTP
chub.smtplib.SMTP_SSL = FakeSMTP
jarvis.fetch_unified_inbox = lambda limit=20: {"ok": True, "messages": []}


def save(**kw):
    args = dict(email="yo@gmail.com", mode="imap", preset="gmail", imap_host="imap.gmail.com", imap_port=993,
                smtp_host="smtp.gmail.com", smtp_port=465, password=GOOD, verify=True)
    args.update(kw)
    r = api.save_mail_account(**args)
    print(("OK " if r["ok"] else "ERR"), r.get("field") or "-", "|", r["message"])
    return r


def test_errores_de_correo():
    assert save(email="yo-arroba-gmail")["field"] == "email"
    r = save(password="mala")
    assert r["field"] == "password" and "contraseña de aplicación" in r["message"]
    assert save(imap_host="")["field"] == "host"
    r = save(imap_host="imap.no-existe.invalid")
    assert r["field"] == "host" and "no se encuentra" in r["message"].lower()
    assert agb.has_secret("mail_password") is False, "un intento fallido no debe guardar nada"


def test_guardar_correo_ok_sin_exponer_contrasena():
    r = save()
    assert r["ok"] and "42 mensajes" in r["message"]
    cfg = jarvis.get_mail_config()
    assert cfg["email"] == "yo@gmail.com" and cfg["has_password"]
    assert GOOD not in agb.CONFIG_FILE.read_text()
    assert GOOD not in json.dumps(jarvis.get_accounts_config())
    assert agb.get_secret("mail_password") == GOOD
    r2 = save(password="")   # contraseña vacía = conservar
    assert r2["ok"] and agb.get_secret("mail_password") == GOOD
    resp = jarvis.execute_command_sync("cuál es mi correo", speak_out=False)
    assert "yo@gmail.com" in resp, resp


def test_outlook_en_mac_da_error_claro():
    r = save(mode="outlook")
    assert (not r["ok"] and r["field"] == "mode") or jarvis.outlk.HAS_OUTLOOK_COM


def test_telefono():
    bad = api.save_phone_account("12", "Móvil", 8765)
    assert not bad["ok"]
    ok = api.save_phone_account("600 11 22 33", "Mi iPhone", 8765)
    assert ok["ok"], ok
    assert "token" not in ok["state"]
    resp = jarvis.execute_command_sync("cuál es mi teléfono", speak_out=False)
    assert "600" in resp and "Mi iPhone" in resp, resp


def test_olvidar_contrasena():
    api.forget_mail_password()
    assert not agb.has_secret("mail_password")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("OK", name)
