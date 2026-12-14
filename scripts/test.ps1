# Run offline regression suites and TypeScript checks with installed dependencies.
[CmdletBinding()]
param(
    [switch]$PythonOnly,
    [switch]$NodeOnly,
    [switch]$Coverage
)

$ErrorActionPreference = "Stop"
if ($PythonOnly -and $NodeOnly) { throw "Choose one test scope." }
$repoRoot = Split-Path -Parent $PSScriptRoot

function Invoke-Checked([string]$Executable, [string[]]$Arguments) {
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
$oldPath = $env:PYTHONPATH
$oldHf = $env:HF_HUB_OFFLINE
$oldTransformers = $env:TRANSFORMERS_OFFLINE
$oldNoBytecode = $env:PYTHONDONTWRITEBYTECODE
try {
    if (-not $NodeOnly) {
        $paths = @("shared/python/src", "modules/knowledge-brain/src", "modules/meeting-intelligence/src") |
            ForEach-Object { Join-Path $repoRoot $_ }
        if ($oldPath) { $paths += $oldPath }
        $env:PYTHONPATH = $paths -join [IO.Path]::PathSeparator
        $env:HF_HUB_OFFLINE = "1"
        $env:TRANSFORMERS_OFFLINE = "1"
        $env:PYTHONDONTWRITEBYTECODE = "1"
        $python = "python"
        foreach ($candidate in @(".venv/Scripts/python.exe", "modules/knowledge-brain/.venv/Scripts/python.exe")) {
            if (Test-Path -LiteralPath $candidate -PathType Leaf) {
                $python = Join-Path $repoRoot $candidate
                break
            }
        }
        $testArgs = @("-m", "pytest", "--rootdir", $repoRoot, "-p", "no:cacheprovider", "modules/knowledge-brain/tests", "shared/python/tests")
        if (Test-Path -LiteralPath "modules/meeting-intelligence/tests" -PathType Container) {
            $meetingTests = Get-ChildItem -LiteralPath "modules/meeting-intelligence/tests" -Filter "test_*.py" -Recurse -File
            if ($meetingTests) { $testArgs += "modules/meeting-intelligence/tests" }
        }
        if ($VerbosePreference -eq "Continue") { $testArgs += "-v" } else { $testArgs += "-q" }
        if ($Coverage) { $testArgs += "--cov", "--cov-report=term-missing" }
        Invoke-Checked $python $testArgs
    }

    if (-not $PythonOnly) {
        foreach ($module in @("modules/inbox-agent", "shared/typescript", "dashboard")) {
            Push-Location (Join-Path $repoRoot $module)
            try {
                $vitestArgs = @("test", "--", "--passWithNoTests")
                if ($Coverage) { $vitestArgs += "--coverage" }
                Invoke-Checked "npm.cmd" $vitestArgs
                Invoke-Checked ".\node_modules\.bin\tsc.cmd" @("--noEmit", "--incremental", "false")
            } finally {
                Pop-Location
            }
        }
    }
} finally {
    $env:PYTHONPATH = $oldPath
    $env:HF_HUB_OFFLINE = $oldHf
    $env:TRANSFORMERS_OFFLINE = $oldTransformers
    $env:PYTHONDONTWRITEBYTECODE = $oldNoBytecode
    Pop-Location
}
