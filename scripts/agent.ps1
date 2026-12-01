# Open Claude Code as the easy-video agent (docs/agent-scope-proposal.md section 7).
# It runs in its own folder outside the repo, with no shell and no file access: only web lookups
# (WebSearch/WebFetch) and the app's MCP server, which edits timelines through the REST API.
#   powershell -ExecutionPolicy Bypass -File scripts\agent.ps1               # chat
#   powershell -ExecutionPolicy Bypass -File scripts\agent.ps1 -Prompt "..." # one request, no chat
# Needs the API running (scripts\start.ps1).
param([string]$Prompt, [string]$ApiUrl = "http://127.0.0.1:8000")

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Work = Join-Path $env:LOCALAPPDATA "easy-video-agent"

function Fail($msg) {
    Write-Host ""
    Write-Host "LOI: $msg" -ForegroundColor Red
    exit 1
}

if (-not (Get-Command claude -ErrorAction SilentlyContinue)) { Fail "khong tim thay Claude Code (lenh claude)." }
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { Fail "khong tim thay uv." }
try {
    Invoke-RestMethod "$ApiUrl/api/projects" -TimeoutSec 5 | Out-Null
} catch {
    Fail "API chua chay o $ApiUrl. Chay scripts\start.ps1 truoc."
}

# the workspace: role, permissions, MCP config. Rewritten every start so changes in the repo's
# agent\ folder apply. Outside the repo, so the developer CLAUDE.md is not loaded.
# The role goes in through --append-system-prompt-file: Claude Code does NOT pick up a CLAUDE.md
# in this folder (checked 2026-11-28, v2.1.332), so it is copied as role.md instead.
New-Item -ItemType Directory -Force (Join-Path $Work ".claude") | Out-Null
$role = Join-Path $Work "role.md"
Copy-Item (Join-Path $Root "agent\CLAUDE.md") $role -Force
Remove-Item (Join-Path $Work "CLAUDE.md") -ErrorAction SilentlyContinue  # from older versions
Copy-Item (Join-Path $Root "agent\settings.json") (Join-Path $Work ".claude\settings.json") -Force
$mcp = @{
    mcpServers = @{
        easyvideo = @{
            type    = "stdio"
            command = "uv"
            args    = @("run", "--directory", $Backend, "python", "-m", "app.agent.mcp_server")
            env     = @{ EASYVIDEO_API_URL = $ApiUrl }
        }
    }
} | ConvertTo-Json -Depth 6
$mcpPath = Join-Path $Work "mcp.json"
[System.IO.File]::WriteAllText($mcpPath, $mcp)  # UTF-8 without BOM

$env:ENABLE_CLAUDEAI_MCP_SERVERS = "false"  # no claude.ai connectors (Gmail, Drive...) here
$cli = @(
    "--tools=WebSearch,WebFetch",  # no built-in tools except read-only web lookups
    "--strict-mcp-config", "--mcp-config", $mcpPath,
    "--allowedTools", "mcp__easyvideo,WebSearch,WebFetch",
    "--append-system-prompt-file", $role
)
Push-Location $Work
try {
    if ($Prompt) {
        claude @cli -p $Prompt
    } else {
        Write-Host "Tro ly easy-video. Mo editor (http://localhost:3000) ben canh de xem ket qua. Thoat: /exit" -ForegroundColor Cyan
        claude @cli
    }
} finally {
    Pop-Location
}
