$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RootDir "backend"
$FrontendDir = Join-Path $RootDir "frontend"
$VenvPy = Join-Path $BackendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPy)) {
    $VenvPy = Join-Path $BackendDir ".venv\bin\python"
}
if (-not (Test-Path $VenvPy)) {
    Write-Error "Backend virtualenv not found. Run setup from README.md first."
    exit 1
}

Write-Host "==> Backend tests (pytest -v)"
Push-Location $BackendDir
try {
    & $VenvPy -m pytest -v
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

Write-Host "==> Frontend unit tests (vitest run)"
Push-Location $FrontendDir
try {
    npm test
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "==> Frontend build (tsc -b && vite build)"
    npm run build
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

Write-Host "All verification checks passed."
