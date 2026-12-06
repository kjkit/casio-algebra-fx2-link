@echo off
setlocal
pushd "%~dp0"

set "UV_PROJECT_ENVIRONMENT=%LOCALAPPDATA%\afx20-venv"
set "AFX20_EXE=%UV_PROJECT_ENVIRONMENT%\Scripts\afx20.exe"
set "AFX20_PY=%UV_PROJECT_ENVIRONMENT%\Scripts\python.exe"

set "NEED_SYNC=0"
if not exist "%AFX20_EXE%" set "NEED_SYNC=1"
if exist "%AFX20_PY%" (
    "%AFX20_PY%" -c "import PyQt6" 2>nul
    if errorlevel 1 set "NEED_SYNC=1"
)

if "%NEED_SYNC%"=="1" (
    echo Synchronizacja lokalnego srodowiska Python w %UV_PROJECT_ENVIRONMENT%...
    uv sync --extra all
    if errorlevel 1 (
        echo BLAD: Nie udalo sie przygotowac srodowiska uv.
        pause
        popd
        exit /b 1
    )
)

"%AFX20_EXE%" gui
if errorlevel 1 pause

popd
endlocal
