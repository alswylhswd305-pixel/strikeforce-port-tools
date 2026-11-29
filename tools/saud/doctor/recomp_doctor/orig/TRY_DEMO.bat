@echo off
cd /d "%~dp0"
py -3 doctor.py locks native.jsonl
py -3 doctor.py compare reference.jsonl native.jsonl
pause
