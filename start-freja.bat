@echo off
cd /d "%~dp0"

REM GUI (Client HUD) and Backend run unified on the same server (server.py on port 8888).
REM Opening the server URL directly launches the full Client HUD without a separate proxy process.
if "%FREJA_URL%"=="" set FREJA_URL=http://192.168.107.15:8888

start "" "%FREJA_URL%"


