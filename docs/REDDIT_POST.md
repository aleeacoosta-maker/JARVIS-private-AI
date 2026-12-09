# Post para Reddit

**Subreddits sugeridos:** r/programacion, r/esHispano (Flair: Proyecto), r/LocalLLaMA (versión en inglés abajo), r/Python, r/selfhosted

---

## Título

> He hecho un JARVIS en español que funciona en local: «Hey Jarvis», conversación continua, Moodle, correo y voces personalizables (código abierto)

## Cuerpo

¡Buenas! Llevo un tiempo construyendo **JARVIS**, un asistente de voz de escritorio en español que corre **en tu propio ordenador** (macOS, Windows y Linux). Lo hice para mi día a día de estudiante y ya está lo bastante pulido como para compartirlo.

**Qué hace**

- 🎙️ **«Hey Jarvis» una vez y conversación continua**, como Siri/Alexa. Tras 10 s de silencio vuelve a modo espera. Indicador de estado (En espera / Escuchando / Procesando / Hablando) y anti-eco para que no se escuche a sí mismo.
- 🧠 **IA local con Ollama** (qwen2.5:3b por defecto) y **memoria para charlas largas**: ventana deslizante + resumen progresivo en segundo plano, así aguanta ~2 h coherente sin disparar los tokens ni la latencia.
- 🎓 **Moodle**: sincroniza tareas, fechas de entrega y avisos, y te los resume por voz («resúmeme Moodle»). Detecta si tu centro usa SSO y te propone el enlace iCal.
- ✉️ **Correo y teléfono**: IMAP/SMTP con ajustes rápidos para Gmail/iCloud/Yahoo/Outlook, «lee el último correo», contactos, WhatsApp.
- 🗣️ **Voces**: mujer, hombre, **robot** (efecto DSP propio con numpy) e **importación** de voces Piper (offline) o cualquier voz neuronal de Edge TTS.
- ⚙️ Panel de ajustes completo y temas de interfaz.
- 🔐 Las contraseñas van al **llavero del sistema** (Keychain / Windows Credential Manager / Secret Service), nunca a archivos.

**Stack:** Python · faster-whisper · Silero VAD · openWakeWord · Ollama · Edge TTS / Piper · pywebview (HTML/JS).

**Instalación en un comando** (te crea `JARVIS.app` en Mac o un acceso directo en Windows/Linux):

```
curl -fsSL https://raw.githubusercontent.com/alejandroacostaortega1-maker/JARVIS-private-AI/HEAD/instalar_jarvis.py | python3 -
```

En Windows: `python -c "import urllib.request as u;exec(u.urlopen('https://raw.githubusercontent.com/alejandroacostaortega1-maker/JARVIS-private-AI/HEAD/instalar_jarvis.py').read())"`

👉 **Código:** https://github.com/alejandroacostaortega1-maker/JARVIS-private-AI

Está todo en español y es mi primer proyecto «serio» de este tamaño, así que cualquier crítica es bienvenida: rendimiento de Whisper en CPU, ideas de comandos, integraciones… ¿Qué le añadiríais?

*Capturas: [panel principal] · [ajustes de voz] · [Moodle con tareas]*

---

## English version (r/LocalLLaMA, r/Python)

**Title:** I built a fully local Spanish-speaking JARVIS: wake word, continuous conversation, 2-hour memory, Moodle & email integration (open source)

Wake word → continuous conversation with a 10 s silence timeout, VAD + anti-echo, faster-whisper STT, Ollama (qwen2.5:3b) with a sliding window + rolling-summary memory that keeps ~2-hour chats coherent without blowing the context, Edge TTS / Piper voices (plus a numpy "robot" DSP voice), Moodle and IMAP/SMTP integration with secrets stored in the OS keychain. pywebview HUD. One-command installers for macOS/Linux/Windows.

Repo: https://github.com/alejandroacostaortega1-maker/JARVIS-private-AI · install: `curl -fsSL https://raw.githubusercontent.com/alejandroacostaortega1-maker/JARVIS-private-AI/HEAD/instalar_jarvis.py | python3 -` — feedback very welcome, especially on CPU Whisper latency.
