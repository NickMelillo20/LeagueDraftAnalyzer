@echo off
rem ============================================================================
rem  League Draft Analyzer - one-click start
rem  Double-click this file (or run it from a terminal) after a reboot.
rem  Safe to run twice: healthy services are kept, broken leftovers are restarted.
rem  Plain batch on purpose: no PowerShell or execution-policy changes needed.
rem ============================================================================
setlocal
cd /d "%~dp0"
title League Draft Analyzer - starting

echo.
echo === League Draft Analyzer ===
echo.

rem --- [1/8] Prerequisites and .env -------------------------------------------
echo [1/8] Checking prerequisites...
where docker >nul 2>&1
if errorlevel 1 goto :no_docker
where uv >nul 2>&1
if errorlevel 1 goto :no_uv
where npm >nul 2>&1
if errorlevel 1 goto :no_npm
if exist ".env" goto :env_ready
copy ".env.example" ".env" >nul
echo   Created .env from .env.example. Add your Riot API key there when you need it.
:env_ready

rem --- [2/8] Docker Desktop ---------------------------------------------------
echo [2/8] Checking Docker...
docker info >nul 2>&1
if not errorlevel 1 goto :docker_ready
echo   Docker is not running. Starting Docker Desktop...
if exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
if not exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" echo   Could not find Docker Desktop. Please start it manually.
set /a DOCKER_WAIT=0
:wait_docker
rem ping is used as a sleep: unlike "timeout" it also works when input is redirected.
ping -n 4 127.0.0.1 >nul
docker info >nul 2>&1
if not errorlevel 1 goto :docker_ready
set /a DOCKER_WAIT+=3
if %DOCKER_WAIT% GEQ 120 goto :docker_timeout
goto :wait_docker
:docker_ready

rem --- [3/8] Database ---------------------------------------------------------
echo [3/8] Starting PostgreSQL...
docker compose up -d --wait
if errorlevel 1 goto :db_failed

rem --- [4/8] Dependencies -----------------------------------------------------
echo [4/8] Checking dependencies...
rem Engine: "uv run" installs/updates the Python environment automatically.
if not exist "engine\.venv" echo   First run: uv will install the engine dependencies, this can take a minute.
rem Web: reinstall when node_modules is missing or package-lock.json changed
rem since the last successful install (a copy is kept in node_modules).
if not exist "web\node_modules\.bin\next.cmd" goto :npm_install
if not exist "web\node_modules\.lda-lockfile" goto :npm_install
fc /b "web\package-lock.json" "web\node_modules\.lda-lockfile" >nul 2>&1
if errorlevel 1 goto :npm_install
goto :npm_done
:npm_install
echo   Installing web dependencies...
pushd web
call npm ci
if errorlevel 1 goto :npm_failed
copy /y "package-lock.json" "node_modules\.lda-lockfile" >nul
popd
:npm_done

rem --- [5/8] Database migrations ----------------------------------------------
echo [5/8] Applying database migrations...
pushd engine
uv run alembic upgrade head
if errorlevel 1 goto :migrate_failed
popd

rem --- [6/8] Champion data (idempotent, one quick request) --------------------
echo [6/8] Refreshing champion data from Data Dragon...
pushd engine
uv run python -m engine.ingest.ddragon
if errorlevel 1 echo   WARNING: champion sync failed - are you offline? Continuing with existing data.
popd

rem --- [7/8] Engine and web, each in its own window ---------------------------
echo [7/8] Starting services...
call :port_owner 8000
if not defined OWNER_PID goto :start_engine
call :is_ours
if not defined IS_OURS goto :engine_port_taken
curl.exe -s -f -o NUL --max-time 10 http://localhost:8000/health >nul 2>&1
if not errorlevel 1 goto :engine_running
echo   Engine on port 8000 is not responding (leftover from an earlier run). Restarting it...
taskkill /T /F /PID %OWNER_PID% >nul 2>&1
ping -n 3 127.0.0.1 >nul
goto :start_engine
:engine_running
echo   Engine already running on port 8000.
goto :engine_done
:start_engine
start "LDA Engine" /D "%~dp0engine" cmd /k uv run uvicorn engine.api.main:app --reload --port 8000
echo   Engine starting in the "LDA Engine" window.
:engine_done

