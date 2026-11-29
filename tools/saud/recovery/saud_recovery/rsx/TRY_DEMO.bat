@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (set "PY=python") else (set "PY=py -3")
%PY% rsx_recovery.py inspect demo_native.jsonl
if errorlevel 1 goto done
%PY% rsx_recovery.py compare demo_reference.jsonl demo_native.jsonl
:done
pause
