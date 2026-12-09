"""Prueba del flujo de voz sin micrófono real.

Simula el audio frame a frame (80 ms cada uno) y comprueba:
  * tras activar, JARVIS atiende varias órdenes seguidas sin repetir "Hey Jarvis";
  * 10 s de silencio seguidos cierran la sesión (y 9,9 s no);
  * el ruido que no se transcribe a texto no deja la sesión abierta para siempre;
  * los estados visibles pasan por Escuchando -> Procesando -> Hablando -> En espera.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jarvis  # noqa: E402

FRAME = jarvis.FRAME


class Script:
    """Guion de audio: lista de ('voz'|'silencio', segundos)."""

    def __init__(self, parts):
        self.frames = []
        for kind, secs in parts:
            n = int(round(secs / jarvis.FRAME_SEC))
            self.frames += [kind] * n
        self.i = 0

    def next(self):
        kind = self.frames[self.i] if self.i < len(self.frames) else "silencio"
        self.i += 1
        return kind


class FakeVad:
    def __init__(self, script):
        self.script = script
        self.current = "silencio"

    def reset(self):
        pass

    def prob(self, _x):
        return 0.95 if self.current == "voz" else 0.01


def run_session(parts, transcripts):
    script = Script(parts)
    vad = FakeVad(script)
    events = {"commands": [], "spoken": [], "states": [], "frames": 0}

    def read_block(_stream):
        vad.current = script.next()
        events["frames"] += 1
        return np.zeros(FRAME, dtype=np.int16), (-20.0 if vad.current == "voz" else -70.0)

    queue = list(transcripts)

    def transcribe_step(_audio):
        txt = queue.pop(0) if queue else ""
        return txt, -0.3

    jarvis.vad = vad
    jarvis.read_block = read_block
    jarvis.transcribe_step = transcribe_step
    jarvis.handle_command = lambda c: events["commands"].append(c)
    jarvis.speak = lambda t, force=False: events["spoken"].append(t)
    jarvis.play_earcon = lambda kind: events["spoken"].append(f"<{kind}>")
    jarvis._wait_until_not_speaking = lambda stream: None
    jarvis.set_voice_state = lambda st: events["states"].append(st)
    jarvis.ACTIVE_SILENCE_TIMEOUT = 10.0
    jarvis.handle_wake(None, [], manual_trigger=True)
    events["seconds"] = round(events["frames"] * jarvis.FRAME_SEC, 2)
    return events


def test_conversacion_continua_y_cierre_a_los_10s():
    ev = run_session(
        [("voz", 1.0), ("silencio", 1.5), ("voz", 1.2), ("silencio", 9.9), ("voz", 0.8), ("silencio", 30)],
        ["qué hora es", "y qué tiempo hace", "apúntame estudiar"],
    )
    assert ev["commands"] == ["qué hora es", "y qué tiempo hace", "apúntame estudiar"], ev["commands"]
    # Tras la última orden: 1,15 s de pausa que cierra la frase + 10 s de silencio.
    last_voice_end = 1.0 + 1.5 + 1.2 + 9.9 + 0.8
    closing = ev["seconds"] - last_voice_end
    assert 10.0 <= closing <= 11.5, closing
    assert ev["states"][-1] == "idle"
    assert "processing" in ev["states"] and "listening" in ev["states"]
    assert ev["spoken"][0] == "<start>" and ev["spoken"][-1] == "<end>"


def test_silencio_inmediato_cierra_en_10s():
    ev = run_session([("silencio", 60)], [])
    assert ev["commands"] == []
    assert abs(ev["seconds"] - 10.0) <= 0.2, ev["seconds"]


def test_ruido_sin_palabras_no_deja_la_sesion_abierta():
    ev = run_session([("voz", 0.6), ("silencio", 1.3)] * 10, ["", "", "", "", ""])
    assert ev["commands"] == []
    assert ev["seconds"] < 10, ev["seconds"]  # se cierra por 3 turnos vacíos, no espera
    assert ev["states"][-1] == "idle"


def test_frase_de_despedida_cierra_la_sesion():
    ev = run_session([("voz", 1.0), ("silencio", 1.5), ("voz", 1), ("silencio", 20)], ["gracias jarvis", "otra cosa"])
    assert ev["commands"] == []
    assert any("avísame" in s for s in ev["spoken"])


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("OK", name)
