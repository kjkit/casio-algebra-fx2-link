# Build standalone Windows executables (CLI + GUI) using PyInstaller via uv
$ErrorActionPreference = "Stop"

if (-not $env:UV_PROJECT_ENVIRONMENT) {
    $env:UV_PROJECT_ENVIRONMENT = "$env:LOCALAPPDATA\afx20-venv"
}

Write-Host "Syncing dependencies (all + build)..." -ForegroundColor Cyan
uv sync --extra all --extra build

Write-Host "Building afx20-gui.exe (windowed)..." -ForegroundColor Cyan
uv run --no-sync pyinstaller --noconfirm --onefile --windowed --icon src/afx20/gui/assets/afx20.ico --name afx20-gui src/afx20/gui/app.py

Write-Host "Building afx20.exe (CLI console)..." -ForegroundColor Cyan
uv run --no-sync pyinstaller --noconfirm --onefile --console --icon src/afx20/gui/assets/afx20.ico --name afx20 src/afx20/__main__.py

Write-Host "Done! Executables are located in .\dist\" -ForegroundColor Green
