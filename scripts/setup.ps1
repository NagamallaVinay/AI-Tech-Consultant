<# 
.SYNOPSIS
    Setup script for AI Business Assistant - installs dependencies and initializes databases.

.DESCRIPTION
    This script sets up the complete development environment for the AI Business Assistant prototype.
    It installs Python dependencies (via uv), Node.js dependencies (via npm), and initializes SQLite databases.

.NOTES
    Run from the repository root: .\scripts\setup.ps1
#>

param(
    [switch]$SkipPython,
    [switch]$SkipNode,
    [switch]$SkipDbInit,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot

Write-Host "===========================================" -ForegroundColor Cyan
Write-Host "AI Business Assistant - Setup" -ForegroundColor Cyan
Write-Host "===========================================" -ForegroundColor Cyan
Write-Host ""

# Check prerequisites
Write-Host "Checking prerequisites..." -ForegroundColor Yellow

$pythonVersion = python --version 2>$null
if (-not $pythonVersion) {
    Write-Error "Python not found. Please install Python 3.11+"
    exit 1
}
Write-Host "  Python: $pythonVersion" -ForegroundColor Green

$nodeVersion = node --version 2>$null
if (-not $nodeVersion) {
    Write-Error "Node.js not found. Please install Node.js 20+"
    exit 1
}
Write-Host "  Node.js: $nodeVersion" -ForegroundColor Green

$npmVersion = npm --version 2>$null
Write-Host "  npm: $npmVersion" -ForegroundColor Green

# Check for uv
$uvAvailable = $false
try {
    $uvVersion = uv --version 2>$null
    if ($uvVersion) {
        Write-Host "  uv: $uvVersion" -ForegroundColor Green
        $uvAvailable = $true
    }
} catch {
    Write-Warning "uv not found. Will use pip instead."
}

# Check for sqlite-vec
Write-Host ""
Write-Host "Checking sqlite-vec availability..." -ForegroundColor Yellow
try {
    python -c "import sqlite3; conn = sqlite3.connect(':memory:'); conn.enable_load_extension(True); conn.load_extension('sqlite_vec'); print('sqlite-vec available')" 2>$null
    Write-Host "  sqlite-vec: Available" -ForegroundColor Green
    $sqliteVecAvailable = $true
} catch {
    Write-Warning "  sqlite-vec not available. Will use NumPy fallback for vector search."
    $sqliteVecAvailable = $false
}

# Create .env if not exists
$envPath = Join-Path $repoRoot ".env"
$envExamplePath = Join-Path $repoRoot ".env.example"
if (-not (Test-Path $envPath)) {
    Write-Host ""
    Write-Host "Creating .env from template..." -ForegroundColor Yellow
    Copy-Item $envExamplePath $envPath
    Write-Host "  Created .env - Please edit with your API keys" -ForegroundColor Green
} else {
    Write-Host "  .env already exists" -ForegroundColor Gray
}

# Python dependencies
if (-not $SkipPython) {
    Write-Host ""
    Write-Host "Installing Python dependencies..." -ForegroundColor Yellow

    $modules = @(
        "modules/knowledge-brain",
        "modules/meeting-intelligence",
        "dashboard"  # dashboard uses Python for backend? No, dashboard is React/TypeScript
    )

    foreach ($module in $modules) {
        $modulePath = Join-Path $repoRoot $module
        if (Test-Path (Join-Path $modulePath "pyproject.toml")) {
            Write-Host "  Installing $module..." -ForegroundColor Cyan
            if ($uvAvailable) {
                Push-Location $modulePath
                uv sync --dev
                Pop-Location
            } else {
                Push-Location $modulePath
                pip install -e ".[dev]"
                Pop-Location
            }
        }
    }

    # Shared Python package
    $sharedPath = Join-Path $repoRoot "shared/python"
    if (Test-Path (Join-Path $sharedPath "pyproject.toml")) {
        Write-Host "  Installing shared/python..." -ForegroundColor Cyan
        if ($uvAvailable) {
            Push-Location $sharedPath
            uv sync --dev
            Pop-Location
        } else {
            Push-Location $sharedPath
            pip install -e ".[dev]"
            Pop-Location
        }
    } else {
        # Install shared dependencies directly
        Write-Host "  Installing shared dependencies..." -ForegroundColor Cyan
        if ($uvAvailable) {
            uv pip install fastapi uvicorn pydantic pydantic-settings httpx sentence-transformers numpy trafilatura selectolax python-multipart PyMuPDF python-docx mcp loguru
        } else {
            pip install fastapi uvicorn pydantic pydantic-settings httpx sentence-transformers numpy trafilatura selectolax python-multipart PyMuPDF python-docx mcp loguru
        }
    }
}

# Node.js dependencies
if (-not $SkipNode) {
    Write-Host ""
    Write-Host "Installing Node.js dependencies..." -ForegroundColor Yellow

    $nodeModules = @(
        "modules/inbox-agent",
        "shared/typescript",
        "dashboard"
    )

    foreach ($module in $nodeModules) {
        $modulePath = Join-Path $repoRoot $module
        if (Test-Path (Join-Path $modulePath "package.json")) {
            Write-Host "  Installing $module..." -ForegroundColor Cyan
            Push-Location $modulePath
            npm install
            Pop-Location
        }
    }
}

$setupPython = "python"
foreach ($candidate in @(".venv/Scripts/python.exe", "modules/knowledge-brain/.venv/Scripts/python.exe")) {
    $localPython = Join-Path $repoRoot $candidate
    if (Test-Path -LiteralPath $localPython -PathType Leaf) {
        $setupPython = $localPython
        break
    }
}

# Initialize databases
if (-not $SkipDbInit) {
    Write-Host ""
    Write-Host "Initializing databases..." -ForegroundColor Yellow

    try {
        & $setupPython -c "
import os
import sys
os.chdir(r'$repoRoot')
sys.path.insert(0, r'$repoRoot/shared/python/src')
from ai_assistant_shared.db import init_all_databases
init_all_databases()
print('Databases initialized successfully')
"
        if ($LASTEXITCODE -ne 0) { throw "Python database initialization exited with code $LASTEXITCODE." }
        Write-Host "  Databases initialized" -ForegroundColor Green
    } catch {
        Write-Error "Database initialization failed: $_"
        exit 1
    }
}

# Build TypeScript
Write-Host ""
Write-Host "Building TypeScript..." -ForegroundColor Yellow
Push-Location (Join-Path $repoRoot "shared/typescript")
try { npm run build } catch { Write-Warning "shared/typescript build failed (may not have build script)" }
Pop-Location

Push-Location (Join-Path $repoRoot "modules/inbox-agent")
try { npm run build } catch { Write-Warning "inbox-agent build failed" }
Pop-Location

# Verify installation
Write-Host ""
Write-Host "Verifying installation..." -ForegroundColor Yellow

$errors = 0

# Check Python imports
try {
    & $setupPython -c "
import fastapi, uvicorn, pydantic, pydantic_settings, httpx, sentence_transformers, numpy, trafilatura, selectolax, mcp
print('  All Python imports OK')
"
    if ($LASTEXITCODE -ne 0) { throw "Python import check exited with code $LASTEXITCODE." }
} catch {
    Write-Error "  Python import check failed"
    $errors++
}

# Check Node modules
$nodeModuleDirs = @(
    "modules/inbox-agent/node_modules",
    "shared/typescript/node_modules",
    "dashboard/node_modules"
)
foreach ($dir in $nodeModuleDirs) {
    if (-not (Test-Path (Join-Path $repoRoot $dir))) {
        Write-Warning "  Missing: $dir"
    }
}

# Check databases
$dbFiles = @(
    "data/knowledge_brain.db",
    "data/inbox_agent.db",
    "data/meeting_intelligence.db"
)
foreach ($db in $dbFiles) {
    if (Test-Path (Join-Path $repoRoot $db)) {
        Write-Host "  Database exists: $db" -ForegroundColor Green
    } else {
        Write-Warning "  Missing database: $db"
    }
}

Write-Host ""
Write-Host "===========================================" -ForegroundColor Cyan
if ($errors -eq 0) {
    Write-Host "Setup completed successfully!" -ForegroundColor Green
    Write-Host ""
    Write-Host "Next steps:" -ForegroundColor Yellow
    Write-Host "  1. Edit .env with your API keys (NVIDIA, OpenAI, etc.)"
    Write-Host "  2. Run .\scripts\start.ps1 to start all services"
    Write-Host "  3. Open http://localhost:5173 for the dashboard"
} else {
    Write-Host "Setup completed with $errors error(s)" -ForegroundColor Red
}
Write-Host "===========================================" -ForegroundColor Cyan