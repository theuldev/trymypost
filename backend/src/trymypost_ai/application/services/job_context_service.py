"""Recuperação orientada a vaga (job-context) sobre o RAG existente.

Recebe a descrição de uma vaga e/ou seus requisitos e devolve, do
currículo/base de conhecimento, os trechos relevantes organizados por
categoria — SEM gerar respostas de candidatura (isso é etapa posterior).

Fluxo (determinístico — nenhum LLM na recuperação):
  1. Normaliza os requisitos recebidos. Aceita strings simples
     ("C#", "RabbitMQ") ou objetos {description, technology, category},
     o mesmo formato da extração de vaga (job_extraction.yaml) — pronto
     para a futura extensão de navegador;
  2. Constrói consultas direcionadas: lotes de até 4 tecnologias,
     consultas específicas por categoria (idioma, formação, certificação,
     soft skill), contatos do candidato e o resumo da vaga;
  3. Busca múltipla no RAG existente (rag_service.search, k por
     consulta, rerank quando ativado nas configurações);
  4. Scan determinístico de TODOS os chunks para casar requisito ↔
     evidência textual (rag_metadata.requirement_matches_text). É daqui
     que saem matched/unmatched — um requisito sem presença escrita na
     base nunca é reportado como "matched" (anti-alucinação);
  5. Queries de verificação para requisitos com evidência em chunks
     fora do pool semântico;
  6. Organiza os trechos aceitos (score >= rag_min_score) por categoria:
     experiences, projects, skills, education, courses, certifications,
     other — chunks legados sem metadata caem em "other".
"""
import logging
from typing import Any, Dict, List, Optional, Tuple, Union

import trymypost_ai.domain.rag_metadata as rag_metadata
from trymypost_ai.application.rag import service as rag_service

logger = logging.getLogger(__name__)

K_PER_QUERY = 3
MAX_REQUIREMENTS = 24
MAX_VERIFICATION_QUERIES = 8
MAX_PER_BUCKET = 6
MAX_TOTAL_ITEMS = 24
DESCRIPTION_QUERY_MAX_CHARS = 500

CONTACT_QUERY = (
    "Nome completo, telefone, WhatsApp, e-mail, LinkedIn, GitHub e outros contatos do candidato"
)
DESCRIPTION_QUERY_PREFIX = (
    "Experiências profissionais, projetos, tecnologias e formação do candidato "
    "relevantes para a vaga: "
)
VERIFICATION_QUERY_PREFIX = (
    "Experiência, projetos, tecnologias e formação do candidato relacionados a: "
)

BUCKET_BY_TYPE = {
    "experience": "experiences",
    "project": "projects",
    "skill": "skills",
    "education": "education",
    "course": "courses",
    "certification": "certifications",
    "other": "other",
}
BUCKET_NAMES = tuple(BUCKET_BY_TYPE.values())


