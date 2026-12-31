@echo off
setlocal
set "PY_EXE=python"
if defined CODEMATE_PYTHON set "PY_EXE=%CODEMATE_PYTHON%"
"%PY_EXE%" "%~dp0launcher.py" start
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%
