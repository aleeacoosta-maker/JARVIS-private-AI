# Arquitectura

## Flujo de voz

```mermaid
stateDiagram-v2
    [*] --> EnEspera
    EnEspera --> Escuchando: «Hey Jarvis» (openWakeWord) o botón 🎙️
    Escuchando --> Procesando: VAD detecta fin de frase
    Procesando --> Hablando: Whisper → comando o IA (Ollama)
    Hablando --> Escuchando: pausa anti-eco
    Procesando --> Escuchando: ruido sin palabras (máx. 3 seguidos)
    Escuchando --> EnEspera: 10 s de silencio · «gracias Jarvis»
```

- **Wake word:** openWakeWord (`hey_jarvis`) más una detección fonética en español como respaldo.
- **VAD:** Silero VAD por bloques de 80 ms. El temporizador de silencio solo cuenta mientras JARVIS escucha; no cuenta mientras transcribe ni mientras habla.
- **Anti-eco:** mientras suena la voz (`is_speaking`) y durante una breve pausa posterior, el audio del micrófono se descarta.
- **STT:** faster-whisper (`large-v3-turbo` con GPU, `small` con CPU), `language="es"`, *beam search*, sin contexto entre frases para evitar alucinaciones.

## Memoria de conversación (`conversation_memory.py`)

```mermaid
flowchart LR
    T[Nuevo turno] --> W[Ventana: últimos N mensajes literales]
    W -- se desbordan --> P[Pendientes]
    P -- hilo en segundo plano --> S[Resumen progresivo ≤ 1600 caracteres]
    S --> Prompt
    W --> Prompt
    Prompt -- presupuesto de tokens --> Ollama
```

La respuesta nunca espera al resumen: mientras se genera, lo pendiente se incluye en versión extractiva. Si Ollama falla, se usa un resumen extractivo sin IA. Tras 30 min sin hablar empieza una conversación nueva (configurable).

## Módulos

| Archivo | Responsabilidad |
|---|---|
| `jarvis.py` | Bucle de audio, enrutado de comandos, IA, API de la interfaz (`HudApi`) |
| `voice_engine.py` | Voces Edge/Piper, efecto robot (numpy), pitidos de estado |
| `conversation_memory.py` | Ventana deslizante + resumen progresivo |
| `moodle_account.py` | Verificación de cuentas de Moodle con errores por campo |
| `agenda_bridge.py` | Agenda unificada, sincronización con Moodle (REST, web e iCal), almacén de secretos |
| `comms_hub.py` | Correo IMAP/SMTP, contactos, teléfono, puente móvil |
| `ollama_boot.py` | Arranque y llamadas seguras a Ollama |
| `hud.html`, `*_panel.js/css` | Interfaz (pywebview) |
| `instalar_jarvis.py` | Instalador y actualizador en un comando |

## Secretos

```mermaid
flowchart LR
    UI[Formulario] -- contraseña --> API[HudApi]
    API --> V{¿Verificada?}
    V -- sí --> K[(Llavero del sistema)]
    V -- no --> E[Error por campo]
    K -. solo "hay contraseña: sí/no" .-> UI
```
