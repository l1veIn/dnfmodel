@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PANEL=%~dp0scripts\open_action_dashboard.py"
for %%P in ("%~dp0.venv\Scripts\python.exe" "%~dp0.local\workbench-venv\Scripts\python.exe") do (
    if exist "%%~P" (
        set "PANEL_PYTHON=%%~P"
        goto local
    )
)
for %%P in (py.exe) do set "LAUNCHER=%%~$PATH:P"
if defined LAUNCHER goto launch
python -X utf8 "%PANEL%" %*
exit /b %ERRORLEVEL%

:launch
"%LAUNCHER%" -3 -X utf8 "%PANEL%" %*
exit /b %ERRORLEVEL%

:local
"%PANEL_PYTHON%" -X utf8 "%PANEL%" %*
exit /b %ERRORLEVEL%
