"""Actualizador: una instalación antigua detecta la versión nueva, se actualiza
(por zip o por git pull) y conserva los datos del usuario."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for v in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
    os.environ.pop(v, None)
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "*"

CODE = ["updater.py", "instalar_jarvis.py", "requirements.txt", "jarvis.py", "VERSION", "CHANGELOG.md"]


def make_release(dst: Path, version: str, marker: str) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for f in CODE:
        shutil.copy2(ROOT / f, dst / f)
    (dst / "VERSION").write_text(version + "\n", encoding="utf-8")
    (dst / "hud.html").write_text(f"<html>{marker}</html>", encoding="utf-8")
    (dst / "CHANGELOG.md").write_text(f"# Cambios\n\n## [{version}] — hoy\n\n### Añadido\n- {marker}\n", encoding="utf-8")


def load_updater(install: Path, base_url: str):
    sys.modules.pop("updater", None)
    sys.modules.pop("instalar_jarvis", None)
    sys.path.insert(0, str(install))
    import updater
    sys.path.remove(str(install))
    updater.BASE_DIR = str(install)
    updater.RAW = base_url + "/remote"
    updater.ZIP_URL = base_url + "/remote.zip"
    updater._pip_install = lambda log: True  # sin red: no reinstalar paquetes
    return updater


def test_actualizacion_por_zip_conserva_datos():
    tmp = Path(tempfile.mkdtemp())
    make_release(tmp / "web" / "remote", "9.9.0", "VERSION-NUEVA")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for p in (tmp / "web" / "remote").rglob("*"):
            z.write(p, "Private-assist-Jarvis-main/" + str(p.relative_to(tmp / "web" / "remote")))
    (tmp / "web" / "remote.zip").write_bytes(buf.getvalue())
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(tmp / "web")))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    inst = tmp / "user"
    make_release(inst, "3.0.0", "VERSION-VIEJA")
    (inst / "config_jarvis.json").write_text(json.dumps({"assistant_name": "Mi Jarvis"}), encoding="utf-8")
    (inst / "AGENDA").mkdir()
    (inst / "AGENDA" / "agenda_unificada.json").write_text('{"items":[{"title":"mía"}]}', encoding="utf-8")

    up = load_updater(inst, base)
    info = up.check_for_update()
    assert info["available"] and info["latest"] == "9.9.0" and "VERSION-NUEVA" in info["notes"], info
    res = up.apply_update(log=lambda m: None)
    assert res["ok"], res
    assert (inst / "VERSION").read_text(encoding="utf-8").strip() == "9.9.0"
    assert "VERSION-NUEVA" in (inst / "hud.html").read_text(encoding="utf-8")
    assert json.loads((inst / "config_jarvis.json").read_text(encoding="utf-8"))["assistant_name"] == "Mi Jarvis"
    assert "mía" in (inst / "AGENDA" / "agenda_unificada.json").read_text(encoding="utf-8")
    assert not up.check_for_update()["available"]
    srv.shutdown()


def test_actualizacion_por_git_pull():
    if not shutil.which("git"):
        return
    tmp = Path(tempfile.mkdtemp())
    g = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main"]
    src = tmp / "src"
    make_release(src, "3.0.0", "VIEJA")
    subprocess.run(g + ["init", "-q", str(src)], check=True)
    subprocess.run(g + ["-C", str(src), "add", "-A"], check=True)
    subprocess.run(g + ["-C", str(src), "commit", "-qm", "v3"], check=True)
    inst = tmp / "user"
    subprocess.run(["git", "clone", "-q", str(src), str(inst)], check=True)
    (inst / "config_jarvis.json").write_text('{"x":1}', encoding="utf-8")  # dato del usuario (ignorado por git)
    make_release(src, "3.2.0", "NUEVA")
    subprocess.run(g + ["-C", str(src), "commit", "-qam", "v3.2"], check=True)

    web = tmp / "web" / "remote"
    make_release(web, "3.2.0", "NUEVA")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(tmp / "web")))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    up = load_updater(inst, f"http://127.0.0.1:{srv.server_address[1]}")
    assert up.check_for_update()["available"]
    res = up.apply_update(log=lambda m: None)
    assert res["ok"], res
    assert (inst / "VERSION").read_text(encoding="utf-8").strip() == "3.2.0" and "NUEVA" in (inst / "hud.html").read_text(encoding="utf-8")
    assert (inst / "config_jarvis.json").read_text(encoding="utf-8") == '{"x":1}'
    srv.shutdown()


def test_sin_conexion_no_rompe():
    tmp = Path(tempfile.mkdtemp())
    make_release(tmp, "3.0.0", "x")
    up = load_updater(tmp, "http://127.0.0.1:9")
    info = up.check_for_update()
    assert info["available"] is False and "error" in info


def test_reinicio_con_espacios_en_la_ruta():
    inst = Path(tempfile.mkdtemp()) / "Ana López" / "JARVIS"
    make_release(inst, "3.0.0", "x")
    (inst / "jarvis.py").write_text("import sys\nopen('reiniciado.txt', 'w').write(sys.argv[1])\n", encoding="utf-8")
    code = "import sys, updater; sys.argv = ['jarvis.py', 'dos palabras']; updater.restart_app()"
    subprocess.run([sys.executable, "-c", code], cwd=inst, check=True, timeout=30)
    out = inst / "reiniciado.txt"
    for _ in range(100):  # en Windows el proceso nuevo sigue por su cuenta
        if out.exists() and out.read_text(encoding="utf-8"):
            break
        time.sleep(0.1)
    assert out.exists() and out.read_text(encoding="utf-8") == "dos palabras"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("OK", name)
