"""Memoria de conversación para sesiones largas (hasta ~2 horas).

Estrategia: ventana deslizante + resumen progresivo.
  * Los últimos N mensajes se envían tal cual al modelo (contexto inmediato).
  * Los mensajes que salen de la ventana se condensan en un resumen acumulado, en segundo plano,
    para no añadir latencia a la respuesta de voz.
  * Un presupuesto de tokens recorta la ventana si los mensajes son muy largos, así el prompt
    nunca crece sin límite aunque la charla dure horas.
  * Tras un rato sin actividad (30 min por defecto) empieza una conversación nueva.
"""
from __future__ import annotations

import threading
import time
from typing import Callable

SummarizeFn = Callable[[str, list[dict[str, str]]], str]


MAX_STORED_CHARS = 6000  # un mensaje enorme (p. ej. un texto pegado) no debe inflar las siguientes peticiones


def estimate_tokens(text: str) -> int:
    # Aproximación conservadora para español: ~3,5 caracteres por token.
    return int(len(text or "") / 3.5) + 4


def _clip(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _clip_keep(text: str, n: int) -> str:
    """Recorta sin aplanar los saltos de línea."""
    text = text or ""
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def extractive_summary(previous: str, messages: list[dict[str, str]], max_chars: int) -> str:
    """Resumen de emergencia sin IA: guarda lo esencial de cada intercambio."""
    lines = [previous] if previous else []
    for m in messages:
        who = "Usuario" if m["role"] == "user" else "JARVIS"
        lines.append(f"{who}: {_clip(m['content'], 140)}")
    text = "\n".join(lines)
    return text[-max_chars:] if len(text) > max_chars else text


class ConversationMemory:
    def __init__(
        self,
        summarize_fn: SummarizeFn | None = None,
        window_messages: int = 10,
        token_budget: int = 2200,
        summary_chars: int = 1600,
        idle_reset_sec: float = 1800.0,
    ) -> None:
        self.summarize_fn = summarize_fn
        self.window_messages = window_messages
        self.token_budget = token_budget
        self.summary_chars = summary_chars
        self.idle_reset_sec = idle_reset_sec
        self._lock = threading.RLock()
        self._recent: list[dict[str, str]] = []
        self._pending: list[dict[str, str]] = []
        self._summary = ""
        self._last_ts = 0.0
        self._summarizing = False
        self.total_messages = 0
        self.started_at = 0.0

    # ------------------------------------------------------------------ #
    def _maybe_reset(self, now: float) -> None:
        if self._last_ts and now - self._last_ts > self.idle_reset_sec:
            self._recent.clear()
            self._pending.clear()
            self._summary = ""
            self.total_messages = 0
            self.started_at = 0.0

    def add_turn(self, user_text: str, assistant_text: str) -> None:
        now = time.time()
        with self._lock:
            self._maybe_reset(now)
            if not self.started_at:
                self.started_at = now
            self._recent.append({"role": "user", "content": _clip_keep(user_text, MAX_STORED_CHARS)})
            self._recent.append({"role": "assistant", "content": _clip_keep(assistant_text, MAX_STORED_CHARS)})
            self.total_messages += 2
            self._last_ts = now
            overflow = len(self._recent) - max(2, self.window_messages)
            if overflow > 0:
                self._pending.extend(self._recent[:overflow])
                del self._recent[:overflow]
        if self._pending_len() >= 4:
            self._summarize_async()

    def _pending_len(self) -> int:
        with self._lock:
            return len(self._pending)

    def build_messages(self, system_prompt: str, user_text: str) -> list[dict[str, str]]:
        """Mensajes listos para el modelo, respetando el presupuesto de tokens."""
        now = time.time()
        with self._lock:
            self._maybe_reset(now)
            summary = self._summary
            pending = list(self._pending)
            recent = list(self._recent)
        sys_text = system_prompt
        if summary or pending:
            extra = summary
            if pending:  # aún sin resumir: incluir versión comprimida para no perder nada
                extra = extractive_summary(summary, pending, self.summary_chars)
            sys_text += "\n\nResumen de lo hablado antes en esta conversación:\n" + extra
        budget = self.token_budget - estimate_tokens(sys_text) - estimate_tokens(user_text)
        kept: list[dict[str, str]] = []
        for m in reversed(recent):
            cost = estimate_tokens(m["content"])
            if budget - cost < 0:
                if not kept and budget > 80:  # el último mensaje es muy largo: se recorta para que quepa
                    kept.insert(0, {**m, "content": _clip_keep(m["content"], int((budget - 4) * 3.5))})
                break
            kept.insert(0, m)
            budget -= cost
        # Nunca empezar la ventana con una respuesta del asistente huérfana.
        while kept and kept[0]["role"] == "assistant" and len(kept) > 1:
            kept.pop(0)
        return [{"role": "system", "content": sys_text}, *kept, {"role": "user", "content": user_text}]

    def mark_session_end(self) -> None:
        """Al cerrar una sesión de voz se resume lo pendiente (en segundo plano)."""
        if self._pending_len():
            self._summarize_async()

    def clear(self) -> None:
        with self._lock:
            self._recent.clear()
            self._pending.clear()
            self._summary = ""
            self.total_messages = 0
            self.started_at = 0.0

    def stats(self) -> dict[str, object]:
        with self._lock:
            return {
                "messages": self.total_messages,
                "window": len(self._recent),
                "pending": len(self._pending),
                "summary_chars": len(self._summary),
                "minutes": round((time.time() - self.started_at) / 60, 1) if self.started_at else 0,
            }

    # ------------------------------------------------------------------ #
    def _summarize_async(self) -> None:
        with self._lock:
            if self._summarizing or not self._pending:
                return
            self._summarizing = True
            batch = list(self._pending)
            previous = self._summary
        threading.Thread(target=self._summarize, args=(previous, batch), daemon=True).start()

    def summarize_now(self) -> None:
        """Versión síncrona (usada en pruebas)."""
        with self._lock:
            if not self._pending:
                return
            self._summarizing = True
            batch = list(self._pending)
            previous = self._summary
        self._summarize(previous, batch)

    def _summarize(self, previous: str, batch: list[dict[str, str]]) -> None:
        new_summary = ""
        try:
            if self.summarize_fn is not None:
                new_summary = (self.summarize_fn(previous, batch) or "").strip()
        except Exception:
            new_summary = ""
        if not new_summary:
            new_summary = extractive_summary(previous, batch, self.summary_chars)
        with self._lock:
            self._summary = new_summary[: self.summary_chars]
            # Quitar solo lo que se ha resumido (pueden haber llegado mensajes nuevos mientras tanto).
            del self._pending[: len(batch)]
            self._summarizing = False
        if self._pending_len() >= 4:
            self._summarize_async()
