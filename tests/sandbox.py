"""Redirige todos los archivos de datos de JARVIS a una carpeta temporal para que las pruebas
no toquen tu configuración, tu agenda ni tus contraseñas reales."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["NO_PROXY"] = "*"
os.environ["no_proxy"] = "*"
for var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
    os.environ.pop(var, None)

import agenda_bridge as agb  # noqa: E402
import comms_hub as chub  # noqa: E402
import document_engine as doceng  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="jarvis_test_"))
agb.BASE_DIR = TMP
agb.AGENDA_DIR = TMP / "AGENDA"
agb.AGENDA_FILE = agb.AGENDA_DIR / "agenda_unificada.json"
agb.LEGACY_AGENDA_FILE = agb.AGENDA_DIR / "agenda.json"
agb.MOODLE_NOTICES_FILE = agb.AGENDA_DIR / "moodle_notices.json"
agb.CONFIG_FILE = TMP / "config_jarvis.json"
agb.SECRETS_FILE = TMP / ".secrets_store.json"
agb.KEYRING_SERVICE = "JARVIS-Assistant-TEST"
doceng.BASE_DIR = TMP
doceng.ASIGNATURAS_DIR = TMP / "Asignaturas"
chub.CONTACTS_FILE = TMP / "contacts.json"
chub.MOBILE_TOKEN_FILE = TMP / "mobile_token.txt"

import jarvis  # noqa: E402,F401
