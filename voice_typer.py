import os
import sys
import time
import signal
from pathlib import Path

# 1. На macOS инициализируем AppKit СТРОГО ДО импорта torch, gigaam и sounddevice!
if sys.platform == "darwin":
    import AppKit
    import Foundation
    import objc
    _MAC_APP = AppKit.NSApplication.sharedApplication()
    _MAC_APP.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
    _MAC_STATUS_ITEM = AppKit.NSStatusBar.systemStatusBar().statusItemWithLength_(28.0)
    _MAC_STATUS_ITEM.button().setTitle_("●")
    _MAC_APP.activateIgnoringOtherApps_(True)

import wave
import tempfile
import logging
import json
import re
import threading
import numpy as np
import sounddevice as sd
import requests
import pyperclip
import pystray
import gigaam
import shutil
from PIL import Image, ImageDraw

# Платформенный хук, вставка и трей
if sys.platform == "win32":
    import pystray
    from hook_win import MouseHook, TRIGGERS, DEFAULT_TRIGGER, paste_ctrl_v
elif sys.platform == "darwin":
    import AppKit
    import Foundation
    from hook_mac import MouseHook, TRIGGERS, DEFAULT_TRIGGER, paste_cmd_v
else:
    raise NotImplementedError(f"Platform {sys.platform} not supported yet")


# Кэш моделей и PATH для ffmpeg (Windows: BASE_DIR/ffmpeg.exe, macOS: Homebrew / системный)
BASE_DIR = Path(__file__).resolve().parent
CACHE_DIR = BASE_DIR / "models_cache"
CACHE_DIR.mkdir(exist_ok=True)

TMP_DIR = BASE_DIR / "tmp"
TMP_DIR.mkdir(exist_ok=True)

PID_FILE = BASE_DIR / "voice_typer.pid"

def ensure_single_instance():
    if PID_FILE.exists():
        try:
            old_pid = int(PID_FILE.read_text().strip())
            if old_pid != os.getpid():
                os.kill(old_pid, signal.SIGTERM)
                time.sleep(0.3)
        except (ValueError, ProcessLookupError, PermissionError, OSError):
            pass
    PID_FILE.write_text(str(os.getpid()))

os.environ["HF_HOME"] = str(CACHE_DIR / "hf")
os.environ["TORCH_HOME"] = str(CACHE_DIR / "torch")

extra_paths = [str(BASE_DIR)]
if sys.platform == "darwin":
    extra_paths.extend(["/opt/homebrew/bin", "/usr/local/bin"])
os.environ["PATH"] = os.pathsep.join(extra_paths) + os.pathsep + os.environ.get("PATH", "")

# Настройки по умолчанию (используются для создания config.json при первом запуске)
CONFIG_PATH = BASE_DIR / "config.json"

DEFAULT_CONFIG = {
    "trigger": DEFAULT_TRIGGER,
    "sample_rate": 16000,
    "model_candidates": ["v4_rnnt", "v3_e2e_rnnt", "v2_rnnt"],
    "longform_threshold": 25.0,
    "use_llm": False,
    "llm_url": "http://localhost:12000/v1/chat/completions",
    "llm_model": r"Qwen3VL-8B-Instruct-Q8_0.gguf",
    "use_log": False,
    "max_record_seconds": 900,
    "min_free_mb": 50,    
    "slang_fixes": [
        ["чё", "что"],
        ["ничё", "ничего"],
    ],
    "system_prompt": (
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
    ),
}

def load_config() -> dict:
    cfg = DEFAULT_CONFIG.copy()
    need_save = not CONFIG_PATH.exists()
    if not need_save:
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception as e:
            print(f"Ошибка чтения config.json, используются настройки по умолчанию: {e}")

    if cfg.get("trigger") not in TRIGGERS:
        cfg["trigger"] = DEFAULT_TRIGGER
        need_save = True

    if need_save:
        try:
            CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            print(f"Не удалось создать config.json: {e}")
    return cfg


CONFIG = load_config()

