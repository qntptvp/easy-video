# Stop the services that scripts\start.ps1 started hidden (API, workers, frontend).
# Postgres (Docker) keeps running; stop it with: docker compose stop postgres
#   powershell -ExecutionPolicy Bypass -File scripts\stop.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "services.ps1")

$n = Stop-EasyVideoServices $Root
if ($n -gt 0) { Write-Host "Da tat $n dich vu." } else { Write-Host "Khong co dich vu nao dang chay (do start.ps1 bat an)." }
