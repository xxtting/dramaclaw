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
REM Normalize to an absolute path without the trailing "..\..\" noise, so the
REM data directory below reads as "<repo>\.local-data" instead of
REM "<repo>\scripts\..\.local-data".
for %%I in ("%REPO_ROOT%") do set "REPO_ROOT=%%~fI"
pushd "%REPO_ROOT%" || exit /b 1

REM ---------------------------------------------------------------------------
REM  Toolchain discovery.
REM  When this script runs from a scheduled task, a service account, or any
REM  context that has a minimal PATH, uv / node / pnpm are invisible and the
REM  deployment dies with "missing tool" errors. Probe the well-known install
REM  locations so the script works no matter who launched it.
REM ---------------------------------------------------------------------------
call :ensure_path "%LOCALAPPDATA%\Microsoft\WinGet\Links"
call :ensure_path "%USERPROFILE%\.workbuddy\binaries\node\versions"
call :ensure_path "%USERPROFILE%\.workbuddy\binaries\node\versions\current"
call :ensure_path "%ProgramFiles%\WorkBuddy\versions\5.12.3\resources\vendor\PortableGit\mingw64\bin"
call :ensure_path "%ProgramFiles%\Docker\Docker\resources\bin"

REM The node version folder is versioned (e.g. 22.23.4-6); add every child.
if exist "%USERPROFILE%\.workbuddy\binaries\node\versions" (
    for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\node\versions\*") do (
        call :ensure_path "%%~fD"
    )
)

set "VENV_PY=.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo [ERROR] Virtual environment not found: %REPO_ROOT%\.venv
    echo         Run first: uv sync --group dev
    popd
    exit /b 2
)

set "ACTION=%~1"
if "%ACTION%"=="" set "ACTION=run"

REM NOTE: "%REPO_ROOT%" already ends with a backslash, so a separator must be
REM       added explicitly -- "%REPO_ROOT%.local-data" would become
REM       "scripts\...local-data" and point at a bogus directory.
set "DATA_ROOT=%NOVELVIDEO_DATA_ROOT%"
if "%DATA_ROOT%"=="" set "DATA_ROOT=%REPO_ROOT%\.local-data"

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

:ensure_path
if not exist "%~1" goto :eof
if "%PATH%"=="%~1;%PATH%" goto :eof
set "PATH=%~1;%PATH%"
goto :eof
