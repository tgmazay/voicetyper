@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo === VoiceTyper: установка окружения ===
python --version >nul 2>&1
if errorlevel 1 (
    echo Python не найден. Установи Python 3.10+ и отметь "Add Python to PATH".
    pause
    exit /b 1
)

echo [1/4] Создаю venv...
if not exist venv python -m venv venv
call venv\Scripts\activate.bat

echo [2/4] Ставлю torch (CPU-сборка, VRAM не трогает)...
python -m pip install --upgrade pip
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu

echo [3/4] Ставлю зависимости...
pip install -r requirements.txt

echo [4/4] Портативный ffmpeg...
if not exist ffmpeg.exe (
    curl -L -o ffmpeg.zip https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip
    powershell -NoProfile -Command "Expand-Archive -Path ffmpeg.zip -DestinationPath ffmpeg_tmp -Force"
    for /d %%d in (ffmpeg_tmp\ffmpeg-*) do copy /y "%%d\bin\ffmpeg.exe" ffmpeg.exe >nul
    rmdir /s /q ffmpeg_tmp
    del /q ffmpeg.zip
) else (
    echo ffmpeg.exe уже есть, пропускаю.
)

echo.
echo Готово. При ПЕРВОМ запуске веса модели скачаются в models_cache\ (~1-2 ГБ).
echo Запуск: run.bat (с консолью) или run_silent.vbs (тихо).
pause