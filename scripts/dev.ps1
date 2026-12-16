$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $Root "backend"
$FrontendDir = Join-Path $Root "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
  Write-Host "Backend virtualenv not found. Run setup from README.md first." -ForegroundColor Red
  exit 1
}

Write-Host "Starting DemoCut Backend (http://127.0.0.1:8000) and Frontend (http://localhost:5173)..." -ForegroundColor Cyan

$backendJob = Start-Process -FilePath $VenvPython -ArgumentList "-m", "uvicorn", "app.main:app", "--reload", "--port", "8000" -WorkingDirectory $BackendDir -PassThru
try {
  Push-Location $FrontendDir
  npm run dev
} finally {
  Pop-Location
  if ($backendJob -and -not $backendJob.HasExited) {
    Stop-Process -Id $backendJob.Id -Force -ErrorAction SilentlyContinue
  }
}
