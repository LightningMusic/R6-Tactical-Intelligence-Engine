"""
Keys that work while the game has the screen, through Windows' own RegisterHotKey.

Windows tells this app when the key is pressed. Nothing is hooked, injected or read from the game, which is what
anti-cheat bans people for; keep it that way (no keyboard hooks, no overlay inside the game).
"""
from __future__ import annotations

import sys
import threading
from typing import Callable

KEYS = {**{f"F{n}": 0x6F + n for n in range(1, 12)},          # F12 is reserved by Windows for debuggers
        "Insert": 0x2D, "Home": 0x24, "End": 0x23, "Page Up": 0x21, "Page Down": 0x22, "Pause": 0x13}
OFF = "Off"
_CTRL, _NOREPEAT = 0x0002, 0x4000
_WM_HOTKEY, _WM_QUIT = 0x0312, 0x0012


class GlobalHotkeys:
    """key: on_press(), Ctrl+key: on_ctrl(). The callbacks run on this object's own thread."""

    def __init__(self, on_press: Callable[[], None], on_ctrl: Callable[[], None]) -> None:
        self._callbacks = {1: on_press, 2: on_ctrl}
        self._thread: threading.Thread | None = None
        self._thread_id = 0

    def listen(self, key: str) -> list[str]:
        """Switches to this key. Returns the ones Windows refused because another program has them."""
        self.stop()
        vk = KEYS.get(key)
        if vk is None or not sys.platform.startswith("win"):
            return []
        refused: list[str] = []
        ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(key, vk, refused, ready), daemon=True, name="Hotkeys")
        self._thread.start()
        ready.wait(3)
        return refused

    def stop(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
            self._thread.join(3)
        self._thread = None

    def _run(self, key: str, vk: int, refused: list[str], ready: threading.Event) -> None:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)          # gives this thread a message queue
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        held = []
        for ident, mods, name in ((1, 0, key), (2, _CTRL, f"Ctrl+{key}")):
            if user32.RegisterHotKey(None, ident, mods | _NOREPEAT, vk):
                held.append(ident)
            else:
                refused.append(name)
        ready.set()
        while held and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == _WM_HOTKEY and msg.wParam in self._callbacks:
                try:
                    self._callbacks[msg.wParam]()
                except Exception as e:                                  # noqa: BLE001 - the key must keep working
                    print(f"[Hotkey] {e}")
        for ident in held:
            user32.UnregisterHotKey(None, ident)