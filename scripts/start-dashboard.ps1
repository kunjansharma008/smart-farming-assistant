$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Project virtual environment is missing.' }
if (-not (Test-Path -LiteralPath (Join-Path $root 'frontend\dist\index.html'))) {
    throw 'Dashboard build is missing. Run npm.cmd run build in the frontend directory.'
}
Push-Location (Join-Path $root 'backend')
try {
    Write-Output 'Open http://127.0.0.1:8000 and select Briefings.'
    & $python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
} finally {
    Pop-Location
}
