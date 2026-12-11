@echo off
rem Optional AI review of a manuscript with Claude. Advisory only; uses your Anthropic API credits.
rem It shows the plan and the most it can cost, and asks before anything is sent.
rem It never changes your files. The ordinary check (Start Publishing Checker.bat) is not affected.
setlocal
cd /d "%~dp0"
if not exist "publishing_checker\ai_review.py" (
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
echo AI review (advisory only). Drag a file into this window to paste its path, then press Enter.
echo.
set /p "BOOK=Manuscript (.docx, .odt, .epub or .txt): "
if not defined BOOK (
  echo No manuscript given. Nothing was sent.
  pause
  exit /b 2
)
set /p "GUIDE=Style guide for the voice check (optional, press Enter to skip): "
set /p "CAP=Most to spend in US dollars (press Enter for 5): "
if not defined CAP set "CAP=5"
set "BOOK=%BOOK:"=%"
if defined GUIDE set "GUIDE=%GUIDE:"=%"
echo.
if defined GUIDE (
  %PYCMD% -B -m publishing_checker.ai_review "%BOOK%" --guide "%GUIDE%" --max-dollars %CAP%
) else (
  %PYCMD% -B -m publishing_checker.ai_review "%BOOK%" --max-dollars %CAP%
)
echo.
pause
