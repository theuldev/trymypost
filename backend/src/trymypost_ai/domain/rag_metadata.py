"""Estruturação determinística de documentos para o RAG (sem LLM).

Funções puras usadas na ingestão e na recuperação orientada a vagas:

- ``split_into_sections`` — divide um documento (ex.: currículo) em
  seções a partir de cabeçalhos (markdown, MAIÚSCULAS, ":" ou palavras
  conhecidas como "Experiência Profissional", "Formação", "Projects"...);
- ``classify_section_title`` — classifica uma seção em um dos tipos de
  chunk: experience | project | education | course | skill |
  certification | other;
- ``extract_technologies`` — detecta tecnologias citadas no texto a
  partir de um dicionário curado (C#, ASP.NET Core, RabbitMQ, Docker...).
  Só marca o que está escrito no texto — nunca inventa;
- ``infer_position_company`` — heurística conservadora de cargo/empresa
  a partir da primeira linha de um bloco de experiência/projeto;
- ``requirement_matches_text`` — casa um requisito de vaga com evidência
  textual real (frase completa, tecnologia citada ou todos os termos
  significativos). É o núcleo anti-alucinação do job-context: um
  requisito só é "matched" se houver evidência escrita na base;
- ``build_chunk_metadata`` — monta o metadata JSONB gravado em
  rag_chunks na ingestão.

Tudo aqui é determinístico (regex + normalização) e testável sem
infraestrutura. Documentos mal estruturados simplesmente caem no tipo
"other" — nenhum conteúdo é perdido.
"""
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

# Tipos de chunk suportados (metadata["type"] em rag_chunks)
CHUNK_TYPES = (
    "experience",
    "project",
    "education",
    "course",
    "skill",
    "certification",
    "other",
)


# ---------------------------------------------------------------------------
# Normalização
# ---------------------------------------------------------------------------

