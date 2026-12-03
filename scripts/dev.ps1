<#
.SYNOPSIS
  Runs TryMyPost locally without Docker: API (uvicorn) + web app (Vite).

.EXAMPLE
  .\scripts\dev.ps1            # install deps if needed, start API and web app
  .\scripts\dev.ps1 -Test      # run backend, frontend and extension test suites
#>
param([switch]$Test)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'

if (-not (Test-Path (Join-Path $root '.env')) -and (Test-Path (Join-Path $root '.env.example'))) {
  Copy-Item (Join-Path $root '.env.example') (Join-Path $root '.env')
  Write-Host 'Created .env from .env.example - review it before real use.'
}

Push-Location $backend; uv sync --locked --group dev; Pop-Location
if (-not (Test-Path (Join-Path $frontend 'node_modules'))) {
  Push-Location $frontend; pnpm install; Pop-Location
}

if ($Test) {
  Push-Location $backend; uv run pytest -q; Pop-Location
  Push-Location $frontend; pnpm exec tsc --noEmit; pnpm exec eslint .; pnpm exec vitest run; Pop-Location
  return
}

$api = Start-Process -PassThru -NoNewWindow -WorkingDirectory $backend uv -ArgumentList 'run', 'python', '-m', 'trymypost_ai', '--host', '127.0.0.1', '--port', '8000', '--reload'
try {
  Push-Location $frontend
  pnpm exec vite --host 127.0.0.1
} finally {
  Pop-Location
  if ($api -and -not $api.HasExited) { Stop-Process -Id $api.Id -Force }
}
