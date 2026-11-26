# Start API, cpu worker, gpu worker and the frontend, each in its own window.
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1          # frontend in dev mode
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1 -Prod    # build + next start (faster UI)
param([switch]$Prod)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"

if (Get-Command docker -ErrorAction SilentlyContinue) {
    Push-Location $Root
    docker compose up -d --wait postgres
    Pop-Location
}

function Start-Window($title, $dir, $cmd) {
    Start-Process powershell -WorkingDirectory $dir -ArgumentList @(
        "-NoExit", "-Command", "`$Host.UI.RawUI.WindowTitle = '$title'; $cmd"
    )
}

Start-Window "easy-video API"        $Backend  "uv run alembic upgrade head; uv run uvicorn app.main:app --host 127.0.0.1 --port 8000"
Start-Window "easy-video worker cpu" $Backend  "uv run python -m app.jobs.worker --queue cpu"
Start-Window "easy-video worker gpu" $Backend  "uv run python -m app.jobs.worker --queue gpu"
if ($Prod) {
    Start-Window "easy-video frontend" $Frontend "pnpm build; pnpm start"
} else {
    Start-Window "easy-video frontend" $Frontend "pnpm dev"
}

Write-Host "Opening http://localhost:3000 (give it a few seconds) ..."
Start-Sleep -Seconds 6
Start-Process "http://localhost:3000"
