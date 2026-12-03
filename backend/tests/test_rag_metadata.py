"""Testes das funções puras de rag_metadata.

Cobrem: split de seções de currículo (PT/EN/markdown), classificação de
tipos, extração de tecnologias (sem falsos positivos), inferência de
cargo/empresa e o matching determinístico requisito ↔ evidência textual
(núcleo anti-alucinação do job-context).
"""
import pytest

from trymypost_ai.domain import rag_metadata as rm


# ---------------------------------------------------------------------------
# split_into_sections / classify_section_title
# ---------------------------------------------------------------------------

class TestSplitIntoSections:
    def test_curriculo_pt_com_secoes(self, sample_curriculum):
        blocks = rm.split_into_sections(sample_curriculum)
        types = {b.type for b in blocks}
        assert types == {
            "other",       # RESUMO
            "experience",  # EXPERIÊNCIA PROFISSIONAL
            "education",   # FORMAÇÃO ACADÊMICA
            "course",      # CURSOS
            "certification",  # CERTIFICAÇÕES
            "project",     # PROJETOS
            "skill",       # HABILIDADES
        }
        by_type = {b.type: b for b in blocks}
        assert by_type["experience"].title == "EXPERIÊNCIA PROFISSIONAL"
        assert "Empresa Alfa" in by_type["experience"].text
        assert "Bacharelado" in by_type["education"].text
        assert "AZ-204" in by_type["certification"].text
        assert "Sistema de pedidos" in by_type["project"].text
        assert "RabbitMQ" in by_type["skill"].text

    def test_curriculo_ingles(self):
        cv = """JOHN DOE

SUMMARY
Backend developer.

PROFESSIONAL EXPERIENCE
Senior .NET Developer | ACME Corp (2020 - Present)
Built REST APIs.

EDUCATION
BSc in Computer Science.

SKILLS
C#, Docker, Kubernetes.
"""
        blocks = rm.split_into_sections(cv)
        by_type = {b.type: b for b in blocks}
        assert "experience" in by_type
        assert "education" in by_type
        assert "skill" in by_type
        assert by_type["experience"].title == "PROFESSIONAL EXPERIENCE"

    def test_sem_cabecalhos_vira_secao_unica_other(self):
        text = "Texto corrido sem qualquer cabeçalho de seção. " * 10
        blocks = rm.split_into_sections(text)
        assert len(blocks) == 1
        assert blocks[0].type == "other"
        assert blocks[0].title is None
        assert blocks[0].text.strip() == text.strip()

    def test_headers_markdown_e_colons(self):
        text = "## Experience\n- work a\n\nSkills:\nC# and Docker"
        blocks = rm.split_into_sections(text)
        assert [b.type for b in blocks] == ["experience", "skill"]
        assert blocks[0].title == "Experience"
        assert blocks[1].title == "Skills"

    def test_linha_com_bullet_nao_e_cabecalho(self):
        # "- Cursos de inglês concluídos recentemente" tem palavra-chave
        # mas é item de lista — não pode virar fronteira de seção.
        text = "## Skills\n- Cursos de Docker concluídos\n- C# avançado"
        blocks = rm.split_into_sections(text)
        assert len(blocks) == 1
        assert blocks[0].type == "skill"
        assert "Cursos de Docker" in blocks[0].text

    def test_conteudo_nao_e_perdido(self, sample_curriculum):
        blocks = rm.split_into_sections(sample_curriculum)
        joined = "\n".join(b.text for b in blocks)
        for fragment in (
            "Candidato Exemplo",
            "Empresa Alfa",
            "Empresa Beta",
            "Universidade Exemplo",
            "Plataforma Exemplo",
            "Microsoft (2023)",
            "Sistema de pedidos",
            "xUnit",
        ):
            assert fragment in joined


class TestClassifySectionTitle:
    @pytest.mark.parametrize("title,expected", [
        ("EXPERIÊNCIA PROFISSIONAL", "experience"),
        ("Experiência", "experience"),
        ("Work Experience", "experience"),
        ("PROJETOS", "project"),
        ("Projects", "project"),
        ("FORMAÇÃO ACADÊMICA", "education"),
        ("Education", "education"),
        ("Cursos", "course"),
        ("Formação Complementar", "course"),
        ("HABILIDADES", "skill"),
        ("Technical Skills", "skill"),
        ("Idiomas", "skill"),
        ("CERTIFICAÇÕES", "certification"),
        ("Certifications", "certification"),
        ("Resumo", "other"),
        ("Dados Pessoais", "other"),
        ("Título Não Mapeado", "other"),
        (None, "other"),
    ])
    def test_classification(self, title, expected):
        assert rm.classify_section_title(title) == expected


