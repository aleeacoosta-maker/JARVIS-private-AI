"""APIs de IA propias contra servidores falsos (formato OpenAI y Anthropic):
cargar modelos, probar y guardar, clave incorrecta, usar la API para responder
con memoria, la clave fuera de la configuración y vuelta a la IA local si la API falla."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import sandbox  # noqa: F401
import agenda_bridge as agb
import jarvis

GOOD = "sk-buena-123"
SEEN = {"last": None}


class FakeAI(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, data):
        raw = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _auth(self):
        return self.headers.get("Authorization") == f"Bearer {GOOD}" or self.headers.get("x-api-key") == GOOD

    def do_GET(self):
        if not self._auth():
            return self._json(401, {"error": {"message": "Incorrect API key"}})
        if self.path.endswith("/models"):
            return self._json(200, {"data": [{"id": "modelo-rapido"}, {"id": "modelo-listo"}]})
        return self._json(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN["last"] = (self.path, body)
        if not self._auth():
            return self._json(401, {"error": {"message": "Incorrect API key"}})
        if body.get("model") == "no-existe":
            return self._json(404, {"error": {"message": "model not found"}})
        last_user = [m for m in body["messages"] if m["role"] == "user"][-1]["content"]
        reply = "OK" if "Responde solo" in last_user else f"Respuesta a: {last_user}"
        if self.path.endswith("/messages"):  # Anthropic
            return self._json(200, {"content": [{"type": "text", "text": reply}]})
        return self._json(200, {"choices": [{"message": {"role": "assistant", "content": reply}}]})


srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeAI)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}/v1"
api = jarvis.HudApi()


def test_openai_compatible():
    data = {"preset": "custom", "name": "Mi API", "base_url": BASE, "model": ""}
    r = api.list_api_models(data, "mala")
    assert not r["ok"] and r["field"] == "api_key", r
    r = api.list_api_models(data, GOOD)
    assert r["ok"] and r["models"] == ["modelo-listo", "modelo-rapido"], r
    r = api.save_ai_api({**data, "model": ""}, GOOD)
    assert not r["ok"] and r["field"] == "model"
    r = api.save_ai_api({**data, "model": "no-existe"}, GOOD)
    assert not r["ok"] and r["field"] == "model", r
    r = api.save_ai_api({**data, "model": "modelo-rapido"}, GOOD)
    assert r["ok"], r
    st = r["state"]
    assert st["provider"] == "api" and st["profiles"][0]["has_key"]
    assert GOOD not in agb.CONFIG_FILE.read_text(), "la clave no debe guardarse en la configuración"
    assert GOOD not in json.dumps(st), "la clave no debe enviarse a la interfaz"
    # Responde con la API y con memoria de la conversación
    a1 = jarvis.ask_llm("me llamo Ana")
    a2 = jarvis.ask_llm("¿cómo me llamo?")
    assert a1 == "Respuesta a: me llamo Ana" and a2.startswith("Respuesta a:"), (a1, a2)
    path, body = SEEN["last"]
    assert path.endswith("/chat/completions") and any("me llamo Ana" in m["content"] for m in body["messages"])
    assert body["messages"][0]["role"] == "system"
    print("OK OpenAI compatible:", a2)


def test_anthropic_y_cambio_de_api_activa():
    r = api.save_ai_api({"preset": "anthropic", "name": "Claude", "base_url": BASE, "model": "claude-x"}, GOOD)
    assert r["ok"], r
    ans = jarvis.ask_llm("hola")
    path, body = SEEN["last"]
    assert path.endswith("/messages") and "system" in body and body["messages"][0]["role"] == "user", body
    assert ans == "Respuesta a: hola"
    ids = [p["id"] for p in r["state"]["profiles"]]
    st = api.set_active_ai_api(ids[0])
    assert st["active"] == ids[0]
    print("OK Anthropic y cambio de API")


def test_si_la_api_falla_usa_la_local():
    st = api.get_ai_state()
    pid = st["active"]
    agb.set_secret("api_key_" + pid, "clave-caducada")
    jarvis.ollama_boot.safe_chat = lambda **kw: {"message": {"content": "respuesta local"}}
    jarvis.magent.classify_task_route = lambda t, p: {"provider": "local", "multi_agent": False, "reason": ""}
    assert jarvis.ask_llm("qué tal") == "respuesta local"
    print("OK vuelta a la IA local")


def test_quitar_api():
    st = api.get_ai_state()
    for p in st["profiles"]:
        st = api.delete_ai_api(p["id"])
    assert st["profiles"] == [] and jarvis.SELECTED_AI_PROVIDER == "local"
    assert not agb.has_secret("api_key_" + p["id"])
    print("OK quitar APIs")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("Todas las pruebas de API OK")
