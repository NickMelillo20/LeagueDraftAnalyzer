@echo off
rem ============================================================================
rem  League Draft Analyzer - keep downloading matches
rem  You already have far more players than matches can keep up with: the Riot
rem  development key allows ~50 requests a minute, and every match costs one.
rem  This loops forever: queue match ids for 500 players, download up to 10000
rem  matches, repeat. Safe to close any time (progress is saved); run it again
rem  to continue. Afterwards double-click update-data.cmd.
rem ============================================================================
setlocal
cd /d "%~dp0"
title League Draft Analyzer - downloading matches (close window to stop)

where uv >nul 2>&1
if errorlevel 1 goto :no_uv
docker info >nul 2>&1
if errorlevel 1 goto :no_docker
docker compose up -d --wait
if errorlevel 1 goto :failed
cd engine

:loop
echo.
echo === %date% %time%  Queueing match ids for 500 more players ===
uv run python -m engine.ingest.crawl matches --max-players 500 --per-player 100
if errorlevel 1 goto :failed
echo.
echo === Downloading up to 10000 matches ===
uv run python -m engine.ingest.crawl fetch --max-matches 10000
if errorlevel 1 goto :failed
uv run python -m engine.ingest.crawl status
goto :loop

:no_uv
echo uv is not installed or not on PATH. See README.
goto :end
:no_docker
echo Docker Desktop is not running. Start it and try again.
goto :end
:failed
echo.
echo Stopped. If it says the API key is invalid, it expired: make a new one at
echo developer.riotgames.com and put it in .env, then run this again.
:end
pause
