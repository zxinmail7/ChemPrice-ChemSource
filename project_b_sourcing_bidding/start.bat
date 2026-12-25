@echo off
chcp 65001 >nul
title Project B - Sourcing Bidding Agent
where python >nul 2>nul
if %errorlevel%==0 (
    python "%~dp0start.py"
) else (
    py "%~dp0start.py"
)
pause
