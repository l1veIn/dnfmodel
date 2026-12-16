@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PYTHONUTF8=1"
set "PYTHONPATH="
set "PYTHONHOME="
set "VIRTUAL_ENV="
set "UV_OFFLINE=1"
set "UV_NO_CONFIG=1"
set "BOOT=%~dp0scripts\workbench\bootstrap.py"
for %%P in (py.exe) do set "LAUNCHER=%%~$PATH:P"
for %%P in (python.exe) do set "SYSTEMPY=%%~$PATH:P"
for %%P in (python3.exe) do set "PYTHON3=%%~$PATH:P"
for %%P in (uv.exe) do set "UV=%%~$PATH:P"
for %%P in ("%~dp0.venv\Scripts\python.exe" "%~dp0.local\workbench-venv\Scripts\python.exe" "%LAUNCHER%" "%SYSTEMPY%" "%PYTHON3%") do (
    set "CANDIDATE=%%~P"
    call :probe
    if not errorlevel 1 goto python
)
if defined UV goto uv
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "%~dp0scripts\workbench\get_uv.ps1"
if errorlevel 1 goto needpython
set "UV=%~dp0.local\uv-0.12.0\uv.exe"
goto uvlocal

:probe
if not defined CANDIDATE exit /b 1
if not exist "%CANDIDATE%" exit /b 1
if /i not "%CANDIDATE:\Microsoft\WindowsApps\=%"=="%CANDIDATE%" exit /b 1
set "FLAGS="
if /i "%CANDIDATE%"=="%LAUNCHER%" set "FLAGS=-3"
"%CANDIDATE%" %FLAGS% -I -c "import sys; sys.exit(sys.version_info < (3, 11) or sys.maxsize <= 2**32)" >nul 2>&1
if errorlevel 1 exit /b 1
exit /b 0

:python
"%CANDIDATE%" %FLAGS% -X utf8 "%BOOT%" %*
set "RC=%ERRORLEVEL%"
goto finish

:uv
"%UV%" python find --system --no-project --no-python-downloads ">=3.11" >nul 2>&1
if errorlevel 1 goto uvlocal
"%UV%" run --no-project --no-python-downloads --python ">=3.11" python -X utf8 "%BOOT%" %*
set "RC=%ERRORLEVEL%"
goto finish

:uvlocal
set "UV_PYTHON_INSTALL_DIR=%~dp0.local\python"
set "UV_PYTHON_BIN_DIR=%~dp0.local\bin"
set "UV_CACHE_DIR=%~dp0.local\cache"
"%UV%" python find --managed-python --no-project --no-python-downloads 3.12 >nul 2>&1
if not errorlevel 1 goto uvlaunch
if "%DNF_WORKBENCH_OFFLINE%"=="1" goto needpython
set "UV_OFFLINE=0"
"%UV%" python install 3.12 --no-registry --no-bin
if errorlevel 1 goto needpython

:uvlaunch
"%UV%" run --no-project --managed-python --no-python-downloads --python 3.12 python -X utf8 "%BOOT%" %*
set "RC=%ERRORLEVEL%"

:finish
if not "%RC%"=="0" if "%~1"=="" pause
exit /b %RC%

:needpython
echo Automatic Python setup failed. Check access to PyPI and GitHub or install 64-bit Python 3.12 with Add Python to PATH.
echo https://www.python.org/downloads/windows/
set "RC=3"
goto finish
