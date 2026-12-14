"""Windows: низкоуровневый хук мыши через WinAPI."""
import ctypes
from ctypes import wintypes
import threading

WH_MOUSE_LL = 14
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MBUTTONDBLCLK = 0x0209
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_XBUTTONDBLCLK = 0x020D

TRIGGERS = {
    "middle":   dict(down=(WM_MBUTTONDOWN, WM_MBUTTONDBLCLK), up=(WM_MBUTTONUP,),
                     code=None, label="Мышь: средняя (блокирует новую вкладку!)"),
    "xbutton1": dict(down=(WM_XBUTTONDOWN, WM_XBUTTONDBLCLK), up=(WM_XBUTTONUP,),
                     code=0x0001, label="Мышь: боковая «Назад»"),
    "xbutton2": dict(down=(WM_XBUTTONDOWN, WM_XBUTTONDBLCLK), up=(WM_XBUTTONUP,),
                     code=0x0002, label="Мышь: боковая «Вперёд»"),
}
DEFAULT_TRIGGER = "xbutton1"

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


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class MouseHook:
    def __init__(self, on_down, on_up, trigger_key="xbutton1", log_fn=print):
        self.on_down = on_down
        self.on_up = on_up
        self.trigger_key = trigger_key
        self.log = log_fn
        self._hook_thread_id = None
        self._hook_proc = None
        self._hook_id = None

    def start(self, running_flag):
        self._hook_thread_id = kernel32.GetCurrentThreadId()

        def low_level_mouse_proc(nCode, wParam, lParam):
            if nCode >= 0:
                t = TRIGGERS[self.trigger_key]
                if wParam in t["down"] or wParam in t["up"]:
                    info = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                    code = (info.mouseData >> 16) & 0xFFFF
                    if t["code"] is None or code == t["code"]:
                        if wParam in t["down"]:
                            self.on_down()
                        else:
                            self.on_up()
                        return 1
            return user32.CallNextHookEx(None, nCode, wParam, lParam)

        self._hook_proc = HOOKPROC(low_level_mouse_proc)
        self._hook_id = user32.SetWindowsHookExW(WH_MOUSE_LL, self._hook_proc, None, 0)
        if not self._hook_id:
            self.log(f"Не удалось установить хук мыши: {kernel32.GetLastError()}")
            return
        self.log(f"Хук мыши установлен, кнопка записи: {TRIGGERS[self.trigger_key]['label']}.")

        msg = wintypes.MSG()
        while running_flag() and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.UnhookWindowsHookEx(self._hook_id)

    def stop(self):
        if self._hook_thread_id:
            user32.PostThreadMessageW(self._hook_thread_id, 0x0012, 0, 0)  # WM_QUIT

    def set_trigger(self, key):
        self.trigger_key = key