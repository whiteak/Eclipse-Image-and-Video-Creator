@echo off
rem Stops Eclipse the way Ctrl+C does. Refuses while a film or render is running; add "force" to stop anyway.
rem Finds the port Eclipse answers on (another ComfyUI may hold 8188); FREEVIDEO_PORT overrides.
set "PORT=%FREEVIDEO_PORT%"
if "%PORT%"=="" if exist "%~dp0envs\unified\Scripts\python.exe" (
    for /f "tokens=1,2" %%A in ('""%~dp0envs\unified\Scripts\python.exe" -B "%~dp0scripts\eclipse_port.py""') do if "%%A"=="running" set "PORT=%%B"
)
if "%PORT%"=="" set "PORT=8188"
set "Q="
if /i "%~1"=="force" set "Q=?force=1"
curl.exe -s -X POST -H "X-Eclipse-Quit: yes" "http://127.0.0.1:%PORT%/freevideo/server/quit%Q%"
echo.
exit /b %ERRORLEVEL%
