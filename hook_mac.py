"""macOS: хук мыши и клавиатуры через Quartz CGEvent tap."""
import Quartz

# Коды кнопок мыши в Quartz
MOUSE_BUTTONS = {
    "middle":   dict(down=(Quartz.kCGEventOtherMouseDown,), up=(Quartz.kCGEventOtherMouseUp,),
                     button=2, label="Мышь: средняя (блокирует новую вкладку!)"),
    "xbutton1": dict(down=(Quartz.kCGEventOtherMouseDown,), up=(Quartz.kCGEventOtherMouseUp,),
                     button=3, label="Мышь: боковая «Назад»"),
    "xbutton2": dict(down=(Quartz.kCGEventOtherMouseDown,), up=(Quartz.kCGEventOtherMouseUp,),
                     button=4, label="Мышь: боковая «Вперёд»"),
}

# Клавиатурные триггеры: keycode, флаг модификатора, отменять при комбо?
KEY_TRIGGERS = {
    "loption":  dict(keycode=58, flag=Quartz.kCGEventFlagMaskAlternate,
                     cancel_on_combo=True, label="Левый Option (удерживать)"),
}

TRIGGERS = {**MOUSE_BUTTONS, **KEY_TRIGGERS}
DEFAULT_TRIGGER = "loption"


def paste_cmd_v():
    """Отправляет Cmd+V через Quartz независимо от текущей раскладки."""
    v_keycode = 9  # kVK_ANSI_V (физическая клавиша V)
    src = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStateHIDSystemState)

    key_down = Quartz.CGEventCreateKeyboardEvent(src, v_keycode, True)
    Quartz.CGEventSetFlags(key_down, Quartz.kCGEventFlagMaskCommand)

    key_up = Quartz.CGEventCreateKeyboardEvent(src, v_keycode, False)
    Quartz.CGEventSetFlags(key_up, Quartz.kCGEventFlagMaskCommand)

    Quartz.CGEventPost(Quartz.kCGHIDEventTap, key_down)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, key_up)


class MouseHook:
    def __init__(self, on_down, on_up, trigger_key=DEFAULT_TRIGGER, log_fn=print):
        self.on_down = on_down
        self.on_up = on_up
        self.trigger_key = trigger_key
        self.log = log_fn
        self._tap = None
        self._run_loop_source = None
        self._cf_run_loop = None
        self._running_flag = lambda: False
        self._reload_requested = False
        self._is_recording = lambda: False
        self._combo_cancelled = False

    def _build_mask(self, trigger):
        mask = 0
        if "button" in trigger:
            mask |= Quartz.CGEventMaskBit(Quartz.kCGEventOtherMouseDown)
            mask |= Quartz.CGEventMaskBit(Quartz.kCGEventOtherMouseUp)
        if "keycode" in trigger:
            mask |= Quartz.CGEventMaskBit(Quartz.kCGEventFlagsChanged)
            if trigger.get("cancel_on_combo"):
                mask |= Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown)
        return mask

    def start(self, running_flag):
        self._running_flag = running_flag
        self._cf_run_loop = Quartz.CFRunLoopGetCurrent()

        while self._running_flag():
            self._reload_requested = False
            trigger = TRIGGERS.get(self.trigger_key)
            if not trigger:
                self.log(f"Неизвестный триггер: {self.trigger_key}")
                return

            mask = self._build_mask(trigger)

            def callback(proxy, event_type, event, refcon):
                # Если macOS временно отключила тап по таймауту — включаем обратно
                if event_type in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
                    if self._tap:
                        Quartz.CGEventTapEnable(self._tap, True)
                    return event

                # Клавиатурные события
                if "keycode" in trigger and event_type in (Quartz.kCGEventFlagsChanged, Quartz.kCGEventKeyDown):
                    keycode = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)

                    if (event_type == Quartz.kCGEventKeyDown
                            and trigger.get("cancel_on_combo")
                            and self._is_recording()):
                        self._combo_cancelled = True
                        self.on_up(cancel=True)
                        self.log("Комбо отменено")
                        return event

                    if keycode == trigger["keycode"]:
                        flags = Quartz.CGEventGetFlags(event)
                        pressed = bool(flags & trigger["flag"])
                        if pressed:
                            if not self._is_recording() and not self._combo_cancelled:
                                self.on_down()
                        else:
                            self._combo_cancelled = False
                            if self._is_recording():
                                self.on_up()
                    return event

                # Мышиные события
                if "button" in trigger and event_type in trigger.get("down", ()) + trigger.get("up", ()):
                    button = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGMouseEventButtonNumber)
                    if button == trigger["button"]:
                        if event_type in trigger.get("down", ()):
                            self.on_down()
                        else:
                            self.on_up()
                        return None
                    return event

                return event

            self._tap = Quartz.CGEventTapCreate(
                Quartz.kCGHIDEventTap,
                Quartz.kCGHeadInsertEventTap,
                Quartz.kCGEventTapOptionDefault,
                mask,
                callback,
                None
            )

            if not self._tap:
                self.log("ОШИБКА: Не удалось создать event tap! Выдайте права Accessibility и Input Monitoring для Terminal/Python.")
                return

            self._run_loop_source = Quartz.CFMachPortCreateRunLoopSource(None, self._tap, 0)
            Quartz.CFRunLoopAddSource(self._cf_run_loop, self._run_loop_source, Quartz.kCFRunLoopCommonModes)
            Quartz.CGEventTapEnable(self._tap, True)
            self.log(f"Хук установлен, триггер: {trigger['label']}")

            while self._running_flag() and not self._reload_requested:
                Quartz.CFRunLoopRunInMode(Quartz.kCFRunLoopDefaultMode, 0.1, True)

            self._cleanup_tap()

    def _cleanup_tap(self):
        if self._tap:
            Quartz.CGEventTapEnable(self._tap, False)
            if self._cf_run_loop and self._run_loop_source:
                Quartz.CFRunLoopRemoveSource(self._cf_run_loop, self._run_loop_source, Quartz.kCFRunLoopCommonModes)
            self._tap = None
            self._run_loop_source = None

    def stop(self):
        self._cleanup_tap()
        if self._cf_run_loop:
            Quartz.CFRunLoopStop(self._cf_run_loop)

    def set_trigger(self, key):
        self.trigger_key = key
        self._combo_cancelled = False
        self._reload_requested = True
        if self._cf_run_loop:
            Quartz.CFRunLoopStop(self._cf_run_loop)
