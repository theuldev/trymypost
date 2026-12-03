"""Contexto do candidato a partir da Base de Conhecimento (RAG).

Substitui o antigo "Perfil do Candidato" (campos fixos na tabela
user_profiles): o currículo cadastrado na página Armazenamento passa a
ser a fonte única de nome, contatos, experiência e pretensão salarial.

Usado pelos pipelines de e-mail e de análise de vaga:
  1. Recupera chunks do currículo no vector store (rag_service.search)
  2. Extrai dados estruturados via LLM (candidate_extractor.yaml)
  3. Formata o resumo para os prompts de matching/synthesis
"""
import logging
from typing import Any, Callable, Dict, List, Optional, Tuple

from langchain_core.prompts import PromptTemplate
from langchain_core.output_parsers import StrOutputParser

from trymypost_ai.application.rag import service as rag_service
from trymypost_ai.application.prompts import get_prompt
from trymypost_ai.application.services.llm_retry import invoke_with_rate_limit_retry

logger = logging.getLogger(__name__)

MAX_EVIDENCE_CHUNKS = 14
MAX_JOB_ALIGNED_QUERIES = 6

CANDIDATE_FIELDS = (
    "full_name",
    "phone_or_whatsapp",
    "linkedin_url",
    "github_url",
    "salary_expectation",
)

# Queries fixas: contatos + experiência geral + pretensão salarial
CONTACT_QUERY = (
    "Nome completo, telefone, WhatsApp, LinkedIn, GitHub e outros contatos do candidato"
)
EXPERIENCE_QUERY = (
    "Experiências profissionais, projetos, tecnologias e responsabilidades do candidato"
)
SALARY_QUERY = (
    "Pretensão salarial, expectativa salarial ou faixa de salário do candidato"
)


def _parse_json(text: Any):
    """Leniently parse JSON from an LLM response. Returns a list/dict or None."""
    import json
    import re

    if text is None:
        return None
    if isinstance(text, (list, dict)):
        return text

    s = text if isinstance(text, str) else str(text)

    # Strip markdown code fences
    fence = re.search(r'```(?:json)?\s*([\s\S]*?)```', s)
    if fence:
        s = fence.group(1)

    s = s.strip()

    # Try direct parse first
    try:
        return json.loads(s)
    except Exception:
        pass

    # Try to extract the first JSON array/object
    for start, end in (('[', ']'), ('{', '}')):
        i = s.find(start)
        if i == -1:
            continue
        j = s.rfind(end)
        if j > i:
            candidate = s[i:j + 1]
            try:
                return json.loads(candidate)
            except Exception:
                continue

    return None


def build_job_aligned_queries(
    key_requirements: Optional[List[str]],
    technologies: Optional[List[str]],
    max_queries: int = MAX_JOB_ALIGNED_QUERIES,
) -> List[str]:
    """Queries de RAG alinhadas à vaga, no padrão do pipeline de análise."""
    queries: List[str] = []
    for requirement in list(key_requirements or []):
        description = str(requirement).strip()
        if description:
            queries.append(
                f"Experiência profissional do candidato relacionada a: {description}"
            )
        if len(queries) >= max_queries:
            return queries
    for technology in list(technologies or []):
        tech = str(technology).strip()
        if tech:
            queries.append(f"Experiência do candidato com a tecnologia: {tech}")
        if len(queries) >= max_queries:
            break
    return queries


async def ensure_resume_available(settings) -> None:
    """Garante que há currículo na Base de Conhecimento antes de gerar e-mail.

    Levanta erro claro quando não há documento cadastrado ou o vector
    store está fora do ar — substitui a antiga validação de full_name.
    """
    store_ok = await rag_service.ensure_vector_store(settings)
    if not store_ok:
        raise RuntimeError(
            "Base de conhecimento indisponível. Verifique a conexão do "
            "vector store na página Armazenamento e tente novamente."
        )
    documents = await rag_service.list_documents(settings)
    if not documents:
        raise ValueError(
            "Nenhum currículo encontrado na Base de Conhecimento. "
            "Cadastre seu currículo (PDF, DOCX ou TXT) na página "
            "Armazenamento antes de gerar e-mails de candidatura."
        )


