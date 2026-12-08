@echo off
setlocal DisableDelayedExpansion
if not defined FREEVIDEO_HOME (
    if exist "%~dp0launcher-source.json" (
        set "FREEVIDEO_HOME=%LOCALAPPDATA%\FreeVideo"
    ) else (
        set "FREEVIDEO_HOME=%~dp0."
    )
)
set "ECLIPSE_PC_PY=%FREEVIDEO_HOME%\envs\unified\Scripts\python.exe"
if exist "%ECLIPSE_PC_PY%" goto installed
where py.exe >nul 2>&1
if errorlevel 1 goto no_python
py.exe -3.12 -B -c "import sys" >nul 2>&1
if errorlevel 1 goto no_python
py.exe -3.12 -B -X utf8 "%~dp0scripts\second_pc.py" %*
goto finished

:no_python
set "ECLIPSE_PC_YES="
set "ECLIPSE_PC_LICENSE="
for %%A in (%*) do (
    if "%%~A"=="--check-only" goto readonly
    if "%%~A"=="--help" goto usage
    if "%%~A"=="-h" goto usage
    if "%%~A"=="--yes" set "ECLIPSE_PC_YES=1"
    if "%%~A"=="--accept-model-license" set "ECLIPSE_PC_LICENSE=1"
)
if defined ECLIPSE_PC_YES if not defined ECLIPSE_PC_LICENSE goto review
echo WARNING - Installation: Opening existing Eclipse setup. Review its plan and model license before approving downloads.
if defined ECLIPSE_PC_YES (
    call "%~dp0setup.cmd" --plain --no-color --yes --accept-model-license
) else (
    call "%~dp0setup.cmd" --plain --no-color
)
if errorlevel 1 goto review
if not exist "%ECLIPSE_PC_PY%" goto review

:installed
"%ECLIPSE_PC_PY%" -B -X utf8 "%~dp0scripts\second_pc.py" %*
goto finished

:readonly
echo NEEDS ACTION - Check: Eclipse's Python is not installed. Use Python 3.12 or run normal setup first. No files were changed.
goto failed

:review
echo NEEDS ACTION - Installation: Run setup.cmd, review and approve its plan, then run second-pc.cmd again.
:failed
set "ECLIPSE_PC_EXIT=1"
goto done

:usage
echo Usage: second-pc.cmd [--backup "folder"] [--check-only] [--yes] [--probe]
echo With --yes, add --accept-model-license only if you have reviewed and accepted the existing setup license terms.
exit /b 0

:finished
set "ECLIPSE_PC_EXIT=%ERRORLEVEL%"
:done
if "%~1"=="" pause
exit /b %ECLIPSE_PC_EXIT%
