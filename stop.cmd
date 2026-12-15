@echo off
rem ============================================================================
rem  League Draft Analyzer - stop everything (your data is kept).
rem  Only stops this app's own processes: anything else on ports 8000/3000 is
rem  left alone.
rem ============================================================================
setlocal
cd /d "%~dp0"

echo Stopping League Draft Analyzer...
set "KILLED=."
call :stop_port 8000 engine
call :stop_port 3000 web
echo   You can close any leftover "LDA Engine" and "LDA Web" windows.

rem Stop (not remove) the database container, so all data stays.
docker info >nul 2>&1
if errorlevel 1 goto :no_docker
docker compose stop
echo   PostgreSQL stopped. Your data is kept.
goto :done
:no_docker
echo   Docker is not running, nothing to stop there.
:done
echo Done.
ping -n 4 127.0.0.1 >nul
endlocal
exit /b 0

rem ============================================================================
rem  Helpers
rem ============================================================================

:stop_port
rem %1 = port, %2 = label. Checks every process listening on the port.
rem A listening TCP socket has a foreign address ending in ":0" (0.0.0.0:0 or [::]:0);
rem matching that instead of the word LISTENING works on every Windows language.
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:":%~1 *[^ ]*:0 "') do call :maybe_kill %%p %~1 %~2
goto :eof

:maybe_kill
rem %1 = PID, %2 = port, %3 = label. Kills the PID only if it is Python, uv or Node.
rem Skip PIDs already stopped (one process can listen on IPv4 and IPv6).
echo %KILLED% | findstr /l /c:"[%~1]" >nul && goto :eof
set "IMG="
for /f "tokens=1,2 delims=," %%i in ('tasklist /FI "PID eq %~1" /NH /FO CSV') do if "%%~j"=="%~1" set "IMG=%%~i"
rem Empty means the process already exited (for example killed with its parent).
if not defined IMG goto :eof
if /i "%IMG%"=="python.exe" goto :do_kill
if /i "%IMG%"=="uv.exe" goto :do_kill
if /i "%IMG%"=="node.exe" goto :do_kill
echo   Port %~2 is used by %IMG%, not this app - left alone.
goto :eof
:do_kill
taskkill /PID %~1 /T /F >nul 2>&1
set "KILLED=%KILLED%[%~1]"
echo   Stopped %~3 process %~1 [%IMG%].
goto :eof
