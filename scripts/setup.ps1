# Install the workspace into a local virtual environment and locked Node workspaces.
[CmdletBinding()]
param(
    [switch]$SkipPython,
    [switch]$SkipNode,
    [switch]$SkipDbInit,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot

function Invoke-Checked([string]$Executable, [string[]]$Arguments) {
    # Windows PowerShell surfaces redirected native stderr as error records.
    # Installers can write notices there even on success.
    $previous = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        & $Executable @Arguments
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    if ($exitCode -ne 0) { throw "$Executable exited with code $exitCode." }
}

Push-Location $repoRoot
$previousPythonPath = $env:PYTHONPATH
try {
    if (-not (Test-Path -LiteralPath ".env")) {
        Copy-Item -LiteralPath ".env.example" -Destination ".env"
        Write-Host "Created .env from the credential-free template."
    }

    $python = (Get-Command python -CommandType Application | Select-Object -First 1).Source
    $localPython = Join-Path $repoRoot ".venv/Scripts/python.exe"
    if (-not $SkipPython) {
        if (-not (Test-Path -LiteralPath $localPython -PathType Leaf)) {
            Invoke-Checked $python @("-m", "venv", ".venv")
        }
        Invoke-Checked $localPython @(
            "-m", "pip", "install", "-e", "./shared/python[dev]",
            "-e", "./modules/knowledge-brain[dev]", "-e", "./modules/meeting-intelligence[dev]"
        )
    }
    if (Test-Path -LiteralPath $localPython -PathType Leaf) { $python = $localPython }

    if (-not $SkipNode) {
        foreach ($workspace in @("shared/typescript", "modules/inbox-agent", "dashboard")) {
            Push-Location $workspace
            try { Invoke-Checked "npm.cmd" @("ci") } finally { Pop-Location }
        }
        foreach ($workspace in @("shared/typescript", "modules/inbox-agent")) {
            Push-Location $workspace
            try { Invoke-Checked "npm.cmd" @("run", "build") } finally { Pop-Location }
        }
    }

    if (-not $SkipDbInit) {
        $paths = @("shared/python/src", "modules/knowledge-brain/src", "modules/meeting-intelligence/src") |
            ForEach-Object { Join-Path $repoRoot $_ }
        if ($previousPythonPath) { $paths += $previousPythonPath }
        $env:PYTHONPATH = $paths -join [IO.Path]::PathSeparator
        Invoke-Checked $python @("-c", "from ai_assistant_shared.db import init_all_databases; init_all_databases()")
    }

    Write-Host "Setup complete. Start the workspace with .\scripts\start.ps1."
} finally {
    $env:PYTHONPATH = $previousPythonPath
    Pop-Location
}
