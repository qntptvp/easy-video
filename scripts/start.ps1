# Start API, cpu worker, gpu worker and the frontend.
# By default they run HIDDEN (no console windows); their output goes to data\logs\<name>.log and
# their status is shown on the home page (projects list, box "He thong"). Stop: scripts\stop.ps1.
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1            # frontend in dev mode
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1 -Prod      # production UI (~90 MB RAM instead of ~400+);
#                                                                          rebuilt only when frontend code changed
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1 -NoDocker  # Postgres installed natively
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1 -Windows   # old way: one window each
#   -Quiet (desktop shortcut, scripts\launch.vbs): already running -> just open the browser;
#          errors in a message box (there is no console to read them)
param([switch]$Prod, [switch]$NoDocker, [switch]$Windows, [switch]$Quiet)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
. (Join-Path $PSScriptRoot "services.ps1")

function Fail($msg) {
    if ($Quiet) {
        Add-Type -AssemblyName System.Windows.Forms
        [System.Windows.Forms.MessageBox]::Show("Khong bat duoc easy-video:`n`n$msg", "easy-video", "OK", "Error") | Out-Null
    } else {
        Write-Host ""
        Write-Host "LOI: $msg" -ForegroundColor Red
    }
    exit 1
}
# any other unexpected error: show it too, instead of the hidden window closing silently
trap { Fail "$($_.Exception.Message)" }

function Test-Url($url) {
    try {
        Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3 | Out-Null
        return $true
    } catch {
        return $false
    }
}

# from the shortcut: if it already runs, only open it
if ($Quiet -and (Test-Path (Get-EasyVideoRunFile $Root)) -and (Test-Url "http://127.0.0.1:8000/api/system") -and (Test-Url "http://localhost:3000")) {
    Start-Process "http://localhost:3000"
    exit 0
}

function Test-DockerReady {
    # Windows PowerShell 5.1 turns a native command's stderr into an error record; with "Stop"
    # that ends the script when the engine is down (hidden, so nothing was shown). Local scope only.
    $ErrorActionPreference = "Continue"
    docker info *> $null
    return $LASTEXITCODE -eq 0
}

# what an earlier start left running is stopped first, so nothing runs twice
$stopped = Stop-EasyVideoServices $Root
if ($stopped -gt 0) { Write-Host "Da tat $stopped dich vu cu." }
foreach ($port in 8000, 3000) {
    $busy = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue
    if ($busy) {
        $owner = (Get-CimInstance Win32_Process -Filter "ProcessId=$($busy[0].OwningProcess)").CommandLine
        Fail "cong $port dang bi chiem (PID $($busy[0].OwningProcess): $owner). Tat chuong trinh do roi chay lai."
    }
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

# production: build again only when a frontend source is newer than the last build
function Test-FrontendBuildNeeded {
    $stamp = Join-Path $Frontend ".next\BUILD_ID"
    if (-not (Test-Path $stamp)) { return $true }
    $built = (Get-Item $stamp).LastWriteTimeUtc
    $sources = @("app", "components", "lib", "public") | ForEach-Object { Join-Path $Frontend $_ } | Where-Object { Test-Path $_ }
    $files = @(Get-ChildItem $sources -Recurse -File -ErrorAction SilentlyContinue)
    $files += @("package.json", "pnpm-lock.yaml", "next.config.ts", "tsconfig.json", ".env.local") |
        ForEach-Object { Join-Path $Frontend $_ } | Where-Object { Test-Path $_ } | ForEach-Object { Get-Item $_ }
    return [bool]($files | Where-Object { $_.LastWriteTimeUtc -gt $built } | Select-Object -First 1)
}
$frontendCmd = "pnpm dev"
if ($Prod) {
    if (Test-FrontendBuildNeeded) {
        Write-Host "Giao dien co thay doi: build ban production (khoang 10-30 giay) ..."
        $frontendCmd = "pnpm build && pnpm start"
    } else {
        $frontendCmd = "pnpm start"
    }
}
$services = @(
    @{ Name = "api";        Dir = $Backend;  Cmd = "uv run alembic upgrade head && uv run uvicorn app.main:app --host 127.0.0.1 --port 8000" },
    @{ Name = "worker-cpu"; Dir = $Backend;  Cmd = "uv run python -m app.jobs.worker --queue cpu" },
    @{ Name = "worker-gpu"; Dir = $Backend;  Cmd = "uv run python -m app.jobs.worker --queue gpu" },
    @{ Name = "frontend";   Dir = $Frontend; Cmd = $frontendCmd }
)

if ($Windows) {
    foreach ($s in $services) {
        $cmd = $s.Cmd -replace "&&", ";"
        Start-Process powershell -WorkingDirectory $s.Dir -ArgumentList @(
            "-NoExit", "-Command", "`$Host.UI.RawUI.WindowTitle = 'easy-video $($s.Name)'; $cmd"
        )
    }
} else {
    $logs = Get-EasyVideoLogDir $Root
    $env:PYTHONIOENCODING = "utf-8"  # logs are read as UTF-8 by the "He thong" panel
    $env:PYTHONUNBUFFERED = "1"      # lines reach the log at once
    $started = @()
    foreach ($s in $services) {
        $log = Join-Path $logs "$($s.Name).log"
        Move-OldLog $log
        [System.IO.File]::AppendAllText($log, "===== $(Get-Date -Format s) start: $($s.Cmd)`r`n")  # no BOM
        # cmd.exe redirects the raw bytes (PowerShell 5.1 would write UTF-16)
        $p = Start-Process cmd.exe -WorkingDirectory $s.Dir -WindowStyle Hidden -PassThru `
            -ArgumentList "/d", "/c", "$($s.Cmd) >> `"$log`" 2>&1"
        $started += @{ name = $s.Name; pid = $p.Id }
    }
    Save-EasyVideoServices $Root $started
    Write-Host "Da bat an 4 dich vu. Log: $logs"
    Write-Host "Trang thai va log: o 'He thong' tren trang danh sach project. Tat: powershell -ExecutionPolicy Bypass -File scripts\stop.ps1"
}

Write-Host "Dang cho API va frontend ..."
$deadline = (Get-Date).AddSeconds(120)
$ready = $false
while ((Get-Date) -lt $deadline) {
    if ((Test-Url "http://127.0.0.1:8000/api/system") -and (Test-Url "http://localhost:3000")) { $ready = $true; break }
    Start-Sleep -Seconds 2
}
if (-not $ready -and -not $Windows) {
    Fail "API hoac giao dien chua chay sau 2 phut. Xem log trong $(Get-EasyVideoLogDir $Root) (api.log, frontend.log)."
}
Start-Process "http://localhost:3000"
