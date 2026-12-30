# Windows setup. Run once:  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

$python = $null
foreach ($candidate in @("py", "python")) {
    if (Get-Command $candidate -ErrorAction SilentlyContinue) {
        & $candidate -c "import sys; sys.exit(sys.version_info < (3, 12))"
        if ($LASTEXITCODE -eq 0) { $python = $candidate; break }
    }
}
if (-not $python) { throw "Install Python 3.12 or newer from python.org, then run this again." }

if (-not (Test-Path .venv)) { & $python -m venv .venv }
& .venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw "Installing the packages failed. See the message above." }
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
Write-Host "Ready. Set up PostgreSQL as README.md describes, then start the app with:  powershell -ExecutionPolicy Bypass -File scripts\start.ps1"
