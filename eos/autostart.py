"""Start with Windows via the per-user registry Run key (no admin rights needed)."""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import List, Optional

log = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "Eos"
LAUNCHER = Path(__file__).resolve().parent.parent / "run_eos.pyw"

try:
    import winreg
except ImportError:
    winreg = None


def _pythonw() -> str:
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    return str(pyw if pyw.exists() else exe)


def launch_args(console: bool = False) -> List[str]:
    """Command that starts Eos. console=False uses pythonw (no window)."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable if console else _pythonw(), str(LAUNCHER)]


def startup_command() -> str:
    return " ".join(f'"{a}"' for a in launch_args(console=False))


def current_value() -> Optional[str]:
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, VALUE)[0]
    except OSError:
        return None


def is_enabled() -> bool:
    return current_value() is not None


def set_enabled(on: bool) -> None:
    if winreg is None:
        log.info("autostart: not on Windows, ignoring")
        return
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, VALUE, 0, winreg.REG_SZ, startup_command())
            log.info("autostart: enabled -> %s", startup_command())
        else:
            try:
                winreg.DeleteValue(k, VALUE)
                log.info("autostart: disabled")
            except FileNotFoundError:
                pass


def sync(on: bool) -> None:
    """Make the registry match the setting (and refresh the path if the folder moved)."""
    try:
        cur = current_value()
        if on and cur != startup_command():
            set_enabled(True)
        elif not on and cur is not None:
            set_enabled(False)
    except OSError:
        log.exception("autostart: could not update the registry")