if CONFIG["use_log"]:
    logging.basicConfig(
        filename=str(BASE_DIR / "voice_typer.log"),
        level=logging.INFO,
        format="%(asctime)s %(message)s",
    )

    def _log_uncaught(exc_type, exc_value, exc_tb):
        logging.error("Uncaught exception", exc_info=(exc_type, exc_value, exc_tb))

    sys.excepthook = _log_uncaught
    threading.excepthook = lambda args: logging.error(
        "Thread exception", exc_info=(args.exc_type, args.exc_value, args.exc_traceback)
    )

def log(msg):
    try:
        print(msg, flush=True)
    except Exception:
        pass
    if CONFIG["use_log"]:
        logging.info(msg)

if sys.platform == "darwin":
    import objc

    class _MacMenuDelegate(Foundation.NSObject):
        def initWithApp_(self, app):
            self = objc.super(_MacMenuDelegate, self).init()
            if self is None:
                return None
            self.app = app
            return self

        def selectTrigger_(self, sender):
            key = sender.representedObject()
            self.app._set_trigger(key)(None, None)

        def toggleLLM_(self, sender):
            self.app._toggle_llm()

        def quitApp_(self, sender):
            self.app.stop_app()

        def menuNeedsUpdate_(self, menu):
            for item in menu.itemArray():
                if item.title() == "LLM-коррекция":
                    item.setState_(AppKit.NSControlStateValueOn if self.app.use_llm else AppKit.NSControlStateValueOff)
                elif item.hasSubmenu():
                    for sub in item.submenu().itemArray():
                        is_sel = (sub.representedObject() == self.app.trigger)
                        sub.setState_(AppKit.NSControlStateValueOn if is_sel else AppKit.NSControlStateValueOff)

        def onTimer_(self, timer):
            self.app._mac_tick()

    import objc

    class MacStatusBar:
        def __init__(self, app):
            self.app = app
            self._last_visual = None
            self._blink_on = True

            self.ns_app = _MAC_APP
            self.status_bar = AppKit.NSStatusBar.systemStatusBar()
            self.status_item = _MAC_STATUS_ITEM
            self.status_item.setVisible_(True)

            self.delegate = _MacMenuDelegate.alloc().initWithApp_(app)

            menu = AppKit.NSMenu.alloc().init()
            menu.setDelegate_(self.delegate)

            trigger_root = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Кнопка записи", None, "")
            trigger_sub = AppKit.NSMenu.alloc().init()
            for k, v in TRIGGERS.items():
                mi = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(v["label"], "selectTrigger:", "")
                mi.setTarget_(self.delegate)
                mi.setRepresentedObject_(k)
                trigger_sub.addItem_(mi)
            trigger_root.setSubmenu_(trigger_sub)
            menu.addItem_(trigger_root)

            llm_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("LLM-коррекция", "toggleLLM:", "")
            llm_item.setTarget_(self.delegate)
            menu.addItem_(llm_item)

            menu.addItem_(AppKit.NSMenuItem.separatorItem())

            quit_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Выход", "quitApp:", "")
            quit_item.setTarget_(self.delegate)
            menu.addItem_(quit_item)

            self.status_item.setMenu_(menu)
            self.set_circle("#2ecc71", 1.0)

        def set_circle(self, hex_color, alpha=1.0):
            r = int(hex_color[1:3], 16) / 255.0
            g = int(hex_color[3:5], 16) / 255.0
            b = int(hex_color[5:7], 16) / 255.0
            color = AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(r, g, b, alpha)
            font = AppKit.NSFont.systemFontOfSize_(16.0)
            attrs = {
                AppKit.NSForegroundColorAttributeName: color,
                AppKit.NSFontAttributeName: font,
            }
            title = Foundation.NSAttributedString.alloc().initWithString_attributes_("●", attrs)
            btn = self.status_item.button()
            if btn:
                btn.setAttributedTitle_(title)

        def tick(self):
            if not self.app.running:
                self.ns_app.terminate_(None)
                return
            state = self.app.state
            if state == "idle":
                if self._last_visual != "idle":
                    self.set_circle("#2ecc71", 1.0)
                    self._last_visual = "idle"
            elif state == "recording":
                if self._last_visual != "recording":
                    self.set_circle("#e74c3c", 1.0)
                    self._last_visual = "recording"
            elif state == "processing":
                vis = f"proc_{self._blink_on}"
                if self._last_visual != vis:
                    self.set_circle("#2ecc71", 1.0 if self._blink_on else 0.25)
                    self._last_visual = vis
                self._blink_on = not self._blink_on

        def run(self):
            self._timer = Foundation.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                0.15, self.delegate, "onTimer:", None, True
            )
            self.ns_app.activateIgnoringOtherApps_(True)
            self.ns_app.run()

        def stop(self):
            self.status_bar.removeStatusItem_(self.status_item)