# ---------------------------------------------------------------------------
# extract_technologies
# ---------------------------------------------------------------------------

class TestExtractTechnologies:
    def test_tecnologias_comuns(self):
        text = "Desenvolvimento com C#, ASP.NET Core, RabbitMQ e Docker em microsserviços"
        assert set(rm.extract_technologies(text)) >= {
            "C#", "ASP.NET Core", "RabbitMQ", "Docker", "Microservices",
        }

    def test_falsos_positivos_evitados(self):
        # "javascript" não deve marcar "Java"; "NosQL" não marca "SQL";
        # "GitHub" não marca "Git"; "ASP.NET" não marca ".NET".
        assert "Java" not in rm.extract_technologies("Muito JavaScript moderno")
        assert "SQL" not in rm.extract_technologies("Banco NoSQL apenas")
        assert "Git" not in rm.extract_technologies("Perfil no GitHub")
        assert ".NET" not in rm.extract_technologies("Apis em ASP.NET Core")

    def test_variacoes_ortograficas(self):
        assert "C#" in rm.extract_technologies("Csharp e C# na veia")
        assert ".NET" in rm.extract_technologies("experiência em dotnet")
        assert "Node.js" in rm.extract_technologies("NodeJS e Node")
        assert "Kubernetes" in rm.extract_technologies("K8s em produção")
        assert "PostgreSQL" in rm.extract_technologies("postgres como SGBD")

    def test_texto_vazio(self):
        assert rm.extract_technologies("") == []
        assert rm.extract_technologies(None) == []

    def test_acentos_normalizados(self):
        assert "Microservices" in rm.extract_technologies("arquitetura de microsserviços")


# ---------------------------------------------------------------------------
# normalize_for_match / infer_position_company
# ---------------------------------------------------------------------------

class TestNormalization:
    def test_normalize_for_match(self):
        assert rm.normalize_for_match("Microsserviços") == "microsservicos"
        assert rm.normalize_for_match("ASP.NET Core 8") == "asp.net core 8"
        assert rm.normalize_for_match("C#") == "c#"
        assert rm.normalize_for_match(None) == ""


class TestInferPositionCompany:
    def test_pipe_com_datas(self):
        position, company = rm.infer_position_company(
            "Desenvolvedor .NET Sênior | Empresa Alfa (2021 - Presente)"
        )
        assert position == "Desenvolvedor .NET Sênior"
        assert company == "Empresa Alfa"

    def test_traco_com_parenteses(self):
        position, company = rm.infer_position_company(
            "Desenvolvedor .NET – Empresa Beta (2018 - 2021)"
        )
        assert position == "Desenvolvedor .NET"
        assert company == "Empresa Beta"

    def test_senioridade_nao_vira_empresa(self):
        position, company = rm.infer_position_company("Desenvolvedor .NET - Pleno")
        assert position == "Desenvolvedor .NET"
        assert company is None

    def test_sem_separador(self):
        assert rm.infer_position_company("Desenvolvedor Backend Sênior") == (None, None)

    def test_texto_vazio(self):
        assert rm.infer_position_company("") == (None, None)
        assert rm.infer_position_company(None) == (None, None)


# ---------------------------------------------------------------------------
# requirement_matches_text — núcleo anti-alucinação
# ---------------------------------------------------------------------------

