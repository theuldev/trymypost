"""Serviço do Candidate Profile: mapeamento flat↔nested, semânticas de
atualização e fatos para a análise de vagas.

Determinístico por definição — nada aqui toca o RAG ou o LLM. O pipeline
de análise (/jobs/analyze) consome `facts_for_job_analysis` e
`salary_expectation_text`, que expõem APENAS fatos profissionais
(localização/disponibilidade/pretensão/cargo desejado). Dados pessoais
de contato (nome, email, telefone, links) NUNCA são enviados ao LLM —
são exclusivos da extensão/preenchimento de formulários.
"""
import json
from typing import Any, Dict, Optional

from pydantic import ValidationError

from trymypost_ai.infrastructure.db.models.candidate_profile import CandidateProfile
from trymypost_ai.transport.http.schemas.candidate_profile import CandidateProfileUpdate, ProfileSalaryExpectation


def _validation_message(exc: ValidationError) -> str:
    for error in exc.errors():
        message = str(error.get("msg") or "")
        if message.startswith("Value error, "):
            message = message[len("Value error, "):]
        if message:
            return message
    return "Pretensão salarial inválida."


def profile_to_dict(profile: CandidateProfile) -> Dict[str, Any]:
    """Modelo plano (colunas) → representação aninhada da API."""
    return {
        "id": profile.id,
        "resume": getattr(profile, "resume_file", None),
        "personal": {
            "full_name": profile.full_name,
            "email": profile.email,
            "phone": profile.phone,
            "postal_code": getattr(profile, "postal_code", None),
            "city": profile.city,
            "state": profile.state,
            "country": profile.country,
        },
        "professional": {
            "desired_position": profile.desired_position,
            "salary_expectation": {
                "min": profile.salary_min,
                "max": profile.salary_max,
                "currency": profile.salary_currency or "BRL",
            },
            "availability": profile.availability,
            "work_mode": profile.work_mode,
        },
        "links": {
            "linkedin": profile.linkedin_url,
            "github": profile.github_url,
            "portfolio": profile.portfolio_url,
        },
        "education": profile.education or [],
        "experiences": profile.experiences or [],
        "projects": profile.projects or [],
        "skills": profile.skills or [],
        "created_at": profile.created_at,
        "updated_at": profile.updated_at,
    }


def _merged_salary(profile: CandidateProfile, provided: Dict[str, Any]) -> ProfileSalaryExpectation:
    """Mescla a pretensão fornecida com a existente e valida o resultado
    (garante min <= max mesmo em updates parciais).

    Erros viram ValueError (contrato das rotas: ValueError → 422)."""
    merged = {
        "min": profile.salary_min,
        "max": profile.salary_max,
        "currency": profile.salary_currency or "BRL",
    }
    merged.update({k: v for k, v in (provided or {}).items() if v is not None})
    try:
        return ProfileSalaryExpectation.model_validate(merged)
    except ValidationError as exc:
        raise ValueError(_validation_message(exc)) from exc


def apply_profile_update(
    profile: CandidateProfile,
    request: CandidateProfileUpdate,
    *,
    partial: bool,
) -> CandidateProfile:
    """Aplica o update no modelo plano, em lugar (sem commit).

    partial=False (POST/PUT): grupos presentes substituem o grupo inteiro
    (campos omitidos dentro do grupo são limpos); grupos ausentes são
    preservados.

    partial=True (PATCH): merge campo a campo — apenas os campos enviados
    mudam; null explícito limpa o campo. A pretensão salarial é mesclada e
    o RESULTADO é re-validado (patch de min pode conflitar com max atual).
    Education é atômica: lista enviada substitui inteira.
    """
    data = request.model_dump(exclude_unset=True)

    if "personal" in data:
        personal = data["personal"]
        if not partial:
            personal = {
                "full_name": None, "email": None, "phone": None, "postal_code": None,
                "city": None, "state": None, "country": None,
                **personal,
            }
        profile.full_name = personal.get("full_name", profile.full_name)
        profile.email = personal.get("email", profile.email)
        profile.phone = personal.get("phone", profile.phone)
        profile.postal_code = personal.get("postal_code", profile.postal_code)
        profile.city = personal.get("city", profile.city)
        profile.state = personal.get("state", profile.state)
        profile.country = personal.get("country", profile.country)

    if "professional" in data:
        professional = data["professional"]
        if not partial:
            professional = {
                "desired_position": None, "salary_expectation": {},
                "availability": None, "work_mode": None,
                **professional,
            }
        if "desired_position" in professional:
            profile.desired_position = professional["desired_position"]
        if "availability" in professional:
            profile.availability = professional["availability"]
        if "work_mode" in professional:
            profile.work_mode = professional["work_mode"]
        if "salary_expectation" in professional:
            salary = _merged_salary(profile, professional["salary_expectation"])
            profile.salary_min = salary.min
            profile.salary_max = salary.max
            profile.salary_currency = salary.currency

    if "links" in data:
        links = data["links"]
        if not partial:
            links = {
                "linkedin": None, "github": None, "portfolio": None,
                **links,
            }
        if "linkedin" in links:
            profile.linkedin_url = links["linkedin"]
        if "github" in links:
            profile.github_url = links["github"]
        if "portfolio" in links:
            profile.portfolio_url = links["portfolio"]

    if "education" in data:
        profile.education = data["education"] or []
    if "experiences" in data:
        profile.experiences = data["experiences"] or []
    if "projects" in data:
        profile.projects = data["projects"] or []
    if "skills" in data:
        profile.skills = data["skills"] or []

    return profile


def salary_expectation_text(profile: CandidateProfile) -> Optional[str]:
    """Pretensão configurada, formatada para contexto do LLM.

    None quando nada foi configurado (o pipeline cai no fallback do RAG).
    """
    if profile.salary_min is None and profile.salary_max is None:
        return None
    currency = profile.salary_currency or "BRL"
    if profile.salary_min is not None and profile.salary_max is not None:
        return (
            f"Pretensão salarial configurada pelo candidato: "
            f"{profile.salary_min} a {profile.salary_max} {currency} (bruto mensal)."
        )
    if profile.salary_min is not None:
        return (
            f"Pretensão salarial configurada pelo candidato: mínimo "
            f"{profile.salary_min} {currency} (bruto mensal)."
        )
    return (
        f"Pretensão salarial configurada pelo candidato: máximo "
        f"{profile.salary_max} {currency} (bruto mensal)."
    )


def facts_for_job_analysis(profile: CandidateProfile) -> Dict[str, Any]:
    """Fatos do perfil para a análise de vagas (/jobs/analyze).

    APENAS fatos profissionais — o que o candidato busca e onde está.
    Dados de contato (nome, email, telefone, links) são excluídos por
    privacidade: a análise não precisa deles e a extensão os busca
    diretamente no GET /candidate-profile.
    """
    salary_min = profile.salary_min
    salary_max = profile.salary_max
    has_salary = salary_min is not None or salary_max is not None
    return {
        "desired_position": profile.desired_position,
        "salary_expectation": (
            {
                "min": salary_min,
                "max": salary_max,
                "currency": profile.salary_currency or "BRL",
            }
            if has_salary else None
        ),
        "availability": profile.availability,
        "work_mode": profile.work_mode,
        "location": {
            "city": profile.city,
            "state": profile.state,
            "country": profile.country,
        },
    }


def facts_json_for_prompt(profile: CandidateProfile) -> str:
    return json.dumps(facts_for_job_analysis(profile), ensure_ascii=False)
