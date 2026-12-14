@echo off
cd /d "%~dp0"
call venv\Scripts\activate
python mouse_test.py
pause