call :port_owner 3000
if not defined OWNER_PID goto :start_web
call :is_ours
if not defined IS_OURS goto :web_port_taken
curl.exe -s -f -o NUL --max-time 30 http://localhost:3000 >nul 2>&1
if not errorlevel 1 goto :web_running
echo   Web app on port 3000 is returning errors (leftover from an earlier run). Restarting it...
taskkill /T /F /PID %OWNER_PID% >nul 2>&1
ping -n 3 127.0.0.1 >nul
goto :start_web
:web_running
echo   Web app already running on port 3000.
goto :web_done
:start_web
start "LDA Web" /D "%~dp0web" cmd /k npm run dev
echo   Web app starting in the "LDA Web" window.
:web_done

rem --- [8/8] Wait for the web app, then open the browser ----------------------
echo [8/8] Waiting for the web app (the first start compiles, give it a minute)...
set /a WEB_TRIES=0
:wait_web
curl.exe -s -f -o NUL --max-time 5 http://localhost:3000 >nul 2>&1
if not errorlevel 1 goto :web_ready
set /a WEB_TRIES+=1
if %WEB_TRIES% GEQ 40 goto :web_timeout
ping -n 3 127.0.0.1 >nul
goto :wait_web
:web_ready
start "" http://localhost:3000

echo.
echo League Draft Analyzer is running at http://localhost:3000
echo Close the "LDA Engine" and "LDA Web" windows, or run stop.cmd, to shut it down.
echo.
ping -n 6 127.0.0.1 >nul
endlocal
exit /b 0

rem ============================================================================
rem  Helpers
rem ============================================================================

:port_owner
rem Sets OWNER_PID and OWNER_IMG for the process listening on port %1 (empty if free).
rem A listening TCP socket has a foreign address ending in ":0" (0.0.0.0:0 or [::]:0).
rem Matching that instead of the word LISTENING works on every Windows language.
set "OWNER_PID="
set "OWNER_IMG="
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:":%~1 *[^ ]*:0 "') do if not defined OWNER_PID set "OWNER_PID=%%p"
if not defined OWNER_PID goto :eof
for /f "tokens=1,2 delims=," %%i in ('tasklist /FI "PID eq %OWNER_PID%" /NH /FO CSV') do if "%%~j"=="%OWNER_PID%" set "OWNER_IMG=%%~i"
goto :eof

:is_ours
rem Sets IS_OURS if OWNER_IMG is a process this app starts (Python, uv or Node).
set "IS_OURS="
if /i "%OWNER_IMG%"=="python.exe" set "IS_OURS=1"
if /i "%OWNER_IMG%"=="uv.exe" set "IS_OURS=1"
if /i "%OWNER_IMG%"=="node.exe" set "IS_OURS=1"
goto :eof

rem ============================================================================
rem  Errors
rem ============================================================================

:no_docker
echo   Docker is not installed. Get Docker Desktop: https://www.docker.com/products/docker-desktop/
goto :fail
:no_uv
echo   uv is not installed. See the Prerequisites section in README.md.
goto :fail
:no_npm
echo   Node.js / npm is not installed. Get Node.js 22+: https://nodejs.org
goto :fail
:docker_timeout
echo   Docker did not start within 2 minutes. Open Docker Desktop, wait for it, then run start.cmd again.
goto :fail
:db_failed
echo   PostgreSQL failed to start. If port 5432 is in use, see README.md.
goto :fail
:npm_failed
popd
echo   Installing web dependencies failed. Delete the web\node_modules folder and run start.cmd again.
goto :fail
:migrate_failed
popd
echo   Migrations failed. See the error above.
goto :fail
:engine_port_taken
echo   Port 8000 is used by %OWNER_IMG% (PID %OWNER_PID%), not by this app. Stop that program or change the port.
goto :fail
:web_port_taken
echo   Port 3000 is used by %OWNER_IMG% (PID %OWNER_PID%), not by this app. Stop that program or change the port.
goto :fail
:web_timeout
echo   The web app did not respond in time. Check the "LDA Web" window for errors.
goto :fail

:fail
echo.
echo Start-up stopped. Fix the problem above, then run start.cmd again.
pause
endlocal
exit /b 1
