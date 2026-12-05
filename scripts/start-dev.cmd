@echo off
REM ============================================================================
REM  DramaClaw / SuperTale CE - one-click local dev environment for Windows
REM
REM  Usage:
REM    start-dev.cmd            Start API + frontend (installs deps on first run)
REM    start-dev.cmd check      Environment diagnostics only
REM    start-dev.cmd stop       Stop running services
REM
REM  NOTE: This file must stay ASCII-only. cmd.exe reads .cmd files using the
REM        system ANSI code page, so non-ASCII characters get mangled.
REM ============================================================================
chcp 65001 >nul 2>&1
setlocal enabledelayedexpansion

set "REPO_ROOT=%~dp0.."
pushd "%REPO_ROOT%" || exit /b 1

set "VENV_PY=.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo [ERROR] Virtual environment not found: %REPO_ROOT%.venv
    echo         Run first: uv sync --group dev
    popd
    exit /b 2
)

set "ACTION=%~1"
if "%ACTION%"=="" set "ACTION=run"

set "DATA_ROOT=%NOVELVIDEO_DATA_ROOT%"
if "%DATA_ROOT%"=="" set "DATA_ROOT=%REPO_ROOT%.local-data"

echo.
echo === DramaClaw local dev environment ===
echo Repo:   %REPO_ROOT%
echo Data:   %DATA_ROOT%
echo.

set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
"%VENV_PY%" -m novelvideo.cli deploy %ACTION% --root "%REPO_ROOT%" --data-root "%DATA_ROOT%"
set "EXITCODE=%ERRORLEVEL%"

popd
exit /b %EXITCODE%