def normalize_for_match(text: Optional[str]) -> str:
    """Normaliza texto para comparação determinística.

    lowercase, sem acentos, mantendo [a-z0-9#+. ] e colapsando espaços.
    Exemplos: "ASP.NET Core" → "asp.net core"; "Microsserviços" →
    "microsservicos"; "C#" → "c#" (o '#' é preservado de propósito).
    """
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", str(text))
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    lowered = stripped.lower()
    lowered = re.sub(r"[^a-z0-9#+.\s]", " ", lowered)
    # Ponto encerrando token (fim de frase) vira espaço; pontos internos
    # de nomes como "asp.net"/"node.js" permanecem preservados.
    lowered = re.sub(r"\.(?=\s|$)", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


# Sinônimos aplicados a agulhas e palheiros normalizados (ambos os lados
# do matching), cobrindo grafias comuns de tecnologias.
_ALIASES = {
    "csharp": "c#",
    "c sharp": "c#",
    "dotnet": ".net",
    "dotnet core": ".net core",
    "aspnet": "asp.net",
    "asp net": "asp.net",
    "aspnet core": "asp.net core",
    "asp net core": "asp.net core",
    "nodejs": "node.js",
    "node js": "node.js",
    "k8s": "kubernetes",
    "powerbi": "power bi",
    "postgres": "postgresql",
    "postgre": "postgresql",
    "sqlserver": "sql server",
    "mssql": "sql server",
    "ef core": "entity framework core",
    "efcore": "entity framework core",
    "cicd": "ci cd",
    "js": "javascript",
}


def _apply_aliases(padded_norm: str) -> str:
    """Aplica os aliases em um texto normalizado (com padding de espaços)."""
    out = f" {padded_norm.strip()} "
    for source, target in sorted(_ALIASES.items(), key=lambda kv: -len(kv[0])):
        out = out.replace(f" {source} ", f" {target} ")
    return out.strip()


# ---------------------------------------------------------------------------
# Seções de currículo
# ---------------------------------------------------------------------------

# (palavra-chave normalizada, tipo). A detecção usa "startswith" na linha
# normalizada — cabeçalhos reais começam com o nome da seção. A lista é
# ordenada por tamanho descrescente para que termos mais específicos
# (ex.: "formacao complementar" → course) vençam os genéricos ("formacao"
# → education).
_SECTION_KEYWORDS: List[Tuple[str, str]] = [
    # experience
    ("experiencias profissionais", "experience"),
    ("experiencia profissional", "experience"),
    ("professional experience", "experience"),
    ("work experience", "experience"),
    ("historico profissional", "experience"),
    ("atuacao profissional", "experience"),
    ("experiencia", "experience"),
    ("experiencias", "experience"),
    ("experience", "experience"),
    ("carreira", "experience"),
    ("employment", "experience"),
    ("emprego", "experience"),
    ("empregos", "experience"),
    # project
    ("projetos", "project"),
    ("projeto", "project"),
    ("projects", "project"),
    ("project", "project"),
    ("portfolio", "project"),
    # certification
    ("certificacoes", "certification"),
    ("certificacao", "certification"),
    ("certifications", "certification"),
    ("certification", "certification"),
    ("licencas", "certification"),
    ("licenca", "certification"),
    ("licenses", "certification"),
    ("license", "certification"),
    ("credenciais", "certification"),
    ("credencial", "certification"),
    ("credential", "certification"),
    ("credentials", "certification"),
    ("badges", "certification"),
    ("badge", "certification"),
    # course (antes de "formacao", que é education)
    ("formacao complementar", "course"),
    ("formacoes complementares", "course"),
    ("cursos", "course"),
    ("curso", "course"),
    ("courses", "course"),
    ("course", "course"),
    ("capacitacao", "course"),
    ("treinamentos", "course"),
    ("treinamento", "course"),
    ("workshops", "course"),
    ("workshop", "course"),
    # education
    ("formacao academica", "education"),
    ("pos graduacao", "education"),
    ("educacao", "education"),
    ("education", "education"),
    ("academic", "education"),
    ("academico", "education"),
    ("academica", "education"),
    ("graduacao", "education"),
    ("ensino", "education"),
    ("mba", "education"),
    ("formacao", "education"),
    # skill
    ("habilidades", "skill"),
    ("habilidade", "skill"),
    ("competencias", "skill"),
    ("competencia", "skill"),
    ("technical skills", "skill"),
    ("soft skills", "skill"),
    ("conhecimentos tecnicos", "skill"),
    ("conhecimentos", "skill"),
    ("conhecimento", "skill"),
    ("tecnologias", "skill"),
    ("tecnologia", "skill"),
    ("stack", "skill"),
    ("skills", "skill"),
    ("skill", "skill"),
    ("linguagens", "skill"),
    ("linguagem", "skill"),
    ("idiomas", "skill"),
    ("idioma", "skill"),
    ("languages", "skill"),
    ("language", "skill"),
    ("ferramentas", "skill"),
    ("ferramenta", "skill"),
    ("tools", "skill"),
    # other (seções reconhecidas como fronteiras, sem categoria específica)
    ("sobre mim", "other"),
    ("informacoes pessoais", "other"),
    ("personal information", "other"),
    ("dados pessoais", "other"),
    ("resumo", "other"),
    ("summary", "other"),
    ("sobre", "other"),
    ("about", "other"),
    ("perfil", "other"),
    ("profile", "other"),
    ("objetivo", "other"),
    ("objective", "other"),
    ("contato", "other"),
    ("contatos", "other"),
    ("contact", "other"),
    ("references", "other"),
    ("referencias", "other"),
    ("publicacoes", "other"),
    ("publications", "other"),
    ("premios", "other"),
    ("premiacoes", "other"),
    ("awards", "other"),
    ("interesses", "other"),
    ("interests", "other"),
    ("atividades", "other"),
    ("activities", "other"),
    ("voluntariado", "other"),
    ("volunteering", "other"),
    ("conquistas", "other"),
    ("achievements", "other"),
    ("realizacoes", "other"),
    ("accomplishments", "other"),
]

_SECTION_KEYWORDS_SORTED = sorted(_SECTION_KEYWORDS, key=lambda kv: -len(kv[0]))

_MD_HEADING_RE = re.compile(r"^#{1,6}\s+\S")
_MD_CLEAN_RE = re.compile(r"[*_`~]+")
_BULLET_RE = re.compile(r"^(?:[-*•▪·→>+>]|\d+[.)])\s+")
_NUMBERING_RE = re.compile(r"^\d+[.)]\s+")


def _clean_header_title(line: str) -> Optional[str]:
    title = line.strip().lstrip("#").strip()
    title = _NUMBERING_RE.sub("", title)
    title = _MD_CLEAN_RE.sub("", title).strip()
    title = title.rstrip(":").strip()
    return title or None


def _is_section_header(line: str) -> bool:
    """Detecta se uma linha é um cabeçalho de seção de currículo.

    Critérios (em ordem):
    1. heading markdown (``#``, ``##``...);
    2. NUNCA linha com bullet (bullets são conteúdo de lista);
    3. linha curta terminando em ``:``;
    4. linha MAIÚSCULA com ≥4 letras (tipografia clássica de currículo);
    5. linha curta (≤8 palavras, sem pontuação de frase) que começa com
       uma palavra-chave de seção conhecida (ex.: "Experiência ...").
    """
    raw = line.strip()
    if not raw:
        return False
    if _MD_HEADING_RE.match(raw):
        return True
    if _BULLET_RE.match(raw):
        return False
    body_kept = _NUMBERING_RE.sub("", raw)
    body_kept = _MD_CLEAN_RE.sub("", body_kept).strip()
    if not body_kept or len(body_kept) > 100:
        return False
    if body_kept.endswith(":") and len(body_kept) <= 60:
        return True
    letters = [ch for ch in body_kept if ch.isalpha()]
    if len(letters) >= 4 and all(ch.isupper() for ch in letters):
        return True
    words = body_kept.split()
    if len(words) <= 8 and not body_kept.rstrip().endswith((".", ";", "!", "?")):
        norm = normalize_for_match(body_kept)
        if norm and any(norm.startswith(kw) for kw, _ in _SECTION_KEYWORDS_SORTED):
            return True
    return False


def classify_section_title(title: Optional[str]) -> str:
    """Classifica um cabeçalho de seção em um dos CHUNK_TYPES."""
    if not title:
        return "other"
    norm = normalize_for_match(_MD_CLEAN_RE.sub("", str(title)).strip().rstrip(":").strip())
    if not norm:
        return "other"
    for keyword, type_ in _SECTION_KEYWORDS_SORTED:
        if norm.startswith(keyword):
            return type_
    return "other"


@dataclass
class SectionBlock:
    """Uma seção detectada no documento: título, tipo e corpo."""
    title: Optional[str]
    type: str
    text: str


def split_into_sections(content: str) -> List[SectionBlock]:
    """Divide o documento em seções a partir dos cabeçalhos detectados.

    Documentos sem cabeçalhos reconhecidos viram uma única seção
    (title=None, type="other"). Nenhum conteúdo é descartado — as seções
    são apenas fronteiras para metadata. Cabeçalhos sem corpo (ex.: o
    nome no topo de um currículo) são preservados como prefixo do texto
    da seção seguinte, para continuarem embutidos e pesquisáveis.
    """
    raw_text = str(content or "")
    blocks: List[Tuple[Optional[str], List[str]]] = []
    title: Optional[str] = None
    lines: List[str] = []
    orphans: List[str] = []
    found_header = False

    for line in raw_text.splitlines():
        if _is_section_header(line):
            if any(entry.strip() for entry in lines):
                # fecha a seção atual, herdando títulos órfãos acima dela
                body = (["\n\n".join(orphans), ""] + lines) if orphans else lines
                blocks.append((title, body))
                orphans = []
                lines = []
            elif title is not None:
                # cabeçalho sem corpo: carrega o título para não perder
                orphans.append(title)
            title = _clean_header_title(line)
            found_header = True
        else:
            lines.append(line)
    if any(entry.strip() for entry in lines):
        body = (["\n\n".join(orphans), ""] + lines) if orphans else lines
        blocks.append((title, body))
        orphans = []
    elif title is not None:
        orphans.append(title)
    if orphans:
        # cabeçalhos sem corpo no fim do documento também são preservados
        blocks.append((None, ["\n\n".join(orphans)]))

    if not found_header:
        text = raw_text.strip()
        return [SectionBlock(title=None, type="other", text=text)] if text else []

    result: List[SectionBlock] = []
    for block_title, block_lines in blocks:
        text = "\n".join(block_lines).strip()
        if text:
            result.append(SectionBlock(
                title=block_title,
                type=classify_section_title(block_title),
                text=text,
            ))
    if not result and raw_text.strip():
        return [SectionBlock(title=None, type="other", text=raw_text.strip())]
    return result


# ---------------------------------------------------------------------------
# Dicionário de tecnologias
# ---------------------------------------------------------------------------

# canonical (nome exibido) → variantes normalizadas. Todas as variantes
# são comparadas com padding de espaços (evita "net" dentro de "internet").
_TECH_VARIANTS: Dict[str, Tuple[str, ...]] = {
    "C#": ("c#", "csharp", "c sharp"),
    "C++": ("c++",),
    "Java": ("java",),
    "JavaScript": ("javascript", "java script", "js"),
    "TypeScript": ("typescript",),
    "Python": ("python",),
    "PHP": ("php",),
    "Kotlin": ("kotlin",),
    ".NET": (".net", "dotnet", "net framework"),
    ".NET Core": (".net core", "dotnet core", "netcore"),
    "ASP.NET": ("asp.net", "asp net", "aspnet"),
    "ASP.NET Core": ("asp.net core", "asp net core", "aspnet core", "aspnetcore"),
    "Blazor": ("blazor",),
    "Entity Framework": ("entity framework",),
    "Entity Framework Core": ("entity framework core", "ef core", "efcore"),
    "Dapper": ("dapper",),
    "LINQ": ("linq",),
    "WPF": ("wpf",),
    "WinForms": ("winforms", "windows forms"),
    "WCF": ("wcf",),
    "Xamarin": ("xamarin",),
    ".NET MAUI": (".net maui", "maui"),
    "Azure": ("azure",),
    "Azure Functions": ("azure functions",),
    "AWS": ("aws", "amazon web services"),
    "AWS Lambda": ("aws lambda",),
    "GCP": ("gcp", "google cloud"),
    "Docker": ("docker", "dockerizacao"),
    "Docker Compose": ("docker compose", "dockercompose"),
    "Kubernetes": ("kubernetes", "k8s"),
    "RabbitMQ": ("rabbitmq", "rabbit mq"),
    "Kafka": ("kafka", "apache kafka"),
    "Redis": ("redis",),
    "PostgreSQL": ("postgresql",),
    "SQL Server": ("sql server", "mssql", "sqlserver"),
    "MySQL": ("mysql",),
    "MongoDB": ("mongodb", "mongo db", "mongo"),
    "Oracle": ("oracle",),
    "SQLite": ("sqlite",),
    "Elasticsearch": ("elasticsearch", "elastic search"),
    "GraphQL": ("graphql", "graph ql"),
    "gRPC": ("grpc",),
    "REST APIs": ("rest api", "apis rest", "restful", "api restful", "web api", "api rest"),
    "Microservices": ("microsservicos", "microservicos", "microservices", "microservice"),
    "DDD": ("ddd", "domain driven design"),
    "Clean Architecture": ("clean architecture", "arquitetura limpa"),
    "Clean Code": ("clean code", "codigo limpo"),
    "CQRS": ("cqrs",),
    "Event Sourcing": ("event sourcing",),
    "CI/CD": ("ci cd", "cicd"),
    "Azure DevOps": ("azure devops",),
    "GitHub Actions": ("github actions",),
    "Git": ("git",),
    "GitLab": ("gitlab", "git lab"),
    "Jenkins": ("jenkins",),
    "Terraform": ("terraform",),
    "Ansible": ("ansible",),
    "Linux": ("linux",),
    "Nginx": ("nginx",),
    "IIS": ("iis",),
    "xUnit": ("xunit", "x unit"),
    "NUnit": ("nunit",),
    "MSTest": ("mstest",),
    "Moq": ("moq",),
    "FluentValidation": ("fluentvalidation", "fluent validation"),
    "MediatR": ("mediatr",),
    "AutoMapper": ("automapper", "auto mapper"),
    "Refit": ("refit",),
    "Hangfire": ("hangfire",),
    "Quartz.NET": ("quartz", "quartz.net", "quartz net"),
    "Serilog": ("serilog",),
    "NLog": ("nlog",),
    "OpenTelemetry": ("opentelemetry", "open telemetry"),
    "Prometheus": ("prometheus",),
    "Grafana": ("grafana",),
    "OAuth": ("oauth", "oauth2"),
    "JWT": ("jwt", "json web token"),
    "SignalR": ("signalr", "signal r"),
    "React": ("react",),
    "React Native": ("react native",),
    "Angular": ("angular",),
    "Vue.js": ("vue", "vue.js", "vue js"),
    "Node.js": ("node.js", "nodejs", "node js", "node"),
    "HTML": ("html",),
    "CSS": ("css",),
    "Tailwind CSS": ("tailwind", "tailwindcss", "tailwind css"),
    "Sass": ("sass", "scss"),
    "Laravel": ("laravel",),
    "Spring Boot": ("spring boot", "spring framework"),
    "Django": ("django",),
    "FastAPI": ("fastapi", "fast api"),
    "Flask": ("flask",),
    "LangChain": ("langchain", "lang chain"),
    "OpenAI": ("openai", "open ai"),
    "Gemini": ("gemini",),
    "Power BI": ("power bi", "powerbi"),
    "Apache Spark": ("apache spark", "spark"),
    "Machine Learning": ("machine learning", "aprendizado de maquina"),
    "Deep Learning": ("deep learning", "aprendizado profundo"),
    "SQL": ("sql",),
    "NoSQL": ("nosql", "no sql"),
    "Scrum": ("scrum",),
    "Kanban": ("kanban",),
    "Agile": ("agile", "agil", "ageis"),
    "Swagger": ("swagger",),
    "OpenAPI": ("openapi", "open api"),
    "Flutter": ("flutter",),
    "Istio": ("istio",),
}


def extract_technologies(text: Optional[str]) -> List[str]:
    """Lista as tecnologias do dicionário CITADAS no texto.

    Determinístico: apenas marca o que está escrito — nunca infere.
    """
    normalized = f" {_apply_aliases(normalize_for_match(text))} "
    if normalized.strip() == "":
        return []
    found: List[str] = []
    for canonical, variants in _TECH_VARIANTS.items():
        for variant in variants:
            if f" {variant} " in normalized:
                found.append(canonical)
                break
    return found


# ---------------------------------------------------------------------------
# Cargo / empresa (heurístico, best-effort)
# ---------------------------------------------------------------------------

_SENIORITY_BLOCKLIST = {
    "junior", "jr", "pleno", "senior", "sr", "especialista", "estagio",
    "estagiario", "trainee", "lead", "tech lead", "staff", "principal",
    "remoto", "remote", "hibrido", "hybrid", "presencial", "clt", "pj",
    "freelance", "meio periodo", "part time", "full time", "integral",
}

_DATE_PAREN_RE = re.compile(r"\s*\([^()]*\d{4}[^()]*\)\s*$")
_TRAILING_RANGE_RE = re.compile(
    r"[\|,;·–—-]\s*\d{4}\s*[-–—]\s*(?:\d{4}|atual|presente?|present)\s*$"
)


def infer_position_company(text: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Tenta extrair (cargo, empresa) da primeira linha de um bloco.

    Padrões aceitos: "Cargo | Empresa", "Cargo – Empresa", "Cargo - Empresa",
    "Cargo @ Empresa", com datas entre parênteses ou no fim sendo removidas.
    Se o lado "empresa" for um nível ("Pleno", "Sênior"...) ou marcação de
    regime, devolve o cargo e empresa=None. Sem match → (None, None).
    """
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return (None, None)
    first = _MD_CLEAN_RE.sub("", lines[0])
    first = _BULLET_RE.sub("", first).strip()
    if not first or len(first) > 120:
        return (None, None)

    core = _DATE_PAREN_RE.sub("", first).strip()
    core = _TRAILING_RANGE_RE.sub("", core).strip()
    if not core:
        return (None, None)

    for separator in ("|", "–", "—", " - ", "@", "::"):
        if separator not in core:
            continue
        left, _, right = core.partition(separator)
        left = left.strip(" -–—*·").strip()
        right = right.strip(" -–—*·").strip()
        right_core = _DATE_PAREN_RE.sub("", right).strip()
        right_core = _TRAILING_RANGE_RE.sub("", right_core).strip() or right
        if not left or not right_core or len(left) > 80 or len(right_core) > 80:
            continue
        if left.endswith((".", ";")) or right_core.endswith((".", ";")):
            continue
        if left.isdigit():
            continue
        if right_core.isdigit() or right_core.lower() in _SENIORITY_BLOCKLIST:
            return (left, None)
        return (left, right_core)
    return (None, None)


# ---------------------------------------------------------------------------
# Matching requisito ↔ evidência (núcleo anti-alucinação)
# ---------------------------------------------------------------------------

# Palavras genéricas removidas na decomposição de requisitos em termos.
# O objetivo é testar apenas o que caracteriza o requisito ("docker",
# "equipe", "ingles"), não o vestiário linguístico ao redor.
_REQUIREMENT_STOPWORDS = {
    "com", "sem", "para", "por", "das", "dos", "que", "uma", "um", "the",
    "and", "with", "for", "from", "experience", "experiencia",
    "experiencias", "conhecimento", "conhecimentos", "knowledge",
    "habilidade", "habilidades", "skill", "skills", "solid", "solida",
    "solido", "boa", "boas", "bom", "bons", "good", "strong", "desejavel",
    "desejaveis", "desired", "preferencial", "preferencialmente",
    "preferably", "plus", "requerido", "requerida", "obrigatorio",
    "obrigatoria", "required", "exigencia", "exigida", "exigido",
    "minimo", "minima", "anos", "ano", "year", "years", "de", "do", "da",
    "in", "on", "at", "em", "no", "na", "ou", "or", "e", "nivel",
    "avancado", "intermediario", "basico", "fluente", "fluency",
    "diferencial", "sera", "valorizado", "visto", "ter", "trabalho",
    "trabalhar", "capacidade", "capaz", "proficiencia", "proeficiencia",
    "proficiente", "proficiency", "familiaridade", "familiarity",
    "usando", "using", "uso", "sobre", "realizar", "atuacao", "area",
}

_ALT_SPLIT_RE = re.compile(r"\s+(?:ou|or)\s+|/")


def _split_alternatives(text: str) -> List[str]:
    return [part for part in _ALT_SPLIT_RE.split(text) if part.strip()]


def _phrase_in(needle: str, haystack_padded: str) -> bool:
    """Contenção de frase com padding de espaços + tolerância de plural."""
    needle = needle.strip()
    if not needle or not haystack_padded:
        return False
    haystack = f" {haystack_padded.strip()} "
    if f" {needle} " in haystack:
        return True
    if needle.endswith("s") and f" {needle[:-1]} " in haystack:
        return True
    if f" {needle}s " in haystack:
        return True
    return False


def _token_in(token: str, haystack_padded: str) -> bool:
    haystack = f" {haystack_padded.strip()} "
    if f" {token} " in haystack:
        return True
    if token.endswith("s") and f" {token[:-1]} " in haystack:
        return True
    if f" {token}s " in haystack:
        return True
    return False


def _tech_in_haystack(canonical: str, haystack_padded: str) -> bool:
    variants = _TECH_VARIANTS.get(canonical)
    if not variants:
        variants = (normalize_for_match(canonical),)
    haystack = f" {haystack_padded.strip()} "
    return any(f" {variant} " in haystack for variant in variants)


def requirement_matches_text(
    requirement: Optional[str],
    content: Optional[str],
    technologies: Optional[List[str]] = None,
) -> bool:
    """Verifica se há evidência TEXTUAL de um requisito no chunk.

    Estratégia (por alternativa do requisito — divide em "ou"/"or"/"/"):
    1. frase completa normalizada (com aliases e tolerância de plural);
    2. qualquer tecnologia do dicionário citada no requisito presente
       no chunk (via variantes, cobrindo PT/EN — "microsserviços" ↔
       "microservices");
    3. todos os termos significativos (≥4 chars, sem stopwords) do
       requisito presentes no chunk.

    Determinístico: nunca retorna True sem a evidência escrita. Isso
    impede, por exemplo, que experiência com Docker seja reportada como
    experiência com Kubernetes.
    """
    if not requirement or not (content or technologies):
        return False
    parts: List[str] = []
    if content:
        parts.append(str(content))
    if technologies:
        parts.append(" ".join(str(t) for t in technologies))
    haystack = _apply_aliases(f" {normalize_for_match(' | '.join(parts))} ")
    if not haystack:
        return False

    # Frase completa primeiro (ex.: "CI/CD" normaliza para "ci cd").
    full_needle = _apply_aliases(f" {normalize_for_match(str(requirement))} ")
    if _phrase_in(full_needle, haystack):
        return True

    for alternative in _split_alternatives(str(requirement)):
        needle = _apply_aliases(f" {normalize_for_match(alternative)} ")
        needle = needle.strip()
        if not needle:
            continue
        if _phrase_in(needle, haystack):
            return True
        techs = extract_technologies(alternative)
        if techs and any(_tech_in_haystack(tech, haystack) for tech in techs):
            return True
        tokens = [
            token for token in needle.split()
            if len(token) >= 4 and token not in _REQUIREMENT_STOPWORDS
        ]
        if tokens and all(_token_in(token, haystack) for token in tokens):
            return True
    return False


# ---------------------------------------------------------------------------
# Construção de metadata por chunk
# ---------------------------------------------------------------------------

def build_chunk_metadata(
    section: SectionBlock,
    chunk_text: str,
    chunk_index: int,
) -> Dict[str, Any]:
    """Monta o metadata JSONB de um chunk a partir da seção de origem.

    Cargo/empresa só são inferidos no primeiro chunk de seções de
    experiência/projeto (onde costuma ficar o título do bloco).
    """
    metadata: Dict[str, Any] = {
        "type": section.type if section.type in CHUNK_TYPES else "other",
        "section": section.title,
    }
    technologies = extract_technologies(chunk_text)
    if technologies:
        metadata["technologies"] = technologies
    if chunk_index == 0 and section.type in ("experience", "project"):
        position, company = infer_position_company(chunk_text)
        if position:
            metadata["position"] = position
        if company:
            metadata["company"] = company
    return metadata


# ---------------------------------------------------------------------------
# Fonte do documento (curriculum vs. document)
# ---------------------------------------------------------------------------

_SOURCE_TITLE_RE = re.compile(r"\bcurricul\w*|\bcv\b|\bresume\b|\blattes\b")


def infer_document_source(title: Optional[str]) -> str:
    """Infere a fonte de um documento pelo título quando não informada.

    A busca é feita sobre o título normalizado (sem acentos) para que
    "Currículo" também seja reconhecido.
    """
    normalized = normalize_for_match(title)
    if not normalized:
        return "document"
    if _SOURCE_TITLE_RE.search(normalized):
        return "curriculum"
    return "document"
