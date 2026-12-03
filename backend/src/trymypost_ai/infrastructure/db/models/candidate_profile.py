from sqlalchemy import Column, String, Integer, JSON, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db.tenancy import UserOwned


class CandidateProfile(UserOwned, Base):
    """Perfil estruturado e DETERMINÍSTICO do candidato.

    Fonte única de dados pessoais/profissionais para preenchimento de
    formulários (futura extensão de navegador) e para a análise de vagas —
    recuperados por leitura direta, sem RAG e sem LLM.

    Separação de responsabilidades:
    - CandidateProfile: quem é o candidato e o que ele busca (dados fixos);
    - RAG: conhecimento contextual (experiências, projetos, tecnologias);
    - LLM: interpretação e geração (análise de vagas, respostas).

    Substitui o antigo "Perfil" (user_profiles), removido da API. O
    armazenamento é plano por grupo (personal/professional/links) com
    education como JSON — o aninhamento acontece na camada de schemas.
    Tabela nova: create_all cobre bases existentes sem migração.
    """
    __tablename__ = "candidate_profiles"

    id = Column(String(36), primary_key=True, index=True)
    app_settings_id = Column(
        String(36), ForeignKey("app_settings.id"), unique=True, nullable=False
    )

    # personal
    full_name = Column(String(200), nullable=True)
    email = Column(String(255), nullable=True)
    phone = Column(String(50), nullable=True)
    postal_code = Column(String(9), nullable=True)
    resume_file = Column(JSON, nullable=True)
    city = Column(String(100), nullable=True)
    state = Column(String(100), nullable=True)
    country = Column(String(100), nullable=True)

    # professional
    desired_position = Column(String(200), nullable=True)
    salary_min = Column(Integer, nullable=True)
    salary_max = Column(Integer, nullable=True)
    salary_currency = Column(String(10), nullable=True)
    availability = Column(String(200), nullable=True)
    work_mode = Column(String(50), nullable=True)

    # links
    linkedin_url = Column(String(500), nullable=True)
    github_url = Column(String(500), nullable=True)
    portfolio_url = Column(String(500), nullable=True)

    # formação para formulários (conhecimento contextual de formação
    # continua no RAG; aqui entram apenas entradas estruturadas simples)
    education = Column(JSON, nullable=True)
    experiences = Column(JSON, nullable=True)
    projects = Column(JSON, nullable=True)
    skills = Column(JSON, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    app_settings = relationship("AppSettings")
