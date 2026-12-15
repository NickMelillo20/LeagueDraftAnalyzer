@echo off
rem ============================================================================
rem  League Draft Analyzer - recalculate everything from the matches you have
rem  Double-click after a crawl. It rebuilds the statistics, retrains the win
rem  model and prints how good the model really is. The running app picks up
rem  the new numbers by itself: no restart needed, just refresh the page.
rem ============================================================================
setlocal
cd /d "%~dp0"
title League Draft Analyzer - updating data

echo.
echo === Updating statistics and model ===
echo.

where uv >nul 2>&1
if errorlevel 1 goto :no_uv
docker info >nul 2>&1
if errorlevel 1 goto :no_docker
docker compose up -d --wait
if errorlevel 1 goto :failed

cd engine

echo [1/4] Rebuilding champion, matchup and synergy statistics...
uv run python -m engine.stats rebuild
if errorlevel 1 goto :failed

echo.
echo [2/4] Data quality report...
uv run python -m engine.stats report
if errorlevel 1 goto :failed

echo.
echo [3/4] Training the win-probability model (this can take a few minutes)...
uv run python -m engine.predict train
if errorlevel 1 goto :failed

echo.
echo [4/4] Model report...
uv run python -m engine.predict report
if errorlevel 1 goto :failed

echo.
echo Done. Refresh the app page (Ctrl+Shift+R) to use the new data.
pause
exit /b 0

:no_uv
echo uv is not installed or not on PATH. Run start.cmd once first.
goto :failed
:no_docker
echo Docker is not running. Run start.cmd first, then try again.
:failed
echo.
echo Something went wrong. Scroll up to see the message above.
pause
exit /b 1
