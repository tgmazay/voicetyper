#!/bin/bash
set -e
cd "$(dirname "$0")"

echo "=== VoiceTyper: install environment ==="

# [1/7] Проверка и установка Homebrew (он сам поставит Xcode CLT при необходимости)
echo "[1/7] Checking for Homebrew..."
if ! command -v brew &>/dev/null; then
    if [ -x "/opt/homebrew/bin/brew" ]; then
        eval "$(/opt/homebrew/bin/brew shellenv)"
    elif [ -x "/usr/local/bin/brew" ]; then
        eval "$(/usr/local/bin/brew shellenv)"
    else
        echo "Homebrew not found. Installing Homebrew (this will also install Xcode CLT)..."
        echo "You may be asked for your macOS password."
        NONINTERACTIVE=1 /bin/bash -c "$(curl -fsSL https://githubusercontent.com)"
        
        if [ -x "/opt/homebrew/bin/brew" ]; then
            eval "$(/opt/homebrew/bin/brew shellenv)"
        elif [ -x "/usr/local/bin/brew" ]; then
            eval "$(/usr/local/bin/brew shellenv)"
        fi
    fi
fi
echo "Homebrew is ready: $(brew --version | head -n 1)"

# [2/7] Установка Python 3.11 и ffmpeg через Homebrew
echo "[2/7] Installing Python 3.11 and ffmpeg via Homebrew..."
brew install python@3.11 ffmpeg

PYTHON_BIN="$(brew --prefix python@3.11)/bin/python3.11"
echo "Using Python: $($PYTHON_BIN --version)"

# [3/7] Создание виртуального окружения
echo "[3/7] Creating virtual environment..."
if [ -d "venv" ]; then
    if ! ./venv/bin/python -c 'import sys; exit(0 if sys.version_info >= (3, 10) else 1)' &>/dev/null; then
        echo "Old venv detected (Python < 3.10). Recreating..."
        rm -rf venv
    fi
fi

if [ ! -d "venv" ]; then
    "$PYTHON_BIN" -m venv venv
fi
source venv/bin/activate

# [4/7] Установка PyTorch
echo "[4/7] Installing torch..."
pip install --upgrade pip
pip install torch torchaudio

# [5/7] Установка остальных зависимостей
echo "[5/7] Installing dependencies..."
pip install -r requirements.txt

# [6/7] Скачивание модели
echo "[6/7] Downloading model..."
if ! python fetch_model.py; then
    echo "Failed to download the model. Check your internet connection and run install.sh again."
    exit 1
fi

# [7/7] Сборка VoiceTyper.app с иконкой
echo "[7/7] Building VoiceTyper.app..."
PROJECT_DIR="$(pwd)"
APP_NAME="VoiceTyper"
APP_DIR="$PROJECT_DIR/${APP_NAME}.app"

rm -rf "$APP_DIR"
mkdir -p "$APP_DIR/Contents/MacOS"
mkdir -p "$APP_DIR/Contents/Resources"

cat << EOF > "$APP_DIR/Contents/MacOS/$APP_NAME"
#!/bin/bash
PROJECT_DIR="$PROJECT_DIR"
cd "\$PROJECT_DIR"
"\$PROJECT_DIR/venv/bin/python" "\$PROJECT_DIR/voice_typer.py" >/dev/null PID=\$!
trap "kill \$PID 2>/dev/null" EXIT
wait \$PID
EOF
chmod +x "$APP_DIR/Contents/MacOS/$APP_NAME"

mkdir -p AppIcon.iconset
python - << 'EOF'
from PIL import Image, ImageDraw

size = 1024
img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
draw = ImageDraw.Draw(img)

draw.rounded_rectangle((64, 64, size - 64, size - 64), radius=220, fill="#1e272e")
draw.ellipse((280, 280, size - 280, size - 280), fill="#2ecc71")
draw.ellipse((340, 340, size - 340, size - 340), outline="#ffffff", width=24)

for s in (16, 32, 128, 256, 512):
    img.resize((s, s), Image.Resampling.LANCZOS).save(f"AppIcon.iconset/icon_{s}x{s}.png")
    img.resize((s * 2, s * 2), Image.Resampling.LANCZOS).save(f"AppIcon.iconset/icon_{s}x{s}@2x.png")
EOF

iconutil -c icns AppIcon.iconset -o "$APP_DIR/Contents/Resources/AppIcon.icns"
rm -rf AppIcon.iconset

cat << 'EOF' > "$APP_DIR/Contents/Info.plist"
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://apple.com">
<plist version="1.0">
<dict>
    <key>CFBundleExecutable</key>
    <string>VoiceTyper</string>
    <key>CFBundleIdentifier</key>
    <string>local.voicetyper.app</string>
    <key>CFBundleName</key>
    <string>VoiceTyper</string>
    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>1.0</string>
    <key>NSMicrophoneUsageDescription</key>
    <string>VoiceTyper использует микрофон для распознавания голоса.</string>
</dict>
</plist>
EOF

codesign --force --deep --sign - "$APP_DIR"
touch "$APP_DIR"

# Финальная инструкция
echo ""
echo "Done! VoiceTyper.app created in $PROJECT_DIR"
echo "Now grant permissions for VoiceTyper.app:"
echo "1. System Settings -> Privacy & Security -> Accessibility -> add VoiceTyper.app"
echo "2. In the same section -> Input Monitoring -> add VoiceTyper.app"
echo "3. On first launch of VoiceTyper.app, allow microphone access"
