# Plano de implementação: publicação no Instagram (Reels) e consolidação do YouTube

> **Para agentes:** execute tarefa por tarefa, na ordem das fases. Os passos usam checkbox (`- [ ]`). Cada fase
> fecha com testes verdes (`.\scripts\dev.ps1 -Test`) e um PR próprio, como nas etapas S1–S5 do organizador.

**Objetivo:** publicar o vídeo de um post do Organizador de posts no **Instagram (Reels)**, agora ou no horário
agendado, com a mesma segurança da publicação no YouTube. Também validar e ajustar a **integração do YouTube**, que já
existe, mas nunca foi testada com uma conta real.

**Arquitetura:** construída sobre a **camada de publicação compartilhada (etapa S7, já no `main`)**:
- `InstagramHub` é uma subclasse de `PublishHub`: um login e um worker por conta, loops e shutdown.
- `InstagramEngine` é uma subclasse de `PublishWorker`: guarda de dono, recuperação na inicialização, gate pesado
  compartilhado por etapa, pastas temporárias e `fetch_and_probe` do Drive. Cabe a ele implementar
  `_process_next`, `_requeue_interrupted` e `_seconds_until_due`.
- O OAuth usa o `OAuthTransactionBook`.
- O bloco `instagram` das views do post entra como mais um decorador de `PostViews`.
- Na UI, `InstagramPublishPanel` fica sobre o `PublishStatusPanel` e `useInstagramConnect` sobre o `useOAuthConnect`.

Continuam valendo os códigos de erro curtos, a máquina de estados em `instagram_publish_jobs` e a regra "nunca
publicar duas vezes". O vídeo vem do Google Drive como no YouTube, mas o Instagram baixa o arquivo de uma
**URL pública temporária**, servida pela própria API.

**Etapas no `docs/migration/IMPLEMENTATION-PLAN.md`:** Fase 0 = S6, Fases 1–2 = S8, Fase 3 = S9, Fase 4 = S11.
A S10 (novidades do YouTube: capa a partir de um frame, revogar ao desconectar, playlist padrão) está descrita lá.

**Stack:** FastAPI, SQLAlchemy async + Alembic (SQLite), httpx, ffprobe/ffmpeg (já usados), React 18 + TypeScript +
TanStack Query, componentes do design system (estilo Linear).

---

## Estado atual (06/12/2026)

