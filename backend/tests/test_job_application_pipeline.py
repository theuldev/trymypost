"""Testes do pipeline de análise de candidatura (jobs) com LLM e RAG mockados.

O fluxo real (extração → RAG → compatibilidade → respostas → salário →
persistência) roda por completo; apenas o LLM (FakeListChatModel com
respostas fixas), o vector store (rag_service mockado) e o pg_notify são
substituídos. Os chunks simulam um currículo ingerido com metadata.
"""
import uuid
from datetime import datetime, timezone

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db.models.app_settings import AppSettings
from trymypost_ai.infrastructure.db.models.post import GenerationTask, PostStatus
from trymypost_ai.infrastructure.db.repositories.job_application_repository import JobApplicationRepository
from trymypost_ai.application.services import job_application_pipeline_service as jap
from trymypost_ai.application.rag import service as rag_service
from trymypost_ai.application.services.job_application_pipeline_service import (
    INSUFFICIENT_ANSWER,
    _compute_matching_skills,
    _normalize_extraction,
    _normalize_salary_range,
)

JOB_DESCRIPTION = (
    "Vaga para Desenvolvedor Backend .NET sênior. Requisitos: C#, ASP.NET Core, "
    "RabbitMQ, Docker, microsserviços. Desejável Kubernetes. Perguntas da "
    "candidatura: 'Descreva sua experiência com RabbitMQ.' e 'Por que você quer "
    "trabalhar conosco?' Faixa salarial: R$ 12.000 a R$ 16.000."
)

EXTRACTION_RESPONSE = {
    "job": {
        "title": "Desenvolvedor Backend .NET",
        "company": "Empresa X",
        "seniority": "Senior",
        "work_model": "hybrid",
        "location": "São Paulo",
        "contract_type": "CLT",
        "salary_raw": "R$ 12.000 - R$ 16.000",
        "salary_range": {"min": 12000, "max": 16000, "currency": "BRL"},
        "benefits": ["Plano de saúde", "VR"],
        "responsibilities": ["Desenvolver microsserviços em .NET"],
        "technologies": ["C#", "ASP.NET Core", "RabbitMQ", "Kubernetes"],
    },
    "requirements": [
        {"description": "Experiência com C#", "technology": "C#",
         "category": "technical", "required": True, "importance": "high"},
        {"description": "Experiência com ASP.NET Core", "technology": "ASP.NET Core",
         "category": "technical", "required": True, "importance": "high"},
        {"description": "Experiência com RabbitMQ", "technology": "RabbitMQ",
         "category": "technical", "required": True, "importance": "medium"},
        {"description": "Kubernetes", "technology": "Kubernetes",
         "category": "technical", "required": False, "importance": "low"},
    ],
    "questions": [
        "Descreva sua experiência com RabbitMQ.",
        "Por que você quer trabalhar conosco?",
    ],
}

COMPAT_RESPONSE = {
    "candidate_seniority": "Senior",
    "fit_score": 72,
    "fit_summary": "O currículo evidencia experiência sólida com a stack principal da vaga.",
    "points_of_attention": [
        {
            "title": "Kubernetes sem evidência",
            "description": "o currículo analisado não apresenta evidências de Kubernetes",
            "severity": "low",
        },
    ],
}

ANSWERS_RESPONSE = {
    "answers": [
        {"id": "Q1", "answer": "Trabalhei com RabbitMQ em microsserviços na Empresa Alfa.",
         "confidence": "high", "sufficient_context": True},
        {"id": "Q2", "answer": "Pela stack .NET e o desafio de microsserviços.",
         "confidence": "low", "sufficient_context": False},
    ]
}

SALARY_RESPONSE = {
    "recommended_range": {"min": 13000, "max": 16000, "currency": "BRL"},
    "reasoning": "Dentro da faixa da vaga, considerando a senioridade evidenciada.",
    "confidence": "medium",
}

