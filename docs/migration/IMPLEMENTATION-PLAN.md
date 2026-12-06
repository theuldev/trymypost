# TryMyPost web migration — implementation plan

Companion to [`WEB-MIGRATION.md`](WEB-MIGRATION.md) (decisions and context).
Each task is small enough to land as one commit on `migration/web`, has an
acceptance check, and lists what it depends on. Status values:
`done`, `next`, `todo`, `blocked` (needs a decision or an environment).

## Constraints (set by the owner)

- **No Docker.** Everything runs natively: `scripts/dev.ps1` starts the API and
  the web app; `scripts/dev.ps1 -Test` runs all suites.
- **No GitHub Actions / CI pipeline** for now. The project is in testing; checks
  are run locally.
- **Cheapest database:** SQLite (one file, WAL mode, no server) + on-disk Chroma is
  the only supported storage. Postgres/pgvector were dropped (dependency, code and
  tasks); `DATABASE_URL` rejects anything but `sqlite+aiosqlite://`.

## Working rules

- One task per commit; the suite for the area touched must be green before commit.
- Backend checks: `cd backend && uv run pytest -q`. Frontend checks:
  `cd frontend && pnpm exec tsc --noEmit && pnpm exec eslint . && pnpm exec vitest run`.
- Anything not exercised in this environment (a real browser, real Google consent) is
  recorded as **not verified**, never as done.
- Do not change the desktop repo.

## Done

| ID | Task |
| --- | --- |
| P1 | Frontend ported to `frontend/`, Tauri removed |
| P2a | `ai-engine` imported as `backend/`, Docker/compose updated |
| P2e | Desktop-only backend code removed (319 tests green on SQLite) |
| P0 | Docker artifacts and `trymypost.ps1` removed; native `scripts/dev.ps1` and a local `.env.example` added |

## P2e — Remove desktop-only backend code (status: done)

Goal: the backend has one runtime mode (web). No sidecar protocol, no OS
keyring, no PyInstaller, no local backup/migration tooling.

| ID | Task | Acceptance |
| --- | --- | --- |
| P2e-1 | Delete `transport/http/desktop_security.py` and the `desktop_mode` branches in `app.py` (TrustedHost, session middleware, docs disabled); keep the existing CORS branch | `app.py` has no reference to `desktop`; tests for it removed |
| P2e-2 | Simplify `__main__.py` to a plain `uvicorn` launcher (`--host`, `--port`); drop sidecar bootstrap, `--self-check`, Windows loop policy and log-privacy filter | `python -m trymypost_ai --help` works; no `TRYMYPOST_DESKTOP` anywhere |
| P2e-3 | Delete `infrastructure/persistence/{backup_restore,credential_migration,data_migration}.py`, `scripts/migrate_legacy_data.py` and the desktop-migration block in `db/session.py::init_db` | `session.py` no longer imports `persistence`; `init_db` still passes `test_db_migrations` |
| P2e-4 | Delete PyInstaller packaging references (`pyproject` groups, `test_packaging.py`), desktop-only tests (`test_desktop_*`, `test_backup_restore`, `test_data_migration`, `test_legacy_migration`, `test_runtime` where it only covers the sidecar) | `pytest -q` green with the remaining tests |
| P2e-5 | Config cleanup: remove the `TRYMYPOST_DESKTOP` env-scrubbing block, keep `TRYMYPOST_DATA_DIR` for media/vector/resume storage, make `cors_origins` env-driven | `test_config.py` updated and green |

Not removed here (needed by later tasks): the credential-store *protocol*
(P2d replaces its implementation), `local_task_queue`, Chroma (P2c).

## P2b / P2c — Postgres and pgvector (status: **dropped**)

Replaced by the cheaper option: a single SQLite file in WAL mode with a 5 s busy
timeout (`infrastructure/db/session.py::configure_sqlite`), applied by Alembic on
startup. All Postgres code paths, `asyncpg`, LISTEN/NOTIFY and the
SQLite→Postgres script were removed. If a multi-instance deployment is ever
needed, this is the place to revisit (vector store protocol + a server database).

## P2d — Server-side secrets (provider API keys, Gmail OAuth) (status: done)

