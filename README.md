# TryMyPost

Gere posts, e-mails de candidatura e análises de vagas com IA, avalie seu
currículo e preencha formulários de candidatura com a extensão de navegador.
Cada conta tem seus próprios dados.

| Pasta | O que é |
| --- | --- |
| `frontend/` | App web (React + TypeScript + Vite + Tailwind) |
| `backend/` | API e motor de IA (FastAPI, SQLAlchemy, Alembic, LangChain, Chroma) |
| `extension/` | Extensão Chrome/Brave "TryMyPost Autofill" (ver `extension/README.md`) |
| `docs/migration/` | Plano e decisões da migração desktop → web |

## Rodar localmente (sem Docker)

Requisitos: Node 24+, pnpm, Python 3.12 e [uv](https://docs.astral.sh/uv/).
No PowerShell, na raiz do repositório:

```powershell
.\scripts\dev.ps1          # instala dependências e sobe API (:8000) + app (:5173)
.\scripts\dev.ps1 -Test    # roda os testes do backend e do frontend
```

Abra `http://localhost:5173`, crie uma conta e configure o provedor de IA em
**Configurações**. Para a extensão, siga `extension/README.md`.

O banco é um único arquivo **SQLite** (modo WAL, sem servidor de banco e sem custo)
e os vetores do RAG ficam em Chroma em disco, ambos em `backend/.data/`. Faça
backup copiando essa pasta com a API parada. Copie `.env.example` para `.env`
para mudar caminhos e chaves.

## Configuração do backend

| Variável | Para quê | Padrão |
| --- | --- | --- |
| `TRYMYPOST_DATA_DIR` | Banco SQLite, mídia, vetores, currículos e segredos | `backend/.data` |
| `DATABASE_URL` | Caminho do arquivo SQLite (`sqlite+aiosqlite:///…`); outros bancos são recusados | `<TRYMYPOST_DATA_DIR>/trymypost.sqlite3` |
| `JWT_SECRET` | Assinatura dos tokens de login. **Defina em qualquer ambiente compartilhado** | gerado em `.data/jwt_secret` |
| `SECRETS_ENCRYPTION_KEY` | Chave(s) Fernet das chaves de API salvas, mais nova primeiro, separadas por vírgula. **Defina em produção** | gerada em `.data/secrets.key` |
| `REGISTRATION_OPEN` | `false` fecha novos cadastros | `true` |
| `MAX_ACTIVE_TASKS_PER_USER` | Gerações simultâneas por conta (`0` = sem limite) | `3` |
| `PUBLIC_BASE_URL` | Endereço público da API, usado no redirect do OAuth do Gmail e do Google Drive | `http://localhost:8000` |
| `TRYMYPOST_DRIVE_SYNC` | `0` desliga a sincronização periódica com o Google Drive (um laço por conta conectada) | ligada |
| `CORS_ORIGINS` | Lista JSON de origens do navegador permitidas | `localhost:5173` |
| `GOOGLE_API_KEY`, `TAVILY_API_KEY` | Chaves padrão do servidor (cada conta pode salvar as suas em Configurações) | vazio |

## Segurança e isolamento

- Login por e-mail e senha (argon2) com token JWT; todas as rotas, exceto
  `/health`, `/auth/register`, `/auth/login` e os callbacks do Gmail e do Google Drive, exigem token.
- Todas as tabelas de dados têm `user_id`; um filtro central do SQLAlchemy
  restringe consultas e atualizações à conta autenticada, e os trechos de
  documentos no Chroma carregam o `user_id`. Há testes de isolamento entre
  contas em `backend/tests/test_tenancy.py` e `test_rag_tenancy.py`.
- Chaves de API e tokens do Gmail e do Google Drive ficam criptografados em disco (Fernet).
- Publicação no YouTube: cada conta usa o seu cliente OAuth do Google e o seu canal; o redirecionamento
  a cadastrar é `<PUBLIC_BASE_URL>/api/v1/integrations/youtube/oauth/callback`. O envio entra na mesma fila de
  trabalho pesado das legendas (um vídeo por vez no servidor). Desconectar não revoga o token no Google.
- Legendas por IA: cada conta usa a sua chave e o seu provedor; um vídeo por vez no servidor
  inteiro (as contas se revezam). Provedores que não leem vídeo transcrevem a fala com
  `faster-whisper`, que é opcional: `uv pip install faster-whisper` (sem ele, só o Google funciona).
- Organizador de posts: cada conta tem o seu login do Drive, o seu motor de sincronização
  (que só abre sessões de banco como a própria conta), o seu cache de miniaturas e o seu laço;
  testes em `backend/tests/test_organizer_tenancy.py` e `test_drive_tenancy.py`.
  Cada conta usa o **seu próprio** cliente OAuth do Google: cadastre
  `<PUBLIC_BASE_URL>/api/v1/integrations/drive/oauth/callback` como URI de redirecionamento autorizado.
- Currículos enviados ficam em `<dados>/private/`, fora do `/media`, e só são
  lidos pela API autenticada; o `/media` recusa esses caminhos. Currículos de
  versões anteriores são movidos para lá na inicialização.
- Limitações conhecidas: imagens geradas em `/media` são públicas para quem souber
  o nome (UUID não adivinhável); limites de tentativa de login são por processo.

## Build de produção (sem Docker)

```powershell
cd frontend; pnpm install --frozen-lockfile; pnpm build      # gera frontend/dist
cd ..\backend; uv sync --locked --no-dev
uv run python -m trymypost_ai --host 0.0.0.0 --port 8000
```

Sirva `frontend/dist` por um servidor web com fallback para `index.html` e
encaminhe `/api` e `/media` para a API, sempre por HTTPS.

## Estado da migração

Veja `docs/migration/IMPLEMENTATION-PLAN.md`. Em resumo: frontend, backend,
autenticação, isolamento por conta, segredos no servidor, Gmail OAuth web e
extensão via HTTPS estão implementados e cobertos por testes automatizados.
**Não verificados neste ambiente:** o fluxo real de consentimento do Google e a
extensão carregada num navegador real. SQLite atende bem uma instância única;
para várias réplicas da API seria preciso outro banco (fora do escopo atual).
