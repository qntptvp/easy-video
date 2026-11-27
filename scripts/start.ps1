# Start API, cpu worker, gpu worker and the frontend, each in its own window.
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1          # frontend in dev mode
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1 -Prod    # build + next start (faster UI)
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1 -NoDocker  # Postgres installed natively
param([switch]$Prod, [switch]$NoDocker)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"

function Fail($msg) {
    Write-Host ""
    Write-Host "LOI: $msg" -ForegroundColor Red
    exit 1
}

function Test-DockerReady {
    docker info *> $null
    return $LASTEXITCODE -eq 0
}

if (-not $NoDocker) {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Fail "khong tim thay docker. Cai Docker Desktop, hoac chay voi -NoDocker neu Postgres cai san tren may."
    }
    # After a reboot Docker Desktop is often not running yet: start it and wait for the engine.
    if (-not (Test-DockerReady)) {
        $desktop = Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
        if (-not (Test-Path $desktop)) { Fail "Docker chua chay va khong tim thay Docker Desktop ($desktop)." }
        Write-Host "Docker chua chay - dang bat Docker Desktop (toi da 3 phut) ..."
        Start-Process $desktop
        $deadline = (Get-Date).AddMinutes(3)
        while (-not (Test-DockerReady)) {
            if ((Get-Date) -gt $deadline) { Fail "Docker Desktop khong san sang sau 3 phut. Mo Docker Desktop bang tay roi chay lai." }
            Start-Sleep -Seconds 3
        }
    }
    Push-Location $Root
    docker compose up -d --wait postgres
    $code = $LASTEXITCODE
    Pop-Location
    # native command errors do not stop the script in Windows PowerShell 5.1: check explicitly
    if ($code -ne 0) { Fail "khong bat duoc Postgres (docker compose up loi $code)." }
    Write-Host "Postgres san sang."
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