class TestRequirementMatchesText:
    CONTENT = (
        "Desenvolvedor .NET na Empresa Alfa. Desenvolvimento de APIs REST com "
        "ASP.NET Core e C#, mensageria com RabbitMQ e deploy com Docker em "
        "ambiente de microsserviços. Inglês fluente para leitura técnica."
    )

    def test_requisito_tecnologia_exata(self):
        assert rm.requirement_matches_text("C#", self.CONTENT)
        assert rm.requirement_matches_text("ASP.NET Core", self.CONTENT)
        assert rm.requirement_matches_text("RabbitMQ", self.CONTENT)
        assert rm.requirement_matches_text("Docker", self.CONTENT)

    def test_requisito_ausente_nao_e_inferido(self):
        # NÃO existe Kubernetes no conteúdo — ter Docker/microsserviços
        # NÃO pode fazer o requisito casar (anti-alucinação).
        assert not rm.requirement_matches_text("Kubernetes", self.CONTENT)
        assert not rm.requirement_matches_text("AWS", self.CONTENT)
        assert not rm.requirement_matches_text("React", self.CONTENT)

    def test_alias_csharp(self):
        assert rm.requirement_matches_text("CSharp", "projetos em C#")
        assert rm.requirement_matches_text("C#", "projetos em CSharp")

    def test_requisito_sentenca_completa(self):
        assert rm.requirement_matches_text(
            "Experiência com mensageria com RabbitMQ", self.CONTENT
        )

    def test_requisito_sentenca_por_termos_significativos(self):
        assert rm.requirement_matches_text("Experiência com Docker", self.CONTENT)
        assert rm.requirement_matches_text("Inglês fluente", self.CONTENT)

    def test_termos_incompletos_nao_casam(self):
        # "trabalho em equipe" não está no conteúdo → não pode casar
        assert not rm.requirement_matches_text("trabalho em equipe", self.CONTENT)

    def test_alternativas_ou(self):
        assert rm.requirement_matches_text("Kafka ou RabbitMQ", self.CONTENT)
        assert not rm.requirement_matches_text("Kafka ou ActiveMQ", self.CONTENT)

    def test_plural(self):
        assert rm.requirement_matches_text("Microsserviços", self.CONTENT)
        assert rm.requirement_matches_text("Microsserviço", "arquitetura de microsserviços")

    def test_via_metadata_technologies(self):
        # O texto não menciona RabbitMQ, mas o metadata registra a tech.
        assert rm.requirement_matches_text("RabbitMQ", "mensageria assíncrona", ["RabbitMQ"])
        assert not rm.requirement_matches_text("Kubernetes", "mensageria", ["RabbitMQ"])

    def test_ingles_vs_portugues(self):
        assert rm.requirement_matches_text("Microservices", "arquitetura de microsserviços")
        assert rm.requirement_matches_text("Microsserviços", "microservices architecture")

    def test_barra_como_alternativa(self):
        assert rm.requirement_matches_text("RabbitMQ/Kafka", self.CONTENT)
        assert not rm.requirement_matches_text("PostgreSQL/SQL Server", self.CONTENT)

    def test_entradas_vazias(self):
        assert not rm.requirement_matches_text("", self.CONTENT)
        assert not rm.requirement_matches_text("C#", "")
        assert not rm.requirement_matches_text(None, None)


# ---------------------------------------------------------------------------
# build_chunk_metadata / infer_document_source
# ---------------------------------------------------------------------------

class TestBuildChunkMetadata:
    def test_primeiro_chunk_experiencia(self):
        section = rm.SectionBlock(
            title="EXPERIÊNCIA PROFISSIONAL", type="experience",
            text="Desenvolvedor .NET | Empresa Alfa (2021 - Presente)\nAPIs com C#",
        )
        metadata = rm.build_chunk_metadata(section, section.text, 0)
        assert metadata["type"] == "experience"
        assert metadata["section"] == "EXPERIÊNCIA PROFISSIONAL"
        assert metadata["position"] == "Desenvolvedor .NET"
        assert metadata["company"] == "Empresa Alfa"
        assert "C#" in metadata["technologies"]

    def test_chunks_seguintes_sem_posicao(self):
        section = rm.SectionBlock(title="Projects", type="project", text="Sistema X")
        metadata = rm.build_chunk_metadata(section, "continuação do texto do projeto", 1)
        assert "position" not in metadata
        assert "company" not in metadata

    def test_secao_sem_estrutura(self):
        section = rm.SectionBlock(title=None, type="other", text="bloco corrido")
        metadata = rm.build_chunk_metadata(section, "bloco corrido", 0)
        assert metadata == {"type": "other", "section": None}


class TestInferDocumentSource:
    def test_titulos_de_curriculo(self):
        assert rm.infer_document_source("curriculo-2024.pdf") == "curriculum"
        assert rm.infer_document_source("Currículo Atual.docx") == "curriculum"
        assert rm.infer_document_source("meu CV final") == "curriculum"
        assert rm.infer_document_source("resume.pdf") == "curriculum"

    def test_titulos_genericos(self):
        assert rm.infer_document_source("notas de reunião") == "document"
        assert rm.infer_document_source("") == "document"
        assert rm.infer_document_source(None) == "document"
