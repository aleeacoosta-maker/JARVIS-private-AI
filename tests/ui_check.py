"""Prueba de interfaz (Playwright) con el backend real en modo sandbox y el Moodle falso."""
import json, os, re, sys, tempfile
sys.argv = [sys.argv[0]]
import test_moodle as tm  # arranca sandbox + servidor Moodle falso
import test_mail_phone  # noqa: F401  (parchea IMAP/SMTP falsos)
from playwright.sync_api import sync_playwright

SHOTS = os.environ.get("SHOTS") or tempfile.gettempdir()
api = tm.api
def py_call(name, args_json):
    fn = getattr(api, name, None)
    if fn is None: return "null"
    try: return json.dumps(fn(*json.loads(args_json)), default=str)
    except Exception as e: print("PY ERROR", name, e); return "null"

SHIM = "window.pywebview={api:new Proxy({},{get:(t,n)=>(...a)=>window.__py_call(String(n),JSON.stringify(a)).then(r=>JSON.parse(r))})};"
errs, results = [], []
def check(n, c):
    results.append(c); print(("PASS " if c else "FAIL ") + n)

html = open(os.path.join(tm.sandbox.ROOT, "hud.html"), encoding="utf-8").read()
ids = re.findall(r'\sid="([^"]+)"', html)
check("sin id repetidos en hud.html", len(ids) == len(set(ids)))

with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1280, "height": 860})
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.expose_function("__py_call", py_call); pg.add_init_script(SHIM)
    pg.goto("file://" + os.path.join(tm.sandbox.ROOT, "hud.html"))
    pg.evaluate("document.getElementById('boot-overlay').style.display='none'")
    check("chip de estado de voz", pg.locator("#voice-state").inner_text().strip().lower() == "en espera")
    for st, lbl in (("listening", "escuchando"), ("processing", "procesando"), ("speaking", "hablando"), ("idle", "en espera")):
        pg.evaluate(f"setVoiceState('{st}')"); check(f"estado {lbl}", pg.locator("#voice-state").inner_text().strip().lower() == lbl)
    pg.evaluate("setVoiceState('listening')"); pg.screenshot(path=f"{SHOTS}/ui_00_state.png", clip={"x": 250, "y": 60, "width": 780, "height": 420})

    pg.get_by_role("button", name="Moodle", exact=True).click(); pg.wait_for_timeout(300)
    check("modal Moodle abierto", pg.locator("#modal-accounts.open").count() == 1)
    pg.fill("#mdl-pass", "secreta")
    eye = pg.locator("#mdl-form .acc-eye")
    eye.click(); check("ojo muestra contraseña", pg.get_attribute("#mdl-pass", "type") == "text" and eye.get_attribute("aria-pressed") == "true")
    eye.click(); check("ojo oculta contraseña", pg.get_attribute("#mdl-pass", "type") == "password")
    pg.fill("#mdl-url", ""); pg.click("#mdl-save")
    check("URL vacía marca el campo", pg.get_attribute("#mdl-url", "aria-invalid") == "true" and "dirección" in pg.inner_text("#mdl-url-err"))
    pg.fill("#mdl-url", tm.BASE); pg.fill("#mdl-user", "alumno"); pg.fill("#mdl-pass", "mala"); pg.click("#mdl-save")
    pg.wait_for_function("document.getElementById('mdl-pass-err').textContent.length > 0", timeout=20000)
    check("contraseña incorrecta bajo el campo", "incorrectos" in pg.inner_text("#mdl-pass-err"))
    pg.screenshot(path=f"{SHOTS}/ui_01_moodle_error.png")
    pg.fill("#mdl-pass", "Correcta1"); pg.click("#mdl-save")
    pg.wait_for_function("document.getElementById('mdl-status').className.includes('ok')", timeout=30000)
    check("cuenta guardada + tareas listadas", "Ejercicios tema 3" in pg.inner_text("#mdl-tasks") and "Cambio de aula" in pg.inner_text("#mdl-notices"))
    check("badge vinculada", pg.inner_text("#mdl-badge").lower() == "vinculada")
    check("contraseña no rellenada desde backend", pg.input_value("#mdl-pass") == "" and "guardada" in pg.get_attribute("#mdl-pass", "placeholder"))
    pg.screenshot(path=f"{SHOTS}/ui_02_moodle_ok.png")
    pg.keyboard.press("Escape"); pg.evaluate("closeModals()")

    pg.evaluate("switchMainView('comms')"); pg.wait_for_timeout(200)
    pg.screenshot(path=f"{SHOTS}/ui_03_comms.png")
    pg.get_by_role("button", name="Configurar correo").click(); pg.wait_for_timeout(400)
    pg.select_option("#mail-preset", "gmail")
    check("preset Gmail rellena servidores", pg.input_value("#mail-imap") == "imap.gmail.com" and "contraseña de aplicación" in pg.inner_text("#mail-preset-note"))
    pg.fill("#mail-email", "mal"); pg.click("#mail-save")
    check("correo inválido marcado", "válida" in pg.inner_text("#mail-email-err"))
    pg.fill("#mail-email", "yo@gmail.com"); pg.fill("#mail-pass", "otra-mala"); pg.click("#mail-save")
    pg.wait_for_function("document.getElementById('mail-pass-err').textContent.length > 0", timeout=15000)
    check("contraseña de correo rechazada bajo el campo", "aplicación" in pg.inner_text("#mail-pass-err"))
    pg.fill("#mail-pass", "app-pass-1234"); pg.click("#mail-save")
    pg.wait_for_function("document.getElementById('mail-status').className.includes('ok')", timeout=15000)
    check("correo guardado", "42 mensajes" in pg.inner_text("#mail-status"))
    pg.screenshot(path=f"{SHOTS}/ui_04_mail.png")
    pg.evaluate("closeModals()")
    check("resumen de correo en la pestaña", "yo@gmail.com" in pg.inner_text("#cm-mail-summary"))
    pg.fill("#ph-user-number", "12"); pg.get_by_role("button", name="Guardar teléfono").click()
    check("teléfono inválido", "no es válido" in pg.inner_text("#ph-feedback"))
    pg.fill("#ph-user-number", "+34 600 11 22 33"); pg.get_by_role("button", name="Guardar teléfono").click(); pg.wait_for_timeout(500)
    check("teléfono guardado", "guardada" in pg.inner_text("#ph-feedback"))
    pg.screenshot(path=f"{SHOTS}/ui_05_comms_saved.png")
    b.close()

print("ERRORES JS:", errs or "ninguno")
print(f"{sum(results)}/{len(results)} OK")
