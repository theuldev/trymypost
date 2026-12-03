"""Testes do job_context_service com o vector store mockado.

O pipeline de recuperação é real; apenas rag_service.search,
rag_service.all_chunks e rag_service.ensure_vector_store são
substituídos. Os chunks simulam um currículo ingerido com metadata
(experience/skill/education) e um chunk legado sem metadata.
"""
import pytest

from trymypost_ai.application.services import job_context_service as jcs
from trymypost_ai.application.rag import service as rag_service

# Chunks simulando o currículo ingerido COM metadata estrutural.
CHUNKS = [
    {
        "id": "c-exp",
        "content": (
            "Desenvolvedor .NET Sênior | Empresa Alfa (2021 - Presente)\n"
            "- APIs REST com ASP.NET Core e C#\n"
            "- Mensageria com RabbitMQ\n"
            "- Deploy com Docker em microsserviços"
        ),
        "metadata": {
            "type": "experience",
            "section": "EXPERIÊNCIA PROFISSIONAL",
            "technologies": ["C#", "ASP.NET Core", "RabbitMQ", "Docker", "Microservices"],
            "company": "Empresa Alfa",
            "position": "Desenvolvedor .NET Sênior",
        },
        "title": "Currículo Exemplo",
        "source": "curriculum",
    },
    {
        "id": "c-skill",
        "content": "Habilidades: C#, .NET, ASP.NET Core, RabbitMQ, Docker, PostgreSQL, Git",
        "metadata": {"type": "skill", "section": "HABILIDADES"},
        "title": "Currículo Exemplo",
        "source": "curriculum",
    },
    {
        "id": "c-edu",
        "content": "Bacharelado em Ciência da Computação — Universidade Exemplo (2018)",
        "metadata": {"type": "education", "section": "FORMAÇÃO ACADÊMICA"},
        "title": "Currículo Exemplo",
        "source": "curriculum",
    },
    {
        # chunk legado: ingerido antes do pipeline de metadata
        "id": "c-legacy",
        "content": "Contato: candidato.exemplo@email.com — github.com/exemplo",
        "metadata": None,
        "title": "Currículo Exemplo",
        "source": "curriculum",
    },
]


def _by_id(matches):
    return {m["id"]: m for m in matches}


@pytest.fixture
def patch_rag(monkeypatch):
    """Vector store mockado: ensure ok, all_chunks fixo, search configurável."""

    async def fake_all_chunks(app_settings=None):
        return CHUNKS

    async def fake_ensure(settings=None):
        return True

    async def fake_search(query, app_settings=None, k=4, llm=None):
        # Busca "semântica": devolve os chunks de experiência/skills para
        # queries de requisitos, contato para a query de contato e
        # formação para queries de formação/gerais.
        if "contatos" in query.lower():
            return [
                {**_by_id(CHUNKS)["c-legacy"], "score": 0.7},
            ]
        if "formação" in query.lower() or "experiências" in query.lower():
            return [{**_by_id(CHUNKS)["c-edu"], "score": 0.6}]
        return [
            {**_by_id(CHUNKS)["c-exp"], "score": 0.9},
            {**_by_id(CHUNKS)["c-skill"], "score": 0.75},
        ][:k]

    monkeypatch.setattr(rag_service, "ensure_vector_store", fake_ensure)
    monkeypatch.setattr(rag_service, "all_chunks", fake_all_chunks)
    monkeypatch.setattr(rag_service, "search", fake_search)
    return fake_search


# ---------------------------------------------------------------------------
# normalize_requirements_input / build_query_groups
# ---------------------------------------------------------------------------

class TestNormalizeRequirements:
    def test_strings_simples(self):
        requirements = jcs.normalize_requirements_input(["C#", "RabbitMQ", "Docker"])
        assert [r["description"] for r in requirements] == ["C#", "RabbitMQ", "Docker"]
        assert all(r["category"] is None for r in requirements)

    def test_objetos_da_extracao(self):
        requirements = jcs.normalize_requirements_input([
            {"description": "Experiência com Docker", "technology": "Docker",
             "category": "technical"},
            {"description": "Inglês fluente", "category": "language"},
        ])
        assert requirements[0]["technology"] == "Docker"
        assert requirements[1]["category"] == "language"

    def test_objeto_somente_technology(self):
        requirements = jcs.normalize_requirements_input([{"technology": "Kubernetes"}])
        assert requirements[0]["description"] == "Kubernetes"

    def test_descarta_vazios_e_duplicados(self):
        requirements = jcs.normalize_requirements_input(["", "C#", "C#", None])
        assert len(requirements) == 1

    def test_teto_de_requisitos(self):
        requirements = jcs.normalize_requirements_input([f"req-{i}" for i in range(40)])
        assert len(requirements) == jcs.MAX_REQUIREMENTS

    def test_vazio(self):
        assert jcs.normalize_requirements_input([]) == []
        assert jcs.normalize_requirements_input(None) == []


