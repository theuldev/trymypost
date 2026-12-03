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
| P1 | Port the desktop React frontend into `frontend/` and remove Tauri | **in progress** (code ported, typecheck green, tests being fixed) |
| P2 | Port the desktop `ai-engine` features into `backend/` (resume analysis, business mode, job recommendations); SQLite → Postgres, Chroma → pgvector, `keyring` → server-side encrypted secrets | not started |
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
