@echo off
rem ============================================================================
rem  League Draft Analyzer - publish code and the trained model
rem  Commits everything (your .env is never included) and pushes it to GitHub.
rem  Render rebuilds the website from GitHub by itself within a few minutes.
rem ============================================================================
setlocal
cd /d "%~dp0"
title League Draft Analyzer - publishing

where git >nul 2>&1
if errorlevel 1 goto :no_git
git remote get-url origin >nul 2>&1
if errorlevel 1 goto :no_remote

git add -A
git commit -m "Update League Draft Analyzer" -q
git push -u origin HEAD
if errorlevel 1 goto :failed

echo.
echo Pushed. Render redeploys automatically; the site updates in a few minutes.
goto :end

:no_git
echo Git is not installed or not on PATH.
goto :end
:no_remote
echo No GitHub repository is connected yet. See DEPLOY.md, step 1.
goto :end
:failed
echo.
echo The push failed. If GitHub asked you to sign in, do that and run this again.
:end
pause