# Chunks simulando o currículo ingerido COM metadata estrutural.
EXP_CHUNK = {
    "id": "c-exp",
    "content": (
        "Desenvolvedor .NET Sênior | Empresa Alfa (2021 - Presente)\n"
        "APIs REST com ASP.NET Core e C#, mensageria com RabbitMQ, deploy com "
        "Docker em microsserviços."
    ),
    "metadata": {
        "type": "experience", "section": "EXPERIÊNCIA PROFISSIONAL",
        "technologies": ["C#", "ASP.NET Core", "RabbitMQ", "Docker", "Microservices"],
        "company": "Empresa Alfa", "position": "Desenvolvedor .NET Sênior",
    },
    "title": "Currículo", "source": "curriculum",
}
SKILL_CHUNK = {
    "id": "c-skill",
    "content": "Habilidades: C#, .NET, ASP.NET Core, RabbitMQ, Docker, PostgreSQL",
    "metadata": {"type": "skill", "section": "HABILIDADES"},
    "title": "Currículo", "source": "curriculum",
}
SALARY_CHUNK = {
    "id": "c-salary",
    "content": "Pretensão salarial: R$ 15.000 (regististrado no currículo)",
    "metadata": {"type": "other", "section": "RESUMO"},
    "title": "Currículo", "source": "curriculum",
}


class StubLLMService:
    """Substitui LLMService: settings reais do banco + LLM falso."""

    def __init__(self, llm):
        self._llm = llm

    async def get_settings(self, db):
        from trymypost_ai.infrastructure.db.repositories.app_settings_repository import AppSettingsRepository
        return await AppSettingsRepository.get(db)

    def create_llm(self, settings):
        return self._llm


class BoomLLM(FakeListChatModel):
    """LLM que sempre falha — simula falha da API de IA."""

    async def ainvoke(self, *args, **kwargs):
        raise RuntimeError("LLM boom")


def _llm_responses(extraction=None, compat=None, answers=None, salary=None):
    """Respostas sequenciais do FakeListChatModel, na ordem das etapas."""
    return [
        json_dump(extraction if extraction is not None else EXTRACTION_RESPONSE),
        json_dump(compat if compat is not None else COMPAT_RESPONSE),
        json_dump(answers if answers is not None else ANSWERS_RESPONSE),
        json_dump(salary if salary is not None else SALARY_RESPONSE),
    ]


def json_dump(value):
    import json
    return json.dumps(value, ensure_ascii=False)


@pytest.fixture
def patch_rag(monkeypatch):
    """Vector store mockado com currículo realista."""

    async def fake_all_chunks(app_settings=None):
        return [EXP_CHUNK, SKILL_CHUNK, SALARY_CHUNK]

    async def fake_ensure(settings=None):
        return True

    async def fake_search(query, app_settings=None, k=4, llm=None):
        q = query.lower()
        if "pretens" in q:
            return [{**SALARY_CHUNK, "score": 0.8}]
        if "trabalhar conosco" in q:
            return []  # pergunta de motivação: sem evidência no currículo
        if "rabbitmq" in q:
            return [{**EXP_CHUNK, "score": 0.9}]
        return [{**EXP_CHUNK, "score": 0.88}, {**SKILL_CHUNK, "score": 0.7}][:k]

    monkeypatch.setattr(rag_service, "ensure_vector_store", fake_ensure)
    monkeypatch.setattr(rag_service, "all_chunks", fake_all_chunks)
    monkeypatch.setattr(rag_service, "search", fake_search)