| Item | Situação |
| --- | --- |
| Canais do post | `tiktok`, `instagram_reels`, `youtube_shorts`, `youtube` (`application/organizer/rules.py`). Curto → TikTok + Reels + Shorts; longo → YouTube. |
| YouTube | **Feito (S4):** OAuth web com cliente Google próprio por conta, upload retomável em partes, agendamento com `privacyStatus=private` + `publishAt`, `#Shorts` automático, nunca reenvia, cota até meia-noite do Pacífico, move para "Postados" no Drive. **Nunca foi exercitado com Google/YouTube reais** (só fakes). |
| Camada de publicação | **Feito (S7, PR #10):** `OAuthTransactionBook`, `PublishWorker`, `PublishHub`, helpers de request, decoradores de `PostViews`, `PublishStatusPanel` e `useOAuthConnect`. O YouTube já roda sobre ela, sem mudança de comportamento. |
| Instagram | Só publicação **manual assistida**: textos por canal com limites (2200 caracteres, 30 hashtags, 20 @ em `platformLimits.ts`) e marcação manual de "Postado". Sem API. |
| Banco | Última migração: `0010_drive_posted_subfolders`. A próxima é `0011`. (Os docstrings de `YoutubeConnection`/`YoutubeUploadJob` citam "migration 0011", mas as tabelas vêm da `0009`: referência herdada do desktop.) |

## Fatos das APIs (conferidos na documentação oficial em 06/12/2026)

**Instagram** (developers.facebook.com, Instagram Platform):

- A conta precisa ser **profissional** (Business ou Creator). Com **Instagram Login** não é preciso Página do Facebook.
  Escopos: `instagram_business_basic` e `instagram_business_content_publish`.
- **Advanced Access + App Review (+ Business Verification)** só são exigidos quando o app atende contas que você não
  possui ou administra. Uma conta que é testadora/função do próprio app publica sem revisão.
- Fluxo de Reels: `POST /<IG_ID>/media` com `media_type=REELS`, `video_url` (**precisa estar num servidor público**),
  `caption`, `share_to_feed`, `cover_url` ou `thumb_offset`. Depois, consultar `GET /<CONTAINER_ID>?fields=status_code`
  (`IN_PROGRESS`, `FINISHED`, `ERROR`, `EXPIRED`, `PUBLISHED`) uma vez por minuto e, por fim,
  `POST /<IG_ID>/media_publish` com `creation_id`. **Containers expiram em 24 h.**
- `upload_type=resumable` (envio direto via `rupload.facebook.com`) é **só para Facebook Login for Business**.
- **Não existe agendamento pela API**: a publicação é imediata. Agendar significa chamar `media_publish` na hora.
- Limite: "100 posts publicados pela API em 24 h móveis", consultável em `GET /<IG_ID>/content_publishing_limit`.
  Outras páginas citam 400 containers e 50 carrosséis. Na dúvida, consultar o endpoint antes de publicar.
- Tokens: o curto dura 1 h. O longo dura **60 dias** e é renovado com
  `GET graph.instagram.com/refresh_access_token?grant_type=ig_refresh_token` (token com pelo menos 24 h e ainda válido).
  Sem renovação, expira.
- Requisitos do vídeo: MP4/MOV com **moov atom no início**, H.264 ou HEVC, 23–60 fps, até 1920 px de largura,
  proporção recomendada 9:16, AAC até 48 kHz, até 25 Mbps, **3 s a 15 min** e **até 300 MB**.

**YouTube** (developers.google.com, YouTube Data API v3):

- `videos.insert` custa **1 unidade por chamada**, com limite padrão de **100 uploads por dia** por projeto, à parte
  das 10.000 unidades diárias dos outros endpoints.
- Projetos não verificados **não** ficam restritos a vídeos privados: a página de compliance diz que dá para enviar
  vídeos públicos ou não listados dentro da cota padrão sem auditoria.
- `status.publishAt` só funciona com `privacyStatus=private` e vídeo nunca publicado. Uma data no passado publica na hora.

> Revalidar estes números no início de cada fase: as duas APIs mudam com frequência e as páginas da Meta
> divergem entre si sobre os limites.

---

## Decisões (recomendação primeiro)

1. **Login do Instagram: Instagram Login com um app da Meta próprio de cada conta** (recomendado). É o mesmo modelo do
   YouTube, em que cada conta traz o próprio cliente OAuth do Google. A pessoa cria um app do tipo Business, adiciona
   o produto "Instagram API with Instagram Login", cadastra a própria conta como testadora e cola App ID e App Secret
   em Configurações. Assim não há App Review. *Alternativa:* um app único do TryMyPost para todas as contas, o que
   exige App Review, Advanced Access e Business Verification. Só vale a pena se o produto for aberto a terceiros.
2. **Entrega do vídeo: URL pública temporária e assinada, servida pela API** (recomendado). Exige `PUBLIC_BASE_URL`
   com HTTPS e acessível da internet. Em desenvolvimento, usar um túnel (por exemplo `cloudflared tunnel`).
   *Alternativa:* Facebook Login for Business com upload retomável (`rupload`), que envia os bytes direto e dispensa
   URL pública, mas exige Página do Facebook vinculada e portfólio empresarial. O cliente deve ser escrito com uma
   estratégia de entrega plugável para permitir essa troca depois.
3. **Agendamento: o próprio servidor publica no horário.** Como o Instagram não tem `publishAt`, o container é
   preparado cerca de 30 min antes e `media_publish` é chamado no horário. **A API precisa estar no ar na hora**,
   diferente do YouTube, que publica sozinho. Se o servidor ficou fora e o atraso é de até 2 h, publica ao voltar.
   Acima disso, o job vira `missed` e a pessoa decide.
4. **Sem transcodificação na v1.** Só remux (`ffmpeg -c copy -movflags +faststart`) quando o problema é a posição do
   moov atom. Qualquer outra especificação fora do padrão falha com código claro.

## Restrições globais

- Toda tabela nova é `UserOwned`. Workers rodam dentro de `use_user(owner)` e recusam sessão de banco fora desse
  contexto, como o `YoutubeEngine`.
- App Secret e tokens ficam no `EncryptedFileCredentialStore` (Fernet) e **nunca** aparecem em resposta, log ou erro.
  O token vai no header `Authorization: Bearer`, nunca na query. Os URLs de staging são capabilities: valem o mesmo
  cuidado das `session_uri` do YouTube.
- Nenhuma escrita no banco durante chamada de rede. Claim otimista (`UPDATE ... WHERE state = 'queued'`) e pasta
  temporária sempre removida.
- Erros são códigos curtos (`instagram_*`), traduzidos no frontend (pt-BR e en-US).
- UI com os componentes do design system (estilo Linear): `SettingsGroup`/`SettingsRow`, `Badge` com ponto de estado,
  `Button`, `Modal`.
- Testes com servidor fake (como `tests/fakes/fake_youtube.py`) e uma suíte de tenancy por integração. Nada depende
  da Meta real nos testes.

## Foco de revisão (riscos)

1. **Publicação duplicada.** Se a resposta de `media_publish` se perder, o job vira `unknown`. O retry explícito
   consulta o container: com `PUBLISHED`, procura a mídia recente e fecha como publicado. Só republica com `FINISHED`.
   Teste: timeout depois do publish no fake.
2. **Vazamento do vídeo pela URL pública.** Token aleatório de 256 bits, guardado só como hash SHA-256, validade de
   2 h, arquivo apagado assim que o container sai de `IN_PROGRESS`. A rota só serve arquivos em staging e responde
   404 para todo o resto. Teste: token de outra conta, token expirado, path traversal.
3. **Token de 60 dias expirando.** Loop diário de renovação. Se falhar com OAuthException 190, marca
   `needs_reconnect` e pausa os jobs sem falhá-los.
4. **Servidor fora do ar no horário.** Janela de 2 h e estado `missed` com aviso na lista.
5. **Limite de publicações.** Consultar `content_publishing_limit` antes de publicar. Se o limite acabou, o job fica
   na fila com `next_attempt_at`.
6. **Vídeo fora da especificação.** Checar com ffprobe antes de criar o container, com mensagens específicas por
   código.

---

## Mapa de arquivos

### Backend: novos

- `integrations/instagram.py`: `InstagramClient` (httpx; `me`, `create_reel_container`, `container_status`,
  `publish`, `media`, `publishing_limit`, `exchange_long_lived`, `refresh_token`), classificação de erros e filtro de
  log.
- `integrations/instagram_credentials.py`: store/load/replace/delete do App Secret e do token longo, mais
  `InstagramTokenProvider`.
- `integrations/instagram_oauth.py`: `InstagramOAuthManager`, com a contabilidade de transações no
  `OAuthTransactionBook` (transação por conta, 10 min, uso único, `state` comparado em tempo constante).
- `application/organizer/instagram_errors.py`, `instagram_metadata.py` (legenda = descrição + hashtags,
  elegibilidade), `instagram_media.py` (checagem de especificação e remux, sobre o `fetch_and_probe` do
  `PublishWorker`), `instagram_staging.py` (arquivos e tokens públicos).
- `instagram_runtime.py` (login e renovação do token), `instagram_engine.py` (subclasse de `PublishWorker`) e
  `instagram_hub.py` (subclasse de `PublishHub`).
- `transport/http/instagram_routes.py` (conexão, app e OAuth), `transport/http/instagram_media_routes.py` (rota
  pública de staging), `transport/http/schemas/instagram.py`.
- `migrations/versions/0011_instagram_publishing.py`.
- Testes: `tests/fakes/fake_instagram.py`, `test_instagram_client.py`, `test_instagram_credentials.py`,
  `test_instagram_oauth.py`, `test_instagram_media.py`, `test_instagram_staging.py`, `test_instagram_engine.py`,
  `test_instagram_api.py`, `test_instagram_tenancy.py`.

### Backend: modificados

- `infrastructure/db/models/organizer.py`: `InstagramConnection`, `InstagramPublishJob` e as colunas novas em
  `OrganizerSettings`.
- `transport/http/app.py`: routers e start/stop do `InstagramHub` no lifespan, com a chave `TRYMYPOST_INSTAGRAM=0`
  para desligar.
- `transport/http/organizer_routes.py`: `POST /organizer/posts/{id}/channels/instagram_reels/instagram/{publish,retry,cancel}`
  e o decorador `instagram` na lista de `PostViews`.
- `application/organizer/service.py`: `decorate_with_instagram` (bloco `instagram` nas views do post) e a marcação
  do canal como postado.
- `infrastructure/config.py`: base URL do Graph configurável (para o fake) e validação de `PUBLIC_BASE_URL` público.

### Frontend: novos (`src/features/organizer/`)

- `instagram.ts` (tipos e helpers), `instagramApi.ts`, `instagramHooks.ts`, `i18nInstagram.ts`.
- `components/instagram/InstagramSettings.tsx`, `useInstagramConnect.ts` (sobre o `useOAuthConnect`),
  `InstagramPublishPanel.tsx` (sobre o `PublishStatusPanel`), com testes.

### Frontend: modificados

- `types.ts` (bloco `instagram` no post), `components/ChannelEditor.tsx` (troca a prop `youtube` por um slot de
  painel genérico, usado pelo canal `instagram_reels`),
  `PostRow.tsx`/`CalendarPostChip.tsx` (estado da publicação), aba "Organizador de posts" das Configurações (bloco
  Instagram), `OrganizerBackground.tsx` (revalidar enquanto houver job ativo).

---

## Fase 0: YouTube, validação real e ajustes

- [ ] **0.1 Teste real ponta a ponta.** Criar um projeto no Google Cloud, ativar a YouTube Data API v3, criar um
  cliente OAuth "Web" com o redirect de `GET /integrations/youtube/oauth/redirect-uri` e deixar a tela de
  consentimento em "Testing" com a conta como usuária de teste. Roteiro: conectar; publicar um curto agora; agendar
  um longo para +30 min e confirmar que vira público sozinho; conferir que o vídeo vai para a pasta datada de
  "Postados" no Drive; revogar o acesso no Google e conferir que aparece `needs_reconnect`; desconectar e reconectar.
- [ ] **0.2 Cota conforme a documentação atual.** `videos.insert` tem limite próprio de 100 uploads/dia. Conferir se
  os motivos `uploadLimitExceeded` e `quotaExceeded` caem os dois na espera até meia-noite do Pacífico
  (`youtube_errors.py`) e cobrir com testes.
- [ ] **0.3 Classificação de Shorts.** Confirmar na central de ajuda do YouTube a regra atual (duração e proporção).
  Mostrar aviso, sem bloquear, quando um post "curto" passar do limite ou for horizontal.
- [ ] **0.4 Estado pós-upload (opcional).** Consultar `videos.list?part=status,processingDetails` depois do upload
  para detectar `rejected`/`failed` e mostrar no canal.
- [ ] **0.5** Corrigir os docstrings que citam "migration 0011" (as tabelas vêm da `0009`).
- [ ] **Checkpoint:** atualizar "Not done / known gaps" em `docs/migration/IMPLEMENTATION-PLAN.md`.

## Fase 1: Instagram, conexão

- [ ] **1.1 Migração `0011_instagram_publishing`.**
  - `instagram_connection` (id `primary` por conta): `ig_user_id`, `username`, `account_type`, `app_id`,
    `credential_ref`, `scopes` (JSON), `token_expires_at`, `token_refreshed_at`, `connected_at`, `needs_reconnect`.
  - `instagram_publish_jobs`: `id`, `post_id` (FK cascade), `platform`, `state`, `publish_at`, `container_id`,
    `media_id`, `permalink`, `attempts`, `last_error`, `next_attempt_at`, `stage_token_hash`, `stage_expires_at`,
    `created_at`, `updated_at`; único `(post_id, platform)` e índice em `state`.
  - `organizer_settings.instagram_share_to_feed` (bool, padrão `true`).
  - Teste de upgrade e downgrade.
- [ ] **1.2 Credenciais.** App Secret e token longo cifrados. A API devolve só `app_id` e flags `configured`.
- [ ] **1.3 OAuth.** Gerar o URL de autorização do Instagram Login com os dois escopos e `state`. O callback público
  `GET /api/v1/integrations/instagram/oauth/callback` troca o code pelo token curto, depois pelo longo, chama
  `GET /me?fields=user_id,username,account_type` e grava a conexão. Contas pessoais (não profissionais) são recusadas
  com `instagram_not_professional`. Conferir hosts e parâmetros exatos na documentação ao implementar.
- [ ] **1.4 Rotas** (espelho de `youtube_routes.py`): `GET`/`DELETE /integrations/instagram`,
  `PUT /integrations/instagram/app`, `GET /oauth/redirect-uri`, `POST /oauth/start`, `GET /oauth/{tx}` e
  `POST /oauth/{tx}/cancel`.
- [ ] **1.5 Renovação do token** no `InstagramRuntime`: verificação diária; renova quando o token tem 24 h ou mais e
  vence em até 15 dias. Se falhar, marca `needs_reconnect`.
- [ ] **1.6 Testes:** OAuth (state, uso único, expiração, dono), credenciais, rotas e tenancy.
- [ ] **1.7 Frontend: `InstagramSettings`** na aba "Organizador de posts": passo a passo do app Meta, campos
  App ID/Secret, `RedirectUriHint`, botão Conectar (nova aba + polling, como no YouTube), conta conectada
  (@usuário, tipo, validade do token), opção "Compartilhar também no feed" e Desconectar. Testes.

## Fase 2: Instagram, preparação e publicação

- [ ] **2.1 `instagram_media.py`:** baixar do Drive com o mesmo caminho do YouTube e checar com ffprobe (contêiner,
  codecs, fps 23–60, largura até 1920, áudio AAC até 48 kHz, 3 s–15 min, até 300 MB). Se só o moov atom estiver no
  fim, fazer o remux. Fixtures de teste geradas com ffmpeg.
- [ ] **2.2 Staging e rota pública** `GET /api/v1/public/instagram-media/{token}`:
  - Arquivos em `<dados>/private/instagram-staging/<usuário>/<job>/`, fora de `/media`.
  - Token com `secrets.token_urlsafe(32)` e só o hash salvo, validade de 2 h.
  - Suporte a `HEAD`/`Range` e `Cache-Control: no-store`.
  - Faxina periódica dos arquivos vencidos.
  - Pré-condição: `PUBLIC_BASE_URL` em HTTPS e sem host local ou privado. Caso contrário, falha com
    `instagram_public_url_unreachable`.
- [ ] **2.3 `InstagramClient`:** classificação de erros (190 → auth; 4/17/32/613 → limite com `Retry-After`;
  subcódigos 2207xxx → rejeitado) e redação de segredos.
- [ ] **2.4 Máquina de estados** (`instagram_engine.py`):
  - Fluxo: `queued → staging → container → processing → ready → publishing → published`, além de `failed`,
    `unknown` e `missed`.
  - Claim otimista. Ao iniciar, os estados em voo voltam para a fila. O gate compartilhado só vale para download e
    remux.
  - `media_publish` nunca é chamado para um job que já tem `media_id`.
- [ ] **2.5 Agendamento:** preparar em `publish_at − 30 min` e publicar em `publish_at`. Se o servidor voltar com
  atraso de até 2 h, publica; acima disso, `missed`. Se o container pronto tiver mais de 23 h, criar outro.
- [ ] **2.6 Limite:** `content_publishing_limit` antes de cada publicação. Se esgotado, fica na fila com
  `next_attempt_at` e o código `instagram_publish_limit`.
- [ ] **2.7 Ao publicar:** canal `instagram_reels` vira postado, com `post_url` = permalink. Se todos os canais
  estiverem postados, dispara o fluxo do Drive que já existe.
- [ ] **2.8 Rotas do organizador** (publish/retry/cancel; 409 se já publicado; 422 com motivo de inelegibilidade)
  e `decorate_with_instagram` nas views do post.
- [ ] **2.9 Lifespan:** um runtime por conta conectada, iniciado também quando uma conta conecta, e cancelado no
  shutdown.
- [ ] **2.10 Testes:**
  - O fake do Instagram baixa o `video_url` de verdade (exercita a rota pública), avança os status e injeta erros.
  - Engine: `unknown` + reconciliação, `missed`, container expirado e limite.
  - API e tenancy: o token da conta A não serve o arquivo da conta B.

## Fase 3: Instagram, frontend da publicação

- [ ] **3.1** Tipos, `instagramApi.ts` e `instagramHooks.ts`.
- [ ] **3.2 `InstagramPublishPanel`** no canal `instagram_reels` do editor (espelho do `YoutubePublishPanel`):
  - Ações: "Publicar agora" e "Publicar no horário agendado".
  - Etapas visíveis: Preparando vídeo → Enviando ao Instagram → Processando → Agendado para HH:mm → Publicado.
  - Link "Ver no Instagram", retry e cancelar, com mensagem por código de erro.
  - Aviso de que o servidor precisa estar ligado no horário.
- [ ] **3.3** Estado da publicação na lista (`Badge` com ponto: agendado, publicado, falhou, perdido) e no chip do
  calendário.
- [ ] **3.4** `OrganizerBackground` revalida os posts enquanto houver job ativo.
- [ ] **3.5** i18n pt-BR/en-US e testes de estados, configuração e runtime de i18n.
- [ ] **3.6 (opcional)** Extrair um `ChannelPublishPanel` comum ao YouTube e ao Instagram.

## Fase 4: verificação real e documentação

- [ ] **4.1 Teste real:**
  - Preparação: app Meta em modo Development e conta profissional própria como testadora. `PUBLIC_BASE_URL` por
    túnel HTTPS em desenvolvimento.
  - Roteiro: conectar; publicar agora; agendar para +40 min; consultar o limite; renovar o token (forçando a
    validade); desconectar.
- [ ] **4.2 Documentação:**
  - README: `PUBLIC_BASE_URL` público e HTTPS passa a ser obrigatório para o Instagram; `TRYMYPOST_INSTAGRAM`.
  - `docs/migration/IMPLEMENTATION-PLAN.md`: nova etapa S6.
  - Guia `docs/organizer/instagram-setup.md` para criar o app Meta.
- [ ] **4.3** Texto de privacidade na UI: o vídeo fica num link secreto temporário para o Instagram baixar e é
  apagado em seguida.

## Fase 5 (opcional): métricas

- Instagram Insights (escopo `instagram_business_manage_insights`: plays e alcance por Reel) e estatísticas do
  YouTube (`videos.list` com `statistics`, que provavelmente exige escopo de leitura e reconexão). Exibir no detalhe
  do post. Fica fora da v1.

## Fora do escopo da v1

- Facebook Login for Business com upload retomável (alternativa da decisão 2).
- Transcodificação de vídeos fora da especificação; carrossel, imagem e Stories; publicação no TikTok; comentários.
- App Meta único com App Review.

## Perguntas para decidir antes da Fase 1

1. **Onde a API vai rodar?** Sem URL pública HTTPS, o Instagram Login não consegue buscar o vídeo e o caminho passa a
   ser Facebook Login com `rupload`.
2. **App Meta por conta (sem revisão) ou app único (com App Review)?** Recomendado: por conta, como no YouTube.
3. **Aceitar que o Instagram só publica no horário com o servidor ligado?** Se não, a alternativa é publicar na hora
   e só lembrar a pessoa.
4. **YouTube:** basta validar e ajustar (Fase 0) ou as métricas da Fase 5 entram agora?

## Ordem sugerida e estimativa grosseira

Fase 0 (1–2 dias) → Fase 1 (2–3 dias) → Fase 2 (4–6 dias) → Fase 3 (2–3 dias) → Fase 4 (1–2 dias). A Fase 0 pode
correr em paralelo com a Fase 1 porque não compartilham código.
