@echo off
cd /d "%~dp0"
set "PY="
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo.
  echo Python is not installed on this computer.
  echo Install it from https://www.python.org/downloads/
  echo During install, tick the box "Add python.exe to PATH".
  echo.
  pause
  exit /b 1
)
title ODIRA Demo Hub - test message
echo Sending made-up messages: MTR-01 goes from S0 to S4. Watch the test page.
echo.
%PY% send_test.py --walk
echo.
pause
