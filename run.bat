@echo off
setlocal
cd /d "%~dp0"
title Nothing Audio Visualizer
if not exist ".venv\Scripts\python.exe" (
  echo Creating Python environment...
  py -3 -m venv .venv
  if errorlevel 1 goto no_python
)
echo Installing/checking dependencies...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --default-timeout=1000 --retries 10 PySide6 numpy SoundCard winrt-Windows.Media.Control winrt-Windows.Storage.Streams
if errorlevel 1 goto install_error
".venv\Scripts\python.exe" nothing_audio.py
if errorlevel 1 pause
exit /b 0
:no_python
echo Python 3 was not found. Install Python 3.11+ and enable the py launcher.
pause
exit /b 1
:install_error
echo Could not install dependencies. Check internet connection.
pause
exit /b 1