class TestBuildQueryGroups:
    def test_lotes_de_tecnologia(self):
        requirements = jcs.normalize_requirements_input(
            ["C#", "ASP.NET Core", "RabbitMQ", "Docker", "Kubernetes"]
        )
        groups = jcs.build_query_groups(requirements, "")
        assert len(groups) == 3  # 2 lotes (4+1) + contatos
        assert "C#, ASP.NET Core, RabbitMQ, Docker" in groups[0]
        assert "Kubernetes" in groups[1]
        assert all("contatos" in g.lower() for g in groups[-1:])

    def test_categorias_especificas(self):
        requirements = [
            {"description": "Inglês fluente", "category": "language"},
            {"description": "Ensino superior", "category": "education"},
            {"description": "AWS Certified", "category": "certification"},
            {"description": "Liderança", "category": "soft_skill"},
            {"description": "Times de alto rendimento", "category": "experience"},
        ]
        groups = jcs.build_query_groups(requirements, "")
        assert any("Idiomas do candidato" in g for g in groups)
        assert any("Formação acadêmica do candidato" in g for g in groups)
        assert any("Certificações do candidato" in g for g in groups)
        assert any("Soft skills" in g for g in groups)
        assert any("relacionada a: Times de alto rendimento" in g for g in groups)

    def test_descricao_da_vaga_gera_query(self):
        groups = jcs.build_query_groups([], "Vaga para desenvolvedor backend sênior")
        assert any("desenvolvedor backend sênior" in g for g in groups)


# ---------------------------------------------------------------------------
# build_job_context — recuperação + anti-alucinação
# ---------------------------------------------------------------------------

