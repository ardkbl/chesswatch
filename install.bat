@echo off
rem Installs Chesswatch into this folder, puts a shortcut on the desktop and opens the app.
rem It can be run again at any time. A folder as the first argument gets the shortcut instead.
setlocal
cd /d "%~dp0"
title Chesswatch setup

if not exist requirements.txt (
    echo Please unzip the whole folder first: right-click the ZIP file, "Extract All".
    echo Then open the new folder and double-click install.bat there.
    goto stop
)

echo Looking for Python...
set "PY="
for %%P in ("py -3" "python") do if not defined PY (
    %%~P -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "PY=%%~P"
)
if not defined PY (
    echo Python 3.11 or newer was not found.
    echo Install it from https://www.python.org/downloads/ and start install.bat again.
    goto stop
)

echo Installing Chesswatch. The first time takes a few minutes...
echo.
".venv\Scripts\python.exe" -c "" >nul 2>nul || %PY% -m venv --clear .venv || goto failed
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto failed
echo.
".venv\Scripts\python.exe" -m chesswatch shortcut %1 || echo The app works without it, too.
start "" ".venv\Scripts\pythonw.exe" -m chesswatch
exit /b 0

:failed
echo.
echo The installation did not finish. Check your internet connection and start install.bat again.
:stop
echo.
pause
exit /b 1
