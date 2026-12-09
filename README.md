<h1 align="center">Private-assist-Jarvis</h1>

<p align="center">
  <img src="docs/img/banner.png" alt="Private-assist-Jarvis — asistente de voz local en español" width="100%">
</p>

<p align="center">
  <a href="https://github.com/alejandroacostaortega1-maker/JARVIS-private-AI/actions/workflows/tests.yml"><img src="https://github.com/alejandroacostaortega1-maker/JARVIS-private-AI/actions/workflows/tests.yml/badge.svg" alt="Pruebas"></a>
  <img src="https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-3776AB?logo=python&logoColor=white" alt="Python 3.10–3.12">
  <img src="https://img.shields.io/badge/plataformas-macOS%20%7C%20Windows%20%7C%20Linux-0e7490" alt="macOS, Windows y Linux">
  <img src="https://img.shields.io/badge/IA-100%25%20local%20(Ollama)-22d3ee" alt="IA local con Ollama">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licencia-MIT-green" alt="Licencia MIT"></a>
</p>

<p align="center">
  <b>Di «Hey Jarvis» y habla con naturalidad.</b> Asistente de voz de escritorio que funciona en tu ordenador:<br>
  reconocimiento de voz con Whisper, IA local con Ollama, voces neuronales, Moodle, correo y agenda.
</p>

<p align="center">
  <a href="#-instalación">Instalación</a> ·
  <a href="#-funciones">Funciones</a> ·
  <a href="#-capturas">Capturas</a> ·
  <a href="#-solución-de-problemas">Problemas</a> ·
  <a href="docs/ARQUITECTURA.md">Arquitectura</a> ·
  <a href="CONTRIBUTING.md">Contribuir</a>
</p>

---

## ⚡ Instalación

### 🍎 macOS

Abre **Terminal** y pega:

```bash
git clone https://github.com/alejandroacostaortega1-maker/JARVIS-private-AI.git ~/JARVIS
cd ~/JARVIS && bash install.sh
```

