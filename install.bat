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

echo [1/4] Create venv...
if not exist venv python -m venv venv
call venv\Scripts\activate.bat

echo [2/4] Install torch (CPU-build, VRAM not needed)...
python -m pip install --upgrade pip
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu

echo [3/4] Install dependencies...
pip install -r requirements.txt

echo [4/4] ffmpeg portable...
if not exist ffmpeg.exe (
    curl -L -o ffmpeg.zip https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip
    powershell -NoProfile -Command "Expand-Archive -Path ffmpeg.zip -DestinationPath ffmpeg_tmp -Force"
    for /d %%d in (ffmpeg_tmp\ffmpeg-*) do copy /y "%%d\bin\ffmpeg.exe" ffmpeg.exe >nul
    rmdir /s /q ffmpeg_tmp
    del /q ffmpeg.zip
) else (
    echo ffmpeg.exe found, skipped.
)

echo.
echo Done! On the first run, the model weights will be downloaded to models_cache\ (~1–2 GB).
echo Run: run.bat (conslole) or run_silent.vbs (silent start).
pause