@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (set "PY=python") else (set "PY=py -3")
%PY% -m unittest -v test_audio_recovery
if errorlevel 1 goto failed
%PY% demo_generate.py
if errorlevel 1 goto failed
%PY% audio_recovery.py trace demo/reference.jsonl demo/native.jsonl > demo/trace_report.json
if errorlevel 1 goto failed
%PY% audio_recovery.py wav demo/reference.wav demo/native.wav > demo/wav_report.json
if errorlevel 1 goto failed
type demo\trace_report.json
echo DEMO PASS - synthetic data only. Reports in demo folder.
pause
exit /b 0
:failed
echo FAILED - verify Python 3 is installed and see error above.
pause
exit /b 1
