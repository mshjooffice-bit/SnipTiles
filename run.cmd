@echo off
setlocal
cd /d "%~dp0"
if not exist ".windows\python.exe" (
    echo Run setup.cmd first.
    pause
    exit /b 1
)
if "%~1"=="" echo Starting SnipTiles ...
".windows\python.exe" -X utf8 -m sniptiles %*
if errorlevel 1 (
    echo SnipTiles exited with an error.
    pause
    exit /b 1
)
