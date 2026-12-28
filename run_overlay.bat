@echo off
title Deadlock WPA Overlay
cd /d "%~dp0"

echo ========================================================
echo   Deadlock WPA Overlay
echo ========================================================
echo  * Default mode: live match advice from deadlock-api.com
echo  * Hover the HUD or open Overlay Settings from the tray
echo    to connect your Steam account ID and choose a view.
echo.
echo  Controls:
echo    F6  Cycle hero preview
echo    F7  Toggle "only while Deadlock is running"
echo    F8  Toggle horizontal / vertical layout
echo    F9  Toggle lock (click-through) / move mode
echo    F10 Hide / show the overlay
echo    Tray icon: right-click for the same actions and Exit
echo ========================================================
echo.

if exist ".venv\Scripts\python.exe" goto local
where uv >nul 2>&1
if not errorlevel 1 goto uv
python main.py %*
exit /b %errorlevel%

:local
".venv\Scripts\python.exe" main.py %*
exit /b %errorlevel%

:uv
uv run python main.py %*
exit /b %errorlevel%