| ID | Task | Result |
| --- | --- | --- |
| P2d-1 | Encrypted credential store implementing the existing `CredentialStore` protocol | **done** — `EncryptedFileCredentialStore`: Fernet (`SECRETS_ENCRYPTION_KEY`, comma-separated newest-first for rotation), one `<uuid>.enc` file per reference under `SECRETS_DIR` (default `<data>/secrets`). Chosen over a DB table because the protocol is synchronous; references are only readable through the owning account's rows. A dev key is generated under the data dir when none is set (logged as a warning). |
| P2d-2 | Select the store from config; delete `WindowsCredentialStore` and `keyring` | **done** — `keyring`/`pywin32-ctypes` removed from `uv.lock` |
| P2d-3 | Gmail OAuth for the web | **done** — per-account transactions, public `GET /integrations/gmail/oauth/callback` (state-checked, single use, runs as the account that started it), `PUBLIC_BASE_URL` builds the redirect URI which the settings screen shows; users bring their own Google *Web application* OAuth client. **Not verified:** a real Google consent round-trip (tests mock Google's endpoints). |

Cross-account test: account B cannot select or delete account A's stored key.

## P3 — Authentication and multi-tenancy (status: done)

Implemented with own e-mail/password + JWT (argon2 hashes, HS256 tokens). If a
managed provider is chosen later, only `auth_service`/`tokens` change; the
tenancy layer is independent of how users sign in.

| ID | Task | Acceptance |
| --- | --- | --- |
| P3-1 | `users` table, password hashing (argon2/bcrypt), `/auth/register`, `/auth/login`, `/auth/me`, refresh/expiry policy | endpoint tests — **done** (7-day access token; no refresh token yet) |
| P3-2 | `get_current_user` dependency; `user_id` FK on every user-owned table (posts, edits, usage, topics, emails, job analyses/applications, candidate profile, rag documents, business, credentials, app settings, audit logs) with an Alembic revision (`0008`) | **done** — enforced centrally by `infrastructure/db/tenancy.py` (ORM filter + stamping) instead of per-query edits; legacy rows stay ownerless/invisible (no backfill) |
| P3-3 | Scope every repository/query by `user_id`; scope the vector store by `user_id` | **done** — every router except health/register/login requires a token; Chroma chunks carry `user_id`; `"primary"` singleton keys are per user. Isolation tests: `test_tenancy.py`, `test_rag_tenancy.py`. Known gaps: `/media` static files are public (unguessable names); Gmail OAuth completion runs outside a user context (P2d-3) |
| P3-4 | Task queue scoped per user; SSE events authorised per task owner | **done** — runner executes each task as its owner; task lookups are ORM-scoped |
| P3-5 | Rate limits and per-user quotas on generation endpoints | **done** — login/register limited (in-process); at most `MAX_ACTIVE_TASKS_PER_USER` (default 3) unfinished generation tasks per account, otherwise `429 too_many_active_tasks` (mapped to a readable message in the UI). Business-video tasks are not counted. |
| P3-6 | Frontend: login/register pages, token storage, 401 handling, route guard | **done** — `features/auth` (AuthGate, LoginPage, authStore), sign-out in the header, query cache cleared on sign-out/account change; 221 frontend tests, tsc and eslint green |

## P4 — Extension over HTTPS (status: done; not exercised in a real browser)

| ID | Task | Result |
| --- | --- | --- |
| P4-1 | Replace `chrome.runtime.connectNative` in `background.js` with an API client (`fetch` + bearer token); keep the message contract with `popup.js`/`content.js` | **done** — profile, resume chunks and suggestions go through `apiRequest`; polling and desktop-pushed commands removed |
| P4-2 | Extension login: popup sign-in against `/auth/login`; token in `chrome.storage.local` | **done** — sign-in card (server, e-mail, password), sign-out, 401 handling; API URL must be https (http only for localhost) |
| P4-3 | Manifest: drop `nativeMessaging`, set host permissions, rename | **done** — `nativeMessaging` removed; existing `http(s)://*/*` host permissions cover the API; dev `key` kept for stable local ID |
| P4-4 | Backend: tighten CORS | **done** — removed the `chrome-extension://.*` regex (service-worker fetches with host permissions are not subject to CORS) |
| P4-5 | Docs | **done** — `extension/README.md` |

Verification: 68 extension tests (background transport, popup sign-in, panel,
autofill) run in jsdom against mocked `chrome`/`fetch`. **Not verified:** loading
the unpacked extension in Chrome/Brave and filling a real application form.
Known leftovers: the `desktop-connection` element id in `popup.html` keeps its
old name; the desktop-UI-triggered scan/fill commands (`poll`) have no web
equivalent — filling starts from the panel only.

## P5 — Cleanup and local delivery

| ID | Task | Acceptance |
| --- | --- | --- |
| P5-1 | Remove the dead `hash` plumbing in `frontend/src/features/workspace` | **done** — also dropped the Ctrl+T/W/Tab tab shortcuts, which only existed for the desktop shell and are reserved by browsers |
| P5-2 | ~~GitHub Actions~~ — **cancelled** (no pipelines at this stage); `scripts/dev.ps1 -Test` is the single local check | script runs all suites |
| P5-3 | Production build notes without Docker (`pnpm build`, `python -m trymypost_ai`) | **done** — in `README.md`; `pnpm build` verified |
| P5-4 | Rewrite root `README.md` for the web product | **done** |

## Order of execution

`P2d-1 → P3 → P2d-2/3 → P4 → P5` (all done). P3 starts before the rest of P2d because per-user secrets depend on
the `user_id` model.

## P6 — Post organizer ("Organizador de Posts", Modo Empresa)

The desktop app had a post organizer that was lost with its working tree (recovered from session transcripts, see
the desktop repository). It is ported to the web in stages; each stage has its own tests and PR.

| Stage | Scope | Status |
| --- | --- | --- |
| S1 | Core backend: posts, per-platform channels (title / description / hashtags), fixed posting slots, calendar occurrences, auto-schedule (preview + apply), assisted manual posting (status changes), settings. Migration `0009_post_organizer` (all 9 organizer tables, already with the AI and YouTube columns). Every table is account-owned (`UserOwned`); singleton rows (settings, Drive state) are one per account. | **done** — `test_organizer_rules/slots/api` (211 tests, 1 skipped) and `test_organizer_tenancy` (23 tests: auth required on every route, posts/slots/settings/scheduling isolated between accounts, same Drive file allowed in two accounts) |
| S2 | Google Drive: web OAuth (redirect + PKCE + state, per-user credentials via `EncryptedFileCredentialStore`), folder mapping, per-user sync loop, moves on "posted", thumbnails | **done** — see below |
| S3 | AI captions per platform (per-user queue) | **done** — see below |
| S4 | YouTube publishing | **done** — see below |
| S5 | Frontend (`features/organizer`: list, calendar, editor, slots, settings, "Empresa" navigation) | **done** — see below |
| S6 | YouTube against a real Google account (runbook, fixes, README "configure YouTube") | planned — needs a real Google Cloud project |
| S7 | Shared publishing layer (OAuth transactions, worker, hub, request helpers; status panel and OAuth hook in the UI) | **done** — see below |
| S8–S9 | Instagram Reels publishing (Instagram API with Instagram Login, signed temporary video URL), backend then UI | planned |
| S10 | New YouTube features (cover from a video frame, optional revoke on disconnect, default playlist) | planned |
| S11 | Instagram against a real account, docs | planned |
| S12 | Post cover picture (upload on create, replace and remove in the editor; migration `0011`, files under `<data>/organizer/covers/<user id>/`, never the thumbnail cache) and the `DateTimePicker` (calendar popover + time, replaces the native `datetime-local` in the create dialog, the editor and the reschedule dialog) | **done** — not yet used when publishing (YouTube `thumbnails.set`, Instagram cover) |

**S2 — what changed from the desktop code**

- OAuth: the desktop's loopback listener became a redirect flow. `GoogleOAuthManager` keeps one pending
  transaction per account (10 minutes, single use, PKCE + `state` compared in constant time); the public
  callback `GET /api/v1/integrations/drive/oauth/callback` has no bearer token, so the transaction remembers who
  started it and the credentials are stored as that account. `status`/`cancel` only answer for the owner.
- Runtime: the process-wide `DriveSyncEngine` became one engine per account (`DriveRuntime.engine_for`). An engine
  runs its tasks inside `use_user(owner)`, refuses to open a database session in any other context, and keeps its
  thumbnails under `<cache>/<user id>/`. The lifespan starts one polling loop per account that has a usable
  connection (and one starts when an account connects); `TRYMYPOST_DRIVE_SYNC=0` turns the loops off. Run a single
  API worker (SQLite, and the loops live in the process).
- Posted videos are filed into **`dd_mm_yyyy/HH_MM/<video name>/`** under "Postados": the date and time the post was
  scheduled for (its own schedule, else the earliest of its channels'; the posting moment when it had none), in the
  time zone of the account's first active posting slot (default `America/Sao_Paulo`), and the file name without its
  extension (accents dropped, anything a folder name cannot hold turned into a space). Until December 2026 it was a
  single `dd-mm-yyyy HH-mm` folder of the posting moment; those folders are still recognized. The folders are created
  when missing (the Drive client can create nothing but empty folders, with a validated name) and reused otherwise;
  moving the post back takes the video out of them and leaves the folders. Sync treats a video one to three folders
  under "Postados" as posted (`content_posts.drive_root_id`, migration `0010`); a sub-folder of "Não postados" or of
  anything else is not ours and marks the post `detached`.
- Tests: ported `test_drive_*` and `test_google_oauth` suites (their harness and fake Drive moved to
  `backend/tests/fakes`; the fake gained `POST /files` for folders) and `test_drive_tenancy` (auth on every route,
  per-account connection/engine/cache/loops, callback connects the account that started the flow).

**S3 — AI captions**

- A short Drive video is downloaded to a per-post temporary folder, checked with ffprobe and sent to the account's
  configured AI provider; the answer (a title plus a caption and hashtags per platform) is written only into the
  fields the AI may write: blank ones, and ones it wrote earlier that the person has not edited since
  (`ai_fields`). Typed text is never replaced. Google gets the whole video (Files API); every other supported
  provider gets one image with a few frames plus a speech transcript made on the server.
- Per account, like Drive: `CaptionRuntime` keeps one `CaptionEngine` per account that has a Drive connection. A worker
  runs its tasks as its owner, refuses to open a database session in any other context, and uses the account's own
  Drive engine and AI key (settings). All workers take turns at **one shared gate**: only one video is downloaded and
  captioned at a time on the whole server. The speech model cache is shared (no user data in it).
- Routes: `POST /organizer/posts/{id}/captions/generate` (202 queued, 200 when already queued or running, 409
  `ai_not_configured`, 422 with the reason when the post cannot take captions), and every post view now carries
  `ai.provider` (upper case, `null` when AI is not usable) so the UI can say where a video would be sent. Turning
  `ai_auto_generate` on wakes the worker.
- The packaged prompt (`prompts/organizer_captions.yaml`, the Byteswork master prompt with a JSON answer contract) was
  rebuilt from the transcripts of the lost desktop tree: same size and sections as the original. The NVIDIA provider
  was added to the chat-model factory (the desktop had it).
- Non-Google providers transcribe speech with `faster-whisper`, which is **not** a hard dependency (heavy: ctranslate2,
  model download). Install it on the server to enable that path (`uv pip install faster-whisper`); without it those
  captions fail with `ai_speech_unavailable`. The Google path does not need it.
- Tests: ported caption suites (service, engine, frames, video, speech); the provider-routing block that was lost
  with the desktop tree was rewritten; new `test_captions_tenancy` (owner guard, shared gate, loops, endpoint,
  isolation). I checked the owner guard and the gate by disabling each: the tests fail.

**S4 — YouTube publishing**

- A post's YouTube channel can be published from the organizer: the video is fetched from Drive to a temporary
  folder, checked with ffprobe and sent to the account's channel in resumable chunks with the title, description
  and hashtags already saved in the channel (`#Shorts` is added to a short's when the setting is on). A scheduled
  upload goes up `private` with `publishAt` and YouTube publishes it at the slot, with the app closed. When YouTube
  has the video the channel is marked posted (with the link) and the Drive flow files the video into its dated folder.
- Safety rules kept from the desktop: a video is never uploaded twice (a job with a video id is never reused); an
  upload whose end is not known (`unknown`) is only retried through its session, never blindly; the quota waits for
  midnight Pacific time; session URIs live in the database row only, never in a response, log or error.
- Per account, like Drive and the captions: `YoutubeHub` keeps one `YoutubeRuntime` (the login) and one `YoutubeEngine`
  (the worker) per account and the shared OAuth manager (public callback `GET /integrations/youtube/oauth/callback`,
  the account is found through the transaction's `state`; each account brings its own Google OAuth client and
  registers `<PUBLIC_BASE_URL>/api/v1/integrations/youtube/oauth/callback`). Workers run as their owner, refuse to
  open a database session in any other context, and take turns at the **same gate as the AI captions**
  (`DriveRuntime.work_gate`): one heavy video job at a time on the whole server. Disconnecting does not revoke the
  token at Google (it could take the Drive grant down with it).
- Routes: `POST /organizer/posts/{id}/channels/{platform}/youtube/{publish,retry,cancel}` and `/integrations/youtube`
  (connection + OAuth). Every post view carries the `youtube` block (login, upload progress, link, eligibility), built
  by `service.decorate_with_youtube`.
- Rebuilt from specs: the recovered desktop tree had the worker and its tests but not the routes nor the `youtube`
  block of the post views (lost with an unrecoverable edit). Both were rewritten from the recovered HTTP tests
  (`test_youtube_api.py`: 95 tests, the same count the desktop recorded). Two lost fix scripts were re-applied to the
  tests from the transcripts.
- Tests: ported client, credentials, metadata, engine, routes and API suites; new `test_youtube_tenancy` (owner guards,
  shared gate, loops, callback, access between accounts). The two owner guards and the gate were checked by
  disabling each: the tests fail.

**S5 — Frontend**

- The organizer lives in the company mode: `/business/posts` (menu item "Organizador de posts", tab title, header) and a
  new "Organizador de posts" tab in Settings (company mode only): fixed posting times, Google Drive (connection, folder
  mapping, options), AI captions, YouTube and reminders. Each block saves itself.
- Built on the components the web app already has (`Button`, `Modal`, `Select`, `Switch`, `IconButton`, `PageContent`,
  `PageHeader`, `Card` look, `useAuthenticatedMedia` for thumbnails behind the login). Additions are optional props or
  new files only: `Modal` (`footer`, `2xl`), `Switch` (`ariaLabel`), toast `action` (the "undo" after marking a post
  as posted), `registerTranslations` in `@/i18n`, and four small presentational components in the same style
  (`ListGroup`/`ListRow`, `SettingsGroup`/`SettingsRow`, `EmptyState`) plus a generic calendar grid
  (`components/calendar`, month/week, drag and drop).
- Web instead of the Tauri shell: links open in a new tab; the OAuth start opens the Google consent page in a new tab
  and polls the transaction (like the Gmail card). Because the server finishes the sign-in, the Drive and YouTube forms
  show the redirect URI to register in the person's Google OAuth client (`GET .../oauth/redirect-uri`).
- `OrganizerBackground` (follows the Drive sync, fires posting reminders with the browser's notifications) is mounted
  once in the layout for the company mode.
- Rewritten because the recovered UI was older than the final one: the AI messages no longer name Google (failure
  texts, the "speech model is downloaded" note for providers that are not Google, the "not configured" text) and the
  privacy texts say the work happens on the server.
- Verified in a browser (Edge) against a real backend with a temporary database: list grouped by status, calendar (free
  posting slots, a scheduled post, the "no date" tray), post editor and Settings. Not exercised: a real Google/Drive/YouTube
  connection.

**S7 — Shared publishing layer**

A refactor with no change of behaviour, so the next platform (Instagram) is built on the same pieces as YouTube:

- `integrations/oauth_transactions.py` (`OAuthTransactionBook`): the redirect-flow bookkeeping that was inside
  `GoogleOAuthManager` (one pending transaction per account, `state` found in constant time, single use, ten
  minutes, `status`/`cancel` for the owner only). `GoogleOAuthManager` keeps its public API and delegates to it; the
  Gmail flow is untouched.
- `application/organizer/publishing/`: `PublishWorker` (owner guard, loop, startup recovery, shared gate per step,
  temporary folders, `fetch_and_probe` from Drive), `PublishHub` (one login and one worker per account, OAuth manager,
  loops, shutdown) and `requests` (post, channel and login state for the request side). `YoutubeEngine` and
  `YoutubeHub` are now subclasses that keep only what is YouTube's.
- `PostViews` applies a list of per-platform decorators (today only `youtube`).
- Frontend: `components/publishing/PublishStatusPanel` (working / done / failed / unknown states, with
  `data-publish-status` and `data-platform`) under `YoutubePublishPanel`, and `useOAuthConnect` under
  `useYoutubeConnect` and `useDriveConnect`. `ChannelEditor` keeps its `youtube` prop for now; it gets a generic
  panel slot with the Instagram panel (S9).
- Tests: no existing assertion was changed. Backend: every YouTube suite, Google OAuth, Gmail OAuth, Drive (routes,
  tenancy, lifespan), organizer (API, tenancy), captions tenancy and architecture pass (947 tests), plus the new
  `test_oauth_transactions` (10). Frontend: the organizer and settings suites pass (688 tests). The rest of the
  backend suite (RAG, resumes, jobs), which this change does not touch, was not re-run.

**Not done / known gaps of the organizer port**

- Nothing was exercised against the real Google Drive, YouTube or an AI provider: the backend tests use fakes and the
  screens were checked against a real backend with fake data only. A first real connection is the next thing to try.
- `faster-whisper` (speech for AI providers that are not Google) is optional and not installed by default.
- The recovered AI components were older than the final desktop version; their texts were updated, but their exact
  final layout could not be recovered.
- The desktop's per-process engines became per-account ones; run a single API worker (SQLite, and the loops live in
  the process).
