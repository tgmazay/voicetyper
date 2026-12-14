# Скачивает веса GigaAM в models_cache и проверяет загрузку модели.
# Вызывается из install.bat; можно и вручную: venv\Scripts\python fetch_model.py
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CACHE_DIR = BASE_DIR / "models_cache"

try:  # имена моделей — из единственного источника, voice_typer.py
    from voice_typer import GIGAAM_MODEL, FALLBACK_MODEL
    CANDIDATES = [GIGAAM_MODEL, FALLBACK_MODEL]
except Exception:
    CANDIDATES = ["v4_rnnt", "v3_e2e_rnnt"]

import gigaam

for name in CANDIDATES:
    try:
        print(f"Download {name}...")
        gigaam.load_model(name, download_root=str(CACHE_DIR / "gigaam"))
        print(f"Model {name} found.")
        break
    except Exception as e:
        print(f"{name}: does not exist ({e})")
else:
    sys.exit("ERROR: can't download molels")