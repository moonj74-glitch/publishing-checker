@echo off
rem Runs the built-in artificial example twice: a clean book, then a book with problems.
rem Nothing is written to disk; the reports are shown in this window.
setlocal
cd /d "%~dp0"
if not exist "publishing_checker\__main__.py" (
  echo The program files were not found next to this launcher.
  echo If you opened the downloaded ZIP file directly, close it, right-click the ZIP file,
  echo choose "Extract All...", and run this launcher from the extracted folder.
  pause
  exit /b 2
)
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
echo ===== Example 1: clean manuscript (expected result: PASS) =====
%PYCMD% -B -m publishing_checker example\manifest.json example\assembled_clean.docx
echo.
echo ===== Example 2: manuscript with problems (expected result: DIFFERENCES) =====
%PYCMD% -B -m publishing_checker example\manifest.json example\assembled_with_problems.txt
echo.
pause