class VoiceTyperApp:
    def __init__(self):
        self.state = "idle"
        self.is_recording = False
        self.audio_frames = []
        self.running = True
        self.config = CONFIG
        self.use_llm = self.config["use_llm"]
        self.trigger = self.config["trigger"]
        self._recorded_samples = 0
        self._guard_samples = 0

        ffmpeg_path = shutil.which("ffmpeg")
        if ffmpeg_path:
            log(f"FFmpeg найден: {ffmpeg_path}")
        else:
            log("ВНИМАНИЕ: ffmpeg не найден!")

        log(f"Загрузка модели GigaAM в {CACHE_DIR}...")
        for candidate in self.config["model_candidates"]:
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
        self.mouse_hook._is_recording = lambda: self.is_recording  # для отмены комбо на Маке

        if sys.platform == "win32":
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
        else:
            self.icon = MacStatusBar(self)

    def _toggle_llm(self, icon=None, item=None):
        self.use_llm = not self.use_llm
        self.config["use_llm"] = self.use_llm
        self._save_config()
        log(f"LLM-коррекция: {'вкл' if self.use_llm else 'выкл'}")

    def _set_trigger(self, key):
        def action(icon, item):
            self.trigger = key
            self.config["trigger"] = key
            self.mouse_hook.set_trigger(key)
            self._save_config()
            log(f"Кнопка записи переключена: {TRIGGERS[key]['label']}")
        return action

    def _save_config(self):
        try:
            CONFIG_PATH.write_text(
                json.dumps(self.config, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as e:
            log(f"Не удалось сохранить config.json: {e}")

    def _save_temp_wav(self, audio_data: np.ndarray) -> str:
        pcm = np.clip(audio_data.flatten() * 32767.0, -32768, 32767).astype(np.int16)
        fd, path = tempfile.mkstemp(suffix=".wav", dir=str(TMP_DIR))
        os.close(fd)
        with wave.open(path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.config["sample_rate"])
            wf.writeframes(pcm.tobytes())
        return path

    def _create_circle_image(self, color):
        # На macOS Retina-бар имеет высоту ~22pt (44px), на Windows трей 16-32px
        size = 44 if sys.platform == "darwin" else 64
        pad = 6 if sys.platform == "darwin" else 8
        image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        if color:
            draw.ellipse((pad, pad, size - pad, size - pad), fill=color)
        return image

    def _tray_animator(self):
        blink_on = True
        last_visual = None
        while self.running:
            if self.state == "idle":
                visual = "idle"
                if visual != last_visual:
                    self.icon.icon = self._create_circle_image("#2ecc71")
                    last_visual = visual
                time.sleep(0.2)
            elif self.state == "recording":
                visual = "recording"
                if visual != last_visual:
                    self.icon.icon = self._create_circle_image("#e74c3c")
                    last_visual = visual
                time.sleep(0.1)
            elif self.state == "processing":
                visual = f"proc_{blink_on}"
                if visual != last_visual:
                    color = "#2ecc71" if blink_on else (46, 204, 113, 60)
                    self.icon.icon = self._create_circle_image(color)
                    last_visual = visual
                blink_on = not blink_on
                time.sleep(0.22)

    def _audio_callback(self, indata, frames, time_info, status):
        if not self.is_recording:
            return
        self.audio_frames.append(indata.copy())
        sr = self.config["sample_rate"]
        self._recorded_samples += len(indata)
        self._guard_samples += len(indata)
        # RAM: предел собственного буфера — по достижении распознаём и ВСТАВЛЯЕМ
        if self._recorded_samples >= self.config["max_record_seconds"] * sr:
            log("Лимит записи достигнут — распознаю и вставляю накопленное")
            self.stop_recording_and_process()   # без cancel → пойдёт в пайплайн и вставится
            return
        # Диск: раз в ~5 с — тут по-прежнему отмена (писать всё равно некуда)
        if self._guard_samples >= sr * 5:
            self._guard_samples = 0
            free_mb = shutil.disk_usage(TMP_DIR).free / (1024 * 1024)
            if free_mb < self.config["min_free_mb"]:
                log(f"Мало места на диске проекта ({free_mb:.0f} МБ) — отменяю запись")
                self.stop_recording_and_process(cancel=True)

    def start_recording(self):
        if self.state != "idle":
            return
        self.audio_frames = []
        self._recorded_samples = 0
        self._guard_samples = 0
        self.is_recording = True
        self.state = "recording"

    def stop_recording_and_process(self, cancel=False):
        if not self.is_recording:
            return
        self.is_recording = False
        if cancel:
            self.audio_frames = []
            self.state = "idle"
            return
        self.state = "processing"
        threading.Thread(target=self._process_pipeline, daemon=True).start()


    def _extract_text(self, result) -> str:
        if isinstance(result, dict):
            result = result.get("e2e") or result.get("raw")
        if isinstance(result, str):
            return result
        return getattr(result, "text", "") or ""

    def _transcribe(self, wav_path: str, duration: float) -> str:
        if duration > self.config["longform_threshold"] and hasattr(self.stt_model, "transcribe_longform"):
            result = self.stt_model.transcribe_longform(wav_path)
            head = result.get("e2e", result) if isinstance(result, dict) else result
            segments = getattr(head, "segments", None)
            if segments:
                return " ".join(seg.text for seg in segments).strip()
            return self._extract_text(head).strip()
        return self._extract_text(self.stt_model.transcribe(wav_path)).strip()

    def _fix_slang(self, text: str) -> str:
        for slang, literary in self.config["slang_fixes"]:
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
            sample_rate = self.config["sample_rate"]
            if len(audio_data) < sample_rate * 0.25:
                return
            duration = len(audio_data) / sample_rate
            need_mb = (len(audio_data) * 2) / (1024 * 1024)   # int16 mono
            free_mb = shutil.disk_usage(TMP_DIR).free / (1024 * 1024)
            if free_mb < need_mb + self.config["min_free_mb"]:
                log(f"Мало места: свободно {free_mb:.0f} МБ, нужно ~{need_mb:.0f} + запас. Пропускаю.")
                return   # finally вернёт state=idle            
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
            "model": self.config["llm_model"],
            "messages": [
                {"role": "system", "content": self.config["system_prompt"]},
                {"role": "user", "content": text},
            ],
            "stream": False,
            "temperature": 0.1,
        }
        try:
            resp = requests.post(self.config["llm_url"], json=payload, timeout=15)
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
        if sys.platform == "win32":
            paste_ctrl_v()
        elif sys.platform == "darwin":
            paste_cmd_v()
        time.sleep(0.15)
        try:
            pyperclip.copy(old_clipboard)
        except Exception:
            pass

    def _audio_worker(self):
        with sd.InputStream(
            samplerate=self.config["sample_rate"], channels=1, dtype="float32", callback=self._audio_callback
        ):
            while self.running:
                time.sleep(0.1)

    def stop_app(self, icon=None, item=None):
        self.running = False
        self.mouse_hook.stop()
        self.icon.stop()
        try:
            PID_FILE.unlink(missing_ok=True)
        except Exception:
            pass

    def _mac_tick(self):
        if sys.platform == "darwin":
            self.icon.tick()

    def run(self):
        threading.Thread(target=self.mouse_hook.start, args=(lambda: self.running,), daemon=True).start()
        threading.Thread(target=self._audio_worker, daemon=True).start()
        if sys.platform == "win32":
            threading.Thread(target=self._tray_animator, daemon=True).start()
        self.icon.run()


if __name__ == "__main__":
    ensure_single_instance()

    # на старте (после ensure_single_instance) сносим осиротевшие WAV от прошлых крашей
    for f in TMP_DIR.glob("*.wav"):
        f.unlink(missing_ok=True)

    app = VoiceTyperApp()
    app.run()