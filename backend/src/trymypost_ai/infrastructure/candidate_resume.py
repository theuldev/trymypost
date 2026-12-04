"""Retain the original resume for explicitly selected application uploads."""
import base64
import io
from pathlib import Path
from uuid import UUID, uuid4
import zipfile
import sys
import re
from xml.sax.saxutils import escape

from fastapi import HTTPException

from trymypost_ai.infrastructure.config import APP_DATA_DIR
from trymypost_ai.infrastructure.file_import import MAX_DOCUMENT_BYTES


def resume_directory() -> Path:
    """Private storage for resumes. Deliberately NOT under the public ``/media`` mount."""
    return APP_DATA_DIR / "private" / "candidate-resumes"


def _legacy_resume_directory() -> Path:
    return APP_DATA_DIR / "media" / "candidate-resumes"


def move_legacy_resumes() -> int:
    """Move resumes written by older versions out of the public media directory.

    Only files named like a resume id (a UUID) are moved, an existing private file
    is never overwritten, and running it again is harmless. Returns how many moved.
    """
    legacy = _legacy_resume_directory()
    if not legacy.is_dir():
        return 0
    target = resume_directory()
    moved = 0
    for path in legacy.iterdir():
        try:
            identifier = str(UUID(path.name))
        except ValueError:
            continue
        if not path.is_file() or identifier != path.name:
            continue
        destination = target / identifier
        if destination.exists():
            continue
        target.mkdir(parents=True, exist_ok=True)
        path.replace(destination)
        moved += 1
    return moved


def resume_text(metadata: dict | None) -> str:
    """Extract evidence from the currently attached resume, without embeddings."""
    if not metadata:
        return ""
    from trymypost_ai.infrastructure.file_import import extract_document_text

    identifier = str(UUID(metadata["id"]))
    path = resume_directory() / identifier
    with path.open("rb") as file:
        raw = file.read(MAX_DOCUMENT_BYTES + 1)
    return extract_document_text(metadata["filename"], raw).strip()

CHUNK_BYTES = 192 * 1024


def registered_resume(title: str, content: str, document_id: str, original: dict | None) -> dict:
    if original:
        identifier = str(UUID(original["id"]))
        try:
            raw = (resume_directory() / identifier).read_bytes()
        except OSError as exc:
            raise HTTPException(404, "O arquivo original do currículo está indisponível.") from exc
        metadata = store_resume(original["filename"], raw)
    else:
        if not content.strip():
            raise HTTPException(422, "O currículo cadastrado não contém texto.")
        metadata = store_resume(f"{Path(title).stem}.pdf", resume_pdf(content))
    return {**metadata, "source_document_id": document_id, "generated_from_text": original is None}


def resume_pdf(content: str) -> bytes:
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph

    font = Path(__file__).resolve().parents[1] / "assets" / "Inter.ttf"
    if getattr(sys, "frozen", False):
        font = Path(sys._MEIPASS) / "business-assets" / "Inter.ttf"
    if "CandidateResume" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("CandidateResume", str(font)))
    body = ParagraphStyle("ResumeBody", fontName="CandidateResume", fontSize=9.5, leading=12.2, spaceAfter=3, alignment=TA_LEFT)
    heading = ParagraphStyle("ResumeHeading", parent=body, fontSize=11, leading=15, spaceBefore=9, spaceAfter=3, keepWithNext=True)
    name = ParagraphStyle("ResumeName", parent=body, fontSize=16, leading=21, spaceAfter=8, keepWithNext=True)
    role = ParagraphStyle("ResumeRole", parent=body, spaceAfter=1, keepWithNext=True)
    sections = {"resumo profissional", "experiência profissional", "experiências profissionais", "projetos relevantes", "educação", "formação", "habilidades técnicas", "idiomas", "experience", "education", "skills"}
    blocks = []
    for line in content.splitlines():
        line = line.strip()
        if not line:
            continue
        if not blocks:
            kind = "name"
        elif line.casefold() in sections:
            kind = "section"
        elif re.match(r"^(tel|telefone|e-mail|email|github|linkedin)\s*:", line, re.I):
            kind = "contact"
        elif re.search(r"\b(?:jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)/\d{4}|\b20\d{2}\s*[–—-]\s*(?:Atual|20\d{2})", line, re.I) or re.search(r"\s[–—-]\s[A-Z]{2}$", line):
            kind = "role"
        elif not line.startswith(("•", "-", "*")) and blocks[-1][1] == "role":
            kind = "role"
        elif not line.startswith(("•", "-", "*")) and blocks[-1][1] == "body":
            blocks[-1] = (blocks[-1][0] + " " + line, "body")
            continue
        else:
            kind = "body"
        blocks.append((line, kind))
    styles = {"name": name, "section": heading, "role": role, "body": body, "contact": body}
    paragraphs = [Paragraph(escape(text), styles[kind]) for text, kind in blocks]
    output = io.BytesIO()
    document = SimpleDocTemplate(output, pagesize=A4, rightMargin=42, leftMargin=42, topMargin=38, bottomMargin=38)
    document.build(paragraphs)
    return output.getvalue()


def store_resume(filename: str, raw: bytes) -> dict:
    filename = Path(filename.replace("\\", "/")).name
    extension = Path(filename).suffix.lower()
    valid = extension == ".pdf" and raw.startswith(b"%PDF-")
    if extension == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                valid = "word/document.xml" in archive.namelist()
        except zipfile.BadZipFile:
            valid = False
    if not valid:
        raise HTTPException(422, "Selecione um currículo PDF ou DOCX válido.")
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise HTTPException(413, "Arquivo excede o limite de 25 MiB.")
    identifier = str(uuid4())
    directory = resume_directory()
    directory.mkdir(parents=True, exist_ok=True)
    temporary = directory / f"{identifier}.tmp"
    temporary.write_bytes(raw)
    temporary.replace(directory / identifier)
    return {"id": identifier, "filename": filename, "size": len(raw), "mime_type": (
        "application/pdf" if extension == ".pdf" else
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )}


def resume_chunk(metadata: dict | None, resume_id: str, offset: int) -> dict:
    if not metadata or metadata["id"] != resume_id:
        raise HTTPException(409, "O currículo mudou. Atualize o perfil na extensão.")
    try:
        identifier = str(UUID(resume_id))
        with (resume_directory() / identifier).open("rb") as file:
            if offset < 0 or offset >= metadata["size"]:
                raise HTTPException(416, "Posição inválida no currículo.")
            file.seek(offset)
            raw = file.read(CHUNK_BYTES)
    except (OSError, ValueError) as exc:
        raise HTTPException(404, "Selecione novamente o arquivo do currículo no perfil.") from exc
    if not raw:
        raise HTTPException(404, "Arquivo do currículo incompleto.")
    return {**metadata, "offset": offset, "next_offset": offset + len(raw), "data": base64.b64encode(raw).decode("ascii")}


def remove_resume(metadata: dict | None) -> None:
    if not metadata:
        return
    try:
        identifier = str(UUID(metadata["id"]))
        (resume_directory() / identifier).unlink(missing_ok=True)
    except (OSError, ValueError):
        # An in-flight file read can temporarily prevent cleanup on Windows.
        pass
