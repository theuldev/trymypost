import pytest
import json
from langchain_core.runnables import RunnableLambda

from trymypost_ai.application.services.autofill_suggestion_service import suggest_answers
from trymypost_ai.transport.http.schemas.autofill import AutofillSuggestionRequest


@pytest.mark.asyncio
@pytest.mark.parametrize("extension", ["docx", "pdf"])
async def test_suggestions_read_attached_resume_without_search_results(monkeypatch, tmp_path, extension):
    import io
    from types import SimpleNamespace
    from trymypost_ai.infrastructure import candidate_resume
    from trymypost_ai.application.services import autofill_suggestion_service as service

    monkeypatch.setattr(candidate_resume, "APP_DATA_DIR", tmp_path)
    output = io.BytesIO()
    fact = "English proficiency: Fluent. Developed Python APIs at Example Company."
    if extension == "docx":
        from docx import Document
        document = Document()
        document.add_paragraph("Candidate resume. " * 60)
        document.add_paragraph(fact)
        document.save(output)
    else:
        from reportlab.pdfgen import canvas
        document = canvas.Canvas(output)
        document.drawString(40, 760, fact)
        document.save()
    resume = candidate_resume.store_resume(f"resume.{extension}", output.getvalue())
    fields = "full_name email phone city state country desired_position salary_min salary_max salary_currency availability work_mode linkedin_url github_url portfolio_url created_at updated_at".split()
    profile = SimpleNamespace(**dict.fromkeys(fields), id="profile", resume_file=resume,
                              education=[], experiences=[], projects=[], skills=[])

    async def search(*_args, **_kwargs):
        raise RuntimeError("Embeddings unavailable")

    monkeypatch.setattr(service.rag_service, "search", search)
    request = AutofillSuggestionRequest(page_url="https://example.test/job", questions=[
        {"id": "english", "label": "English proficiency?", "type": "radio", "options": ["Beginner", "Fluent"]},
        {"id": "consent", "label": "Do you authorize recording?", "type": "radio", "options": ["Yes", "No"]},
    ])
    prompts = []

    async def respond(prompt):
        prompts.append(prompt.to_string())
        return json.dumps({"answers": [{"id": "english", "answer": "Fluent", "supported": True}]})

    response = await suggest_answers(request, profile, object(), RunnableLambda(respond))
    assert len(prompts) == 1
    assert fact in prompts[0]
    assert response.answers[0].answer == "Fluent"
    assert response.answers[0].sources == [f"resume.{extension}"]
    assert response.answers[1].answer is None


@pytest.mark.asyncio
async def test_manual_attestation_has_no_suggestion():
    class Profile:
        full_name = email = phone = city = state = country = None
        desired_position = salary_min = salary_max = salary_currency = availability = work_mode = None
        linkedin_url = github_url = portfolio_url = None
        education = experiences = projects = skills = []
        id = "profile"
        created_at = updated_at = None

    request = AutofillSuggestionRequest(
        page_url="https://example.test/job",
        questions=[{"id": "q1", "label": "Você aceita os termos de privacidade?", "type": "checkbox", "options": ["Sim"]}],
    )
    response = await suggest_answers(request, Profile(), object(), None)
    assert response.answers[0].answer is None
    assert response.answers[0].supported is False


@pytest.mark.asyncio
@pytest.mark.parametrize("resume_file", [None, {"id": "00000000-0000-0000-0000-000000000001", "filename": "missing.pdf"}])
async def test_choice_requires_exact_option_and_preserves_missing_evidence(monkeypatch, resume_file):
    from trymypost_ai.application.services import autofill_suggestion_service as service

    class Profile:
        full_name = email = phone = city = state = country = None
        desired_position = salary_min = salary_max = salary_currency = availability = work_mode = None
        linkedin_url = github_url = portfolio_url = None
        education = experiences = projects = []
        skills = ["Python"]
        id = "profile"
        created_at = updated_at = None

    async def search(*_args, **_kwargs):
        return [{"title": "Currículo", "content": "Projeto com APIs em Python"}]

    monkeypatch.setattr(service.rag_service, "search", search)
    profile = Profile()
    profile.resume_file = resume_file
    request = AutofillSuggestionRequest(
        page_url="https://example.test/job",
        questions=[
            {"id": "q1", "label": "Você já fez projetos com Python?", "type": "select", "options": ["Sim", "Não"]},
            {"id": "q2", "label": "Quantos anos de experiência com Rust?", "type": "text"},
        ],
    )

    async def respond(_prompt):
        return json.dumps({"answers": [
            {"id": "q1", "answer": "Sim", "supported": True},
            {"id": "q2", "answer": "5 anos", "supported": False},
        ]})

    response = await suggest_answers(request, profile, object(), RunnableLambda(respond))
    assert response.answers[0].answer == "Sim"
    assert response.answers[0].sources == ["Currículo"]
    assert response.answers[1].answer is None
