@echo off
rem One-click launcher for auto-ssh on Windows.
rem Double-click to run interactively; or use: auto-ssh.cmd 192.168.1.100 -u root
setlocal
cd /d "%~dp0"

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY (
    where py >nul 2>nul && set "PY=py"
)
if not defined PY (
    echo [X] Python 3 was not found in PATH.
    echo     Install Python 3 and make sure "python" works in a terminal.
    if "%~1"=="" pause
    exit /b 7
)

"%PY%" "%~dp0auto_ssh.py" %*
set "RC=%ERRORLEVEL%"

if "%~1"=="" pause
exit /b %RC%
