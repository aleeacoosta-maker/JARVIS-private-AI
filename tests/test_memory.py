"""Memoria de conversación: 2 horas de charla simuladas sin pasar del presupuesto de tokens."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import conversation_memory as cm  # noqa: E402


def fake_summarizer(previous, batch):
    # Simula al modelo: conserva los "hechos" marcados con DATO.
    facts = [w for m in batch for w in m["content"].split() if w.startswith("DATO-")]
    return (previous + " " + " ".join(facts)).strip()


def test_dos_horas_de_conversacion():
    mem = cm.ConversationMemory(summarize_fn=fake_summarizer, window_messages=10, token_budget=2200)
    max_tokens = 0
    for i in range(360):  # 2 h a un intercambio cada 20 s
        user = f"Pregunta número {i} sobre el proyecto, con bastante texto de relleno para simular frases reales. DATO-{i}" if i % 30 == 0 else f"Pregunta {i} " + "bla " * 25
        msgs = mem.build_messages("Eres JARVIS.", user)
        total = sum(cm.estimate_tokens(m["content"]) for m in msgs)
        max_tokens = max(max_tokens, total)
        mem.add_turn(user, f"Respuesta {i} " + "texto " * 30)
        mem.summarize_now()
    msgs = mem.build_messages("Eres JARVIS.", "¿Qué te dije al principio?")
    system = msgs[0]["content"]
    assert "DATO-0" in system and "DATO-330" in system, system[-300:]
    assert max_tokens <= 2600, max_tokens   # presupuesto + resumen acotado
    assert len(msgs) <= 12
    st = mem.stats()
    assert st["messages"] == 720 and st["pending"] == 0
    print(f"  pico de tokens por petición: {max_tokens}, mensajes en ventana: {len(msgs) - 2}")


def test_resumen_sin_ia_si_falla_el_modelo():
    def broken(prev, batch):
        raise RuntimeError("ollama caído")
    mem = cm.ConversationMemory(summarize_fn=broken, window_messages=4)
    for i in range(10):
        mem.add_turn(f"me llamo Ana y tengo examen el {i}", "anotado")
        mem.summarize_now()
    sys_txt = mem.build_messages("S", "hola")[0]["content"]
    assert "Ana" in sys_txt


def test_conversacion_nueva_tras_inactividad():
    mem = cm.ConversationMemory(window_messages=4, idle_reset_sec=0.2)
    mem.add_turn("hola", "hola")
    time.sleep(0.3)
    msgs = mem.build_messages("S", "nuevo tema")
    assert len(msgs) == 2


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("OK", name)
