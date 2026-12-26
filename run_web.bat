@echo off
setlocal
cd /d "%~dp0"

REM ===================================================================
REM  ValoTalk new UI (local Web / PyWebView) launcher.
REM  Auto-select .venv Python like run.bat. Run from the repo folder.
REM ===================================================================

set "PY="
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if not defined PY if exist "D:\python\python.exe" set "PY=D:\python\python.exe"
if not defined PY if exist "C:\Python313\python.exe" set "PY=C:\Python313\python.exe"
if not defined PY if exist "C:\Python312\python.exe" set "PY=C:\Python312\python.exe"
if not defined PY if exist "C:\Python311\python.exe" set "PY=C:\Python311\python.exe"

if not defined PY (
    echo.
    echo [ERROR] Python 3.10+ not found.
    echo Install it from https://www.python.org/downloads/ and tick "Add to PATH".
    echo.
    pause
    exit /b 1
)

set "PYTHONIOENCODING=utf-8"

echo Starting ValoTalk (Web UI) with %PY% ...
echo.

"%PY%" -X utf8 -m valotalk.web_app
set "RC=%ERRORLEVEL%"

if not "%RC%"=="0" (
    echo.
    echo [ERROR] ValoTalk Web UI exited with code %RC%
    echo.
    pause
)
