@echo off
cd /d "%~dp0"

REM GUI (Client HUD) and Backend run unified on the same local server (server.py on port 8888).
if "%FREJA_PORT%"=="" set FREJA_PORT=8888
if "%FREJA_URL%"=="" set FREJA_URL=http://localhost:%FREJA_PORT%
set FREJA_ALLOW_LOCALHOST_BYPASS=true

if exist "%~dp0venv\Scripts\python.exe" (
    set "PYTHON_EXE=%~dp0venv\Scripts\python.exe"
) else (
    set "PYTHON_EXE=python"
)

REM Start the unified local server unless Freja already answers on the port. An HTTP probe
REM is used instead of netstat: a stale/foreign listener on the port must not stop startup.
curl.exe -s -o nul -m 3 "http://localhost:%FREJA_PORT%/api/system/llm-status" >nul 2>&1
if errorlevel 1 (
    echo [F.R.E.J.A.] Starting unified local server on port %FREJA_PORT%...
    start "F.R.E.J.A. Server" /min "%PYTHON_EXE%" "%~dp0server.py"
    timeout /t 2 /nobreak >nul
)

start "" "%FREJA_URL%"
