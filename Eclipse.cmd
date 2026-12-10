@echo off
rem Eclipse: opens the app in the browser, starting the server first if it is not running.
rem Another ComfyUI (Stability Matrix) may hold 8188: a server only counts as Eclipse when its nodes answer,
rem otherwise Eclipse starts on the next free port. FREEVIDEO_FORK overrides the fork folder.
setlocal
set "FORK=%FREEVIDEO_FORK%"
if "%FORK%"=="" set "FORK=%~dp0..\FreeVideo-ComfyUI"
set "PYW=%~dp0envs\unified\Scripts\pythonw.exe"
if not exist "%PYW%" set "PYW=%~dp0envs\unified\Scripts\python.exe"
start "" "%PYW%" -B "%~dp0scripts\eclipse_port.py" --launch "%FORK%\start-freevideo-fork.cmd"
