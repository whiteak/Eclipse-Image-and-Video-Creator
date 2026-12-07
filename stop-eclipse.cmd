@echo off
rem Stops Eclipse the way Ctrl+C does. Refuses while a film or render is running; add "force" to stop anyway.
set "PORT=%FREEVIDEO_PORT%"
if "%PORT%"=="" set "PORT=8188"
set "Q="
if /i "%~1"=="force" set "Q=?force=1"
curl.exe -s -X POST -H "X-Eclipse-Quit: yes" "http://127.0.0.1:%PORT%/freevideo/server/quit%Q%"
echo.
exit /b %ERRORLEVEL%
