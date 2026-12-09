@echo off
rem ---------------------------------------------------------------
rem  Calendar widget launcher (Windows)
rem  Double-click this file to show the calendar widget on the desktop.
rem  Settings: widget\widget_config.json  (see README, chapter 20)
rem ---------------------------------------------------------------

setlocal
cd /d "%~dp0"

set "VENV=widget\.venv"
set "CONF=widget\widget_config.json"

if not exist "%CONF%" goto noconfig
if exist "%VENV%\Scripts\pythonw.exe" goto run

set "MARKER=%TEMP%\calendar_widget_pycheck_%RANDOM%%RANDOM%.tmp"
set "PYCHECK=import os,sys,tkinter;sys.version_info>=(3,8) and open(os.environ['MARKER'],'w').write('ok')"
set "PY="

del /q "%MARKER%" >nul 2>&1
py -3 -c "%PYCHECK%" >nul 2>&1
if exist "%MARKER%" set "PY=py -3"

if not defined PY del /q "%MARKER%" >nul 2>&1
if not defined PY python -c "%PYCHECK%" >nul 2>&1
if not defined PY if exist "%MARKER%" set "PY=python"

if not defined PY del /q "%MARKER%" >nul 2>&1
if not defined PY python3 -c "%PYCHECK%" >nul 2>&1
if not defined PY if exist "%MARKER%" set "PY=python3"

del /q "%MARKER%" >nul 2>&1
if not defined PY goto nopython

echo.
echo   Preparing the widget for the first time. This takes about a minute...
%PY% -m venv "%VENV%"
if errorlevel 1 goto failed
"%VENV%\Scripts\python.exe" -m pip install --quiet --upgrade pip >nul 2>&1
"%VENV%\Scripts\python.exe" -m pip install --quiet -r widget\requirements.txt
if errorlevel 1 goto failed

:run
start "" "%VENV%\Scripts\pythonw.exe" widget\calendar_widget.py
exit /b 0

:noconfig
copy /y "widget\widget_config.example.json" "%CONF%" >nul
echo.
echo   A settings file was created: %CONF%
echo   Notepad will open it. Fill in your calendar ID and the other values,
echo   save it, and then double-click this file again.
echo   (README, chapter 20 explains each value.)
echo.
start "" notepad "%CONF%"
pause
exit /b 0

:nopython
echo.
echo   A working Python (3.8 or newer, with tkinter) was not found.
echo.
echo   Please install Python from:
echo       https://www.python.org/downloads/
echo   During installation, tick "Add python.exe to PATH"
echo   and keep "tcl/tk and IDLE" selected (it is selected by default).
echo   Then double-click this file again.
echo.
pause
exit /b 0

:failed
echo.
echo   Preparing the widget failed. Check your internet connection,
echo   delete the folder widget\.venv, and double-click this file again.
echo.
pause
exit /b 1
