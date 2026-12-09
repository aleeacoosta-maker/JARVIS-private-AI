import datetime
import re
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
ASIGNATURAS_DIR = BASE_DIR / "Asignaturas"


def _safe_folder_name(name: str, fallback: str = "General") -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", (name or "").strip())
    clean = re.sub(r"\s+", " ", clean).strip(" .")
    return clean[:70] or fallback


def ensure_activity_workspace(activity: dict[str, Any]) -> dict[str, str]:
    """Crea Asignaturas/<Asignatura>/<Nombre>/Enunciado y Trabajo y actualiza enunciado.txt si se enriquece."""
    subj = _safe_folder_name(activity.get("subject") or "Sin_Asignatura", "Sin_Asignatura")
    title = _safe_folder_name(activity.get("title") or activity.get("text") or "Actividad", "Actividad")

    act_root = ASIGNATURAS_DIR / subj / title
    enunciado_dir = act_root / "Enunciado"
    trabajo_dir = act_root / "Trabajo"

    enunciado_dir.mkdir(parents=True, exist_ok=True)
    trabajo_dir.mkdir(parents=True, exist_ok=True)

    enunciado_txt = enunciado_dir / "enunciado.txt"
    detail_str = str(activity.get("detail") or activity.get("description") or "").strip()
    lines = [
        f"ASIGNATURA: {activity.get('subject') or 'Sin especificar'}",
        f"ACTIVIDAD: {activity.get('title') or activity.get('text') or ''}",
        f"TIPO: {activity.get('kind') or 'tarea'}",
        f"FECHA APERTURA: {activity.get('open_date') or 'No especificada'}",
        f"FECHA ENTREGA: {activity.get('due_date') or activity.get('date') or 'No especificada'}",
        f"ENLACE: {activity.get('url') or 'No disponible'}",
        "",
        "DESCRIPCIÓN / INSTRUCCIONES:",
        detail_str or "Sin descripción adicional en Moodle.",
    ]
    new_text = "\n".join(lines)
    if not enunciado_txt.exists():
        enunciado_txt.write_text(new_text, encoding="utf-8")
    elif detail_str:
        try:
            existing = enunciado_txt.read_text(encoding="utf-8", errors="ignore")
            if "Sin descripción adicional en Moodle." in existing:
                enunciado_txt.write_text(new_text, encoding="utf-8")
        except OSError:
            pass

    return {
        "root": str(act_root),
        "enunciado_dir": str(enunciado_dir),
        "trabajo_dir": str(trabajo_dir),
        "enunciado_txt": str(enunciado_txt),
    }


def save_activity_attachment(activity: dict[str, Any], filename: str, data: bytes) -> str:
    """Guarda un archivo adjunto descargado de Moodle dentro de Enunciado/ sin corromper nombres."""
    ws = ensure_activity_workspace(activity)
    safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", (filename or "adjunto.bin").strip()).strip(" .") or "adjunto.bin"
    dest = Path(ws["enunciado_dir"]) / safe_name
    if not dest.exists() or dest.stat().st_size != len(data):
        dest.write_bytes(data)
    return str(dest)


