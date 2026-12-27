@echo off
chcp 65001 >nul
cd /d "%~dp0"

REM ===================================================================
REM  Fallback: remove the downloaded-file zone mark (MOTW / Zone.Identifier)
REM  from every file in this folder. Normally the app unlocks itself on
REM  startup; run this manually if it still reports a blocked assembly.
REM ===================================================================

echo Unblocking files downloaded from the internet (MOTW)...
powershell -NoProfile -Command "Get-ChildItem -Path '%~dp0' -Recurse -File | Unblock-File"
echo.
echo Done. You can now start ValoTalk.exe.
pause