Si tienes [Homebrew](https://brew.sh), `install.sh` instala lo que falte (Python 3.12, Ollama y PortAudio). Después prepara el entorno, descarga el modelo de IA y crea **JARVIS.app** en `~/Applications`, así que podrás abrir JARVIS desde Launchpad o Spotlight.

> ¿Es la primera vez que usas `git`? macOS te ofrecerá instalar las *Command Line Tools*: acepta y vuelve a pegar el comando.

Para actualizar no tienes que hacer nada: JARVIS avisa cuando hay una versión nueva y se actualiza con un clic (o `git pull`).

### 🪟 Windows (recomendado: PowerShell + winget)

Abre **PowerShell** (no hace falta que sea como administrador) y pega:

```powershell
winget install -e --id Git.Git
```

Cierra y vuelve a abrir PowerShell, y pega:

```powershell
git clone https://github.com/alejandroacostaortega1-maker/JARVIS-private-AI.git "$HOME\JARVIS"
cd "$HOME\JARVIS"; powershell -ExecutionPolicy Bypass -File install.ps1
```

`install.ps1` instala con **winget** lo que falte (Python 3.12 y Ollama), prepara el entorno, descarga el modelo y crea un acceso directo **JARVIS** en el Escritorio y en el menú Inicio. Si prefieres no usar la terminal, descarga el ZIP (*Code › Download ZIP*), descomprímelo y haz doble clic en **`install.bat`**.

JARVIS te avisará de cada versión nueva y se actualizará con un clic.

### 🐧 Linux

```bash
sudo apt install git python3.12 python3.12-venv libportaudio2   # o el equivalente de tu distro
git clone https://github.com/alejandroacostaortega1-maker/JARVIS-private-AI.git ~/JARVIS
cd ~/JARVIS && bash install.sh
```

<details>
<summary>Instalación en un solo comando (sin git) y opciones</summary>

```bash
# macOS / Linux
curl -fsSL https://raw.githubusercontent.com/alejandroacostaortega1-maker/JARVIS-private-AI/HEAD/instalar_jarvis.py | python3 -
```
```powershell
# Windows (requiere Python)
python -c "import urllib.request as u;exec(u.urlopen('https://raw.githubusercontent.com/alejandroacostaortega1-maker/JARVIS-private-AI/HEAD/instalar_jarvis.py').read())"
```
Opciones: `bash install.sh --no-model` · `install.ps1 -NoModel` · `bash install.sh --check` (solo comprueba).
Ejecutable de Windows: `.venv\Scripts\python -m pip install pyinstaller` y `.venv\Scripts\python -m PyInstaller --noconfirm --clean jarvis.spec`.
</details>

### Requisitos

| | Mínimo | Recomendado |
|---|---|---|
| Python | 3.10 | 3.12 |
| RAM | 8 GB | 16 GB |
| Disco | 5 GB | 8 GB |
| IA local | [Ollama](https://ollama.com/download) + `qwen2.5:3b` | GPU NVIDIA o Apple Silicon |

---

## ✨ Funciones

| | |
|---|---|
| 🎙️ **Conversación continua** | «Hey Jarvis» una sola vez y sigues hablando. Tras **10 s de silencio** vuelve a modo espera. |
| 🔵 **Estado siempre visible** | *En espera · Escuchando · Procesando · Hablando*, con pitidos al empezar y terminar. |
| 🔇 **Sin eco** | El micrófono se ignora mientras JARVIS habla, así no se responde a sí mismo. |
| 🧠 **Memoria de 2 horas** | Ventana deslizante + resumen progresivo en segundo plano: coherente sin disparar tokens ni latencia. |
| 🎓 **Moodle** | Tareas, entregas y avisos. Errores claros (URL, usuario, contraseña, servidor, SSO). Te lo lee en voz alta. |
| ✉️ **Correo y teléfono** | IMAP/SMTP con ajustes rápidos para Gmail, iCloud, Yahoo y Outlook. «Lee el último correo». |
| 🗣️ **Voces** | Mujer, Hombre, **Robot** e importación de voces Piper (offline) o Edge TTS. |
| ⚙️ **Ajustes completos** | Voz, asistente, audio, interfaz y sistema. Exportar, importar y restaurar. |
| 🤖 **Tu propia IA** | Modelo local con Ollama o **tu API** (OpenAI, Claude, Gemini, Groq, OpenRouter, Mistral, DeepSeek…), desde la pestaña **General**. |
| ⚡ **Rápido** | La interfaz aparece al instante y va a 60 fps; la voz termina de cargar en segundo plano. |
| 🔄 **Se actualiza solo** | Avisa de cada versión nueva y se actualiza con un clic, conservando tu configuración y tu agenda. |
| 🔐 **Privado y seguro** | IA y transcripción en local. Contraseñas en el **llavero del sistema**, nunca en archivos. |

### Ejemplos de órdenes

> *qué tengo hoy* · *resúmeme Moodle* · *qué avisos tengo* · *lee el último correo* · *cuál es mi teléfono* · *apúntame estudiar el jueves a las 6* · *qué tiempo hace* · *abre Steam* · *ponme lo-fi en YouTube* · *gracias Jarvis* (cierra la conversación)

---

## 📸 Capturas

<p align="center"><img src="docs/img/hud.jpg" alt="Panel principal de JARVIS" width="100%"></p>

| Moodle: tareas, entregas y avisos | Ajustes de voz |
|---|---|
| <img src="docs/img/moodle.jpg" alt="Cuenta de Moodle con tareas y avisos"> | <img src="docs/img/ajustes-voz.jpg" alt="Panel de ajustes con las voces Mujer, Hombre y Robot"> |

---

## 🚀 Primer arranque

1. Acepta el permiso de **micrófono**.
2. Pulsa **Moodle** y vincula tu cuenta. Si tu centro entra con Microsoft/Google, pega el enlace de *Calendario › Exportar calendario*.
3. Pulsa **Correo**, elige tu proveedor y usa una **contraseña de aplicación**.
4. ¿Prefieres otro modelo? En la pestaña **General › Modelo de IA** elige *Mi API*, pega tu clave y pulsa *Probar y guardar*.
5. En **⚙ Ajustes** (o `Ctrl/Cmd + ,`) elige voz, nombre, ciudad del tiempo y demás preferencias.

Todo se configura desde la app. Si lo prefieres, también puedes usar variables de entorno: copia [`.env.example`](.env.example) como `.env`.

---

## 🛠 Solución de problemas

| Problema | Solución |
|---|---|
| No me oye | ⚙ › Audio y micrófono › *Probar micrófono*. En macOS: Ajustes del Sistema › Privacidad › Micrófono. |
| Se activa solo | Baja la *sensibilidad de activación* o sube el *umbral de detección de voz*. |
| Me corta al hablar | Sube *Pausa que cierra tu frase* (p. ej. 1,6 s). |
| «Usuario o contraseña de Moodle incorrectos» | Compruébalo en la web; usa 👁 para ver lo que has escrito. |
| «Tu Moodle usa inicio de sesión externo» | Usa el enlace iCal de *Calendario › Exportar calendario*. |
| Gmail / iCloud / Outlook rechaza la contraseña | Necesitas una **contraseña de aplicación**: el aviso del proveedor te dice dónde crearla. |
| No habla | Las voces Edge necesitan internet; sin conexión importa una voz Piper (`pip install piper-tts`). |
| Falla `sounddevice` / PortAudio | macOS: `brew install portaudio` · Linux: `sudo apt install libportaudio2`. |
| Ollama no responde | `ollama serve` y `ollama pull qwen2.5:3b`. |
| «Desarrollador no identificado» en macOS | Clic derecho sobre JARVIS.app › **Abrir** (solo la primera vez). |

Registros: `~/Library/Logs/JARVIS.log` (macOS). Si nada de esto lo arregla, [abre una incidencia](https://github.com/alejandroacostaortega1-maker/JARVIS-private-AI/issues/new/choose).

---

## 🔐 Privacidad

- Voz, transcripción e IA se procesan **en tu ordenador**. Solo salen a internet: síntesis de voz Edge TTS, el tiempo (Open-Meteo), Moodle, tu servidor de correo y, si la activas, tu API de IA.
- Las contraseñas y claves de API van al **llavero del sistema** (Keychain, Administrador de credenciales de Windows o Secret Service). Nunca se guardan en el proyecto ni se envían a la interfaz.
- `.gitignore` excluye todos tus datos personales. Para informar de una vulnerabilidad, consulta [SECURITY.md](SECURITY.md).

---

## 🧪 Desarrollo

```bash
python tests/test_voice_session.py   # flujo de voz y cierre a los 10 s (audio simulado)
python tests/test_memory.py          # 2 horas de conversación simuladas
python tests/test_moodle.py          # contra un servidor Moodle falso local
python tests/test_mail_phone.py      # correo (IMAP/SMTP simulados) y teléfono
python tests/test_updater.py         # actualizaciones por zip y por git pull
python tests/test_ai_api.py          # API propia (formatos OpenAI y Claude, servidores falsos)
python tests/test_estres.py          # 10 pruebas de estrés: voz, órdenes, memoria, APIs, Moodle, agenda, ajustes, seguridad e interfaz
```

Las pruebas se ejecutan automáticamente en cada *push* con GitHub Actions. Consulta [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md) y [CONTRIBUTING.md](CONTRIBUTING.md).

## 📄 Licencia

[MIT](LICENSE). Proyecto personal sin relación con Marvel, Disney ni Microsoft.
