@echo off
REM ===================================================================
REM  lava-entity demo launcher (Windows)
REM  Double-click to open the interactive viewer on the bundled demo
REM  result. Needs only Python 3.10+ (no numpy/pandas required for the
REM  viewer: the server and the CLI use the standard library only).
REM ===================================================================
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%\src"

set "PYEXE="
where py >nul 2>nul && set "PYEXE=py -3"
if not defined PYEXE (
  where python >nul 2>nul && set "PYEXE=python"
)
if not defined PYEXE (
  echo.
  echo   Python 3.10+ was not found on PATH.
  echo   Install it from https://www.python.org/downloads/ and try again.
  echo.
  pause
  exit /b 1
)

echo.
echo   lava-entity  -  starting the viewer on demo\site01 ...
echo   (close this window or press Ctrl+C to stop)
echo.
%PYEXE% -m lavaentity serve -r demo\site01 --port 8765
pause
