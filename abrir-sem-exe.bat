@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (py -3 -m fga_multibox) else (python -m fga_multibox)
if errorlevel 1 pause
