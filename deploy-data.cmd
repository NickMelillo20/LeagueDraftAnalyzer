@echo off
rem ============================================================================
rem  League Draft Analyzer - copy your local database to the online one
rem  Run this after update-data.cmd whenever you want the website to show newer
rem  data. It REPLACES the online database with a copy of your local one.
rem  The connection string is typed here, used once and not saved anywhere.
rem ============================================================================
setlocal
cd /d "%~dp0"
title League Draft Analyzer - uploading data

docker info >nul 2>&1
if errorlevel 1 goto :no_docker
docker compose up -d --wait
if errorlevel 1 goto :failed

echo.
echo Paste your Neon connection string (starts with postgresql://) and press Enter.
echo It stays on this computer and is not saved.
set /p NEON_URL=Connection string: 
if "%NEON_URL%"=="" goto :failed
rem Use the direct host: the pooled one keeps session settings that break a restore.
set "NEON_URL=%NEON_URL:-pooler=%"

echo.
echo Copying the local database online. This can take a minute...
docker compose exec -T db pg_dump -U lda -d lda --clean --if-exists --no-owner --no-acl | docker run --rm -i postgres:17 psql "%NEON_URL%" -v ON_ERROR_STOP=1 -q
if errorlevel 1 goto :failed

set NEON_URL=
echo.
echo Done. The website now shows your latest data after a refresh.
goto :end

:no_docker
echo Docker Desktop is not running. Start it and try again.
goto :end
:failed
set NEON_URL=
echo.
echo Something went wrong. Check the connection string and your internet, then run this again.
:end
pause
