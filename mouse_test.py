import ctypes
from ctypes import wintypes
import threading
import pystray
from PIL import Image, ImageDraw

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# Обязательно задаем типы аргументов и возвращаемых значений для 64-битной Windows
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, ctypes.c_void_p, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t

WH_MOUSE_LL = 14
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
XBUTTON1 = 0x0001

class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]

HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

def create_circle_icon(color):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((8, 8, 56, 56), fill=color)
    return img

def on_xbutton1_down():
    print(">>> XBUTTON1 НАЖАТА: Старт записи")
    icon.icon = create_circle_icon("red")

def on_xbutton1_up():
    print("<<< XBUTTON1 ОТПУЩЕНА: Стоп записи")
    icon.icon = create_circle_icon("green")

def low_level_mouse_proc(nCode, wParam, lParam):
    if nCode >= 0 and wParam in (WM_XBUTTONDOWN, WM_XBUTTONUP):
        info = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
        xbutton = (info.mouseData >> 16) & 0xFFFF

        if xbutton == XBUTTON1:
            if wParam == WM_XBUTTONDOWN:
                on_xbutton1_down()
            else:
                on_xbutton1_up()
            return 1  # Блокируем стандартное "Назад"

    return user32.CallNextHookEx(None, nCode, wParam, lParam)

# Сохраняем ссылку глобально, чтобы GC не удалил коллбэк!
hook_callback = HOOKPROC(low_level_mouse_proc)

def mouse_hook_thread():
    hook_id = user32.SetWindowsHookExW(WH_MOUSE_LL, hook_callback, None, 0)
    if not hook_id:
        print(f"Ошибка установки хука: {kernel32.GetLastError()}")
        return

    print("Хук мыши успешно запущен в фоне")
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))

    user32.UnhookWindowsHookEx(hook_id)

def on_quit(icon, item):
    icon.stop()

icon = pystray.Icon("VoiceTyper", create_circle_icon("green"), "VoiceTyper", menu=pystray.Menu(
    pystray.MenuItem("Выход", on_quit)
))

if __name__ == "__main__":
    t = threading.Thread(target=mouse_hook_thread, daemon=True)
    t.start()
    icon.run()
