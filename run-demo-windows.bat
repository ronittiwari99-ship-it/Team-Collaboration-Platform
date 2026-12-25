@echo off
cd /d "%~dp0"
set TEAMSYNC_DB=%CD%\data\demo.sqlite
where py >nul 2>nul
if errorlevel 1 (
  python seed_demo.py
  python server.py
) else (
  py -3 seed_demo.py
  py -3 server.py
)
pause
