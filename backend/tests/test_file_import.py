from __future__ import annotations

from io import BytesIO

import pytest
from docx import Document
from pypdf import PdfWriter

from trymypost_ai.infrastructure.file_import import (
    MAX_DOCUMENT_BYTES,
    DocumentImportError,
    extract_document_text,
)


def _pdf_bytes() -> bytes:
    output = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.write(output)
    return output.getvalue()


def _docx_bytes() -> bytes:
    output = BytesIO()
    document = Document()
    document.add_paragraph("Resume contents")
    document.save(output)
    return output.getvalue()


def test_extracts_utf8_text_and_rejects_invalid_encoding() -> None:
    assert extract_document_text("resume.md", "Olá experiência".encode()) == "Olá experiência"
    with pytest.raises(DocumentImportError, match="UTF-8"):
        extract_document_text("resume.txt", b"\xff\xfe")


def test_accepts_valid_pdf_and_rejects_bad_or_truncated_pdf() -> None:
    assert extract_document_text("resume.pdf", _pdf_bytes()) == ""
    for data in (b"not a PDF", b"%PDF-1.7\ntruncated"):
        with pytest.raises(DocumentImportError, match="PDF"):
            extract_document_text("resume.pdf", data)


def test_accepts_valid_docx_and_rejects_malformed_zip_or_missing_document() -> None:
    assert extract_document_text("resume.docx", _docx_bytes()) == "Resume contents"
    with pytest.raises(DocumentImportError, match="DOCX"):
        extract_document_text("resume.docx", b"PK\x03\x04malformed")

    output = BytesIO()
    from zipfile import ZipFile

    with ZipFile(output, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
    with pytest.raises(DocumentImportError, match="DOCX"):
        extract_document_text("resume.docx", output.getvalue())


def test_enforces_supported_types_and_twenty_five_mib_boundary() -> None:
    with pytest.raises(DocumentImportError, match="Formato não suportado"):
        extract_document_text("resume.exe", b"text")
    assert len(extract_document_text("large.txt", b"a" * MAX_DOCUMENT_BYTES)) == MAX_DOCUMENT_BYTES
    with pytest.raises(DocumentImportError) as error:
        extract_document_text("large.txt", b"a" * (MAX_DOCUMENT_BYTES + 1))
    assert error.value.status_code == 413


def test_extracts_docx_table_and_header_text() -> None:
    output = BytesIO()
    document = Document()
    document.sections[0].header.paragraphs[0].text = "Ana Example · ana@example.com"
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Experience"
    table.cell(0, 1).text = "Engineer at Example Ltd, 2020–2024"
    document.save(output)

    text = extract_document_text("resume.docx", output.getvalue())
    assert "ana@example.com" in text
    assert "Engineer at Example Ltd" in text
