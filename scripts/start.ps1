# Start the three APIs and the dashboard using installed dependencies.
[CmdletBinding()]
param(
    [switch]$NoDashboard,
    [switch]$NoBrowser,
    [switch]$PassThru,
    [string]$LogDirectory
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot

function Get-Python([string]$ModuleDir) {
    foreach ($base in @($ModuleDir, $repoRoot)) {
        $candidate = Join-Path $base ".venv\Scripts\python.exe"
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
    }
    return (Get-Command python -CommandType Application | Select-Object -First 1).Source
}

$kb = Join-Path $repoRoot "modules\knowledge-brain"
$mi = Join-Path $repoRoot "modules\meeting-intelligence"
$ia = Join-Path $repoRoot "modules\inbox-agent"
$dashboard = Join-Path $repoRoot "dashboard"
$node = (Get-Command node -CommandType Application | Select-Object -First 1).Source
$tsx = Join-Path $ia "node_modules\tsx\dist\cli.mjs"
$vite = Join-Path $dashboard "node_modules\vite\bin\vite.js"

foreach ($dependency in @($tsx, (Join-Path $repoRoot "shared\typescript\dist\config.js"))) {
    if (-not (Test-Path -LiteralPath $dependency -PathType Leaf)) {
        throw "Dependency missing at $dependency. Run scripts\setup.ps1."
    }
}
if (-not $NoDashboard -and -not (Test-Path -LiteralPath $vite -PathType Leaf)) {
    throw "Dashboard dependencies are missing. Run scripts\setup.ps1."
}

function Resolve-Port([string]$Name, [int]$Default) {
    $value = [Environment]::GetEnvironmentVariable($Name)
    if (-not $value) { return $Default }
    $port = 0
    if (-not [int]::TryParse($value, [ref]$port) -or $port -lt 1 -or $port -gt 65535) {
        throw "$Name must be a valid TCP port."
    }
    return $port
}

function Start-LocalProcess([string]$Name, [string]$Executable, [string[]]$Arguments, [string]$Cwd) {
    $options = @{
        FilePath = $Executable
        ArgumentList = $Arguments
        WorkingDirectory = $Cwd
        WindowStyle = "Hidden"
        PassThru = $true
    }
    if ($LogDirectory) {
        $options.RedirectStandardOutput = Join-Path $LogDirectory "$Name.stdout.log"
        $options.RedirectStandardError = Join-Path $LogDirectory "$Name.stderr.log"
    }
    Start-Process @options
}

if ($LogDirectory) {
    $LogDirectory = [IO.Path]::GetFullPath($LogDirectory)
    New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null
}
$kbPort = Resolve-Port "KNOWLEDGE_BRAIN_PORT" 8001
$iaPort = Resolve-Port "INBOX_AGENT_PORT" 8002
$miPort = Resolve-Port "MEETING_INTELLIGENCE_PORT" 8003
$dashboardPort = Resolve-Port "DASHBOARD_PORT" 5173
$previousPythonPath = $env:PYTHONPATH
$previousKbUrl = $env:KNOWLEDGE_BRAIN_URL
$previousInboxDb = $env:INBOX_AGENT_DB_PATH
if (-not $previousInboxDb) { $env:INBOX_AGENT_DB_PATH = Join-Path $repoRoot "data/inbox_agent.db" }
if (-not $previousKbUrl) { $env:KNOWLEDGE_BRAIN_URL = "http://127.0.0.1:$kbPort" }
$paths = @((Join-Path $repoRoot "shared\python\src"), (Join-Path $kb "src"), (Join-Path $mi "src"))
if ($previousPythonPath) { $paths += $previousPythonPath }
$env:PYTHONPATH = $paths -join [IO.Path]::PathSeparator
$processes = @()
try {
    $kbArgs = @("-m", "uvicorn", "main:app", "--app-dir", ('"{0}"' -f (Join-Path $kb "src")), "--host", "127.0.0.1", "--port", "$kbPort")
    $miArgs = @("-m", "uvicorn", "main:app", "--app-dir", ('"{0}"' -f (Join-Path $mi "src")), "--host", "127.0.0.1", "--port", "$miPort")
    $processes += Start-LocalProcess "knowledge-brain" (Get-Python $kb) $kbArgs $repoRoot
    $processes += Start-LocalProcess "inbox-agent" $node @("--import", "tsx", "src/main.ts") $ia
    $processes += Start-LocalProcess "meeting-intelligence" (Get-Python $mi) $miArgs $repoRoot
    if (-not $NoDashboard) {
        $viteArgs = @(('"{0}"' -f $vite), "--host", "127.0.0.1", "--port", "$dashboardPort", "--strictPort")
        $processes += Start-LocalProcess "dashboard" $node $viteArgs $dashboard
    }
} catch {
    $processes | Where-Object { -not $_.HasExited } | Stop-Process
    throw
} finally {
    $env:PYTHONPATH = $previousPythonPath
    $env:KNOWLEDGE_BRAIN_URL = $previousKbUrl
    $env:INBOX_AGENT_DB_PATH = $previousInboxDb
}

Write-Host ("Started service processes " + ($processes.Id -join ", "))
Write-Host "API health endpoints http://127.0.0.1:$kbPort/health, http://127.0.0.1:$iaPort/health, http://127.0.0.1:$miPort/health"
if (-not $NoDashboard -and -not $NoBrowser) { Start-Process "http://127.0.0.1:$dashboardPort" }
if ($PassThru) { $processes }
