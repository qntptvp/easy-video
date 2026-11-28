# Put two shortcuts on the desktop: "easy-video" (start it hidden, or open it if it already
# runs) and "Tat easy-video" (stop it). They run scripts\launch.vbs, so no console window shows.
# Run again after moving the repo.
#   powershell -ExecutionPolicy Bypass -File scripts\install-shortcut.ps1             # Postgres in Docker
#   powershell -ExecutionPolicy Bypass -File scripts\install-shortcut.ps1 -NoDocker   # Postgres installed natively
#   powershell -ExecutionPolicy Bypass -File scripts\install-shortcut.ps1 -Dev        # UI in dev mode (hot reload, more RAM)
# By default the shortcut runs the UI in production mode (start.ps1 -Prod: less RAM).
#   powershell -ExecutionPolicy Bypass -File scripts\install-shortcut.ps1 -Remove     # take them away
param([switch]$NoDocker, [switch]$Dev, [switch]$Remove)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$launcher = Join-Path $PSScriptRoot "launch.vbs"
$icon = Join-Path $Root "frontend\app\favicon.ico"
$desktop = [Environment]::GetFolderPath("Desktop")  # also right when OneDrive moved the desktop
$wscript = Join-Path $env:SystemRoot "System32\wscript.exe"

$items = @(
    @{ File = "easy-video.lnk"; Args = "`"$launcher`"" + $(if ($NoDocker) { " -NoDocker" } else { "" }) + $(if ($Dev) { "" } else { " -Prod" });
       Tip = "Bat easy-video (an), hoac mo trinh duyet neu dang chay" },
    @{ File = "Tat easy-video.lnk"; Args = "`"$launcher`" stop"; Tip = "Tat cac dich vu cua easy-video" }
)

$shell = New-Object -ComObject WScript.Shell
foreach ($it in $items) {
    $path = Join-Path $desktop $it.File
    if ($Remove) {
        Remove-Item $path -ErrorAction SilentlyContinue
        Write-Host "Da xoa $path"
        continue
    }
    $lnk = $shell.CreateShortcut($path)
    $lnk.TargetPath = $wscript
    $lnk.Arguments = $it.Args
    $lnk.WorkingDirectory = $Root
    $lnk.Description = $it.Tip
    if (Test-Path $icon) { $lnk.IconLocation = "$icon,0" }
    $lnk.Save()
    Write-Host "Da tao $path"
}
