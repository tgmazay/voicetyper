import os
import wave
import tempfile
import logging
import json
import re
import time
import threading
import sys
import numpy as np
import sounddevice as sd
import requests
import pyperclip
import keyboard
from PIL import Image, ImageDraw
import pystray
import gigaam
from pathlib import Path

# Платформенный хук
if sys.platform == "win32":
    from hook_win import MouseHook, TRIGGERS, DEFAULT_TRIGGER
else:
    # Пока заглушка — добавим hook_mac на следующем шаге
    raise NotImplementedError(f"Platform {sys.platform} not supported yet")

# Кэш моделей
BASE_DIR = Path(__file__).resolve().parent
CACHE_DIR = BASE_DIR / "models_cache"
CACHE_DIR.mkdir(exist_ok=True)
os.environ["HF_HOME"] = str(CACHE_DIR / "hf")
os.environ["TORCH_HOME"] = str(CACHE_DIR / "torch")
os.environ["PATH"] = str(BASE_DIR) + os.pathsep + os.environ.get("PATH", "")

# Настройки
SAMPLE_RATE = 16000
MODEL_CANDIDATES = ["v4_rnnt", "v3_e2e_rnnt", "v2_rnnt"]
LONGFORM_THRESHOLD = 25.0
USE_LLM = False
LLM_URL = "http://localhost:12000/v1/chat/completions"
LLM_MODEL = r"E:\llama_models\Qwen3-VL-8B\Qwen3VL-8B-Instruct-Q8_0.gguf"
CONFIG_PATH = BASE_DIR / "config.json"

SLANG_FIXES = [
    ("чё", "что"),
    ("ничё", "ничего"),
]

SYSTEM_PROMPT = (
    "Ты — корректор диктовки. Исправляй ошибки распознавания речи, расставляй знаки препинания, "
    "заглавные буквы и абзацы. Тематика: автомобили (Jeep Grand Cherokee WK2, Chrysler, Pentastar 3.6, "
    "ГБЦ, бортсеть, отзывная кампания, диодный мост, генератор, AGM-аккумулятор, заслонки климата), "
    "IT (Golang, PostgreSQL, Docker, Linux, Python, API, Git), мотопутешествия. "
    "Восстанавливай искажённые термины по контексту: «портсеть» → «бортсеть», "
    "«назывная компания» → «отзывная кампания». "
    "Сохраняй обращение (ты/вы), стиль и аббревиатуры говорящего — не раскрывай их и не добавляй слов от себя. "
    "Если не уверен в слове — оставь как распознано, не выдумывай названия и сущности. "
    "СТРОГО ЗАПРЕЩЕНО отвечать на вопросы из текста и комментировать. Верни ТОЛЬКО исправленный текст. "
    "Разговорные формы (чё, ничё) заменяй на литературные (что, ничего)"
)

logging.basicConfig(
    filename=str(BASE_DIR / "voice_typer.log"),
    level=logging.INFO,
    format="%(asctime)s %(message)s",
)


def log(msg):
    try:
        print(msg, flush=True)
    except Exception:
        pass
    logging.info(msg)


