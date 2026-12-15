"""Windows: низкоуровневый хук мыши и клавиатуры через WinAPI."""
import ctypes
from ctypes import wintypes

WH_MOUSE_LL = 14
WH_KEYBOARD_LL = 13

WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MBUTTONDBLCLK = 0x0209
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_XBUTTONDBLCLK = 0x020D

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105

VK_LMENU = 0xA4   # Левый Alt
VK_CONTROL = 0x11
VK_V = 0x56
VK_F24 = 0x87     # Неиспользуемая клавиша, чтобы сбить активацию меню по Alt
KEYEVENTF_KEYUP = 0x0002
LLKHF_INJECTED = 0x10  # флаг синтетического события в KBDLLHOOKSTRUCT.flags

MOUSE_TRIGGERS = {
    "middle":   dict(down=(WM_MBUTTONDOWN, WM_MBUTTONDBLCLK), up=(WM_MBUTTONUP,),
                     code=None, label="Мышь: средняя (блокирует новую вкладку!)"),
    "xbutton1": dict(down=(WM_XBUTTONDOWN, WM_XBUTTONDBLCLK), up=(WM_XBUTTONUP,),
                     code=0x0001, label="Мышь: боковая «Назад»"),
    "xbutton2": dict(down=(WM_XBUTTONDOWN, WM_XBUTTONDBLCLK), up=(WM_XBUTTONUP,),
                     code=0x0002, label="Мышь: боковая «Вперёд»"),
}

KEY_TRIGGERS = {
    "lalt":     dict(vk=VK_LMENU, cancel_on_combo=True, label="Левый Alt (удерживать)"),
}

TRIGGERS = {**MOUSE_TRIGGERS, **KEY_TRIGGERS}
DEFAULT_TRIGGER = "middle"

def paste_ctrl_v():
    """Отправляет Ctrl+V через WinAPI независимо от раскладки и сбрасывает залипший Alt."""
    user32.keybd_event(VK_LMENU, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(VK_V, 0, 0, 0)
    user32.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, ctypes.c_void_p, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class MouseHook:
    def __init__(self, on_down, on_up, trigger_key=DEFAULT_TRIGGER, log_fn=print):
        self.on_down = on_down
        self.on_up = on_up
        self.trigger_key = trigger_key
        self.log = log_fn
        self._hook_thread_id = None
        self._mouse_proc = None
        self._kb_proc = None
        self._mouse_hook_id = None
        self._kb_hook_id = None
        self._is_recording = lambda: False
        self._combo_cancelled = False

    def start(self, running_flag):
        self._hook_thread_id = kernel32.GetCurrentThreadId()

        def low_level_mouse_proc(nCode, wParam, lParam):
            if nCode >= 0:
                t = TRIGGERS.get(self.trigger_key, {})
                if "down" in t and (wParam in t["down"] or wParam in t["up"]):
                    info = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                    code = (info.mouseData >> 16) & 0xFFFF
                    if t["code"] is None or code == t["code"]:
                        if wParam in t["down"]:
                            self.on_down()
                        else:
                            self.on_up()
                        return 1
            return user32.CallNextHookEx(None, nCode, wParam, lParam)

        def low_level_kb_proc(nCode, wParam, lParam):
            if nCode >= 0:
                t = TRIGGERS.get(self.trigger_key, {})
                if "vk" in t:
                    info = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    # синтетика (наши F24/Ctrl+V, чужие макросы) не трогает триггер
                    if info.flags & LLKHF_INJECTED:
                        return user32.CallNextHookEx(None, nCode, wParam, lParam)
                    is_down = wParam in (WM_KEYDOWN, WM_SYSKEYDOWN)
                    is_up = wParam in (WM_KEYUP, WM_SYSKEYUP)

                    if info.vkCode == t["vk"]:
                        if is_down and not self._is_recording() and not self._combo_cancelled:
                            self.on_down()
                        elif is_up:
                            was_recording = self._is_recording()
                            self._combo_cancelled = False
                            if was_recording:
                                # Подавляем активацию системного меню окна от одиночного Alt
                                user32.keybd_event(VK_F24, 0, 0, 0)
                                user32.keybd_event(VK_F24, 0, KEYEVENTF_KEYUP, 0)
                                self.on_up()
                    elif is_down and t.get("cancel_on_combo") and self._is_recording():
                        # Нажали другую клавишу (например Alt+Tab) — отменяем запись
                        self._combo_cancelled = True
                        self.on_up(cancel=True)
                        self.log("Комбо отменено")
            return user32.CallNextHookEx(None, nCode, wParam, lParam)

        self._mouse_proc = HOOKPROC(low_level_mouse_proc)
        self._kb_proc = HOOKPROC(low_level_kb_proc)

        self._mouse_hook_id = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_proc, None, 0)
        self._kb_hook_id = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kb_proc, None, 0)

        if not self._mouse_hook_id or not self._kb_hook_id:
            self.log(f"Не удалось установить хук: {kernel32.GetLastError()}")
            return

        self.log(f"Хук установлен, кнопка записи: {TRIGGERS[self.trigger_key]['label']}.")

        msg = wintypes.MSG()
        while running_flag() and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._mouse_hook_id:
            user32.UnhookWindowsHookEx(self._mouse_hook_id)
        if self._kb_hook_id:
            user32.UnhookWindowsHookEx(self._kb_hook_id)

    def stop(self):
        if self._hook_thread_id:
            user32.PostThreadMessageW(self._hook_thread_id, 0x0012, 0, 0)

    def set_trigger(self, key):
        self.trigger_key = key
        self._combo_cancelled = False
