import re
import threading
from collections.abc import Callable
from typing import Any

import ollama_boot

_CODE_RE = re.compile(r"\b(?:codigo|python|sql|javascript|html|css|funcion|script|bug|error|programa)\b")
_LONG_WORK_RE = re.compile(
    r"\b(?:presentacion|powerpoint|pptx|documento|docx|informe|redacta|desarrolla|trabajo completo|extenso)\b"
)
_WEB_RESEARCH_RE = re.compile(r"\b(?:busca en internet|investiga|actualidad|noticias|precio actual|ultima version)\b")
_DOC_ANALYSIS_RE = re.compile(r"\b(?:analiza el documento|resume el pdf|enunciado|archivo adjunto)\b")


def _extract_content(response: Any) -> str:
    """Extrae el texto tanto si ollama devuelve dict como objeto Pydantic."""
    if response is None:
        return ""
    msg = response.get("message") if isinstance(response, dict) else getattr(response, "message", None)
    if msg is None:
        return ""
    content = msg.get("content", "") if isinstance(msg, dict) else getattr(msg, "content", "")
    return str(content or "").strip()


def classify_task_route(prompt: str, forced_provider: str = "auto") -> dict[str, Any]:
    """Decide qué proveedor/modelo usar según la complejidad y tipo de tarea."""
    fp = (forced_provider or "auto").lower().strip()
    if fp == "api":
        fp = "local"
    if fp in ("chatgpt", "gemini", "claude", "local"):
        return {
            "provider": fp,
            "reason": f"Selección manual del usuario ({fp.upper()})",
            "multi_agent": False,
        }

    low = (prompt or "").lower()
    if _WEB_RESEARCH_RE.search(low):
        return {"provider": "gemini", "reason": "Investigación con acceso web recomendada", "multi_agent": False}
    if _LONG_WORK_RE.search(low):
        return {"provider": "claude", "reason": "Redacción extensa y estructurada recomendada", "multi_agent": True}
    if _CODE_RE.search(low) or _DOC_ANALYSIS_RE.search(low):
        return {"provider": "local", "reason": "Pipeline multiagente local en GPU", "multi_agent": True}

    return {"provider": "local", "reason": "Consulta rápida resuelta localmente con Qwen", "multi_agent": False}


def _chat_step(
    model_name: str,
    system_prompt: str,
    user_prompt: str,
    num_predict: int,
    temperature: float,
    keep_alive: str = "30m",
) -> str:
    resp = ollama_boot.safe_chat(
        model=model_name,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        think=False,
        keep_alive=keep_alive,
        options={"num_predict": num_predict, "temperature": temperature},
    )
    return _extract_content(resp)


def run_local_multiagent(
    user_prompt: str,
    context_text: str,
    model_name: str,
    step_cb: Callable[[str, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, str]:
    """
    Pipeline multiagente secuencial sobre Ollama con tolerancia a fallos:
    1. Supervisor -> 2. Investigador (si hay contexto) -> 3. Especialista -> 4. Verificador.
    """
    def _notify(stage: str, msg: str) -> None:
        if callable(step_cb):
            try:
                step_cb(stage, msg)
            except Exception:
                pass

    def _cancelled() -> bool:
        return cancel_event is not None and cancel_event.is_set()

    plan = ""
    extracted_facts = ""
    draft = ""

    # 1. Supervisor
    if not _cancelled():
        _notify("PLANNING", "Supervisor analizando objetivo...")
        try:
            plan = _chat_step(
                model_name=model_name,
                system_prompt="Eres el Agente Supervisor. Define en 3 puntos breves el plan para resolver la petición.",
                user_prompt=f"Petición: {user_prompt}\nContexto disponible: {bool(context_text and context_text.strip())}",
                num_predict=140,
                temperature=0.2,
            )
        except Exception:
            plan = "1. Analizar petición. 2. Desarrollar solución. 3. Verificar coherencia."

    # 2. Investigador
    if not _cancelled() and context_text and context_text.strip():
        _notify("THINKING", "Investigador extrayendo requisitos del documento...")
        try:
            extracted_facts = _chat_step(
                model_name=model_name,
                system_prompt=(
                    "Eres el Agente Investigador. Extrae requisitos obligatorios, fechas y datos técnicos "
                    "del texto sin inventar nada."
                ),
                user_prompt=context_text[:7000],
                num_predict=260,
                temperature=0.1,
            )
        except Exception:
            extracted_facts = ""

    if _cancelled():
        return {"plan": plan, "facts": extracted_facts, "final": "Operación cancelada."}

    # 3. Especialista
    _notify("EXECUTING", "Especialista elaborando resultado...")
    spec_parts = []
    if plan:
        spec_parts.append(f"Plan:\n{plan}")
    if extracted_facts:
        spec_parts.append(f"Requisitos detectados:\n{extracted_facts}")
    spec_parts.append(f"Tarea del usuario:\n{user_prompt}")

    try:
        draft = _chat_step(
            model_name=model_name,
            system_prompt="Eres el Agente Especialista. Desarrolla la solución completa, precisa y bien estructurada en español.",
            user_prompt="\n\n".join(spec_parts),
            num_predict=700,
            temperature=0.35,
        )
    except Exception as exc:
        return {"plan": plan, "facts": extracted_facts, "final": f"No se pudo completar la generación local: {exc}"}

    # 4. Verificador
    final_output = draft
    if not _cancelled() and draft:
        _notify("EXECUTING", "Verificador revisando calidad y exactitud...")
        try:
            verified = _chat_step(
                model_name=model_name,
                system_prompt=(
                    "Eres el Agente Verificador. Corrige posibles fallos técnicos o de redacción y devuelve "
                    "únicamente la respuesta final lista para entregar."
                ),
                user_prompt=f"Petición original: {user_prompt}\n\nBorrador:\n{draft}",
                num_predict=750,
                temperature=0.2,
            )
            if verified:
                final_output = verified
        except Exception:
            final_output = draft

    return {
        "plan": plan,
        "facts": extracted_facts,
        "final": (final_output or "").strip() or "No se generó contenido.",
    }