class VoiceTyperApp:
    def __init__(self):
        self.state = "idle"
        self.is_recording = False
        self.audio_frames = []
        self.running = True
        self.use_llm = USE_LLM
        self.trigger = self._load_config()

        log(f"Загрузка модели GigaAM в {CACHE_DIR}...")
        for candidate in MODEL_CANDIDATES:
            try:
                self.stt_model = gigaam.load_model(candidate, download_root=str(CACHE_DIR / "gigaam"))
                log(f"Модель: {candidate}. Готово! Зажмите кнопку и говорите.")
                break
            except Exception as e:
                log(f"{candidate}: недоступна ({e})")
        else:
            raise RuntimeError("Не удалось загрузить ни одну модель GigaAM")

        self.mouse_hook = MouseHook(
            on_down=self.start_recording,
            on_up=self.stop_recording_and_process,
            trigger_key=self.trigger,
            log_fn=log,
        )

        self.icon = pystray.Icon(
            "VoiceTyper",
            self._create_circle_image("#2ecc71"),
            "Голосовой ввод",
            menu=pystray.Menu(
                pystray.MenuItem(
                    "Кнопка записи",
                    pystray.Menu(
                        *[
                            pystray.MenuItem(
                                TRIGGERS[k]["label"],
                                self._set_trigger(k),
                                radio=True,
                                checked=lambda item, key=k: self.trigger == key,
                            )
                            for k in TRIGGERS
                        ]
                    ),
                ),
                pystray.MenuItem("LLM-коррекция", self._toggle_llm, checked=lambda item: self.use_llm),
                pystray.MenuItem("Выход", self.stop_app),
            ),
        )

    def _toggle_llm(self, icon=None, item=None):
        self.use_llm = not self.use_llm
        log(f"LLM-коррекция: {'вкл' if self.use_llm else 'выкл'}")

    def _set_trigger(self, key):
        def action(icon, item):
            self.trigger = key
            self.mouse_hook.set_trigger(key)
            self._save_config()
            log(f"Кнопка записи переключена: {TRIGGERS[key]['label']}")
        return action

    def _load_config(self):
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if data.get("trigger") in TRIGGERS:
                return data["trigger"]
        except Exception:
            pass
        return DEFAULT_TRIGGER

    def _save_config(self):
        try:
            CONFIG_PATH.write_text(json.dumps({"trigger": self.trigger}, ensure_ascii=False),
                                   encoding="utf-8")
        except Exception as e:
            log(f"Не удалось сохранить config.json: {e}")

    def _save_temp_wav(self, audio_data: np.ndarray) -> str:
        pcm = np.clip(audio_data.flatten() * 32767.0, -32768, 32767).astype(np.int16)
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        with wave.open(path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(pcm.tobytes())
        return path

    def _create_circle_image(self, color):
        size = 64
        image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        if color:
            draw.ellipse((8, 8, size - 8, size - 8), fill=color)
        return image

    def _tray_animator(self):
        blink_on = True
        while self.running:
            if self.state == "idle":
                self.icon.icon = self._create_circle_image("#2ecc71")
                time.sleep(0.2)
            elif self.state == "recording":
                self.icon.icon = self._create_circle_image("#e74c3c")
                time.sleep(0.1)
            elif self.state == "processing":
                color = "#2ecc71" if blink_on else None
                self.icon.icon = self._create_circle_image(color)
                blink_on = not blink_on
                time.sleep(0.22)

    def _audio_callback(self, indata, frames, time_info, status):
        if self.is_recording:
            self.audio_frames.append(indata.copy())

    def start_recording(self):
        if self.state != "idle":
            return
        self.audio_frames = []
        self.is_recording = True
        self.state = "recording"

    def stop_recording_and_process(self):
        if not self.is_recording:
            return
        self.is_recording = False
        self.state = "processing"
        threading.Thread(target=self._process_pipeline, daemon=True).start()

    def _extract_text(self, result) -> str:
        if isinstance(result, dict):
            result = result.get("e2e") or result.get("raw")
        if isinstance(result, str):
            return result
        return getattr(result, "text", "") or ""

    def _transcribe(self, wav_path: str, duration: float) -> str:
        if duration > LONGFORM_THRESHOLD and hasattr(self.stt_model, "transcribe_longform"):
            result = self.stt_model.transcribe_longform(wav_path)
            head = result.get("e2e", result) if isinstance(result, dict) else result
            segments = getattr(head, "segments", None)
            if segments:
                return " ".join(seg.text for seg in segments).strip()
            return self._extract_text(head).strip()
        return self._extract_text(self.stt_model.transcribe(wav_path)).strip()

    def _fix_slang(self, text: str) -> str:
        for slang, literary in SLANG_FIXES:
            def repl(m, literary=literary):
                return literary.capitalize() if m.group(0)[0].isupper() else literary
            text = re.sub(rf"\b{slang}\b", repl, text, flags=re.IGNORECASE)
        return text

    def _process_pipeline(self):
        wav_path = None
        try:
            if not self.audio_frames:
                return
            audio_data = np.concatenate(self.audio_frames, axis=0)
            if len(audio_data) < SAMPLE_RATE * 0.25:
                return
            duration = len(audio_data) / SAMPLE_RATE
            wav_path = self._save_temp_wav(audio_data)
            t0 = time.perf_counter()
            raw_text = self._transcribe(wav_path, duration)
            if not raw_text:
                return
            raw_text = self._fix_slang(raw_text)
            log(f"[STT {time.perf_counter() - t0:.2f}s / {duration:.1f}s аудио]: {raw_text}")
            if self.use_llm:
                final_text = self._correct_text_with_llm(raw_text)
                log(f"[LLM]: {final_text}")
            else:
                final_text = raw_text
            self._paste_text(final_text)
        except Exception as e:
            log(f"Ошибка обработки: {e}")
        finally:
            self.state = "idle"
            if wav_path:
                try:
                    os.remove(wav_path)
                except OSError:
                    pass

    def _correct_text_with_llm(self, text):
        payload = {
            "model": LLM_MODEL,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": text},
            ],
            "stream": False,
            "temperature": 0.1,
        }
        try:
            resp = requests.post(LLM_URL, json=payload, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            if "message" in data:
                return data["message"]["content"].strip()
            if "choices" in data:
                return data["choices"][0]["message"]["content"].strip()
        except Exception as e:
            log(f"LLM недоступна, вставляю сырой текст: {e}")
        return text

    def _paste_text(self, text):
        try:
            old_clipboard = pyperclip.paste()
        except Exception:
            old_clipboard = ""
        pyperclip.copy(text)
        time.sleep(0.05)
        keyboard.send("ctrl+v")
        time.sleep(0.12)
        try:
            pyperclip.copy(old_clipboard)
        except Exception:
            pass

    def stop_app(self, icon=None, item=None):
        self.running = False
        self.mouse_hook.stop()
        self.icon.stop()

    def run(self):
        threading.Thread(target=self._tray_animator, daemon=True).start()
        threading.Thread(target=self.mouse_hook.start, args=(lambda: self.running,), daemon=True).start()
        with sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=self._audio_callback
        ):
            self.icon.run()


if __name__ == "__main__":
    app = VoiceTyperApp()
    app.run()