async def retrieve_candidate_evidence(
    settings,
    extra_queries: Optional[List[str]] = None,
) -> Tuple[List[Dict[str, Any]], bool]:
    """Busca chunks do currículo: contatos + experiência + queries extras."""
    try:
        store_ok = await rag_service.ensure_vector_store(settings)
    except Exception:
        logger.warning(
            "RAG: vector store indisponível para recuperar o currículo",
            exc_info=True,
        )
        return [], False
    if not store_ok:
        return [], False

    queries = [CONTACT_QUERY, EXPERIENCE_QUERY, SALARY_QUERY] + list(
        extra_queries or []
    )

    pool: List[Dict[str, Any]] = []
    seen: set = set()
    for query in queries:
        try:
            matches = await rag_service.search(query, app_settings=settings, k=3)
        except Exception:
            continue
        for m in matches:
            content = (m.get("content") or "").strip()
            key = content[:200]
            if content and key not in seen:
                seen.add(key)
                pool.append({
                    "content": content,
                    "title": m.get("title"),
                    "score": m.get("score"),
                })

    pool.sort(key=lambda e: e.get("score") or 0, reverse=True)
    return pool[:MAX_EVIDENCE_CHUNKS], True


def format_evidence_pool(pool: List[Dict[str, Any]]) -> str:
    """Formata o pool de evidências para injeção em prompts."""
    if not pool:
        return "(nenhuma evidência recuperada — a base de conhecimento pode estar vazia)"
    blocks = []
    for i, e in enumerate(pool, 1):
        blocks.append(f"[E{i}] (fonte: {e.get('title') or 'documento'}) {e['content']}")
    return "\n\n".join(blocks)


async def extract_candidate_data(
    llm,
    pool: List[Dict[str, Any]],
    tracker: Any = None,
    on_retry: Optional[Callable] = None,
) -> Dict[str, Optional[str]]:
    """Extrai dados estruturados do candidato do pool de evidências via LLM.

    Retorna {full_name, phone_or_whatsapp, linkedin_url, github_url,
    salary_expectation} — None onde o currículo não informar.
    """
    if not pool:
        return {field: None for field in CANDIDATE_FIELDS}

    if tracker:
        tracker.set_step("candidate_extraction")
    run_config = {"callbacks": [tracker]} if tracker else None

    prompt_data = get_prompt("candidate_extractor")
    if not prompt_data:
        return {field: None for field in CANDIDATE_FIELDS}

    template = prompt_data.get("template", "")
    input_variables = prompt_data.get("input_variables", ["evidence_pool"])

    prompt = PromptTemplate(template=template, input_variables=input_variables)
    chain = prompt | llm | StrOutputParser()

    raw = await invoke_with_rate_limit_retry(
        lambda: chain.ainvoke(
            {"evidence_pool": format_evidence_pool(pool)}, config=run_config
        ),
        description="candidate data extraction",
        on_retry=on_retry,
    )

    parsed = _parse_json(raw)
    if not isinstance(parsed, dict):
        logger.warning("Extração de dados do candidato não retornou JSON válido")
        parsed = {}

    extracted: Dict[str, Optional[str]] = {}
    for field in CANDIDATE_FIELDS:
        value = parsed.get(field)
        # LLMs às vezes retornam números (ex.: salário) — aceita como string
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            value = str(value)
        if isinstance(value, str) and value.strip():
            extracted[field] = value.strip()
        else:
            extracted[field] = None
    return extracted


def format_profile_summary(extracted: Dict[str, Optional[str]]) -> str:
    """Resumo estruturado do candidato para os prompts de job matching/synthesis."""
    parts = []
    if extracted.get("full_name"):
        parts.append(f"Name: {extracted['full_name']}")
    if extracted.get("phone_or_whatsapp"):
        parts.append(f"Phone/WhatsApp: {extracted['phone_or_whatsapp']}")
    if extracted.get("linkedin_url"):
        parts.append(f"LinkedIn: {extracted['linkedin_url']}")
    if extracted.get("github_url"):
        parts.append(f"GitHub: {extracted['github_url']}")
    if extracted.get("salary_expectation"):
        parts.append(f"Stated salary expectation: {extracted['salary_expectation']}")
    return "\n".join(parts) or "(no candidate data found in the knowledge base)"
