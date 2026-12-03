@echo off
rem Wrapper around scripts/db.ps1.
rem Reason: this host blocks every .ps1 by execution policy (see docs/bug.md ENV-003).
rem .cmd files are not subject to PowerShell execution policy.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0db.ps1" %*
exit /b %errorlevel%
