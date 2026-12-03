"""Schemas do Candidate Profile — dados estruturados e determinísticos.

Separação de responsabilidades da aplicação:
- Candidate Profile (aqui): dados pessoais/profissionais fixos, lidos
  direto do banco — sem RAG, sem LLM;
- RAG: conhecimento contextual (experiências, projetos, tecnologias);
- LLM: interpretação/geração (análise de vagas, respostas).

Contrato pensado para a futura extensão de navegador: um único
GET /candidate-profile devolve todos os campos (null quando vazios) —
mapeamento direto campo do formulário → propriedade do perfil.

Validações propositalmente flexíveis (formulários do mundo real aceitam
telefone com máscaras, URLs com variações): aceita-se o razoável,
rejeita-se o claramente inválido.
"""
import re
from datetime import datetime
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


def _empty_str_to_none(value: Any) -> Any:
    """Normaliza strings vazias como None (campos opcionais)."""
    if isinstance(value, str) and not value.strip():
        return None
    return value


_PHONE_CHARS_RE = re.compile(r"^[+()\[\]\s\d\-.]{6,25}$")


class ProfileSalaryExpectation(BaseModel):
    """Pretensão salarial configurada pelo candidato (não confundir com a
    recomendação calculada por /jobs/analyze, que nunca sobrescreve esta)."""
    min: Optional[int] = Field(None, ge=0)
    max: Optional[int] = Field(None, ge=0)
    currency: str = Field("BRL", min_length=3, max_length=5)

    model_config = ConfigDict(protected_namespaces=())

    @field_validator("currency")
    @classmethod
    def _normalize_currency(cls, value):
        if value is None:
            return "BRL"
        currency = str(value).strip().upper()
        return currency or "BRL"

    @model_validator(mode="after")
    def _validate_range(self):
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(
                "O valor mínimo da pretensão salarial não pode ser maior que o máximo."
            )
        return self


class PersonalInfo(BaseModel):
    full_name: Optional[str] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    postal_code: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    country: Optional[str] = None

    model_config = ConfigDict(protected_namespaces=())

    @field_validator("*", mode="before")
    @classmethod
    def _normalize_strings(cls, value):
        return _empty_str_to_none(value)

    @field_validator("full_name", "city", "state", "country")
    @classmethod
    def _strip_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("phone")
    @classmethod
    def _validate_phone(cls, value):
        """Telefones com formatos razoáveis (máscaras, +, espaços) são
        aceitos como enviados — sem normalização rígida, pronto para
        preencher formulários."""
        if value is None:
            return None
        cleaned = value.strip()
        digits = re.sub(r"\D", "", cleaned)
        if len(digits) < 8 or len(digits) > 15:
            raise ValueError("Telefone deve ter entre 8 e 15 dígitos.")
        if not _PHONE_CHARS_RE.fullmatch(cleaned):
            raise ValueError("Telefone contém caracteres inválidos.")
        return cleaned

    @field_validator("postal_code")
    @classmethod
    def _validate_postal_code(cls, value):
        if value is None:
            return None
        digits = re.sub(r"\D", "", value)
        if not re.fullmatch(r"\d{5}-?\d{3}", value.strip()):
            raise ValueError("CEP deve conter 8 dígitos.")
        return f"{digits[:5]}-{digits[5:]}"


class ProfessionalInfo(BaseModel):
    desired_position: Optional[str] = None
    salary_expectation: ProfileSalaryExpectation = Field(default_factory=ProfileSalaryExpectation)
    availability: Optional[str] = None
    work_mode: Optional[str] = None

    model_config = ConfigDict(protected_namespaces=())

    @field_validator("*", mode="before")
    @classmethod
    def _normalize_strings(cls, value):
        return _empty_str_to_none(value)

    @field_validator("desired_position", "availability", "work_mode")
    @classmethod
    def _strip_text(cls, value):
        return value.strip() if isinstance(value, str) else value


def _validate_profile_url(value: Optional[str], expected_host: Optional[str], field_name: str) -> Optional[str]:
    if value is None:
        return None
    url = value.strip()
    if not re.match(r"^https?://", url):
        raise ValueError(f"{field_name} deve ser uma URL começando com http:// ou https://.")
    host = urlparse(url).netloc.lower()
    if not host:
        raise ValueError(f"{field_name} deve conter um domínio válido.")
    if expected_host and expected_host not in host:
        raise ValueError(f"{field_name} deve ser uma URL de {expected_host}.")
    return url


class ProfileLinks(BaseModel):
    linkedin: Optional[str] = None
    github: Optional[str] = None
    portfolio: Optional[str] = None

    model_config = ConfigDict(protected_namespaces=())

    @field_validator("*", mode="before")
    @classmethod
    def _normalize_strings(cls, value):
        return _empty_str_to_none(value)

    @field_validator("linkedin")
    @classmethod
    def _validate_linkedin(cls, value):
        return _validate_profile_url(value, "linkedin.com", "LinkedIn")

    @field_validator("github")
    @classmethod
    def _validate_github(cls, value):
        return _validate_profile_url(value, "github.com", "GitHub")

    @field_validator("portfolio")
    @classmethod
    def _validate_portfolio(cls, value):
        # portfólio aceita qualquer host http(s)
        return _validate_profile_url(value, None, "Portfólio")


