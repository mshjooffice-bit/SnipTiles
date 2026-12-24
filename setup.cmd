@echo off
setlocal
cd /d "%~dp0"
if not exist ".windows" mkdir ".windows" || goto failed
echo Preparing a private Windows runtime for SnipTiles ...
curl.exe --fail --location --silent --show-error --retry 3 -o ".windows\python.zip" "https://www.python.org/ftp/python/3.15.3/python-3.15.3-embed-amd64.zip" || goto failed
powershell.exe -NoProfile -NonInteractive -Command "if ((Get-FileHash -Algorithm SHA256 -LiteralPath '.windows\python.zip').Hash -ne '7a81e95e5d28752c0a22b3eb6511738ce22749c78d58785bcd41678477b1be50') {exit 1}" || goto failed
tar.exe -xf ".windows\python.zip" -C ".windows" || goto failed
".windows\python.exe" -X utf8 "tools\windows_setup.py" || goto failed
exit /b 0
:failed
echo Setup failed. Check your connection and free space, then run setup.cmd again.
pause
exit /b 1
