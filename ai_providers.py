"""Proveedores de IA por API (opcionales) para Private-assist-Jarvis.

El usuario puede añadir una o varias APIs desde la pestaña General y elegir cuál usa
JARVIS para responder. Se habla el protocolo compatible con OpenAI (OpenAI, Google
Gemini, Groq, OpenRouter, Mistral, DeepSeek, LM Studio, Ollama remoto...) y el de
Anthropic (Claude). Sin dependencias extra: solo urllib.

Las claves NO se guardan aquí: jarvis.py las guarda en el llavero del sistema.
"""
from __future__ import annotations

import json
import re
import socket
import ssl
import uuid
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

PRESETS: dict[str, dict[str, Any]] = {
    "openai": {"label": "OpenAI (ChatGPT)", "kind": "openai", "base_url": "https://api.openai.com/v1",
               "key_url": "https://platform.openai.com/api-keys", "needs_key": True},
    "anthropic": {"label": "Anthropic (Claude)", "kind": "anthropic", "base_url": "https://api.anthropic.com/v1",
                  "key_url": "https://console.anthropic.com/settings/keys", "needs_key": True},
    "gemini": {"label": "Google Gemini", "kind": "openai",
               "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "key_url": "https://aistudio.google.com/apikey", "needs_key": True},
    "groq": {"label": "Groq", "kind": "openai", "base_url": "https://api.groq.com/openai/v1",
             "key_url": "https://console.groq.com/keys", "needs_key": True},
    "openrouter": {"label": "OpenRouter", "kind": "openai", "base_url": "https://openrouter.ai/api/v1",
                   "key_url": "https://openrouter.ai/keys", "needs_key": True},
    "mistral": {"label": "Mistral", "kind": "openai", "base_url": "https://api.mistral.ai/v1",
                "key_url": "https://console.mistral.ai/api-keys", "needs_key": True},
    "deepseek": {"label": "DeepSeek", "kind": "openai", "base_url": "https://api.deepseek.com/v1",
                 "key_url": "https://platform.deepseek.com/api_keys", "needs_key": True},
    "custom": {"label": "Otra (compatible con OpenAI)", "kind": "openai", "base_url": "",
               "key_url": "", "needs_key": False},
}

TIMEOUT = 45
ANTHROPIC_VERSION = "2023-06-01"


class ProviderError(Exception):
    def __init__(self, message: str, field: str = "", status: int = 0, detail: str = "") -> None:
        super().__init__(message)
        self.field = field
        self.status = status
        self.detail = detail


# Modelos de razonamiento de OpenAI (o1, o3, o4-mini, gpt-5…): no aceptan `max_tokens`
# (usan `max_completion_tokens`) ni una `temperature` distinta de la de serie.
_REASONING_RE = re.compile(r"^(?:openai/)?(?:o\d|gpt-5)", re.I)


def new_id() -> str:
    return "api-" + uuid.uuid4().hex[:8]


def normalize_profile(data: dict[str, Any]) -> dict[str, Any]:
    preset = str(data.get("preset") or "custom")
    if preset not in PRESETS:
        preset = "custom"
    base = str(data.get("base_url") or PRESETS[preset]["base_url"]).strip().rstrip("/")
    name = re.sub(r"\s+", " ", str(data.get("name") or "")).strip()[:40] or PRESETS[preset]["label"]
    return {
        "id": str(data.get("id") or new_id()),
        "name": name,
        "preset": preset,
        "kind": PRESETS[preset]["kind"],
        "base_url": base,
        "model": str(data.get("model") or "").strip()[:120],
    }


def validate_profile(p: dict[str, Any], api_key: str) -> None:
    if not p["base_url"] or not re.match(r"^https?://", p["base_url"]):
        raise ProviderError("La URL de la API no es válida (debe empezar por https://).", "base_url")
    if PRESETS[p["preset"]]["needs_key"] and not api_key:
        raise ProviderError("Falta la clave de la API.", "api_key")
    if not p["model"]:
        raise ProviderError("Elige o escribe el modelo (pulsa «Cargar modelos»).", "model")


def _headers(p: dict[str, Any], api_key: str) -> dict[str, str]:
    h = {"Content-Type": "application/json", "User-Agent": "Private-assist-Jarvis"}
    if p["kind"] == "anthropic":
        h["x-api-key"] = api_key
        h["anthropic-version"] = ANTHROPIC_VERSION
    elif api_key:
        h["Authorization"] = f"Bearer {api_key}"
    if p["preset"] == "openrouter":
        h["X-Title"] = "Private-assist-Jarvis"
    return h


def _request(url: str, headers: dict[str, str], body: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = Request(url, data=data, headers=headers, method="POST" if body is not None else "GET")
    try:
        with urlopen(req, timeout=timeout or TIMEOUT) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        try:
            return json.loads(raw or "{}")
        except ValueError:
            raise ProviderError("Esa dirección responde, pero no es una API de IA (devuelve una página web). "
                                "Revisa la URL: suele terminar en /v1.", "base_url") from None
    except HTTPError as exc:
        detail = ""
        try:
            payload = json.loads(exc.read().decode("utf-8", errors="replace") or "{}")
            err = payload.get("error", payload)
            detail = err.get("message") if isinstance(err, dict) else str(err)
        except Exception:
            pass
        if exc.code in (401, 403):
            raise ProviderError("La API ha rechazado la clave (no es válida o no tiene permisos).", "api_key") from None
        if exc.code == 404:
            raise ProviderError("La API no encuentra ese modelo o esa URL. " + (detail or ""), "model") from None
        if exc.code == 429:
            raise ProviderError("Has superado el límite o el saldo de la API. " + (detail or ""), "") from None
        raise ProviderError(f"Error {exc.code} de la API. {detail}".strip(), "", exc.code, detail or "") from None
    except (URLError, socket.timeout, TimeoutError, ssl.SSLError) as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, socket.gaierror):
            raise ProviderError("No se encuentra el servidor de la API. Revisa la URL o tu conexión.", "base_url") from None
        if isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in str(reason):
            raise ProviderError("La API no responde (tiempo de espera agotado).", "") from None
        raise ProviderError(f"No se pudo conectar con la API: {reason}", "base_url") from None


def list_models(p: dict[str, Any], api_key: str) -> list[str]:
    data = _request(p["base_url"] + "/models", _headers(p, api_key), timeout=20)
    items = data.get("data") if isinstance(data, dict) else data
    ids = []
    for m in items or []:
        mid = m.get("id") if isinstance(m, dict) else str(m)
        if mid:
            ids.append(str(mid).replace("models/", "", 1))
    return sorted(set(ids))


def chat(p: dict[str, Any], api_key: str, messages: list[dict[str, str]],
         max_tokens: int = 300, temperature: float = 0.4) -> str:
    """Envía la conversación (formato OpenAI: system/user/assistant) y devuelve el texto."""
    if p["kind"] == "anthropic":
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        convo = [{"role": m["role"], "content": m["content"]} for m in messages if m["role"] in ("user", "assistant")]
        while convo and convo[0]["role"] != "user":
            convo.pop(0)
        body = {"model": p["model"], "max_tokens": int(max_tokens), "temperature": float(temperature),
                "messages": convo}
        if system:
            body["system"] = system
        data = _request(p["base_url"] + "/messages", _headers(p, api_key), body)
        parts = [b.get("text", "") for b in data.get("content", []) if isinstance(b, dict) and b.get("type") == "text"]
        return "".join(parts).strip()

    reasoning = bool(_REASONING_RE.match(p["model"]))
    body: dict[str, Any] = {"model": p["model"], "messages": messages}
    if reasoning:
        body["max_completion_tokens"] = max(int(max_tokens) * 8, 1024)  # el razonamiento también gasta tokens
    else:
        body["max_tokens"] = int(max_tokens)
        body["temperature"] = float(temperature)
    url = p["base_url"] + "/chat/completions"
    try:
        data = _request(url, _headers(p, api_key), body)
    except ProviderError as exc:
        low = exc.detail.lower()
        if exc.status != 400 or not any(k in low for k in ("max_tokens", "temperature", "unsupported")):
            raise
        # Modelo que no admite esos parámetros: se reintenta con los de los modelos nuevos.
        body.pop("temperature", None)
        if "max_tokens" in body:
            body["max_completion_tokens"] = max(int(body.pop("max_tokens")) * 8, 1024)
        else:
            body.pop("max_completion_tokens", None)
        data = _request(url, _headers(p, api_key), body)
    try:
        return str(data["choices"][0]["message"]["content"] or "").strip()
    except (KeyError, IndexError, TypeError):
        raise ProviderError("La API respondió en un formato inesperado.", "") from None


def test(p: dict[str, Any], api_key: str) -> str:
    """Prueba real: pide una respuesta mínima. Devuelve el texto recibido."""
    return chat(p, api_key, [{"role": "user", "content": "Responde solo: OK"}], max_tokens=16, temperature=0)