class EducationEntry(BaseModel):
    """Entrada de formação para formulários.

    Todos os campos são opcionais e chaves extras são preservadas — a
    extensão pode confiar nos campos conhecidos e o usuário pode guardar
    detalhes adicionais sem perder nada.
    """
    institution: Optional[str] = None
    degree: Optional[str] = None
    field: Optional[str] = None
    start_year: Optional[int] = Field(None, ge=1900, le=2100)
    end_year: Optional[int] = Field(None, ge=1900, le=2100)
    notes: Optional[str] = None

    model_config = ConfigDict(extra="allow", protected_namespaces=())

    @field_validator("*", mode="before")
    @classmethod
    def _normalize_strings(cls, value):
        return _empty_str_to_none(value)


class ExperienceEntry(BaseModel):
    role: Optional[str] = Field(None, max_length=200)
    company: Optional[str] = Field(None, max_length=200)
    description: Optional[str] = Field(None, max_length=3000)
    technologies: List[str] = Field(default_factory=list, max_length=40)


class ProjectEntry(BaseModel):
    name: Optional[str] = Field(None, max_length=200)
    description: Optional[str] = Field(None, max_length=3000)
    technologies: List[str] = Field(default_factory=list, max_length=40)



class CandidateProfileUpdate(BaseModel):
    """Request de criação/atualização (POST/PUT/PATCH).

    Todos os grupos são opcionais:
    - POST/PUT: grupos presentes substituem o grupo inteiro (campos
      omitidos dentro do grupo são limpos);
    - PATCH: merge campo a campo (campos omitidos são preservados).
    """
    personal: Optional[PersonalInfo] = None
    professional: Optional[ProfessionalInfo] = None
    links: Optional[ProfileLinks] = None
    education: Optional[List[EducationEntry]] = None
    experiences: Optional[List[ExperienceEntry]] = None
    projects: Optional[List[ProjectEntry]] = None
    skills: Optional[List[str]] = None

    model_config = ConfigDict(protected_namespaces=())


class CandidateProfileResponse(BaseModel):
    """Perfil completo — sempre presente no GET (perfil inexistente vira
    um perfil vazio com nulls, shape estável para a extensão)."""
    id: str
    resume: Optional[Dict[str, Any]] = None
    personal: PersonalInfo = Field(default_factory=PersonalInfo)
    professional: ProfessionalInfo = Field(default_factory=ProfessionalInfo)
    links: ProfileLinks = Field(default_factory=ProfileLinks)
    education: List[EducationEntry] = Field(default_factory=list)
    experiences: List[ExperienceEntry] = Field(default_factory=list)
    projects: List[ProjectEntry] = Field(default_factory=list)
    skills: List[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(protected_namespaces=())


class CandidateProfileExtractionRequest(BaseModel):
    document_id: str = Field(min_length=1, max_length=36)


class CandidateProfileExtractedSalary(BaseModel):
    min: Optional[int] = Field(None, ge=0)
    max: Optional[int] = Field(None, ge=0)
    currency: Optional[str] = Field(None, min_length=3, max_length=5)

    model_config = ConfigDict(protected_namespaces=())


class CandidateProfileExtractedPersonal(BaseModel):
    full_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    country: Optional[str] = None

    model_config = ConfigDict(protected_namespaces=())


class CandidateProfileExtractedProfessional(BaseModel):
    desired_position: Optional[str] = None
    salary_expectation: CandidateProfileExtractedSalary = Field(default_factory=CandidateProfileExtractedSalary)
    availability: Optional[str] = None
    work_mode: Optional[str] = None

    model_config = ConfigDict(protected_namespaces=())


class CandidateProfileExtractedLinks(BaseModel):
    linkedin: Optional[str] = None
    github: Optional[str] = None
    portfolio: Optional[str] = None

    model_config = ConfigDict(protected_namespaces=())


class CandidateProfileExtractionResponse(BaseModel):
    personal: CandidateProfileExtractedPersonal = Field(default_factory=CandidateProfileExtractedPersonal)
    professional: CandidateProfileExtractedProfessional = Field(default_factory=CandidateProfileExtractedProfessional)
    links: CandidateProfileExtractedLinks = Field(default_factory=CandidateProfileExtractedLinks)
    education: List[EducationEntry] = Field(default_factory=list)
    experiences: List[ExperienceEntry] = Field(default_factory=list)
    projects: List[ProjectEntry] = Field(default_factory=list)
    skills: List[str] = Field(default_factory=list)

    model_config = ConfigDict(protected_namespaces=())
