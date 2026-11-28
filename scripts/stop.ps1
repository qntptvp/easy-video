# Stop the services that scripts\start.ps1 started hidden (API, workers, frontend).
# Postgres (Docker) keeps running; stop it with: docker compose stop postgres
#   powershell -ExecutionPolicy Bypass -File scripts\stop.ps1   [-Quiet: result in a message box]
param([switch]$Quiet)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "services.ps1")

$n = Stop-EasyVideoServices $Root
$msg = if ($n -gt 0) { "Da tat $n dich vu." } else { "Khong co dich vu nao dang chay (do start.ps1 bat an)." }
if ($Quiet) {
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show($msg, "easy-video", "OK", "Information") | Out-Null
} else {
    Write-Host $msg
}
