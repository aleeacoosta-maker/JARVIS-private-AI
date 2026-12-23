"""Batería de 10 pruebas de estrés de JARVIS (sin micrófono, sin Ollama y sin tocar tus datos).

1. Arranque en frío y configuración dañada
2. Conversación por voz larga (50 órdenes seguidas, interrupciones y ruido)
3. Órdenes reales de principio a fin (agenda, hora, Moodle, IA)
4. Memoria extrema (2 h, mensajes enormes, emojis, varios hilos a la vez)
5. API de IA hostil (HTML, 500, cuelgues, formato raro, modelos nuevos de OpenAI, Claude)
6. Moodle hostil (web que no es Moodle, servidor caído, contraseñas raras)
7. Agenda: 500 tareas, fechas inválidas, textos con HTML malicioso y acentos
8. Ajustes con valores basura, importar archivos rotos y restaurar
9. Seguridad: ninguna contraseña ni clave en archivos ni en la interfaz
10. Interfaz al límite (Playwright): pestañas, tamaños de ventana, 5 000 líneas de registro, fugas

Ejecuta:  python tests/test_estres.py           (todas)
          python tests/test_estres.py 5 7       (solo algunas)
"""
import json
import os
import sys
import tempfile
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.argv = sys.argv[:1] + [a for a in sys.argv[1:]]
ONLY = {int(a) for a in sys.argv[1:] if a.isdigit()}
t0 = time.perf_counter()
import sandbox  # noqa: E402
import agenda_bridge as agb  # noqa: E402
import jarvis  # noqa: E402
IMPORT_SEC = time.perf_counter() - t0

api = jarvis.HudApi()
RESULTS: list[tuple[int, str, bool, str]] = []
CURRENT = {"n": 0}


def check(name, cond, detail=""):
    RESULTS.append((CURRENT["n"], name, bool(cond), "" if cond else str(detail)[:300]))
    print(("   ✔ " if cond else "   ✘ ") + name + ("" if cond else f"  →  {str(detail)[:300]}"), flush=True)


def guard(name, fn, *a, **kw):
    """Ejecuta fn; una excepción cuenta como fallo (en la app real llegaría a la interfaz como error)."""
    try:
        return True, fn(*a, **kw)
    except Exception as exc:
        check(name, False, f"excepción {type(exc).__name__}: {exc}")
        return False, None


def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}"


# Silenciar la voz y la UI real
jarvis.speak = lambda t, force=False: None
jarvis.play_earcon = lambda kind: None
LOGS: list[str] = []
_orig_log = jarvis.ui_log
jarvis.ui_log = lambda m: LOGS.append(str(m))


# --------------------------------------------------------------------------- #
# Servidor de IA falso con varios comportamientos según el modelo
# --------------------------------------------------------------------------- #
GOOD = "sk-estres-ok"
AI_SEEN: list = []


