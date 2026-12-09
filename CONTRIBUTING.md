# Cómo contribuir

¡Gracias por querer mejorar JARVIS! Estas son las pautas básicas.

## Preparar el entorno
```bash
git clone https://github.com/alejandroacostaortega1-maker/JARVIS-private-AI.git && cd JARVIS-private-AI
bash install.sh --no-model        # Windows: powershell -ExecutionPolicy Bypass -File install.ps1 -NoModel
source .venv/bin/activate
```

## Antes de abrir un pull request
1. Crea una rama: `git checkout -b mejora/descripcion-corta`.
2. Ejecuta las pruebas (no necesitan micrófono, Ollama ni internet):
   ```bash
   python tests/test_voice_session.py && python tests/test_memory.py \
     && python tests/test_moodle.py && python tests/test_mail_phone.py
   ```
3. Si añades una función, añade también su prueba en `tests/`.
4. Describe en el PR qué cambia y cómo lo has probado.

## Estilo
- Python 3.10+, tipado cuando aporte claridad, y textos de la interfaz en español.
- Nada de datos personales, contraseñas ni tokens en el código: usa el llavero (`agenda_bridge.set_secret`) o variables de entorno.
- Los errores que ve el usuario deben decir **qué** ha fallado y **cómo** arreglarlo.

## Informar de errores
Usa las [plantillas de incidencias](https://github.com/alejandroacostaortega1-maker/JARVIS-private-AI/issues/new/choose) e incluye tu sistema operativo, la versión de Python y las últimas líneas del registro. Quita antes cualquier dato personal.

Al participar aceptas el [código de conducta](CODE_OF_CONDUCT.md).
