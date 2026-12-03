# TryMyPost — Desktop → Web migration

Branch: `migration/web`. Source of truth for the new features is the
`theuldev/trymypost-desktop` repository (Tauri 2 + Python sidecar +
Chrome extension). This repository is the web product we are returning to.

## Decisions

| Topic | Decision |
| --- | --- |
| Repository | Work in this repo (`trymypost`), branch `migration/web` |
| Backend hosting | Multi-user server (Postgres, pgvector, workers, object storage) |
| Extension transport | Direct HTTPS to the web API with a user token; no Native Messaging |
| Auth | **Open** — default assumption is e-mail + password with JWT; revisit before P3 |

## Phases

| Phase | Scope | Status |
| --- | --- | --- |
| P1 | Port the desktop React frontend into `frontend/` and remove Tauri | **done** (typecheck, lint and 211 tests green) |
| P2 | Port the desktop `ai-engine` features into `backend/` (resume analysis, business mode, job recommendations); SQLite → Postgres, Chroma → pgvector, `keyring` → server-side encrypted secrets | **in progress** — P2a done: `ai-engine` imported as `backend/` (362 tests green on SQLite), Dockerfile/compose updated. Remaining: P2b Postgres verification and Alembic on Postgres, P2c pgvector, P2d server-side secrets. P2e (remove desktop-only modules) is done |
| P3 | Authentication and multi-tenancy: users, `user_id` on every table, per-user RAG isolation, rate limits | not started |
| P4 | Browser extension: replace Native Messaging/named pipe with HTTPS + token login; CORS and `host_permissions` review | not started |
| P5 | Cleanup and deploy: production Dockerfiles, web CI, remove desktop-only docs | not started |

## P1 notes (frontend)

Removed from the desktop frontend:

- `@tauri-apps/*` dependencies, WebDriver/e2e tooling and `src-tauri`.
- `platform/BackendGate`, `platform/backendRuntime` (sidecar lifecycle and
  loopback session token).
- Native file import for RAG documents and resume preview (the browser file
  inputs already existed as the non-desktop path).
- `Ctrl+Shift+B` sidebar shortcut (conflicts with the browser bookmarks bar).
- Hash-based routing: the workspace now always uses real paths. The
  `hash` plumbing in `features/workspace` is still present but always
  `false`; remove it in a follow-up cleanup.

Behaviour changes to be aware of:

- `services/api.ts` is web-only. Requests go to `VITE_API_URL` or `/api/v1`
  and send `Authorization: Bearer <auth_token>` from `localStorage` until P3
  defines the real session handling.
- Gmail connect (`GmailConnectionSettings`) opens the Google consent page with
  `window.open`. The desktop loopback OAuth flow does not work on the web: the
  backend needs a redirect URI and callback route (tracked for P2/P3).
- Provider API keys can no longer live in the Windows Credential Manager; the
  settings screen must store them server-side per user (P2/P3).

## Open questions

1. Auth provider (own JWT vs. managed provider).
2. Where to host (affects object storage for resumes/RAG documents and the
   Google OAuth redirect URI).
3. Extension distribution: unpacked ID/`key` in `manifest.json` is the
   development key; a published ID is still needed for production CORS.

## P2 notes (backend)

- `backend/` is now the desktop `ai-engine` (`trymypost_ai`), replacing the old
  `app/` package. The old RabbitMQ worker was dropped: tasks use the DB-backed
  `local_task_queue`, processed in the API process. `worker`/`email-worker`
  were removed from `docker-compose.yml`. Move to a separate worker process
  before running more than one API replica.
- **Not verified:** Postgres. The Docker daemon was not running when this was
  done, so the image build and an API boot on Postgres have not been tested.
- **Known gap:** on non-SQLite databases `init_db` runs
  `create_all` + legacy `ALTER`s and **skips Alembic**; revisions
  `0002`–`0007` are only applied on SQLite. Postgres needs a real migration
  path (P2b) before the first deploy.
- Still desktop-only and slated for removal (P2e): `desktop_security`,
  `--desktop-sidecar` entry point, `keyring` credential store, PyInstaller
  packaging, backup/restore and legacy data migration.
