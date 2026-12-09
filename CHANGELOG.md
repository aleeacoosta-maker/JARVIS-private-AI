# Registro de cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y [versionado semántico](https://semver.org/lang/es/).

## [3.1.1] — 2026-12-09

### Cambiado
- El repositorio ahora se llama **JARVIS-private-AI**: enlaces, instalador y actualizador apuntan al nombre nuevo.

## [3.1.0] — 2026-12-09

### Añadido
- Interfaz renovada: más limpia, en español y con fuentes Inter y Space Grotesk incluidas.
- «Módulos conectados» muestra el estado real de Moodle, correo, teléfono, agenda, IA y juegos.
- Actualizaciones automáticas: JARVIS avisa de las versiones nuevas y se actualiza con un clic sin perder tus datos.
- Lista de asignaturas configurable en Ajustes › Asistente.

### Corregido
- JARVIS ya no se cierra al arrancar si el sistema no tiene servidor de audio.

## [3.0.0] — 2026-12-09

### Añadido
- Instalación con `git clone` + `install.sh` (macOS/Linux) o `install.ps1` con winget (Windows), con accesos directos.
- Instalador en un comando (`instalar_jarvis.py`) para macOS, Windows y Linux, con actualización que conserva los datos del usuario.
- `JARVIS.app` para macOS (`scripts/crear_app_mac.sh`), con icono y permiso de micrófono.
- Panel **⚙ Ajustes** con pestañas: Voz, Asistente, Audio y micrófono, Interfaz y Sistema; exportar, importar y restaurar.
- Voces **Mujer**, **Hombre** y **Robot**; importación de voces Piper (`.onnx`) y Edge TTS.
- Indicador de estado de voz (*En espera, Escuchando, Procesando, Hablando*) y pitidos de inicio y fin.
- Memoria de conversación larga: ventana deslizante + resumen progresivo (hasta ~2 h).
- Moodle: verificación previa con errores por campo, botón de mostrar contraseña, lista de tareas y avisos, y resumen por voz.
- Correo: cuenta propia con ajustes rápidos (Gmail, iCloud, Yahoo, Outlook) y prueba de IMAP/SMTP.
- Pruebas automáticas y GitHub Actions.

### Corregido
- Moodle mostraba «guardado correctamente» aunque fallara el inicio de sesión.
- Guardar con la contraseña vacía borraba la contraseña guardada.
- Una sesión de voz con ruido sin palabras podía no cerrarse nunca.
- Un error de la API de Moodle tras obtener el token detenía la sincronización en silencio.

### Seguridad
- Contraseñas en el llavero del sistema (antes, Base64 en macOS/Linux) con migración automática.
- La interfaz ya no recibe contraseñas.
- Eliminados del código servidores y datos personales.