def extract_text_from_file(file_path: str, chunk_size: int = 3500) -> dict[str, Any]:
    """Extrae texto de PDF, DOCX, PPTX, XLSX, TXT o imagen (OCR) dividido en fragmentos."""
    clean_input = (file_path or "").strip().strip('"').strip("'")
    if not clean_input:
        return {"ok": False, "error": "Indica la ruta de un archivo para extraer su contenido.", "text": "", "chunks": []}

    p = Path(clean_input)
    if not p.is_file():
        return {"ok": False, "error": f"No existe el archivo: {clean_input}", "text": "", "chunks": []}

    ext = p.suffix.lower()
    raw_text = ""
    method = "texto"

    try:
        if ext in (".txt", ".md", ".sql", ".py", ".json", ".csv", ".html", ".xml"):
            raw_text = p.read_text(encoding="utf-8", errors="replace")

        elif ext == ".pdf":
            import fitz  # PyMuPDF

            with fitz.open(str(p)) as doc:
                pages = [page.get_text("text") for page in doc]
                raw_text = "\n\n".join(pages).strip()
                method = "PyMuPDF"
                if len(raw_text) < 40:
                    ocr_pages = []
                    for page in doc:
                        pix = page.get_pixmap(dpi=180)
                        ocr_pages.append(_ocr_image_bytes(pix.tobytes("png")))
                    ocr_joined = "\n".join(t for t in ocr_pages if t).strip()
                    if ocr_joined:
                        raw_text = ocr_joined
                        method = "PyMuPDF + OCR"

        elif ext == ".docx":
            import docx

            d = docx.Document(str(p))
            parts = [para.text for para in d.paragraphs if para.text.strip()]
            for tbl in d.tables:
                for row in tbl.rows:
                    parts.append(" | ".join(cell.text.strip() for cell in row.cells))
            raw_text = "\n".join(parts)
            method = "python-docx"

        elif ext == ".pptx":
            from pptx import Presentation

            prs = Presentation(str(p))
            slides_txt = []
            for idx, slide in enumerate(prs.slides, 1):
                st = [f"--- Diapositiva {idx} ---"]
                for shape in slide.shapes:
                    if hasattr(shape, "text") and shape.text.strip():
                        st.append(shape.text.strip())
                slides_txt.append("\n".join(st))
            raw_text = "\n\n".join(slides_txt)
            method = "python-pptx"

        elif ext in (".xlsx", ".xlsm"):
            import openpyxl

            wb = openpyxl.load_workbook(str(p), data_only=True, read_only=True)
            try:
                sheets_txt = []
                for name in wb.sheetnames:
                    ws = wb[name]
                    rows = [f"=== Hoja: {name} ==="]
                    for r in ws.iter_rows(values_only=True):
                        vals = [str(v) if v is not None else "" for v in r]
                        if any(vals):
                            rows.append(" | ".join(vals))
                    sheets_txt.append("\n".join(rows))
                raw_text = "\n\n".join(sheets_txt)
                method = "openpyxl"
            finally:
                wb.close()

        elif ext in (".png", ".jpg", ".jpeg", ".bmp", ".webp"):
            raw_text = _ocr_image_bytes(p.read_bytes())
            method = "OCR"

        else:
            return {"ok": False, "error": f"Formato no soportado aún: {ext}", "text": "", "chunks": []}

    except ImportError as ie:
        return {"ok": False, "error": f"Falta librería Python para {ext}: {ie}", "text": "", "chunks": []}
    except Exception as e:
        return {"ok": False, "error": f"Error leyendo {p.name}: {e}", "text": "", "chunks": []}

    clean = re.sub(r"\n{3,}", "\n\n", raw_text).strip()
    chunks = [clean[i:i + chunk_size] for i in range(0, len(clean), chunk_size)] if clean else []
    return {
        "ok": True,
        "file": p.name,
        "method": method,
        "chars": len(clean),
        "chunks_count": len(chunks),
        "text": clean,
        "chunks": chunks,
    }


def _ocr_image_bytes(img_bytes: bytes) -> str:
    try:
        import io

        import pytesseract
        from PIL import Image

        img = Image.open(io.BytesIO(img_bytes))
        return pytesseract.image_to_string(img, lang="spa+eng").strip()
    except Exception:
        return ""


def _unique_output_path(folder: Path, base_name: str, ext: str) -> Path:
    stem = _safe_folder_name(base_name, "Entrega")
    candidate = folder / f"{stem}{ext}"
    counter = 1
    while candidate.exists():
        candidate = folder / f"{stem}_v{counter}{ext}"
        counter += 1
    return candidate