async def _setup_test_db(test_db_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{test_db_path.as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        db.add(AppSettings(id=str(uuid.uuid4())))
        task_id = str(uuid.uuid4())
        db.add(GenerationTask(
            id=task_id, status=PostStatus.PENDING,
            current_step="Starting...", progress=0,
        ))
        await db.commit()
    return engine, factory, task_id


def _patch_pipeline(monkeypatch, factory, llm):
    monkeypatch.setattr(jap, "AsyncSessionLocal", factory)
    monkeypatch.setattr(jap, "LLMService", StubLLMService(llm))
    # notify_task_event real roda: o guard de dialeto do task_events ignora
    # pg_notify no SQLite (progresso via polling — como em produção local).


# ---------------------------------------------------------------------------
# Pipeline completo (task → persistência)
# ---------------------------------------------------------------------------

class TestRunJobApplicationPipeline:
    async def test_caminho_feliz_completo(self, test_db_path, patch_rag, monkeypatch):
        engine, factory, task_id = await _setup_test_db(test_db_path)
        try:
            llm = FakeListChatModel(responses=_llm_responses())
            _patch_pipeline(monkeypatch, factory, llm)

            await jap.run_job_application_pipeline(task_id, {
                "description": JOB_DESCRIPTION,
                "title": None, "company": None, "job_url": None,
            })

            async with factory() as db:
                task = await db.get(GenerationTask, task_id)
                assert task.status == PostStatus.COMPLETED
                assert task.progress == 100
                analysis_id = task.result["analysis_id"]

                analysis = await JobApplicationRepository.get_by_id(db, analysis_id)
                assert analysis is not None
                assert analysis.job_title == "Desenvolvedor Backend .NET"
                assert analysis.company_name == "Empresa X"
                assert analysis.fit_score == 72
                assert analysis.salary_recommended_min == 13000
                assert analysis.salary_recommended_max == 16000

                result = analysis.result
                # Vaga estruturada
                job = result["job"]
                assert job["seniority"] == "Senior"
                assert job["work_mode"] == "hybrid"
                assert job["salary_range"] == {"min": 12000, "max": 16000, "currency": "BRL"}
                assert {r["description"] for r in job["requirements"]} == {
                    "Experiência com C#", "Experiência com ASP.NET Core",
                    "Experiência com RabbitMQ", "Kubernetes",
                }
                assert "Kubernetes" in job["technologies"]

                # Análise do candidato — matched/unmatched determinísticos
                candidate = result["candidate_analysis"]
                assert candidate["knowledge_base_available"] is True
                assert "Experiência com C#" in candidate["matched_requirements"]
                assert "Experiência com RabbitMQ" in candidate["matched_requirements"]
                assert candidate["unmatched_requirements"] == ["Kubernetes"]
                assert candidate["matching_skills"] == ["C#", "ASP.NET Core", "RabbitMQ"]
                assert candidate["fit_score"] == 72
                assert candidate["candidate_seniority"] == "Senior"
                # disclaimer de estimativa presente
                assert "não é uma avaliação objetiva" in candidate["fit_note"]
                # experiências relevantes com rastreabilidade
                assert candidate["relevant_experiences"]
                exp = candidate["relevant_experiences"][0]
                assert exp["company"] == "Empresa Alfa"
                assert exp["position"] == "Desenvolvedor .NET Sênior"
                assert "Experiência com RabbitMQ" in exp["matched_requirements"]
                # ponto de atenção preserva linguagem de ausência de evidência
                assert any("não apresenta evidências" in p["description"]
                          for p in candidate["points_of_attention"])

                # Perguntas com respostas e fontes
                questions = result["questions"]
                assert len(questions) == 2
                q1, q2 = questions
                assert q1["question"] == "Descreva sua experiência com RabbitMQ."
                assert q1["suggested_answer"].startswith("Trabalhei com RabbitMQ")
                assert q1["sufficient_context"] is True
                assert q1["confidence"] == "high"
                assert q1["sources"], "resposta com contexto deve ter fontes"
                assert q1["sources"][0]["type"] == "experience"
                assert q1["sources"][0]["content"]
                assert q2["sufficient_context"] is False
                assert q2["sources"] == []

                # Pretensão salarial
                salary = result["salary_expectation"]
                assert salary["recommended_range"]["min"] == 13000
                assert salary["confidence"] == "medium"
                assert salary["reasoning"]

                assert result["model_used"] == "gemini-2.5-flash"
        finally:
            await engine.dispose()

    async def test_rag_indisponivel_continua_com_ausencia_de_evidencia(
        self, test_db_path, monkeypatch,
    ):
        """Falha de recuperação não derruba a análise: sinaliza currículo
        indisponível, pula a compatibilidade (LLM) e não afirma unmatched."""
        engine, factory, task_id = await _setup_test_db(test_db_path)
        try:
            async def fake_ensure(settings=None):
                return False

            async def fake_all_chunks(app_settings=None):
                return []

            async def fake_search(query, app_settings=None, k=4, llm=None):
                return []

            monkeypatch.setattr(rag_service, "ensure_vector_store", fake_ensure)
            monkeypatch.setattr(rag_service, "all_chunks", fake_all_chunks)
            monkeypatch.setattr(rag_service, "search", fake_search)

            responses = [
                json_dump(EXTRACTION_RESPONSE),
                json_dump(ANSWERS_RESPONSE),  # compat é pulada: sem KB
                json_dump(SALARY_RESPONSE),
            ]
            _patch_pipeline(monkeypatch, factory, FakeListChatModel(responses=responses))

            await jap.run_job_application_pipeline(task_id, {"description": JOB_DESCRIPTION})

            async with factory() as db:
                task = await db.get(GenerationTask, task_id)
                assert task.status == PostStatus.COMPLETED
                result = (await JobApplicationRepository.get_by_id(
                    db, task.result["analysis_id"]
                )).result

                candidate = result["candidate_analysis"]
                assert candidate["knowledge_base_available"] is False
                # indeterminado ≠ sem evidência: matched/unmatched vazios
                assert candidate["matched_requirements"] == []
                assert candidate["unmatched_requirements"] == []
                assert candidate["fit_score"] is None
                assert candidate["matching_skills"] == []
                assert any("não disponível" in p["title"]
                           for p in candidate["points_of_attention"])
        finally:
            await engine.dispose()

    async def test_falha_do_llm_falha_a_task_com_erro_estruturado(
        self, test_db_path, patch_rag, monkeypatch,
    ):
        engine, factory, task_id = await _setup_test_db(test_db_path)
        try:
            _patch_pipeline(monkeypatch, factory, BoomLLM(responses=[]))
            await jap.run_job_application_pipeline(task_id, {"description": JOB_DESCRIPTION})

            async with factory() as db:
                task = await db.get(GenerationTask, task_id)
                assert task.status == PostStatus.FAILED
                assert task.error == "operation_failed"
                assert "LLM boom" not in task.error
                assert task.progress == 0
                assert task.result is None
        finally:
            await engine.dispose()

    async def test_vaga_sem_perguntas_pula_respostas(
        self, test_db_path, patch_rag, monkeypatch,
    ):
        extraction = dict(EXTRACTION_RESPONSE)
        extraction["questions"] = []
        engine, factory, task_id = await _setup_test_db(test_db_path)
        try:
            responses = [
                json_dump(extraction),
                json_dump(COMPAT_RESPONSE),
                json_dump(SALARY_RESPONSE),
            ]
            _patch_pipeline(monkeypatch, factory, FakeListChatModel(responses=responses))
            await jap.run_job_application_pipeline(task_id, {"description": JOB_DESCRIPTION})

            async with factory() as db:
                task = await db.get(GenerationTask, task_id)
                assert task.status == PostStatus.COMPLETED
                result = (await JobApplicationRepository.get_by_id(
                    db, task.result["analysis_id"]
                )).result
                assert result["questions"] == []
        finally:
            await engine.dispose()

    async def test_titulo_e_empresa_informados_prevalecem(
        self, test_db_path, patch_rag, monkeypatch,
    ):
        engine, factory, task_id = await _setup_test_db(test_db_path)
        try:
            _patch_pipeline(monkeypatch, factory, FakeListChatModel(responses=_llm_responses()))
            await jap.run_job_application_pipeline(task_id, {
                "description": JOB_DESCRIPTION,
                "title": "Backend .NET Pleno",
                "company": "Minha Empresa Fictícia",
            })
            async with factory() as db:
                result = (await JobApplicationRepository.get_by_id(
                    db, (await db.get(GenerationTask, task_id)).result["analysis_id"]
                )).result
                assert result["job"]["title"] == "Backend .NET Pleno"
                assert result["job"]["company"] == "Minha Empresa Fictícia"
        finally:
            await engine.dispose()


# ---------------------------------------------------------------------------
# Funções puras do pipeline
# ---------------------------------------------------------------------------

class TestNormalizeExtraction:
    def test_campos_extraidos(self):
        job_info, requirements, questions = _normalize_extraction(
            EXTRACTION_RESPONSE, None, None,
        )
        assert job_info["title"] == "Desenvolvedor Backend .NET"
        assert job_info["salary_range"] == {"min": 12000, "max": 16000, "currency": "BRL"}
        assert "C#" in job_info["technologies"]
        assert len(requirements) == 4
        assert requirements[3]["required"] is False  # Kubernetes desejável
        assert len(questions) == 2

    def test_titulo_empresa_do_usuario_prevalecem(self):
        job_info, _r, _q = _normalize_extraction(
            EXTRACTION_RESPONSE, "Título Informado", "Empresa Informada",
        )
        assert job_info["title"] == "Título Informado"
        assert job_info["company"] == "Empresa Informada"

    def test_extracao_vazia_tem_defaults_seguros(self):
        job_info, requirements, questions = _normalize_extraction({}, "T", "C")
        assert job_info["title"] == "T"
        assert job_info["company"] == "C"
        assert job_info["salary_range"] is None
        assert job_info["technologies"] == []
        assert requirements == []
        assert questions == []

    def test_perguntas_sao_limitadas(self):
        parsed = {"questions": [f"q{i}" for i in range(20)]}
        _job, _req, questions = _normalize_extraction(parsed, None, None)
        assert len(questions) == jap.MAX_QUESTIONS

    def test_salary_range_invalido_vira_none(self):
        assert _normalize_salary_range({"min": None, "max": None}) is None
        assert _normalize_salary_range("lixo") is None
        assert _normalize_salary_range({"min": "12000"}) == {
            "min": 12000, "max": None, "currency": "BRL",
        }


class TestComputeMatchingSkills:
    def test_apenas_tecnologias_com_evidencia(self):
        items = [
            {"content": "APIs com ASP.NET Core, C# e RabbitMQ",
             "technologies": ["C#", "ASP.NET Core", "RabbitMQ"]},
        ]
        skills = _compute_matching_skills(
            ["C#", "ASP.NET Core", "RabbitMQ", "Kubernetes"], items
        )
        assert skills == ["C#", "ASP.NET Core", "RabbitMQ"]
        assert "Kubernetes" not in skills  # sem evidência → não inventa

    def test_sem_itens_nao_matches(self):
        assert _compute_matching_skills(["C#"], []) == []

    def test_sem_tecnologias_da_vaga(self):
        assert _compute_matching_skills([], [{"content": "x"}]) == []


class TestAnswerQuestions:
    async def test_pergunta_sem_contexto_recebe_fallback_honesto(
        self, monkeypatch,
    ):
        """Pergunta cujo LLM não responde (ou sem contexto) nunca inventa:
        usa o fallback explícito de ausência de informação."""
        async def fake_search(query, app_settings=None, k=4, llm=None):
            return []

        monkeypatch.setattr(rag_service, "search", fake_search)
        llm = FakeListChatModel(responses=[json_dump({"answers": []})])
        answers = await jap._answer_questions(
            llm, ["Qual sua experiência com Kubernetes?"],
            {"title": "Dev", "company": "X"}, None, "(não encontrada)", None, "",
        )
        assert len(answers) == 1
        answer = answers[0]
        assert answer["suggested_answer"] == INSUFFICIENT_ANSWER
        assert answer["sufficient_context"] is False
        assert answer["confidence"] == "low"
        assert answer["sources"] == []

    async def test_respostas_preservam_fontes_do_rag(self, monkeypatch):
        async def fake_search(query, app_settings=None, k=4, llm=None):
            return [{**EXP_CHUNK, "score": 0.9}]

        monkeypatch.setattr(rag_service, "search", fake_search)
        llm = FakeListChatModel(responses=[json_dump(ANSWERS_RESPONSE)])
        answers = await jap._answer_questions(
            llm, EXTRACTION_RESPONSE["questions"],
            {"title": "Dev", "company": "X"}, None, "(não encontrada)", None, "",
        )
        assert len(answers) == 2
        assert answers[0]["sources"][0]["type"] == "experience"
        assert answers[0]["sufficient_context"] is True
        # Q2 (motivação) tem sources do que foi recuperado, mas o LLM marca
        # contexto insuficiente — honestidade preservada
        assert answers[1]["sufficient_context"] is False


class TestRunSalary:
    async def test_sem_dados_retorna_range_nulo_e_confianca_baixa(self):
        llm = FakeListChatModel(responses=[json_dump({
            "recommended_range": {"min": None, "max": None, "currency": "BRL"},
            "reasoning": "Sem faixa da vaga ou pretensão declarada.",
            "confidence": "low",
        })])
        salary = await jap._run_salary(
            llm, {"title": "Dev", "salary_range": None}, {}, {}, "(não encontrada)",
            None, "",
        )
        assert salary["recommended_range"] is None
        assert salary["confidence"] == "low"
        assert salary["reasoning"]

    async def test_confidence_invalida_vira_low(self):
        llm = FakeListChatModel(responses=[json_dump({
            "recommended_range": {"min": 1000, "max": 2000},
            "confidence": "absoluta",
        })])
        salary = await jap._run_salary(llm, {}, {}, {}, "(não encontrada)", None, "")
        assert salary["confidence"] == "low"
        assert salary["recommended_range"]["min"] == 1000


class TestCandidateProfileIntegration:
    """O pipeline /jobs/analyze consome o Candidate Profile como fonte
    determinística: pretensão configurada tem prioridade sobre o RAG, e
    apenas fatos profissionais (sem dados de contato) vão ao LLM."""

    async def test_pretensao_do_perfil_tem_prioridade_sobre_rag(
        self, test_db_path, monkeypatch,
    ):
        from trymypost_ai.infrastructure.db.repositories.app_settings_repository import AppSettingsRepository
        from trymypost_ai.infrastructure.db.repositories.candidate_profile_repository import CandidateProfileRepository

        engine, factory, task_id = await _setup_test_db(test_db_path)
        try:
            async with factory() as db:
                settings = await AppSettingsRepository.get(db)
                profile = await CandidateProfileRepository.get_or_create(db, settings.id)
                profile.salary_min = 15000
                profile.salary_max = 18000
                profile.salary_currency = "BRL"
                await db.commit()

            rag_queries = []

            async def fake_ensure(settings=None):
                return True

            async def fake_all_chunks(app_settings=None):
                return [EXP_CHUNK, SKILL_CHUNK]

            async def fake_search(query, app_settings=None, k=4, llm=None):
                rag_queries.append(query)
                if "trabalhar conosco" in query.lower():
                    return []
                if "rabbitmq" in query.lower():
                    return [{**EXP_CHUNK, "score": 0.9}]
                return [{**EXP_CHUNK, "score": 0.88}, {**SKILL_CHUNK, "score": 0.7}][:k]

            monkeypatch.setattr(rag_service, "ensure_vector_store", fake_ensure)
            monkeypatch.setattr(rag_service, "all_chunks", fake_all_chunks)
            monkeypatch.setattr(rag_service, "search", fake_search)

            recorded = {}
            original_invoke = jap._invoke_prompt

            async def recording_invoke(prompt_name, variables, llm, tracker, task_id, description):
                recorded[prompt_name] = variables
                return await original_invoke(
                    prompt_name, variables, llm, tracker, task_id, description
                )

            monkeypatch.setattr(jap, "_invoke_prompt", recording_invoke)
            _patch_pipeline(monkeypatch, factory, FakeListChatModel(responses=_llm_responses()))

            await jap.run_job_application_pipeline(task_id, {"description": JOB_DESCRIPTION})

            async with factory() as db:
                task = await db.get(GenerationTask, task_id)
                assert task.status == PostStatus.COMPLETED

            # A pretensão enviada ao prompt de salário é a do PERFIL
            stated = recorded["job_salary"]["stated_expectation"]
            assert "15000" in stated and "18000" in stated
            assert "configurada pelo candidato" in stated
            # O RAG NÃO foi consultado por pretensão (determinístico)
            assert not any("pretens" in q.lower() for q in rag_queries)
        finally:
            await engine.dispose()

    async def test_fatos_do_perfil_para_llm_excluem_dados_pessoais(
        self, test_db_path, monkeypatch,
    ):
        """Privacidade: nome/email/telefone/links nunca vão ao LLM — só
        fatos profissionais (cargo desejado, pretensão, disponibilidade,
        modalidade, localização)."""
        from trymypost_ai.infrastructure.db.repositories.app_settings_repository import AppSettingsRepository
        from trymypost_ai.infrastructure.db.repositories.candidate_profile_repository import CandidateProfileRepository

        engine, factory, task_id = await _setup_test_db(test_db_path)
        try:
            async with factory() as db:
                settings = await AppSettingsRepository.get(db)
                profile = await CandidateProfileRepository.get_or_create(db, settings.id)
                profile.full_name = "Candidato Exemplo"
                profile.email = "candidato@exemplo.com"
                profile.phone = "+55 11 91234-5678"
                profile.linkedin_url = "https://linkedin.com/in/exemplo"
                profile.desired_position = "Desenvolvedor Backend .NET Sênior"
                profile.city = "São Paulo"
                profile.availability = "Imediato"
                await db.commit()

            async def fake_ensure(settings=None):
                return True

            async def fake_all_chunks(app_settings=None):
                return [EXP_CHUNK, SKILL_CHUNK]

            async def fake_search(query, app_settings=None, k=4, llm=None):
                return []

            monkeypatch.setattr(rag_service, "ensure_vector_store", fake_ensure)
            monkeypatch.setattr(rag_service, "all_chunks", fake_all_chunks)
            monkeypatch.setattr(rag_service, "search", fake_search)

            recorded = {}
            original_invoke = jap._invoke_prompt

            async def recording_invoke(prompt_name, variables, llm, tracker, task_id, description):
                recorded[prompt_name] = variables
                return await original_invoke(
                    prompt_name, variables, llm, tracker, task_id, description
                )

            monkeypatch.setattr(jap, "_invoke_prompt", recording_invoke)
            _patch_pipeline(monkeypatch, factory, FakeListChatModel(responses=_llm_responses()))

            await jap.run_job_application_pipeline(task_id, {"description": JOB_DESCRIPTION})

            import json as json_lib
            facts = json_lib.loads(recorded["job_compatibility"]["candidate_profile_json"])
            assert facts["desired_position"] == "Desenvolvedor Backend .NET Sênior"
            assert facts["location"]["city"] == "São Paulo"
            assert facts["availability"] == "Imediato"
            # PII nunca exposto ao LLM
            for forbidden in ("full_name", "email", "phone", "linkedin", "github", "portfolio"):
                assert forbidden not in facts
        finally:
            await engine.dispose()

    async def test_sem_pretensao_no_perfil_mantem_fallback_rag(
        self, test_db_path, patch_rag, monkeypatch,
    ):
        """Perfil vazio (nada configurado) → comportamento anterior
        preservado: pretensão declarada no currículo via RAG."""
        engine, factory, task_id = await _setup_test_db(test_db_path)
        try:
            rag_queries = []
            original_search = rag_service.search

            async def recording_search(query, app_settings=None, k=4, llm=None):
                rag_queries.append(query)
                return await original_search(query, app_settings=app_settings, k=k, llm=llm)

            monkeypatch.setattr(rag_service, "search", recording_search)
            _patch_pipeline(monkeypatch, factory, FakeListChatModel(responses=_llm_responses()))

            await jap.run_job_application_pipeline(task_id, {"description": JOB_DESCRIPTION})

            # fallback acionado: RAG consultado por pretensão salarial
            assert any("pretens" in q.lower() for q in rag_queries)
            async with factory() as db:
                task = await db.get(GenerationTask, task_id)
                assert task.status == PostStatus.COMPLETED
        finally:
            await engine.dispose()
