# Helpers shared by start.ps1 and stop.ps1 (dot-sourced): where the hidden services' PIDs and
# logs live. DATA_DIR comes from .env like in the backend (default: data next to this repo).

function Get-EasyVideoDataDir($Root) {
    $data = "data"
    $envFile = Join-Path $Root ".env"
    if (Test-Path $envFile) {
        $line = Get-Content $envFile | Where-Object { $_ -match "^\s*DATA_DIR\s*=" } | Select-Object -Last 1
        if ($line) { $data = ($line -split "=", 2)[1].Trim().Trim('"') }
    }
    if (-not [System.IO.Path]::IsPathRooted($data)) { $data = Join-Path $Root $data }
    return $data
}

function Get-EasyVideoLogDir($Root) {
    $d = Join-Path (Get-EasyVideoDataDir $Root) "logs"
    New-Item -ItemType Directory -Force $d | Out-Null
    return $d
}

function Get-EasyVideoRunFile($Root) {
    $d = Join-Path (Get-EasyVideoDataDir $Root) "run"
    New-Item -ItemType Directory -Force $d | Out-Null
    return Join-Path $d "services.json"
}

function Save-EasyVideoServices($Root, $list) {
    $json = ConvertTo-Json @($list) -Depth 3
    [System.IO.File]::WriteAllText((Get-EasyVideoRunFile $Root), $json)  # UTF-8 without BOM
}

# Stop what start.ps1 started (whole process trees). Returns how many were still running.
# Found by the PIDs it saved, and also by command line (a cmd.exe that writes into our logs
# folder), so services are found even when services.json is gone.
function Stop-EasyVideoServices($Root) {
    $file = Get-EasyVideoRunFile $Root
    $logs = Get-EasyVideoLogDir $Root
    $pids = @()
    if (Test-Path $file) {
        # assign first: in PowerShell 5.1 a JSON array piped out of ConvertFrom-Json is ONE object
        $saved = Get-Content $file -Raw | ConvertFrom-Json
        foreach ($s in $saved) { $pids += [int]$s.pid }
    }
    foreach ($p in Get-CimInstance Win32_Process -Filter "Name='cmd.exe'") {
        if ($p.CommandLine -and $p.CommandLine.Contains($logs)) { $pids += [int]$p.ProcessId }
    }
    $n = 0
    foreach ($id in ($pids | Select-Object -Unique)) {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$id" -ErrorAction SilentlyContinue
        # only our own cmd.exe wrapper (a reused PID could belong to something else)
        if ($proc -and $proc.Name -eq "cmd.exe" -and $proc.CommandLine -and $proc.CommandLine.Contains($logs)) {
            taskkill /PID $id /T /F 2>&1 | Out-Null
            $n++
        }
    }
    Remove-Item $file -ErrorAction SilentlyContinue
    Get-ChildItem (Split-Path $file) -Filter "worker-*.json" -ErrorAction SilentlyContinue | Remove-Item
    return $n
}

# Keep logs small: over 5 MB the old one becomes <name>.1.log.
function Move-OldLog($log) {
    if ((Test-Path $log) -and (Get-Item $log).Length -gt 5MB) {
        Move-Item $log ($log -replace "\.log$", ".1.log") -Force
    }
}
