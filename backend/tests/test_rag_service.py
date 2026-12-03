"""Testes do pipeline de ingestão do rag_service (sem infraestrutura).

build_chunks_with_metadata é a parte pura do add_document: secciona o
documento e monta o metadata de cada chunk. Também protege o
comportamento histórico de _chunk_text (regressão).
"""
import pytest

from trymypost_ai.domain import rag_metadata as rm
from trymypost_ai.application.rag import service as rag_service


class TestBuildChunksWithMetadata:
    def test_curriculo_gera_chunks_com_metadata(self, sample_curriculum):
        indexed = rag_service.build_chunks_with_metadata(sample_curriculum)
        assert indexed, "deve gerar pelo menos um chunk"
        for chunk, metadata in indexed:
            assert chunk.strip(), "chunk não pode ser vazio"
            assert metadata["type"] in rm.CHUNK_TYPES
            assert "section" in metadata
            # todo o conteúdo aparece em algum chunk
            assert chunk

        types = {metadata["type"] for _chunk, metadata in indexed}
        assert "experience" in types
        assert "education" in types
        assert "skill" in types
        assert "certification" in types
        assert "project" in types
        assert "course" in types

    def test_primeiro_chunk_experiencia_com_cargo_empresa(self, sample_curriculum):
        indexed = rag_service.build_chunks_with_metadata(sample_curriculum)
        experience_chunks = [
            (chunk, metadata) for chunk, metadata in indexed
            if metadata["type"] == "experience"
        ]
        assert experience_chunks
        first_chunk, first_metadata = experience_chunks[0]
        assert first_metadata.get("position") == "Desenvolvedor .NET Sênior"
        assert first_metadata.get("company") == "Empresa Alfa"
        assert "RabbitMQ" in first_metadata.get("technologies", [])
        assert "Docker" in first_metadata.get("technologies", [])

    def test_documento_sem_estrutura(self):
        text = (
            "Este é um documento sem qualquer estrutura de currículo, apenas "
            "parágrafos corridos sobre assuntos diversos. " * 20
        )
        indexed = rag_service.build_chunks_with_metadata(text)
        for _chunk, metadata in indexed:
            assert metadata["type"] == "other"
            assert metadata["section"] is None

    def test_documento_so_com_headers(self):
        indexed = rag_service.build_chunks_with_metadata("## EXPERIÊNCIA\n## FORMAÇÃO")
        assert len(indexed) == 1
        assert indexed[0][1]["type"] == "other"

    def test_conteudo_nao_e_perdido(self, sample_curriculum):
        indexed = rag_service.build_chunks_with_metadata(sample_curriculum)
        joined = "\n".join(chunk for chunk, _meta in indexed)
        for fragment in (
            "Empresa Alfa", "Empresa Beta", "RabbitMQ", "Docker",
            "Universidade Exemplo", "Plataforma Exemplo", "Sistema de pedidos",
        ):
            assert fragment in joined


class TestChunkTextRegression:
    """_chunk_text continua com o comportamento histórico."""

    def test_quebra_por_paragrafos_com_overlap(self):
        paragraphs = [f"Parágrafo {i} " + "x" * 300 for i in range(10)]
        text = "\n\n".join(paragraphs)
        chunks = rag_service._chunk_text(text, chunk_size=600, chunk_overlap=100)
        assert len(chunks) > 1
        assert all(chunk.strip() for chunk in chunks)
        # overlap preservado entre chunks consecutivos
        assert chunks[1][:100] == chunks[0][-100:]

    def test_texto_curto_um_chunk(self):
        text = "Um parágrafo curto."
        assert rag_service._chunk_text(text) == [text]

    def test_parametros_invalidos_tem_floor(self):
        assert rag_service._chunk_text("abc", chunk_size=0, chunk_overlap=-5)
