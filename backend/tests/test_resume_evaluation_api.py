from io import BytesIO
import sqlite3

from docx import Document
from pypdf import PdfWriter

API = "/api/v1/resume-evaluation"


def test_preview_returns_readable_text_without_indexing(api_client, monkeypatch):
    from trymypost_ai.application.rag import service as rag_service

    async def forbidden(*args, **kwargs):
        raise AssertionError("preview must not index")

    monkeypatch.setattr(rag_service, "add_document", forbidden)
    response = api_client.post(f"{API}/preview", files={"file": ("resume.txt", b"Experience\nEngineer at Example Ltd\n2020 - present")})
    assert response.status_code == 200
    assert response.json()["readable"] is True
    assert "Engineer" in response.json()["text"]


def test_image_only_pdf_has_no_readable_score(api_client):
    output = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.write(output)
    response = api_client.post(f"{API}/preview", files={"file": ("scan.pdf", output.getvalue())})
    assert response.status_code == 200
    assert response.json()["readable"] is False
    assert response.json()["warnings"]


def test_garbled_preview_cannot_be_confirmed_as_readable(api_client):
    text = "experience engineer skills contact result " + "�" * 30
    response = api_client.post(f"{API}/preview", files={"file": ("resume.txt", text.encode("utf-8"))})
    assert response.status_code == 200
    assert response.json()["readable"] is False


def test_preview_rejects_oversize_and_missing_document(api_client):
    response = api_client.post(f"{API}/preview", files={"file": ("resume.txt", b"a" * (25 * 1024 * 1024 + 1))})
    assert response.status_code == 413
    assert api_client.get(f"{API}/documents/missing/preview").status_code == 404


def test_preview_rejects_password_protected_pdf(api_client):
    output = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.encrypt("secret")
    writer.write(output)
    response = api_client.post(f"{API}/preview", files={"file": ("locked.pdf", output.getvalue())})
    assert response.status_code == 400
    assert "senha" in response.json()["detail"].lower()


def test_saved_document_preview_reads_sqlite_without_embeddings(api_client, test_db_path, monkeypatch):
    from trymypost_ai.application.rag import service as rag_service

    api_client.get(f"{API}/documents")
    with sqlite3.connect(test_db_path) as connection:
        connection.execute("INSERT INTO rag_documents (id,title,content,chunk_count,embedding_model,vector_dim,source,user_id) VALUES (?,?,?,?,?,?,?,?)", ("saved-1", "Resume", "Experience: Engineer at Example Ltd, 2020 - present", 0, "local", 1, "document", api_client.user_id))

    async def forbidden(*args, **kwargs):
        raise AssertionError("embeddings accessed")

    monkeypatch.setattr(rag_service, "ensure_vector_store", forbidden)
    response = api_client.get(f"{API}/documents/saved-1/preview")
    assert response.status_code == 200
    assert response.json()["readable"] is True
    assert "Engineer" in response.json()["text"]


def test_table_docx_is_readable(api_client):
    output = BytesIO()
    document = Document()
    table = document.add_table(rows=1, cols=1)
    table.cell(0, 0).text = "Experience: Engineer at Example Ltd from 2020 to 2024"
    document.save(output)
    response = api_client.post(f"{API}/preview", files={"file": ("resume.docx", output.getvalue())})
    assert response.status_code == 200
    assert response.json()["readable"] is True


def test_evaluate_serializes_grounded_score_and_separate_job_coverage(api_client):
    text = "Ana Example\nana@example.com\nExperience\nEngineer | Example Ltd | 2020 - present\nBuilt Python APIs for internal teams.\nEducation\nComputer Science\nSkills\nPython"
    response = api_client.post(f"{API}/evaluate", json={"text": text, "job_description": "Required: Python. Nice to have: Kubernetes."})
    assert response.status_code == 200
    result = response.json()
    assert result["score"] is not None
    assert result["rubric_version"]
    assert len(result["criteria"]) == 6
    assert result["job_coverage"]["score"] == 67
    for criterion in result["criteria"]:
        for evidence in criterion["evidence"]:
            assert text[evidence["start"]:evidence["end"]] == evidence["text"]
    assert api_client.post(f"{API}/evaluate", json={"text": text}).json()["score"] == result["score"]


def test_evaluate_unreadable_text_has_no_score(api_client):
    response = api_client.post(f"{API}/evaluate", json={"text": "� �"})
    assert response.status_code == 200
    assert response.json()["score"] is None
    assert response.json()["warnings"]


def test_local_evaluation_accepts_text_longer_than_provider_limit(api_client):
    text = "Experience\n" + ("Built Python services.\n" * 13_000)
    assert len(text) > 250_000
    response = api_client.post(f"{API}/evaluate", json={"text": text})
    assert response.status_code == 200
    assert response.json()["score"] is not None


def test_saved_resume_list_uses_sqlite_without_vector_store(api_client, monkeypatch):
    from trymypost_ai.application.rag import service as rag_service

    async def forbidden(*args, **kwargs):
        raise AssertionError("vector store accessed")

    monkeypatch.setattr(rag_service, "ensure_vector_store", forbidden)
    response = api_client.get(f"{API}/documents")
    assert response.status_code == 200
    assert response.json() == []


def test_improvements_rejects_unrequested_or_invalid_provider_content(api_client, monkeypatch):
    from trymypost_ai.application.services.llm_service import LLMService
    from trymypost_ai.infrastructure.db.repositories.app_settings_repository import AppSettingsRepository

    text = "Ana Example\nana@example.com\nExperience\nEngineer at Example Ltd, 2020 - present\nBuilt Python APIs for internal teams.\nEducation\nComputer Science\nSkills\nPython"
    findings = api_client.post(f"{API}/evaluate", json={"text": text}).json()["findings"]
    response = api_client.post(f"{API}/improvements", json={"text": text, "findings": findings})
    assert response.status_code == 503

    async def fake_settings(*args, **kwargs):
        return object()

    class FakeLLM:
        async def ainvoke(self, *_args, **_kwargs):
            return type("Response", (), {"content": '{"suggestions":[{"criterion":"experience","example":"Led a team of 20 at Google"}]}'})()

    monkeypatch.setattr(AppSettingsRepository, "get_for_use", fake_settings)
    monkeypatch.setattr(LLMService, "create_llm", lambda *_args: FakeLLM())
    response = api_client.post(f"{API}/improvements", json={"text": text, "findings": findings})
    assert response.status_code == 502
    assert response.json()["detail"] == "resume_improvements_invalid"
