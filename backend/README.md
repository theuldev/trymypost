# TryMyPost AI Engine

The AI Engine is the local Python service for TryMyPost Desktop. It contains
migrated workflows, local persistence adapters, provider integrations, prompt
resources, and a loopback-only FastAPI transport. In desktop mode, Tauri starts
and supervises the packaged service; the React frontend calls it through an
authenticated, per-process loopback session.

## Requirements

- Python 3.12
- uv 0.11.14

## Development

From the repository root:

```powershell
uv sync --locked --project services/ai-engine --group dev --group packaging
uv run --project services/ai-engine python -m trymypost_ai --port 8000
uv run --project services/ai-engine pytest -q
```

Set `TRYMYPOST_DESKTOP=1` in the parent process environment before launching
when exercising desktop configuration locally. Desktop mode intentionally
skips `.env`; do not put the desktop flag in that file. Set
`TRYMYPOST_DATA_DIR` to a disposable directory for database, media, or
vector-store work. When run outside Tauri, Windows data defaults to
`%LOCALAPPDATA%\TryMyPost`. The packaged app passes its Tauri-resolved data,
cache, and log directories explicitly. Do not copy personal data into this
repository.

Provider keys are optional for import, health checks, and packaging smoke
tests. Development may load a service-local `.env`; desktop mode ignores `.env`
and provider environment variables. Configure provider credentials through
Settings. Never commit real credentials or put them in `.env.example`.

## Build and verify the Windows service bundle

From the repository root:

```powershell
pnpm sidecar:build
```

This invokes PyInstaller and stages the Windows one-folder service in the
Tauri binary resource directory. The Python-only smoke runner is also
available:

```powershell
uv run --project services/ai-engine --group packaging python `
  services/ai-engine/packaging/smoke_packaged.py `
  services/ai-engine/dist/trymypost-ai-engine/trymypost-ai-engine.exe
```

The smoke runner checks prompt resources, provider and native imports, a
disposable Chroma store, loopback health, and graceful shutdown. `pnpm build`
includes the sidecar and native messaging host before generating the Windows
NSIS installer. See [Windows build](../../docs/release/windows-build.md).

## Package layout

```text
services/ai-engine/
├── packaging/                  # PyInstaller spec and packaged-process smoke runner
├── scripts/                    # Data migration utilities
├── src/trymypost_ai/
│   ├── application/             # Workflows, prompts, task queue and runner
│   ├── domain/                  # Framework-independent domain helpers
│   ├── infrastructure/          # Settings, SQLAlchemy, Chroma and credentials
│   ├── integrations/            # LLM, search and image providers
│   └── transport/http/          # FastAPI routes, schemas and lifecycle
├── migrations/                 # Alembic baseline and schema upgrades
├── tests/                       # Migrated behavior and packaging tests
├── pyproject.toml
└── uv.lock
```

See [`docs/migration/P04-ai-engine-report.md`](../../docs/migration/P04-ai-engine-report.md)
and [`docs/migration/P05-sidecar-integration-report.md`](../../docs/migration/P05-sidecar-integration-report.md)
for migration coverage, packaging evidence, and known release gates.