def normalize_requirements_input(raw: List[Union[str, Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Normaliza requisitos em strings ou objetos da extração de vaga.

    Aceita ["C#"] e [{"description": "...", "technology": "C#",
    "category": "technical"}]. Deduplica, limita o tamanho e aplica o
    teto de MAX_REQUIREMENTS.
    """
    requirements: List[Dict[str, Any]] = []
    seen: set = set()
    for item in raw or []:
        if isinstance(item, dict):
            description = str(item.get("description") or item.get("technology") or "").strip()
            technology = str(item.get("technology") or "").strip()
            category = str(item.get("category") or "").strip().lower()
        else:
            description = str(item or "").strip()
            technology = ""
            category = ""
        if not description:
            continue
        key = description.lower()
        if key in seen:
            continue
        seen.add(key)
        requirements.append({
            "description": description[:300],
            "technology": technology or None,
            "category": category or None,
        })
        if len(requirements) >= MAX_REQUIREMENTS:
            break
    return requirements


def build_query_groups(
    requirements: List[Dict[str, Any]],
    job_description: str,
) -> List[str]:
    """Monta as consultas de recuperação, no padrão do pipeline de
    análise de vaga (lotes de tecnologias + consultas por categoria)."""
    groups: List[str] = []
    technical_batch: List[str] = []

    def flush_technical() -> None:
        if technical_batch:
            groups.append(
                "Experiência profissional do candidato com: " + ", ".join(technical_batch)
            )
            technical_batch.clear()

    for requirement in requirements:
        category = requirement.get("category")
        description = requirement["description"]
        label = requirement.get("technology") or description
        if category in ("language", "education", "soft_skill", "certification", "experience"):
            if category == "language":
                groups.append(f"Idiomas do candidato: {description}")
            elif category == "education":
                groups.append(f"Formação acadêmica do candidato: {description}")
            elif category == "soft_skill":
                groups.append(f"Soft skills e competências comportamentais do candidato: {description}")
            elif category == "certification":
                groups.append(f"Certificações do candidato: {description}")
            else:
                groups.append(f"Experiência profissional do candidato relacionada a: {description}")
        else:
            technical_batch.append(label)
            if len(technical_batch) >= 4:
                flush_technical()
    flush_technical()

    groups.append(CONTACT_QUERY)
    description = (job_description or "").strip()
    if description:
        groups.append(DESCRIPTION_QUERY_PREFIX + description[:DESCRIPTION_QUERY_MAX_CHARS])
    return groups


async def _retrieve_pool(
    groups: List[str],
    settings,
    llm=None,
) -> Tuple[List[Dict[str, Any]], bool]:
    """Consulta o RAG por grupo e monta o pool deduplicado por chunk."""
    try:
        store_ok = await rag_service.ensure_vector_store(settings)
    except Exception:
        logger.warning("RAG: vector store indisponível para job-context", exc_info=True)
        return [], False
    if not store_ok:
        return [], False

    pool: Dict[str, Dict[str, Any]] = {}
    for query in groups:
        try:
            matches = await rag_service.search(
                query, app_settings=settings, k=K_PER_QUERY, llm=llm
            )
        except Exception:
            logger.warning("RAG: falha na consulta de job-context '%s'", query[:80], exc_info=True)
            continue
        for match in matches:
            chunk_id = match.get("id")
            if not chunk_id:
                continue
            current = pool.get(chunk_id)
            if current is None or (match.get("score") or 0) > (current.get("score") or 0):
                pool[chunk_id] = match
    return list(pool.values()), True


async def _scan_requirement_evidence(
    requirements: List[Dict[str, Any]],
    settings,
) -> Tuple[Dict[str, List[Dict[str, Any]]], bool]:
    """Casa cada requisito com evidência textual REAL na base.

    Percorre todos os chunks (conteúdo + technologies do metadata) e
    registra, por requisito, os chunks que o mencionam. Determinístico:
    sem LLM, sem inferência — Kubernetes não é "matched" só porque há
    Docker ou microsserviços no currículo.
    """
    try:
        chunks = await rag_service.all_chunks(settings)
    except Exception:
        logger.warning("RAG: falha ao listar chunks para scan de evidências", exc_info=True)
        chunks = []

    evidence: Dict[str, List[Dict[str, Any]]] = {
        requirement["description"]: [] for requirement in requirements
    }
    for requirement in requirements:
        description = requirement["description"]
        for chunk in chunks:
            metadata = chunk.get("metadata") or {}
            technologies = metadata.get("technologies") if isinstance(metadata, dict) else None
            if rag_metadata.requirement_matches_text(
                description, chunk.get("content") or "", technologies
            ):
                evidence[description].append(chunk)
    return evidence, bool(chunks)


def _item_matched_requirements(
    content: str,
    metadata: Dict[str, Any],
    requirements: List[Dict[str, Any]],
) -> List[str]:
    """Quais requisitos este chunk evidencia textualmente."""
    technologies = metadata.get("technologies") if isinstance(metadata, dict) else None
    return [
        requirement["description"]
        for requirement in requirements
        if rag_metadata.requirement_matches_text(requirement["description"], content, technologies)
    ]


def _to_item(
    match: Dict[str, Any],
    requirements: List[Dict[str, Any]],
) -> Dict[str, Any]:
    metadata = match.get("metadata") or {}
    if not isinstance(metadata, dict):
        metadata = {}
    content = (match.get("content") or "").strip()
    return {
        "content": content,
        "relevance": round(float(match.get("score") or 0.0), 4),
        "matched_requirements": _item_matched_requirements(content, metadata, requirements),
        "source": match.get("source") or "document",
        "document_title": match.get("title"),
        "type": metadata.get("type") or "other",
        "section": metadata.get("section"),
        "technologies": list(metadata.get("technologies") or []),
        "company": metadata.get("company"),
        "position": metadata.get("position"),
    }


def _empty_buckets() -> Dict[str, List[Dict[str, Any]]]:
    return {name: [] for name in BUCKET_NAMES}


async def build_job_context(
    job_description: Optional[str],
    requirements_raw: List[Union[str, Dict[str, Any]]],
    settings=None,
    llm=None,
) -> Dict[str, Any]:
    """Monta o contexto do candidato para uma vaga.

    Retorna matched/unmatched + trechos por categoria. Não gera respostas
    — apenas recupera e organiza conhecimento existente na base.
    """
    description = (job_description or "").strip()
    requirements = normalize_requirements_input(requirements_raw)
    if not requirements and not description:
        raise ValueError(
            "Informe a descrição da vaga e/ou pelo menos um requisito."
        )

    pool, store_ok = await _retrieve_pool(
        build_query_groups(requirements, description), settings, llm
    )
    matched: List[str] = []
    unmatched: List[str] = []
    evidence: Dict[str, List[Dict[str, Any]]] = {}
    kb_has_chunks = False
    if store_ok:
        # matched/unmatched só são afirmados quando dá para verificar de
        # verdade — store fora do ar deixa ambos vazios (indeterminado).
        evidence, kb_has_chunks = await _scan_requirement_evidence(requirements, settings)
        for requirement in requirements:
            if evidence.get(requirement["description"]):
                matched.append(requirement["description"])
            else:
                unmatched.append(requirement["description"])
    knowledge_base_available = store_ok and (kb_has_chunks or bool(pool))

    min_score = getattr(settings, "rag_min_score", None) or 0.5
    accepted: Dict[str, Dict[str, Any]] = {
        match["id"]: match for match in pool
        if match.get("id") and (match.get("score") or 0) >= min_score
    }

    needing_verification = [
        requirement
        for requirement in matched
        if not any(
            chunk.get("id") in accepted for chunk in evidence.get(requirement, [])
        )
    ]
    for requirement in needing_verification[:MAX_VERIFICATION_QUERIES]:
        try:
            matches = await rag_service.search(
                VERIFICATION_QUERY_PREFIX + requirement,
                app_settings=settings,
                k=2,
                llm=llm,
            )
        except Exception:
            continue
        for match in matches:
            if not match.get("id") or (match.get("score") or 0) < min_score:
                continue
            current = accepted.get(match["id"])
            if current is None or (match.get("score") or 0) > (current.get("score") or 0):
                accepted[match["id"]] = match

    buckets = _empty_buckets()
    per_bucket: Dict[str, int] = {name: 0 for name in BUCKET_NAMES}
    total_items = 0
    ordered = sorted(accepted.values(), key=lambda m: m.get("score") or 0, reverse=True)
    for match in ordered:
        if total_items >= MAX_TOTAL_ITEMS:
            break
        metadata = match.get("metadata") or {}
        chunk_type = metadata.get("type") if isinstance(metadata, dict) else None
        bucket = BUCKET_BY_TYPE.get(chunk_type or "other", "other")
        if per_bucket[bucket] >= MAX_PER_BUCKET:
            continue
        buckets[bucket].append(_to_item(match, requirements))
        per_bucket[bucket] += 1
        total_items += 1

    return {
        "matched_requirements": matched,
        "unmatched_requirements": unmatched,
        **buckets,
        "knowledge_base_available": knowledge_base_available,
        "total_items": total_items,
    }
