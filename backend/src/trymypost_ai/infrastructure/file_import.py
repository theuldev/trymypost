"""Size and container validation for user supplied RAG documents."""

from __future__ import annotations

import io
import zipfile

MAX_DOCUMENT_BYTES = 25 * 1024 * 1024
MAX_DOCX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024


class DocumentImportError(ValueError):
    def __init__(self, detail: str, status_code: int = 400):
        super().__init__(detail)
        self.status_code = status_code


def extract_document_text(filename: str, raw: bytes) -> str:
    """Validate the selected format/container before extracting any content."""
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise DocumentImportError("Arquivo excede o limite de 25 MiB", status_code=413)
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()

    if ext in ("txt", "md", "markdown"):
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DocumentImportError("Arquivo de texto deve ser UTF-8") from exc

    if ext == "pdf":
        if not raw.startswith(b"%PDF-") or b"%%EOF" not in raw[-1024:]:
            raise DocumentImportError("Não foi possível ler o PDF")
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(raw), strict=True)
            if reader.is_encrypted:
                raise DocumentImportError("PDF protegido por senha não é suportado")
            return "\n\n".join(page.extract_text() or "" for page in reader.pages)
        except DocumentImportError:
            raise
        except Exception as exc:
            raise DocumentImportError("Não foi possível ler o PDF") from exc

    if ext == "docx":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                names = set(archive.namelist())
                if (
                    "[Content_Types].xml" not in names
                    or "word/document.xml" not in names
                    or sum(info.file_size for info in archive.infolist())
                    > MAX_DOCX_UNCOMPRESSED_BYTES
                    or archive.testzip() is not None
                ):
                    raise DocumentImportError("Não foi possível ler o DOCX")
            from docx import Document
            from docx.text.paragraph import Paragraph

            document = Document(io.BytesIO(raw))
            roots = [section.header._element for section in document.sections]
            roots.append(document.element.body)
            roots.extend(section.footer._element for section in document.sections)
            paragraphs = (
                Paragraph(element, document).text.strip()
                for root in roots
                for element in root.iter()
                if element.tag.endswith("}p")
            )
            return "\n\n".join(text for text in paragraphs if text)
        except DocumentImportError:
            raise
        except Exception as exc:
            raise DocumentImportError("Não foi possível ler o DOCX") from exc

    raise DocumentImportError("Formato não suportado. Use .txt, .md, .pdf ou .docx")
