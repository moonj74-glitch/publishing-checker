@echo off
rem Opens the Publishing Checker window. Double-click this file.
rem It only reads your files; it saves a report only when you click "Save report...".
setlocal
cd /d "%~dp0"
set "PYCMD="
where py >nul 2>nul && set "PYCMD=py -3"
if not defined PYCMD (
  where python >nul 2>nul && set "PYCMD=python"
)
if not defined PYCMD (
  echo Python 3.10 or newer was not found on this computer.
  echo See README.md, section "1. Setup", for how to install it.
  pause
  exit /b 2
)
%PYCMD% -B -m publishing_checker --gui
if errorlevel 1 pause
