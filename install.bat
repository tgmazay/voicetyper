@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo === VoiceTyper: install environment ===
python --version >nul 2>&1
if errorlevel 1 (
    echo Python not found. Please install Python 3.10+ and set "Add Python to PATH".
    pause
    exit /b 1
)

echo [1/5] Create venv...
if not exist venv python -m venv venv
call venv\Scripts\activate.bat

echo [2/5] Install torch (CPU-build, VRAM not needed)...
python -m pip install --upgrade pip
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu

echo [3/5] Install dependencies...
pip install -r requirements.txt

echo [4/5] ffmpeg portable...
if not exist ffmpeg.exe (
    curl -L -o ffmpeg.zip https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip
    powershell -NoProfile -Command "Expand-Archive -Path ffmpeg.zip -DestinationPath ffmpeg_tmp -Force"
    for /d %%d in (ffmpeg_tmp\ffmpeg-*) do copy /y "%%d\bin\ffmpeg.exe" ffmpeg.exe >nul
    rmdir /s /q ffmpeg_tmp
    del /q ffmpeg.zip
) else (
    echo ffmpeg.exe found, skipped.
)

echo [5/5] Download model...
python fetch_model.py
if errorlevel 1 (
    echo Failed to download the model. Check your internet connection and run install.bat again.
    pause
    exit /b 1
)

echo.
echo Done! On the first run, the model weights will be downloaded to models_cache\ (~1-2GB).
echo Run: run.bat (conslole) or run_silent.vbs (silent start).
pause