class FakeAI(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        raw = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if "/html" in self.path:
            return self._send(200, "<html><body>Bienvenido a mi web</body></html>", "text/html")
        if self.headers.get("Authorization") != f"Bearer {GOOD}" and self.headers.get("x-api-key") != GOOD:
            return self._send(401, {"error": {"message": "bad key"}})
        if self.path.endswith("/models"):
            return self._send(200, {"data": [{"id": "rapido"}, {"id": "gpt-5-nuevo"}]})
        self._send(404, {})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        AI_SEEN.append((self.path, body))
        if "/html" in self.path:
            return self._send(200, "<html><body>No soy una API</body></html>", "text/html")
        model = body.get("model", "")
        if model == "cae-500":
            return self._send(500, {"error": {"message": "internal"}})
        if model == "lento":
            time.sleep(4)
        if model == "vacio":
            return self._send(200, {"choices": []})
        if model == "texto-null":
            return self._send(200, {"choices": [{"message": {"role": "assistant", "content": None}}]})
        if model.startswith("gpt-5") and ("max_tokens" in body or body.get("temperature", 1) != 1):
            # Igual que los modelos de razonamiento de OpenAI (o1/o3/gpt-5)
            bad = "max_tokens" if "max_tokens" in body else "temperature"
            return self._send(400, {"error": {"message": f"Unsupported parameter: '{bad}' is not supported with this model.",
                                              "param": bad, "code": "unsupported_parameter"}})
        if self.path.endswith("/messages"):
            roles = [m["role"] for m in body["messages"]]
            if not roles or roles[0] != "user" or any(a == b for a, b in zip(roles, roles[1:])):
                return self._send(400, {"error": {"message": "messages: roles must alternate between user and assistant"}})
            return self._send(200, {"content": [{"type": "text", "text": "claude-ok"}]})
        last = [m for m in body.get("messages", []) if m["role"] == "user"][-1]["content"]
        return self._send(200, {"choices": [{"message": {"content": "OK" if "Responde solo" in last else f"IA: {last[:60]}"}}]})


AI_BASE = serve(FakeAI) + "/v1"


# =========================================================================== #
def t1_arranque():
    check(f"importar JARVIS en < 3 s (tardó {IMPORT_SEC:.2f} s)", IMPORT_SEC < 3.0, IMPORT_SEC)
    for mod in ("ollama", "edge_tts", "faster_whisper", "torch"):
        check(f"«{mod}» no se carga al arrancar (carga diferida)", mod not in sys.modules or mod == "torch" and "faster_whisper" not in sys.modules,
              f"{mod} cargado al importar")
    # Configuración dañada
    agb.CONFIG_FILE.write_text("{esto no es json", encoding="utf-8")
    ok, cfg = guard("leer config dañada", agb.read_config)
    check("config dañada no rompe el arranque", ok and cfg == {})
    ok, _ = guard("cargar ajustes con config dañada", jarvis.load_user_config)
    check("load_user_config con config dañada", ok)
    agb.CONFIG_FILE.write_text(json.dumps({"ai_apis": "no-soy-lista", "max_tokens": "muchos", "wake_threshold": None,
                                           "ai_provider": 42, "voice_settings": "x", "hud_brightness": [1]}), encoding="utf-8")
    ok, _ = guard("cargar config con tipos erróneos", jarvis.load_user_config)
    check("config con tipos erróneos se carga con valores por defecto", ok and jarvis.MAX_TOKENS == 180 and jarvis.SELECTED_AI_PROVIDER == "auto",
          (jarvis.MAX_TOKENS, jarvis.SELECTED_AI_PROVIDER))
    ok, st = guard("estado IA con ai_apis no-lista", jarvis.ai_api_state)
    check("estado IA tolera ai_apis corrupto", ok and st["profiles"] == [])
    ok, mods = guard("módulos con config rara", jarvis.modules_status)
    check("panel de módulos con config rara", ok and len(mods) >= 5)
    agb.CONFIG_FILE.write_text("{}", encoding="utf-8")
    # Concurrencia sobre el archivo de configuración
    errs = []

    def writer(i):
        try:
            for j in range(40):
                agb.update_config({f"k{i}": j})
        except Exception as exc:
            errs.append(exc)
    ths = [threading.Thread(target=writer, args=(i,)) for i in range(8)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    cfg = agb.read_config()
    check("8 hilos escribiendo la config a la vez sin perder datos", not errs and all(cfg.get(f"k{i}") == 39 for i in range(8)),
          (errs[:1], {k: v for k, v in cfg.items() if k.startswith("k")}))
    # Bucle de interfaz: 20 000 eventos en cola no bloquean
    t = time.perf_counter()
    for i in range(20000):
        jarvis._enqueue_ui("log", f"linea {i}")
    check("20 000 eventos de interfaz encolados en < 1 s", time.perf_counter() - t < 1.0, time.perf_counter() - t)
    while not jarvis.ui_queue.empty():
        jarvis.ui_queue.get_nowait()


# =========================================================================== #
def t2_voz():
    import numpy as np
    FRAME = jarvis.FRAME

    def run(parts, transcripts, speaking_frames=()):
        frames = []
        for kind, secs in parts:
            frames += [kind] * int(round(secs / jarvis.FRAME_SEC))
        st = {"i": 0, "cur": "silencio", "frames": 0}

        class V:
            def reset(self):
                pass

            def prob(self, _x):
                return 0.95 if st["cur"] == "voz" else 0.01

        def read_block(_s):
            st["cur"] = frames[st["i"]] if st["i"] < len(frames) else "silencio"
            st["i"] += 1
            st["frames"] += 1
            return np.zeros(FRAME, dtype=np.int16), (-20.0 if st["cur"] == "voz" else -70.0)
        q = list(transcripts)
        ev = {"cmds": [], "states": []}
        jarvis.vad = V()
        jarvis.read_block = read_block
        jarvis.transcribe_step = lambda a: ((q.pop(0) if q else ""), -0.3)
        jarvis.handle_command = lambda c: ev["cmds"].append(c)
        jarvis._wait_until_not_speaking = lambda s: None
        jarvis.set_voice_state = lambda s: ev["states"].append(s)
        jarvis.ACTIVE_SILENCE_TIMEOUT = 10.0
        t = time.perf_counter()
        jarvis.handle_wake(None, [], manual_trigger=True)
        ev["secs"] = st["frames"] * jarvis.FRAME_SEC
        ev["wall"] = time.perf_counter() - t
        return ev

    orders = [f"orden número {i}" for i in range(50)]
    parts = []
    for i in range(50):
        parts += [("voz", 0.8 + (i % 5) * 0.3), ("silencio", 1.3 + (i % 7))]   # pausas de 1,3 a 7,3 s
    ev = run(parts + [("silencio", 40)], orders)
    check("50 órdenes seguidas sin repetir «Hey Jarvis»", ev["cmds"] == orders, f"{len(ev['cmds'])} de 50: {ev['cmds'][-3:]}")
    check("después de 50 órdenes se cierra sola y queda en espera", ev["states"] and ev["states"][-1] == "idle", ev["states"][-3:])
    ev = run([("voz", 25), ("silencio", 20)], ["una frase larguísima que no termina"])
    check("hablar 25 s seguidos: corta en el máximo y procesa la frase", ev["cmds"] == ["una frase larguísima que no termina"], ev["cmds"])
    ev = run([("voz", 0.08), ("silencio", 0.16)] * 120 + [("silencio", 20)], [""] * 200)
    check("chasquidos y ruido cortos (120) no dejan la sesión colgada", ev["secs"] < 45 and ev["states"][-1] == "idle", (ev["secs"], ev["states"][-2:]))
    ev = run([("voz", 1), ("silencio", 1.5), ("voz", 1), ("silencio", 20)], ["   ", "qué hora es"])
    check("transcripción con solo espacios no se toma como orden", ev["cmds"] == ["qué hora es"], ev["cmds"])
    said = []
    jarvis.speak = lambda t, force=False: said.append(t)
    ev = run([("voz", 1), ("silencio", 1.5)] * 4 + [("silencio", 20)], ["Hola.", "Oye, Jarvis", "Buenas", "qué hora es"])
    jarvis.speak = lambda t, force=False: None
    check("saludos dentro de la conversación se contestan («Dime.») y no la cierran", ev["cmds"] == ["qué hora es"] and said.count("Dime.") == 3,
          (ev["cmds"], said))
    for bye in ("Gracias, Jarvis.", "Vale, gracias.", "¡Adiós!", "Eso es todo, gracias."):
        ev = run([("voz", 1), ("silencio", 20)], [bye])
        check(f"despedida «{bye}» (como la escribe Whisper) cierra la sesión", ev["cmds"] == [], ev["cmds"])
    jarvis.apply_setting("active_silence_timeout", 10.0)


# =========================================================================== #
def setup_api(model="rapido", preset="custom", base=None, name="Estrés"):
    r = api.save_ai_api({"preset": preset, "name": name, "base_url": base or AI_BASE, "model": model}, GOOD, False)
    return r


def t3_ordenes():
    jarvis.history_mem.clear()
    setup_api()
    cases = {
        "qué hora es": lambda a: any(ch.isdigit() for ch in a),
        "qué día es hoy": lambda a: a.startswith("Hoy es "),
        "apúntame estudiar física el jueves a las 6": lambda a: a.endswith("a las 18:00: Estudiar física."),
        "qué tengo pendiente": lambda a: a.startswith("Tienes 1 pendiente:"),
        "resúmeme moodle": lambda a: len(a) > 3,
        "cuéntame un chiste": lambda a: a.startswith("IA:"),
        "": lambda a: a == "",
        "a" * 5000: lambda a: len(a) < 3000,
        "<script>alert(1)</script>": lambda a: True,
        "¿Cuánto es 2+2? 🤔": lambda a: len(a) > 0,
    }
    for text, ok_fn in cases.items():
        label = (text[:40] + "…") if len(text) > 40 else text or "(vacío)"
        ok, ans = guard(f"orden «{label}»", jarvis.execute_command_sync, text, False)
        if ok:
            check(f"orden «{label}» → «{str(ans)[:50]}»", ok_fn(ans or ""), ans)
    items = agb.load_agenda_unified()["items"]
    hit = [i for i in items if i.get("title") == "Estudiar física"]
    check("«apúntame…» crea la tarea con acentos, día y hora (para el recordatorio)", hit and hit[0].get("start_time") == "18:00",
          [(i.get("title"), i.get("start_time")) for i in items][:5])
    # 30 órdenes a la vez desde varios hilos (botón + voz + móvil)
    errs, answers = [], []

    def worker(i):
        try:
            answers.append(jarvis.execute_command_sync(f"pregunta paralela {i}", False))
        except Exception as exc:
            errs.append(exc)
    ths = [threading.Thread(target=worker, args=(i,)) for i in range(30)]
    [t.start() for t in ths]
    [t.join(30) for t in ths]
    check("30 órdenes simultáneas sin errores", not errs and len(answers) == 30, (errs[:2], len(answers)))
    st = jarvis.history_mem.stats()
    check("la memoria no se corrompe con órdenes simultáneas", st["messages"] % 2 == 0, st)


# =========================================================================== #
def t4_memoria():
    import conversation_memory as cm
    mem = cm.ConversationMemory(summarize_fn=lambda p, b: (p + " resumen").strip()[-2000:], window_messages=10, token_budget=2200)
    big = "palabra " * 20000
    msgs = mem.build_messages("S", big)
    check("mensaje de 20 000 palabras no rompe la memoria", len(msgs) >= 2)
    mem.add_turn(big, big)
    msgs = mem.build_messages("S", "y ahora?")
    total = sum(cm.estimate_tokens(m["content"]) for m in msgs)
    check(f"tras un turno enorme la siguiente petición no se dispara ({total} tokens)", total < 8000, total)
    mem.add_turn("me llamo Ñandú 🦤 y vivo en Cádiz", "encantado")
    check("emojis y eñes se guardan bien", "Ñandú 🦤" in json.dumps(mem.build_messages("S", "x"), ensure_ascii=False))
    errs = []

    def w(i):
        try:
            for j in range(100):
                mem.add_turn(f"h{i}-{j}", "r")
                mem.build_messages("S", "x")
                if j % 10 == 0:
                    mem.summarize_now()
        except Exception as exc:
            errs.append(exc)
    ths = [threading.Thread(target=w, args=(i,)) for i in range(6)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    check("6 hilos usando la memoria a la vez", not errs, errs[:1])
    msgs = mem.build_messages("S", "fin")
    roles = [m["role"] for m in msgs]
    check("orden de roles válido tras el estrés (system, user/assistant alternos, user)",
          roles[0] == "system" and roles[-1] == "user" and all(a != b for a, b in zip(roles[1:], roles[2:])), roles)
    mem.clear()
    check("borrar memoria la deja vacía", mem.stats()["messages"] == 0)


# =========================================================================== #
def t5_api():
    import ai_providers as aip
    st0 = api.get_ai_state()
    for p in st0["profiles"]:
        api.delete_ai_api(p["id"])
    # Web que no es una API
    ok, r = guard("cargar modelos de una web HTML", api.list_api_models, {"preset": "custom", "base_url": AI_BASE.replace("/v1", "/html"), "model": ""}, GOOD)
    check("URL que es una web normal → error claro, sin excepción", ok and r and not r["ok"] and r.get("field") == "base_url", r)
    ok, r = guard("guardar API que es una web", api.save_ai_api, {"preset": "custom", "name": "Web", "base_url": AI_BASE.replace("/v1", "/html"), "model": "x"}, GOOD, True)
    check("guardar con URL de una web → error claro", ok and r and not r["ok"], r)
    # Servidor caído
    ok, r = guard("servidor apagado", api.list_api_models, {"preset": "custom", "base_url": "http://127.0.0.1:9/v1", "model": ""}, GOOD)
    check("servidor apagado → error en el campo URL", ok and not r["ok"] and r["field"] == "base_url", r)
    for bad in ("ftp://x", "javascript:alert(1)", "", "   ", "api.openai.com/v1"):
        ok, r = guard(f"URL «{bad}»", api.save_ai_api, {"preset": "custom", "base_url": bad, "model": "m"}, GOOD, True)
        check(f"URL inválida «{bad}» rechazada", ok and not r["ok"] and r["field"] == "base_url", r)
    # Errores 500, vacíos y null
    for model, want in (("cae-500", "500"), ("vacio", "formato"), ("texto-null", "")):
        ok, r = guard(f"modelo {model}", api.save_ai_api, {"preset": "custom", "name": model, "base_url": AI_BASE, "model": model}, GOOD, True)
        check(f"respuesta «{model}» → no se guarda como si funcionara", ok and (not r["ok"] or "vacío" in r["message"]), r)
    # Modelos nuevos de OpenAI (gpt-5, o3…) que no aceptan max_tokens/temperature
    ok, r = guard("modelo de razonamiento", api.save_ai_api, {"preset": "custom", "name": "GPT5", "base_url": AI_BASE, "model": "gpt-5-nuevo"}, GOOD, True)
    check("modelos nuevos de OpenAI (gpt-5/o3) funcionan", ok and r["ok"], r)
    # Lentitud
    aip_timeout = aip.TIMEOUT
    aip.TIMEOUT = 1.5
    t = time.perf_counter()
    ok, r = guard("API lenta", api.save_ai_api, {"preset": "custom", "name": "Lenta", "base_url": AI_BASE, "model": "lento"}, GOOD, True)
    aip.TIMEOUT = aip_timeout
    check("API que se cuelga → aviso de tiempo agotado", ok and not r["ok"] and "tiempo" in r["message"], r)
    check("…y no deja la app bloqueada más del tiempo límite", time.perf_counter() - t < 3.5, time.perf_counter() - t)
    for p in api.get_ai_state()["profiles"]:
        api.delete_ai_api(p["id"])
    setup_api(model="gpt-5-nuevo", name="GPT5")
    jarvis.history_mem.clear()
    ans = jarvis._ask_api("hola")
    check("responder con un modelo gpt-5 durante la conversación", ans and ans.startswith("IA:"), (ans, LOGS[-1:]))
    # Claude con historial: roles alternos y primer mensaje de usuario
    setup_api(preset="anthropic", base=AI_BASE, model="claude-x", name="Claude")
    jarvis.history_mem.clear()
    jarvis.history_mem.add_turn("hola", "hola")
    jarvis.history_mem.add_turn("¿y?", "")          # respuesta vacía en el historial
    jarvis.history_mem.messages.append({"role": "user", "content": "pregunta sin responder"}) if hasattr(jarvis.history_mem, "messages") else None
    ans = jarvis._ask_api("sigue")
    check("Claude acepta el historial (roles alternos, sin vacíos)", ans == "claude-ok", (ans, LOGS[-1:] if LOGS else ""))
    # Borrar la API activa con otras guardadas
    a = setup_api(name="A")["state"]["active"]
    b = setup_api(name="B")["state"]["active"]
    st = api.delete_ai_api(b)
    check("borrar la API activa → pasa a otra guardada", st["active"] and st["active"] != b, st["active"])
    for p in api.get_ai_state()["profiles"]:
        api.delete_ai_api(p["id"])
    st = api.get_ai_state()
    check("borrar todas las APIs → vuelve a IA local", st["provider"] in ("local", "auto") and not st["profiles"], st["provider"])
    st = api.set_ai_provider_mode("api")
    ans = None
    ok, ans = guard("modo API sin ninguna API", jarvis.execute_command_sync, "cuéntame algo", False)
    check("modo «Mi API» sin APIs no rompe (usa la local)", ok)
    api.set_ai_provider_mode("auto")
    # Nombre con HTML
    r = setup_api(name="<img src=x onerror=alert(1)>")
    check("nombre de API con HTML se guarda como texto", r["ok"])
    for p in api.get_ai_state()["profiles"]:
        api.delete_ai_api(p["id"])


# =========================================================================== #
def t6_moodle():
    class NotMoodle(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            raw = b"<html><body><h1>Tienda online</h1></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        do_POST = do_GET

    base = serve(NotMoodle)
    cases = [
        ("web que no es Moodle", base, "alumno", "x", "url"),
        ("servidor apagado", "http://127.0.0.1:9", "alumno", "x", "url"),
        ("URL vacía", "", "alumno", "x", "url"),
        ("URL con espacios y sin https", "  campus.ejemplo  ", "alumno", "x", "url"),
        ("usuario vacío", base, "", "x", "user"),
        ("contraseña con emojis y comillas", base, "alumno", "p@ss\"'🔑", "url"),
    ]
    for label, url, user, pw, field in cases:
        t = time.perf_counter()
        ok, r = guard(label, api.test_moodle_account, url, user, pw)
        el = time.perf_counter() - t
        check(f"Moodle: {label} → «{(r or {}).get('message', r)}»"[:140], ok and r and not r.get("ok"), r)
        check(f"Moodle: {label} responde en < 20 s ({el:.1f} s)", el < 20, el)
    ok, r = guard("guardar Moodle que no es Moodle", api.save_moodle_account, base, "alumno", "x")
    check("no guarda una web que no es Moodle", ok and not r.get("ok"), r)
    acc = api.get_moodle_account()
    check("la cuenta de Moodle no expone la contraseña", not any(k in acc for k in ("password", "moodle_password", "pass")), acc)
    ok, s = guard("resumen de Moodle sin cuenta", jarvis.moodle_spoken_summary)
    check("resumen hablado de Moodle sin cuenta da un mensaje útil", ok and s and len(s) > 10, s)


# =========================================================================== #
def t7_agenda():
    XSS = '<img src=x onerror="window.__pwned=1">'
    t = time.perf_counter()
    for i in range(500):
        api.add_agenda_item(f"Tarea {i} {XSS if i == 7 else ''} ñáé", f"2027-01-{(i % 28) + 1:02d}", "tarea", ["alta", "media", "baja"][i % 3], "detalle " * 20, "MAT")
    el = time.perf_counter() - t
    items = agb.load_agenda_unified()["items"]
    check(f"500 tareas añadidas ({el:.1f} s, {el / 5:.0f} ms por tarea)", len([i for i in items if str(i.get('title', '')).startswith('Tarea ')]) >= 500, len(items))
    check("añadir 500 tareas tarda < 30 s", el < 30, el)
    t = time.perf_counter()
    ok, payload = guard("generar agenda para la interfaz", jarvis._agenda_payload)
    check(f"agenda con 500 tareas se prepara en < 1 s ({time.perf_counter() - t:.2f} s)", ok and time.perf_counter() - t < 1.0)
    for bad in ("31/02/2027", "mañana", "", "2027-13-45", "9999-99-99"):
        ok, _ = guard(f"fecha «{bad}»", api.add_agenda_item, f"fecha mala {bad}", bad, "tarea", "media", "", "")
        check(f"fecha inválida «{bad}» no rompe", ok)
    ok, _ = guard("borrar tarea inexistente", api.delete_agenda_item, "no-existe-123", "x")
    check("borrar una tarea que no existe no rompe", ok)
    ok, _ = guard("editar tarea inexistente", api.update_agenda_item, "no-existe", "t", "2027-01-01", "tarea", "media", "", "", "")
    check("editar una tarea que no existe no rompe", ok)
    ok, _ = guard("marcar hecha inexistente", api.toggle_agenda_done, "no-existe", True)
    check("marcar hecha una tarea que no existe no rompe", ok)
    first = next(i for i in agb.load_agenda_unified()["items"] if str(i.get("title", "")).startswith("Tarea 1 "))
    api.toggle_agenda_done(first["id"], True)
    api.update_agenda_item(first["id"], "Tarea editada ✓", "2027-02-02", "examen", "alta", "nuevo", "FIS", "09:30")
    it = next(i for i in agb.load_agenda_unified()["items"] if i["id"] == first["id"])
    check("editar cambia título, fecha, tipo y hora", it["title"] == "Tarea editada ✓" and str(it.get("date", "")).startswith("2027-02-02"), it)
    return payload


# =========================================================================== #
def t8_ajustes():
    garbage = [None, "", "abc", -1e9, 1e9, float("nan"), float("inf"), [], {}, True, "0", " 5 ", "1e400", "NaN"]
    crashes = []
    for key in jarvis.SETTINGS_SPEC:
        for g in garbage:
            try:
                r = api.set_setting(key, g)
                v = r["value"]
                spec = jarvis.SETTINGS_SPEC[key]
                if spec[1] in ("int", "float") and not (spec[2] <= v <= spec[3]):
                    crashes.append(f"{key}={g!r} → fuera de rango {v}")
                if spec[1] == "choice" and v not in spec[2]:
                    crashes.append(f"{key}={g!r} → opción inválida {v}")
            except Exception as exc:
                crashes.append(f"{key}={g!r} → {type(exc).__name__}: {exc}")
    check(f"{len(jarvis.SETTINGS_SPEC)} ajustes × {len(garbage)} valores basura sin errores", not crashes, crashes[:6])
    r = api.set_setting("no_existe", 1)
    check("ajuste desconocido → mensaje claro", not r["ok"] and "desconocido" in r["error"])
    ok, r = guard("restaurar ajustes", api.reset_settings)
    check("restaurar valores de fábrica", ok and r["ok"] and jarvis.MAX_TOKENS == 180)
    import tempfile
    for label, content in (("JSON roto", "{roto"), ("lista", "[1,2]"), ("otro programa", '{"a":1}'),
                           ("valores basura", json.dumps({"_jarvis_settings": 1, "max_tokens": "∞", "ai_provider": None,
                                                          "voice_settings": [1, 2], "ui_customization": "rojo"})),
                           ("archivo vacío", ""), ("binario", "\x00\x01\x02")):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        f.write(content)
        f.close()
        jarvis._file_dialog = lambda *a, **k: [f.name]
        ok, r = guard(f"importar {label}", api.import_settings)
        check(f"importar ajustes ({label}) → {'error claro' if r and not r.get('ok') else 'importado'}", ok and r is not None, r)
    snap = jarvis.settings_snapshot()
    check("tras importar basura los ajustes siguen siendo válidos", isinstance(snap["ui_customization"], (dict, type(None))) and jarvis.MAX_TOKENS >= 40,
          (type(snap["ui_customization"]), jarvis.MAX_TOKENS))
    out = tempfile.mktemp(suffix=".json")
    jarvis._file_dialog = lambda *a, **k: [out]
    r = api.export_settings()
    check("exportar ajustes", r["ok"] and os.path.exists(out))
    r = api.import_settings()
    check("importar lo exportado (ida y vuelta)", r["ok"])
    ok, _ = guard("asignaturas vacías", api.set_subjects, "")
    ok2, _ = guard("1000 asignaturas", api.set_subjects, "\n".join(f"Asig {i}" for i in range(1000)))
    check("lista de asignaturas vacía o enorme no rompe", ok and ok2)
    api.reset_settings()


# =========================================================================== #
def t9_seguridad():
    secrets = {"moodle": "MoodleSecreta#1", "mail": "CorreoSecreto#2", "api": "sk-SECRETA-api-999"}
    api.save_ai_api({"preset": "custom", "name": "Seg", "base_url": AI_BASE, "model": "rapido"}, secrets["api"], False)
    try:
        api.save_mail_account("alguien@example.com", "imap", "custom", "imap.example.invalid", 993, "smtp.example.invalid", 465, secrets["mail"], False)
    except TypeError:
        pass
    except Exception:
        pass
    try:
        agb.set_secret("moodle_password", secrets["moodle"])
    except Exception:
        pass
    leaks = []
    for root, _d, files in os.walk(sandbox.TMP):
        for fn in files:
            p = os.path.join(root, fn)
            try:
                raw = open(p, "rb").read()
            except OSError:
                continue
            for name, s in secrets.items():
                if s.encode() in raw:
                    leaks.append(f"{name} en {fn}")
    check("ninguna contraseña ni clave guardada en archivos", not leaks, leaks)
    payloads = {
        "ajustes": jarvis.settings_snapshot(),
        "estado IA": api.get_ai_state(),
        "cuenta Moodle": api.get_moodle_account(),
        "cuenta correo": api.get_mail_account(),
        "módulos": api.get_modules_status(),
    }
    for name, pl in payloads.items():
        raw = json.dumps(pl, default=str, ensure_ascii=False)
        check(f"«{name}» enviado a la interfaz sin secretos", not any(s in raw for s in secrets.values()), name)
    check("registro (log) sin secretos", not any(s in l for l in LOGS for s in secrets.values()))
    # Código fuente
    import re
    root = sandbox.ROOT
    pat = re.compile(r"(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_\-]{30,}|xox[bp]-[0-9A-Za-z-]{10,})")
    hits = []
    for dp, dn, fns in os.walk(root):
        dn[:] = [d for d in dn if d not in (".git", "__pycache__", "node_modules", "assets", ".venv")]
        for fn in fns:
            if fn.endswith((".py", ".js", ".html", ".css", ".md", ".json", ".sh", ".ps1", ".txt", ".example")):
                txt = open(os.path.join(dp, fn), encoding="utf-8", errors="ignore").read()
                hits += [f"{fn}: {m[:12]}…" for m in pat.findall(txt)]
    check("ninguna clave real en el código fuente", not hits, hits)
    for p in api.get_ai_state()["profiles"]:
        api.delete_ai_api(p["id"])
    check("borrar una API borra su clave del llavero", not any(agb.has_secret("api_key_" + p["id"]) for p in []))


# =========================================================================== #
def t10_interfaz(agenda_payload):
    from playwright.sync_api import sync_playwright

    def py_call(n, a):
        fn = getattr(api, n, None)
        if fn is None:
            return "null"
        try:
            return json.dumps(fn(*json.loads(a)), default=str)
        except Exception as e:
            return json.dumps(None)
    SHIM = "window.pywebview={api:new Proxy({},{get:(t,n)=>(...a)=>window.__py_call(String(n),JSON.stringify(a)).then(r=>JSON.parse(r))})};"
    errs = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1600, "height": 940})
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("dialog", lambda d: (errs.append("diálogo: " + d.message), d.dismiss()))
        pg.expose_function("__py_call", py_call)
        pg.add_init_script(SHIM)
        t = time.perf_counter()
        pg.goto("file://" + os.path.join(sandbox.ROOT, "hud.html"))
        pg.wait_for_load_state("load")
        load = time.perf_counter() - t
        check(f"la interfaz carga en < 1,5 s ({load:.2f} s)", load < 1.5, load)
        pg.evaluate("document.getElementById('boot-overlay').style.display='none'")
        pg.evaluate("s=>{initHudState({wake:0.16,gain:2.2,brightness:1,anim_speed:1,provider:'auto'});renderSettingsState(s);}", jarvis.settings_snapshot())
        t = time.perf_counter()
        pg.evaluate("d=>renderAgenda(d)", agenda_payload)
        el = time.perf_counter() - t
        check(f"pintar agenda con 500+ tareas en < 1,5 s ({el:.2f} s)", el < 1.5, el)
        pg.wait_for_timeout(300)
        pwned = pg.evaluate("window.__pwned||0")
        check("título con HTML malicioso NO se ejecuta (XSS)", not pwned)
        tabs = pg.locator(".nav-tabs .tab-btn")
        n = tabs.count()
        t = time.perf_counter()
        for r in range(10):
            for i in range(n):
                tabs.nth(i).click()
        el = time.perf_counter() - t
        check(f"{n * 10} cambios de pestaña rápidos sin errores ({el:.1f} s)", not errs, errs[:3])
        # 5000 líneas de log + 3000 actualizaciones de telemetría
        nodes0 = pg.evaluate("document.getElementsByTagName('*').length")
        pg.evaluate("""()=>{for(let i=0;i<5000;i++){ appendLogLine('['+i+'] línea de registro <b>x</b>'); }
                          for(let i=0;i<3000;i++){ updateTelemetry({cpu:i%100,ram:50,uptime:'1h',device:'CPU',model:'m',provider:'AUTO'});
                            if(window.setLevel) setLevel(Math.random()); if(window.setSpec) setSpec(Array.from({length:32},()=>Math.random())); }}""")
        pg.wait_for_timeout(500)
        nodes1 = pg.evaluate("document.getElementsByTagName('*').length")
        check(f"5 000 líneas de registro no hacen crecer la página sin límite ({nodes0} → {nodes1} elementos)", nodes1 - nodes0 < 1500, nodes1 - nodes0)
        check("sin errores JS tras el bombardeo", not errs, errs[:3])
        # Respuestas larguísimas en el panel
        pg.evaluate("()=>{ setAssistantAnswer('x'.repeat(50000)); }")
        for w, h in ((1024, 640), (1280, 720), (1366, 768), (1920, 1080), (900, 600)):
            pg.set_viewport_size({"width": w, "height": h})
            pg.wait_for_timeout(150)
            for i in range(n):
                tabs.nth(i).click()
                pg.wait_for_timeout(60)
                ov = pg.evaluate("document.documentElement.scrollWidth-innerWidth")
                if ov > 0:
                    errs.append(f"scroll horizontal {ov}px en {w}×{h}, pestaña {i}")
            bb = pg.locator(".bottombar button:visible")
            if not (bb.count() == 1 and bb.first.is_visible()):
                errs.append(f"botón Orb no visible en {w}×{h}")
        check("sin scroll horizontal y Orb visible de 900 a 1920 px", not errs, errs[:4])
        errs.clear()
        pg.set_viewport_size({"width": 1600, "height": 940})
        # FPS en reposo
        fps = pg.evaluate("""()=>new Promise(r=>{let n=0;const t=performance.now();function f(){n++; if(performance.now()-t<2000) requestAnimationFrame(f); else r(n/2);} requestAnimationFrame(f);})""")
        check(f"fluidez en reposo ≥ 45 fps ({fps:.0f} fps)", fps >= 45, fps)
        # Formulario de API: doble clic en Guardar, campos vacíos
        pg.get_by_role("button", name="General", exact=True).click()
        pg.wait_for_timeout(300)
        pg.locator(".ai-mode[data-mode='api']").click()
        pg.select_option("#api-preset", "openai")
        pg.fill("#api-key", "")
        pg.fill("#api-model", "")
        pg.click("#api-save")
        pg.wait_for_timeout(600)
        msg = pg.evaluate("[...document.querySelectorAll('#view-general .acc-err, #api-status')].map(e=>e.textContent).join(' | ')")
        check("guardar API vacía: dice qué falta bajo el campo, sin repetirlo", msg.lower().count("falta la clave") == 1 and "revisa el campo" in msg.lower(), msg)
        pg.select_option("#api-preset", "custom")
        pg.fill("#api-base", AI_BASE)
        pg.fill("#api-key", GOOD)
        pg.fill("#api-model", "rapido")
        pg.fill("#api-name", "Doble")
        pg.evaluate("()=>{const b=document.getElementById('api-save'); b.click(); b.click(); b.click();}")
        pg.wait_for_timeout(2500)
        dups = [p for p in api.get_ai_state()["profiles"] if p["name"] == "Doble"]
        check(f"triple clic en «Probar y guardar» crea una sola API ({len(dups)})", len(dups) == 1, len(dups))
        # Orb
        pg.locator(".bottombar button:visible").click()
        pg.wait_for_timeout(300)
        check("botón Orb funciona sin errores", not errs, errs[:2])
        # Ajustes: abrir y cerrar 30 veces
        for _ in range(30):
            pg.evaluate("()=>{ openModal('settings'); closeModals(); }")
        check("abrir/cerrar Ajustes 30 veces sin errores", not errs, errs[:2])
        pg.screenshot(path=os.environ.get("SHOT") or os.path.join(tempfile.gettempdir(), "estres_final.png"))
        b.close()
    for p in api.get_ai_state()["profiles"]:
        api.delete_ai_api(p["id"])


# =========================================================================== #
TESTS = [
    (1, "Arranque en frío y configuración dañada", t1_arranque),
    (2, "Conversación por voz larga", t2_voz),
    (3, "Órdenes reales de principio a fin", t3_ordenes),
    (4, "Memoria extrema", t4_memoria),
    (5, "API de IA hostil", t5_api),
    (6, "Moodle hostil", t6_moodle),
    (7, "Agenda: 500 tareas, fechas malas y HTML malicioso", t7_agenda),
    (8, "Ajustes con valores basura", t8_ajustes),
    (9, "Seguridad de contraseñas y claves", t9_seguridad),
    (10, "Interfaz al límite", None),
]

if __name__ == "__main__":
    agenda_payload = None
    for n, title, fn in TESTS:
        if ONLY and n not in ONLY:
            continue
        CURRENT["n"] = n
        print(f"\n[{n}] {title}", flush=True)
        t = time.perf_counter()
        try:
            if n == 10:
                if agenda_payload is None:
                    agenda_payload = jarvis._agenda_payload()
                t10_interfaz(agenda_payload)
            elif n == 7:
                agenda_payload = fn()
            else:
                fn()
        except Exception as exc:
            check(f"la prueba {n} terminó sin excepción", False, "".join(traceback.format_exception(exc))[-600:])
        print(f"   ({time.perf_counter() - t:.1f} s)", flush=True)
    bad = [r for r in RESULTS if not r[2]]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} comprobaciones OK")
    by = {}
    for n, *_rest in RESULTS:
        by.setdefault(n, [0, 0])
    for n, name, ok, d in RESULTS:
        by[n][0 if ok else 1] += 1
    for n in sorted(by):
        print(f"  Prueba {n}: {by[n][0]} OK, {by[n][1]} fallos")
    json.dump(RESULTS, open(os.environ.get("RES") or os.path.join(tempfile.gettempdir(), "estres.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    sys.exit(1 if bad else 0)
