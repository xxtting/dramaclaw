@echo off
REM ============================================================================
REM  DramaClaw / SuperTale CE - Windows 本地开发环境一键启动
REM
REM  用法:
REM    start-dev.cmd            启动 API + 前端（首次会自动装依赖）
REM    start-dev.cmd check      只做环境体检
REM    start-dev.cmd stop       停止服务
REM
REM  前提: 已安装 Python 3.12 / uv / Node.js / pnpm
REM ============================================================================
setlocal enabledelayedexpansion

set "REPO_ROOT=%~dp0.."
pushd "%REPO_ROOT%" || exit /b 1

REM 优先使用项目内虚拟环境里的 novelvideo 命令
set "VENV_PY=".venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo [错误] 未找到虚拟环境: %REPO_ROOT%.venv
    echo        请先运行: uv sync --group dev
    popd
    exit /b 2
)

set "ACTION=%~1"
if "%ACTION%"=="" set "ACTION=run"

set "DATA_ROOT=%NOVELVIDEO_DATA_ROOT%"
if "%DATA_ROOT%"=="" set "DATA_ROOT=%REPO_ROOT%.local-data"

echo.
echo === DramaClaw 本地开发环境 ===
echo 项目目录: %REPO_ROOT%
echo 数据目录: %DATA_ROOT%
echo.

"%VENV_PY%" -m novelvideo.cli deploy %ACTION% --root "%REPO_ROOT%" --data-root "%DATA_ROOT%"
set "EXITCODE=%ERRORLEVEL%"

popd
exit /b %EXITCODE%
