"""One global hotkey (standing mode), registered with Windows.

RegisterHotKey is the ordinary, documented way: no keyboard hook, nothing is
recorded, Windows only tells us when this exact combination is pressed. It needs
a thread with a message loop, which is what Hotkey runs.
"""
from __future__ import annotations

import logging
import threading
from typing import Callable, Optional, Tuple

from . import winapi

log = logging.getLogger(__name__)

MODS = {"ctrl": 0x0002, "alt": 0x0001, "shift": 0x0004, "win": 0x0008}
MOD_NAMES = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win"}
ALIASES = {"control": "ctrl", "windows": "win", "super": "win"}
KEYS = {"Space": 0x20, "PageUp": 0x21, "PageDown": 0x22, "End": 0x23, "Home": 0x24, "Insert": 0x2D, "Pause": 0x13}
KEYS.update({c: ord(c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"})
KEYS.update({f"F{i}": 0x6F + i for i in range(1, 25)})
_BY_LOWER = {k.lower(): k for k in KEYS}


def _split(text: str) -> Tuple[list, str]:
    mods, key = [], ""
    for part in (p.strip().lower() for p in text.split("+")):
        part = ALIASES.get(part, part)
        if part in MODS:
            if part not in mods:
                mods.append(part)
        elif part in _BY_LOWER:
            if key:
                raise ValueError("has more than one main key")
            key = _BY_LOWER[part]
        else:
            raise ValueError(f"has an unknown key, {part!r}" if part else "is not complete")
    if not key:
        raise ValueError("needs a main key, like S or F9")
    if not set(mods) & {"ctrl", "alt", "win"}:
        raise ValueError("needs Ctrl, Alt or Win")
    return [m for m in MODS if m in mods], key


def normalise(text: str) -> str:
    """'control + alt+s' -> 'Ctrl+Alt+S'. Empty stays empty (no hotkey). Raises ValueError."""
    if not text.strip():
        return ""
    mods, key = _split(text)
    return "+".join([MOD_NAMES[m] for m in mods] + [key])


def codes(text: str) -> Tuple[int, int]:
    """(modifier flags, virtual key code) for RegisterHotKey."""
    mods, key = _split(text)
    return sum(MODS[m] for m in mods), KEYS[key]


class Hotkey:
    """Calls callback (on its own thread!) whenever the combination is pressed."""

    def __init__(self, callback: Callable[[], None]):
        self.callback = callback
        self.combo = ""
        self._thread: Optional[threading.Thread] = None
        self._tid = 0

    def set(self, combo: str) -> bool:
        """Switch to a new combination ('' = none). False if another program already owns it."""
        self.stop()
        self.combo = combo
        if not combo or not winapi.IS_WINDOWS:
            return True
        ready = threading.Event()
        result = {"ok": False}
        self._thread = threading.Thread(target=self._run, args=(combo, ready, result), name="hotkey", daemon=True)
        self._thread.start()
        ready.wait(2)
        if result["ok"]:
            log.info("hotkey %s registered", combo)
        else:
            log.warning("hotkey %s could not be registered (used by another program?)", combo)
        return result["ok"]

    def _run(self, combo: str, ready: threading.Event, result: dict) -> None:
        try:
            self._tid = winapi.hotkey_thread_id()
            result["ok"] = winapi.register_hotkey(*codes(combo))
        except Exception:
            log.exception("hotkey registration failed")
        finally:
            ready.set()
        if not result["ok"]:
            return
        try:
            while winapi.wait_hotkey():
                try:
                    self.callback()
                except Exception:
                    log.exception("hotkey callback failed")
        finally:
            winapi.unregister_hotkey()

    def stop(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            winapi.stop_hotkey_thread(self._tid)
            self._thread.join(2)  # it must let go of the old combination before we register again
        self._thread = None
        self._tid = 0
