# One-time setup on a new Windows machine. Safe to run again.
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1            # Postgres via Docker (default)
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -NoDocker  # Postgres already installed locally
param([switch]$NoDocker)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Need($cmd, $hint) {
    if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) {
        Write-Host "MISSING: $cmd  ->  $hint" -ForegroundColor Red
        $script:missing = $true
    }
}

Step "Checking prerequisites"
$missing = $false
Need "uv"      "winget install astral-sh.uv   (or: pip install --user uv)"
Need "node"    "winget install OpenJS.NodeJS.LTS   (Node >= 20)"
Need "pnpm"    "npm install -g pnpm@10"
Need "ffmpeg"  "winget install Gyan.FFmpeg   (FFmpeg >= 7, must be on PATH)"
Need "ffprobe" "comes with ffmpeg"
if (-not $NoDocker) { Need "docker" "install Docker Desktop, or re-run with -NoDocker" }
if ($missing) { throw "Install the missing tools above, open a NEW terminal, then run this script again." }

$ffv = (& ffmpeg -hide_banner -version | Select-Object -First 1)
Write-Host $ffv
if ($ffv -match "version (\d+)\." -and [int]$Matches[1] -lt 7) { throw "FFmpeg >= 7 is required (found $ffv)" }

Step "Config files"
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "created .env from .env.example - review DATABASE_URL / DATA_DIR"
} else {
    Write-Host ".env exists - kept (check DATABASE_URL points at THIS machine's Postgres)"
}
if (-not (Test-Path "frontend\.env.local")) { Copy-Item "frontend\.env.example" "frontend\.env.local" }
New-Item -ItemType Directory -Force "data" | Out-Null

Step "Backend dependencies (uv)"
# A .venv copied from another machine contains absolute paths and is broken here.
if (Test-Path "backend\.venv") {
    Push-Location backend
    $ok = $true
    try { uv run --no-sync python -c "import fastapi" 2>$null; if ($LASTEXITCODE -ne 0) { $ok = $false } } catch { $ok = $false }
    Pop-Location
    if (-not $ok) { Write-Host "backend\.venv is not usable on this machine - recreating"; Remove-Item -Recurse -Force "backend\.venv" }
}
Push-Location backend
uv python install 3.12
uv sync
Pop-Location

Step "Frontend dependencies (pnpm)"
Push-Location frontend
pnpm install --frozen-lockfile
Pop-Location

if (-not $NoDocker) {
    Step "Starting Postgres (docker compose)"
    docker compose up -d --wait postgres
    # test database (wiped by every pytest run)
    $exists = docker compose exec -T postgres psql -U easyvideo -d easyvideo -tAc "SELECT 1 FROM pg_database WHERE datname='easyvideo_test'"
    if ("$exists".Trim() -ne "1") { docker compose exec -T postgres createdb -U easyvideo easyvideo_test }
}

Step "Database migrations"
Push-Location backend
uv run alembic upgrade head
Pop-Location

Step "Done"
Write-Host "Start everything with:  powershell -ExecutionPolicy Bypass -File scripts\start.ps1" -ForegroundColor Green