class TestBuildJobContext:
    async def test_matched_unmatched_por_evidencia_textual(self, patch_rag):
        result = await jcs.build_job_context(
            job_description=None,
            requirements_raw=["C#", "ASP.NET Core", "RabbitMQ", "Docker", "Kubernetes"],
        )
        assert "C#" in result["matched_requirements"]
        assert "ASP.NET Core" in result["matched_requirements"]
        assert "Docker" in result["matched_requirements"]
        # Kubernetes NÃO está em nenhum chunk — não pode ser matched.
        assert result["unmatched_requirements"] == ["Kubernetes"]
        assert result["knowledge_base_available"] is True

    async def test_buckets_por_categoria(self, patch_rag):
        result = await jcs.build_job_context(
            job_description="Vaga .NET",
            requirements_raw=["C#", "RabbitMQ"],
        )
        experience_items = result["experiences"]
        assert experience_items, "deve haver ao menos um trecho de experiência"
        item = experience_items[0]
        assert item["type"] == "experience"
        assert item["company"] == "Empresa Alfa"
        assert item["position"] == "Desenvolvedor .NET Sênior"
        assert item["source"] == "curriculum"
        assert item["document_title"] == "Currículo Exemplo"
        assert "C#" in item["matched_requirements"]
        assert "RabbitMQ" in item["matched_requirements"]
        assert item["relevance"] == pytest.approx(0.9)
        # skills entraram por outra query, mas em nenhum outro bucket
        assert result["skills"], "chunk de skills deve ser recuperado"

    async def test_chunk_legado_vai_para_other(self, patch_rag):
        result = await jcs.build_job_context(
            job_description="Vaga .NET", requirements_raw=["C#"],
        )
        assert any("candidato.exemplo@email.com" in i["content"] for i in result["other"])

    async def test_min_score_filtra_irrelevantes(self, monkeypatch):
        async def fake_all_chunks(app_settings=None):
            return CHUNKS

        async def fake_ensure(settings=None):
            return True

        async def fake_search(query, app_settings=None, k=4, llm=None):
            match = dict(_by_id(CHUNKS)["c-exp"])
            match["score"] = 0.3  # abaixo do rag_min_score padrão (0.5)
            return [match]

        monkeypatch.setattr(rag_service, "ensure_vector_store", fake_ensure)
        monkeypatch.setattr(rag_service, "all_chunks", fake_all_chunks)
        monkeypatch.setattr(rag_service, "search", fake_search)

        result = await jcs.build_job_context(None, ["C#"])
        # matched vem do scan textual; buckets ficam vazios pelo score baixo
        assert "C#" in result["matched_requirements"]
        assert result["total_items"] == 0
        assert result["experiences"] == []

    async def test_requisito_existente_mocado_por_tecnologia(self, patch_rag):
        result = await jcs.build_job_context(None, ["PostgreSQL"])
        # PostgreSQL citado no chunk de skills (scan) mas não recuperado
        # pelas queries → verificação deve incluir um item.
        assert "PostgreSQL" in result["matched_requirements"]
        assert result["total_items"] > 0

    async def test_sem_requisitos_e_sem_descricao_erro(self, patch_rag):
        with pytest.raises(ValueError):
            await jcs.build_job_context(None, [])

    async def test_base_vazia(self, monkeypatch):
        async def fake_all_chunks(app_settings=None):
            return []

        async def fake_ensure(settings=None):
            return True

        async def fake_search(query, app_settings=None, k=4, llm=None):
            return []

        monkeypatch.setattr(rag_service, "ensure_vector_store", fake_ensure)
        monkeypatch.setattr(rag_service, "all_chunks", fake_all_chunks)
        monkeypatch.setattr(rag_service, "search", fake_search)

        result = await jcs.build_job_context(None, ["C#", "Docker"])
        assert result["matched_requirements"] == []
        assert result["unmatched_requirements"] == ["C#", "Docker"]
        assert result["knowledge_base_available"] is False
        assert result["total_items"] == 0

    async def test_vector_store_fora_do_ar(self, monkeypatch):
        async def fake_ensure(settings=None):
            return False

        async def fake_all_chunks(app_settings=None):
            return []

        monkeypatch.setattr(rag_service, "ensure_vector_store", fake_ensure)
        monkeypatch.setattr(rag_service, "all_chunks", fake_all_chunks)

        result = await jcs.build_job_context(None, ["C#"])
        assert result["knowledge_base_available"] is False
        assert result["matched_requirements"] == []
        assert result["unmatched_requirements"] == []
        assert result["total_items"] == 0

    async def test_teto_por_bucket(self, monkeypatch):
        many = [
            {
                "id": f"chunk-{i}",
                "content": f"Experiência {i} com C# e Docker na Empresa {i}",
                "metadata": {"type": "experience", "section": "EXPERIÊNCIA"},
                "title": "Currículo",
                "source": "curriculum",
                "score": 0.9 - (i * 0.01),
            }
            for i in range(10)
        ]

        async def fake_all_chunks(app_settings=None):
            return many

        async def fake_ensure(settings=None):
            return True

        async def fake_search(query, app_settings=None, k=4, llm=None):
            if "contatos" in query.lower():
                return []
            return list(many)

        monkeypatch.setattr(rag_service, "ensure_vector_store", fake_ensure)
        monkeypatch.setattr(rag_service, "all_chunks", fake_all_chunks)
        monkeypatch.setattr(rag_service, "search", fake_search)

        result = await jcs.build_job_context(None, ["C#", "Docker"])
        assert len(result["experiences"]) == jcs.MAX_PER_BUCKET
        assert result["total_items"] <= jcs.MAX_TOTAL_ITEMS
        # ordenado por relevância (desc)
        relevances = [item["relevance"] for item in result["experiences"]]
        assert relevances == sorted(relevances, reverse=True)

    async def test_query_de_verificacao_para_evidencia_fora_do_pool(
        self, monkeypatch,
    ):
        """Requisito com evidência textual mas fora do pool semântico
        recebe uma query de verificação direcionada."""
        evidence_chunk = {
            "id": "c-verify",
            "content": "Habilidades: Kubernetes, Helm e service mesh",
            "metadata": {"type": "skill", "section": "HABILIDADES"},
            "title": "Currículo",
            "source": "curriculum",
        }
        verification_queries = []

        async def fake_all_chunks(app_settings=None):
            return [CHUNKS[0], evidence_chunk]

        async def fake_ensure(settings=None):
            return True

        async def fake_search(query, app_settings=None, k=4, llm=None):
            if query.startswith(jcs.VERIFICATION_QUERY_PREFIX):
                verification_queries.append(query)
                return [{**evidence_chunk, "score": 0.8}]
            # queries de grupo NÃO devolvem o chunk de Kubernetes
            return [{**_by_id(CHUNKS)["c-exp"], "score": 0.9}]

        monkeypatch.setattr(rag_service, "ensure_vector_store", fake_ensure)
        monkeypatch.setattr(rag_service, "all_chunks", fake_all_chunks)
        monkeypatch.setattr(rag_service, "search", fake_search)

        result = await jcs.build_job_context(None, ["C#", "Kubernetes"])
        assert "Kubernetes" in result["matched_requirements"]
        assert verification_queries, "esperava uma query de verificação"
        assert "Kubernetes" in verification_queries[0]
        assert any(
            "Kubernetes, Helm" in item["content"] for item in result["skills"]
        ), "chunk de evidência deve entrar no bucket após verificação"

    async def test_requisitos_como_objetos_da_extracao(self, patch_rag):
        result = await jcs.build_job_context(
            job_description=None,
            requirements_raw=[
                {"description": "Experiência com ASP.NET Core", "technology": "ASP.NET Core",
                 "category": "technical"},
                {"description": "Kubernetes (desejável)", "category": "technical"},
            ],
        )
        assert result["matched_requirements"] == ["Experiência com ASP.NET Core"]
        assert result["unmatched_requirements"] == ["Kubernetes (desejável)"]