def generate_deliverable(activity: dict[str, Any], fmt: str, content_body: str, author: str = "Alumno") -> dict[str, Any]:
    """Genera DOCX, PPTX, SQL o TXT dentro de Trabajo/ sin sobrescribir archivos existentes."""
    ws = ensure_activity_workspace(activity)
    trabajo_dir = Path(ws["trabajo_dir"])
    title = activity.get("title") or activity.get("text") or "Actividad"
    subj = activity.get("subject") or "Módulo"
    fmt_clean = (fmt or "docx").lower().strip(".")

    try:
        if fmt_clean == "docx":
            import docx

            doc = docx.Document()
            doc.add_heading(title, level=0)
            p_meta = doc.add_paragraph()
            p_meta.add_run(
                f"Asignatura: {subj}  |  Autor: {author}  |  Fecha: {datetime.date.today().isoformat()}"
            ).italic = True
            doc.add_paragraph("")
            for block in (content_body or "").split("\n"):
                line = block.strip()
                if not line:
                    continue
                if line.startswith("## "):
                    doc.add_heading(line[3:], level=2)
                elif line.startswith("# "):
                    doc.add_heading(line[2:], level=1)
                elif line.startswith(("- ", "* ")):
                    doc.add_paragraph(line[2:], style="List Bullet")
                else:
                    doc.add_paragraph(line)
            out_path = _unique_output_path(trabajo_dir, title, ".docx")
            doc.save(str(out_path))
            return {"ok": True, "path": str(out_path), "format": "DOCX"}

        if fmt_clean == "pptx":
            from pptx import Presentation

            prs = Presentation()
            s0 = prs.slides.add_slide(prs.slide_layouts[0])
            s0.shapes.title.text = title
            s0.placeholders[1].text = f"{subj} · {author} · {datetime.date.today().isoformat()}"

            sections = [s.strip() for s in re.split(r"\n(?=#+\s)", content_body or "") if s.strip()]
            if not sections:
                sections = [content_body or "Desarrollo de la actividad"]

            if len(sections) > 1:
                s_idx = prs.slides.add_slide(prs.slide_layouts[1])
                s_idx.shapes.title.text = "Índice de contenidos"
                tf = s_idx.placeholders[1].text_frame
                tf.clear()
                for sec in sections[:8]:
                    h_line = sec.splitlines()[0].lstrip("# ").strip()
                    p = tf.add_paragraph()
                    p.text = h_line

            for sec in sections[:12]:
                lines = [ln.strip() for ln in sec.splitlines() if ln.strip()]
                heading = lines[0].lstrip("# ").strip()
                body_lines = lines[1:] or ["Puntos clave desarrollados."]
                sl = prs.slides.add_slide(prs.slide_layouts[1])
                sl.shapes.title.text = heading[:80]
                tf = sl.placeholders[1].text_frame
                tf.clear()
                for bl in body_lines[:8]:
                    p = tf.add_paragraph()
                    p.text = bl.lstrip("-* ").strip()

            s_end = prs.slides.add_slide(prs.slide_layouts[1])
            s_end.shapes.title.text = "Conclusión"
            s_end.placeholders[1].text = f"Trabajo generado para {subj}. Revisar antes de entregar en Moodle."

            out_path = _unique_output_path(trabajo_dir, title, ".pptx")
            prs.save(str(out_path))
            return {"ok": True, "path": str(out_path), "format": "PPTX"}

        ext = ".sql" if fmt_clean == "sql" else ".txt"
        out_path = _unique_output_path(trabajo_dir, title, ext)
        out_path.write_text(content_body or "", encoding="utf-8")
        return {"ok": True, "path": str(out_path), "format": ext.upper().lstrip(".")}

    except ImportError as ie:
        return {"ok": False, "error": f"Instala la librería requerida: {ie}"}
    except Exception as e:
        return {"ok": False, "error": f"Error generando documento: {e}"}


def list_activity_files(activity: dict[str, Any]) -> dict[str, Any]:
    ws = ensure_activity_workspace(activity)
    enun_dir = Path(ws["enunciado_dir"])
    trab_dir = Path(ws["trabajo_dir"])
    enun_files = sorted(f.name for f in enun_dir.iterdir() if f.is_file())
    trab_files = sorted(f.name for f in trab_dir.iterdir() if f.is_file())
    attachments = [
        {"name": f.name, "local_path": str(f)}
        for f in sorted(enun_dir.iterdir(), key=lambda x: x.name.lower())
        if f.is_file() and f.name.lower() != "enunciado.txt"
    ]
    return {
        "workspace": ws,
        "enunciado_files": enun_files,
        "trabajo_files": trab_files,
        "attachments": attachments,
    }
